#!/usr/bin/env python3
"""
Create the IAM execution role required for AgentCore Runtime.

This role allows the AgentCore service to:
  - Assume the role to run the MCP server
  - Write CloudWatch logs
  - (Optional) Read Secrets Manager for Doris credentials

Usage:
    python scripts/setup_iam_role.py
"""

import json
import os
import sys

import boto3
from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_REGION", "us-east-1")
ACCOUNT_ID = os.environ.get("AWS_ACCOUNT_ID", "")
ROLE_NAME = os.environ.get("IAM_ROLE_NAME", "DorisMCPAgentCoreRole")


def get_account_id():
    if ACCOUNT_ID:
        return ACCOUNT_ID
    sts = boto3.client("sts")
    return sts.get_caller_identity()["Account"]


def main():
    account_id = get_account_id()
    iam = boto3.client("iam")

    # ---- Trust Policy ----
    trust_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
                "Action": "sts:AssumeRole",
                "Condition": {
                    "StringEquals": {"aws:SourceAccount": account_id}
                },
            }
        ],
    }

    # ---- Create Role ----
    print(f"[1/3] Creating IAM Role: {ROLE_NAME} ...")
    try:
        role_resp = iam.create_role(
            RoleName=ROLE_NAME,
            AssumeRolePolicyDocument=json.dumps(trust_policy),
            Description="Execution role for Doris MCP Server on AgentCore Runtime",
            MaxSessionDuration=3600,
        )
        role_arn = role_resp["Role"]["Arn"]
        print(f"      Role ARN: {role_arn}")
    except ClientError as e:
        if e.response["Error"]["Code"] == "EntityAlreadyExists":
            role_arn = f"arn:aws:iam::{account_id}:role/{ROLE_NAME}"
            print(f"      Role already exists: {role_arn}")
        else:
            raise

    # ---- Attach CloudWatch Logs Policy ----
    print("[2/3] Attaching CloudWatch Logs permissions...")
    logs_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": [
                    "logs:CreateLogGroup",
                    "logs:CreateLogStream",
                    "logs:PutLogEvents",
                ],
                "Resource": f"arn:aws:logs:{REGION}:{account_id}:*",
            }
        ],
    }
    iam.put_role_policy(
        RoleName=ROLE_NAME,
        PolicyName="DorisMCPCloudWatchLogs",
        PolicyDocument=json.dumps(logs_policy),
    )
    print("      CloudWatch Logs policy attached.")

    # ---- (Optional) Attach Secrets Manager Policy ----
    print("[3/3] Attaching Secrets Manager permissions (for Doris credentials)...")
    secrets_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": ["secretsmanager:GetSecretValue"],
                "Resource": f"arn:aws:secretsmanager:{REGION}:{account_id}:secret:doris-mcp-*",
            }
        ],
    }
    iam.put_role_policy(
        RoleName=ROLE_NAME,
        PolicyName="DorisMCPSecretsAccess",
        PolicyDocument=json.dumps(secrets_policy),
    )
    print("      Secrets Manager policy attached.")

    # ---- Output ----
    print("\n" + "=" * 60)
    print("IAM Role setup complete.")
    print("=" * 60)
    print(f"  Role Name: {ROLE_NAME}")
    print(f"  Role ARN:  {role_arn}")
    print(f"  Account:   {account_id}")

    output_path = os.path.join(os.path.dirname(__file__), "..", "iam_output.json")
    with open(output_path, "w") as f:
        json.dump({"role_name": ROLE_NAME, "role_arn": role_arn, "account_id": account_id}, f, indent=2)
    print(f"\nSaved to {os.path.abspath(output_path)}")


if __name__ == "__main__":
    main()
