#!/usr/bin/env python3
"""
Configure VPC networking for AgentCore Runtime.

Use this script when your Doris server is inside a VPC and not
accessible via public internet. It updates the AgentCore agent's
network configuration to use VPC mode with your subnets and
security groups.

Usage:
    python scripts/configure_vpc.py \
        --subnet-ids subnet-aaa,subnet-bbb \
        --security-group-ids sg-xxx

Prerequisites:
    - Agent already deployed via deploy.sh
    - Subnets must be private subnets (at least 2, different AZs)
    - Security group must allow outbound TCP 9030 to Doris FE
"""

import argparse
import json
import os
import sys

import boto3


def main():
    parser = argparse.ArgumentParser(description="Configure VPC for AgentCore Doris MCP")
    parser.add_argument("--subnet-ids", required=True, help="Comma-separated private subnet IDs")
    parser.add_argument("--security-group-ids", required=True, help="Comma-separated security group IDs")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    args = parser.parse_args()

    subnets = [s.strip() for s in args.subnet_ids.split(",") if s.strip()]
    sgs = [s.strip() for s in args.security_group_ids.split(",") if s.strip()]

    if len(subnets) < 2:
        print("WARNING: AWS recommends at least 2 subnets in different AZs.")

    # Load agent ARN
    project_dir = os.path.join(os.path.dirname(__file__), "..")
    deploy_path = os.path.join(project_dir, "deploy_output.json")
    if not os.path.exists(deploy_path):
        print("ERROR: deploy_output.json not found. Run deploy.sh first.")
        sys.exit(1)

    with open(deploy_path) as f:
        deploy = json.load(f)

    agent_arn = deploy["agent_arn"]
    # Extract agent ID from ARN: arn:aws:bedrock-agentcore:region:account:agent/name
    agent_id = agent_arn.split("/")[-1]

    print(f"Agent:           {agent_id}")
    print(f"Subnets:         {subnets}")
    print(f"Security Groups: {sgs}")

    client = boto3.client("bedrock-agentcore", region_name=args.region)

    print("\nUpdating network configuration to VPC mode...")
    try:
        client.update_agent(
            agentId=agent_id,
            networkConfiguration={
                "networkMode": "VPC",
                "vpcConfig": {
                    "subnetIds": subnets,
                    "securityGroupIds": sgs,
                },
            },
        )
        print("VPC configuration updated successfully.")
        print("\nNote: AgentCore creates ENIs in your subnets. Ensure:")
        print("  - Security group allows outbound TCP 9030 to Doris FE")
        print("  - Subnets can route to Doris (same VPC, peering, or Transit Gateway)")
        print("  - If internet access needed: add NAT Gateway to private subnets")
    except Exception as e:
        print(f"ERROR: {e}")
        print("\nIf the API is not available, configure VPC via the AWS Console:")
        print("  Bedrock > AgentCore > Agents > doris-mcp-server > Network Configuration")
        sys.exit(1)


if __name__ == "__main__":
    main()
