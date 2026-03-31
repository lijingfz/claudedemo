#!/usr/bin/env python3
"""
Create Amazon Cognito resources required for Quick Suite OAuth authentication.

This script creates:
  1. Cognito User Pool
  2. Cognito Domain (required for /oauth2/token endpoint)
  3. Resource Server with scope (required for client_credentials flow)
  4. App Client with secret (used by Quick Suite)

Usage:
    python scripts/setup_cognito.py

Outputs the four values needed to configure Quick Suite integration.
"""

import json
import os
import sys

import boto3
from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_REGION", "us-east-1")
DOMAIN_PREFIX = os.environ.get("COGNITO_DOMAIN_PREFIX", "doris-mcp-auth")
RESOURCE_SERVER_ID = "doris-mcp"
SCOPE_NAME = "access"


def main():
    cognito = boto3.client("cognito-idp", region_name=REGION)

    # ---- 1. Create User Pool ----
    print("[1/4] Creating Cognito User Pool...")
    pool_resp = cognito.create_user_pool(
        PoolName="doris-mcp-auth-pool",
        Policies={
            "PasswordPolicy": {
                "MinimumLength": 8,
                "RequireUppercase": True,
                "RequireLowercase": True,
                "RequireNumbers": True,
                "RequireSymbols": False,
            }
        },
        AdminCreateUserConfig={"AllowAdminCreateUserOnly": True},
    )
    pool_id = pool_resp["UserPool"]["Id"]
    print(f"     User Pool ID: {pool_id}")

    # ---- 2. Create Domain ----
    print(f"[2/4] Creating Cognito Domain: {DOMAIN_PREFIX}...")
    try:
        cognito.create_user_pool_domain(Domain=DOMAIN_PREFIX, UserPoolId=pool_id)
        print(f"     Domain created: {DOMAIN_PREFIX}")
    except ClientError as e:
        if "InvalidParameterException" in str(e):
            print(f"     Domain '{DOMAIN_PREFIX}' already exists or is invalid.")
            print("     Set COGNITO_DOMAIN_PREFIX to a globally unique value and retry.")
            sys.exit(1)
        raise

    token_url = f"https://{DOMAIN_PREFIX}.auth.{REGION}.amazoncognito.com/oauth2/token"

    # ---- 3. Create Resource Server + Scope ----
    print("[3/4] Creating Resource Server with scope...")
    cognito.create_resource_server(
        UserPoolId=pool_id,
        Identifier=RESOURCE_SERVER_ID,
        Name="Doris MCP Server",
        Scopes=[
            {
                "ScopeName": SCOPE_NAME,
                "ScopeDescription": "Access Doris MCP tools",
            }
        ],
    )
    full_scope = f"{RESOURCE_SERVER_ID}/{SCOPE_NAME}"
    print(f"     Scope: {full_scope}")

    # ---- 4. Create App Client ----
    print("[4/4] Creating App Client...")
    client_resp = cognito.create_user_pool_client(
        UserPoolId=pool_id,
        ClientName="quick-suite-doris-mcp",
        GenerateSecret=True,
        AllowedOAuthFlows=["client_credentials"],
        AllowedOAuthScopes=[full_scope],
        AllowedOAuthFlowsUserPoolClient=True,
        ExplicitAuthFlows=[],
    )
    client_id = client_resp["UserPoolClient"]["ClientId"]

    # Retrieve client secret
    desc = cognito.describe_user_pool_client(UserPoolId=pool_id, ClientId=client_id)
    client_secret = desc["UserPoolClient"]["ClientSecret"]

    # ---- Output ----
    discovery_url = (
        f"https://cognito-idp.{REGION}.amazonaws.com/{pool_id}"
        f"/.well-known/openid-configuration"
    )

    print("\n" + "=" * 60)
    print("Cognito setup complete. Save the following values:")
    print("=" * 60)
    print(f"  Pool ID:        {pool_id}")
    print(f"  Client ID:      {client_id}")
    print(f"  Client Secret:  {client_secret}")
    print(f"  Token URL:      {token_url}")
    print(f"  Discovery URL:  {discovery_url}")
    print("=" * 60)

    # Save to file for use by deploy script
    output = {
        "pool_id": pool_id,
        "client_id": client_id,
        "client_secret": client_secret,
        "token_url": token_url,
        "discovery_url": discovery_url,
        "region": REGION,
    }
    output_path = os.path.join(os.path.dirname(__file__), "..", "cognito_output.json")
    with open(output_path, "w") as f:
        json.dump(output, f, indent=2)
    print(f"\nSaved to {os.path.abspath(output_path)}")

    print("\n--- For Quick Suite Integration ---")
    print(f"  MCP Server Endpoint: (get from deploy.sh output)")
    print(f"  Auth Method:         Service Authentication")
    print(f"  Client ID:           {client_id}")
    print(f"  Client Secret:       {client_secret}")
    print(f"  Token URL:           {token_url}")

    print("\n--- For agentcore configure -ac flag ---")
    authorizer = {
        "customJWTAuthorizer": {
            "discoveryUrl": discovery_url,
            "allowedClients": [client_id],
        }
    }
    print(f"  {json.dumps(authorizer)}")


if __name__ == "__main__":
    main()
