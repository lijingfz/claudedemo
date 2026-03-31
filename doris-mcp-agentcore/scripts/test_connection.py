#!/usr/bin/env python3
"""
Test the deployed Doris MCP Server.

Supports two modes:
  1. Local test:   python scripts/test_connection.py --local
  2. Remote test:  python scripts/test_connection.py --remote

Remote mode reads deploy_output.json and cognito_output.json
for the endpoint URL and OAuth credentials.
"""

import argparse
import asyncio
import json
import os
import sys

# For remote test
try:
    import httpx
except ImportError:
    httpx = None


async def test_local():
    """Test against a locally running MCP server at localhost:8000/mcp."""
    try:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client
    except ImportError:
        print("ERROR: Install mcp package: pip install mcp")
        sys.exit(1)

    url = "http://localhost:8000/mcp"
    print(f"Connecting to local MCP server: {url}")

    async with streamablehttp_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # List tools
            tools = await session.list_tools()
            print(f"\nDiscovered {len(tools.tools)} tools:")
            for t in tools.tools:
                print(f"  - {t.name}: {t.description[:60]}...")

            # Test get_db_list
            print("\nCalling get_db_list...")
            result = await session.call_tool("get_db_list", {"catalog_name": "internal"})
            print(f"Result: {result.content[0].text[:200]}...")

            print("\nLocal test passed!")


async def test_remote():
    """Test against the deployed AgentCore endpoint with OAuth."""
    if httpx is None:
        print("ERROR: Install httpx: pip install httpx")
        sys.exit(1)

    # Load config
    project_dir = os.path.join(os.path.dirname(__file__), "..")
    deploy_path = os.path.join(project_dir, "deploy_output.json")
    cognito_path = os.path.join(project_dir, "cognito_output.json")

    if not os.path.exists(deploy_path):
        print(f"ERROR: {deploy_path} not found. Run deploy.sh first.")
        sys.exit(1)
    if not os.path.exists(cognito_path):
        print(f"ERROR: {cognito_path} not found. Run setup_cognito.py first.")
        sys.exit(1)

    with open(deploy_path) as f:
        deploy = json.load(f)
    with open(cognito_path) as f:
        cognito = json.load(f)

    mcp_endpoint = deploy["mcp_endpoint"]
    token_url = cognito["token_url"]
    client_id = cognito["client_id"]
    client_secret = cognito["client_secret"]

    print(f"MCP Endpoint: {mcp_endpoint}")
    print(f"Token URL:    {token_url}")

    # Step 1: Get OAuth token
    print("\n[1/3] Requesting OAuth token...")
    async with httpx.AsyncClient() as client:
        token_resp = await client.post(
            token_url,
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
                "scope": "doris-mcp/access",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if token_resp.status_code != 200:
            print(f"ERROR: Token request failed: {token_resp.status_code}")
            print(token_resp.text)
            sys.exit(1)

        token = token_resp.json()["access_token"]
        print(f"      Token obtained (first 20 chars): {token[:20]}...")

    # Step 2: Initialize MCP session
    print("[2/3] Initializing MCP session...")
    try:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        headers = {"Authorization": f"Bearer {token}"}
        async with streamablehttp_client(mcp_endpoint, headers=headers) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()

                # Step 3: List tools
                tools = await session.list_tools()
                print(f"\n[3/3] Discovered {len(tools.tools)} tools:")
                for t in tools.tools:
                    print(f"  - {t.name}")

                # Quick test
                print("\nCalling get_db_list...")
                result = await session.call_tool("get_db_list", {"catalog_name": "internal"})
                print(f"Result: {result.content[0].text[:300]}...")

                print("\nRemote test passed!")

    except Exception as e:
        print(f"ERROR: MCP connection failed: {e}")
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Test Doris MCP Server")
    parser.add_argument("--local", action="store_true", help="Test local server (localhost:8000)")
    parser.add_argument("--remote", action="store_true", help="Test deployed AgentCore endpoint")
    args = parser.parse_args()

    if not args.local and not args.remote:
        parser.print_help()
        print("\nSpecify --local or --remote")
        sys.exit(1)

    if args.local:
        asyncio.run(test_local())
    else:
        asyncio.run(test_remote())


if __name__ == "__main__":
    main()
