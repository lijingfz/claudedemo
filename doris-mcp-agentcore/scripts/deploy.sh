#!/usr/bin/env bash
# =============================================================
# Deploy Doris MCP Server to Amazon Bedrock AgentCore Runtime
# =============================================================
#
# Prerequisites:
#   1. pip install bedrock-agentcore-starter-toolkit==0.2.10
#   2. Run: python scripts/setup_iam_role.py
#   3. Run: python scripts/setup_cognito.py
#   4. Set environment variables in .env (copy from .env.example)
#
# Usage:
#   bash scripts/deploy.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

cd "$PROJECT_DIR"

# ---------- Load configuration ----------

if [ ! -f cognito_output.json ]; then
    echo "ERROR: cognito_output.json not found. Run 'python scripts/setup_cognito.py' first."
    exit 1
fi

if [ ! -f iam_output.json ]; then
    echo "ERROR: iam_output.json not found. Run 'python scripts/setup_iam_role.py' first."
    exit 1
fi

REGION=$(python3 -c "import json; print(json.load(open('cognito_output.json'))['region'])")
POOL_ID=$(python3 -c "import json; print(json.load(open('cognito_output.json'))['pool_id'])")
CLIENT_ID=$(python3 -c "import json; print(json.load(open('cognito_output.json'))['client_id'])")
DISCOVERY_URL=$(python3 -c "import json; print(json.load(open('cognito_output.json'))['discovery_url'])")
TOKEN_URL=$(python3 -c "import json; print(json.load(open('cognito_output.json'))['token_url'])")
ROLE_ARN=$(python3 -c "import json; print(json.load(open('iam_output.json'))['role_arn'])")

AGENT_NAME="${AGENTCORE_AGENT_NAME:-doris-mcp-server}"

echo "============================================================="
echo "Deploying Doris MCP Server to AgentCore Runtime"
echo "============================================================="
echo "  Agent Name:    $AGENT_NAME"
echo "  Region:        $REGION"
echo "  Role ARN:      $ROLE_ARN"
echo "  Cognito Pool:  $POOL_ID"
echo "  Client ID:     $CLIENT_ID"
echo "============================================================="

# ---------- Build authorizer config ----------

AUTH_CONFIG=$(cat <<EOF
{"customJWTAuthorizer":{"discoveryUrl":"${DISCOVERY_URL}","allowedClients":["${CLIENT_ID}"]}}
EOF
)

# ---------- Configure AgentCore ----------

echo ""
echo "[1/2] Configuring AgentCore agent..."
agentcore configure \
    -e doris_mcp_server.py \
    -n "$AGENT_NAME" \
    -p MCP \
    -dt direct_code_deploy \
    -rt PYTHON_3_12 \
    -er "$ROLE_ARN" \
    -r "$REGION" \
    -ac "$AUTH_CONFIG" \
    -do \
    -dm \
    -ni

# ---------- Deploy ----------

echo ""
echo "[2/2] Deploying to AgentCore (this may take 3-5 minutes)..."
agentcore deploy --auto-update-on-conflict

# ---------- Extract endpoint ----------

echo ""
echo "============================================================="
echo "Deployment complete!"
echo "============================================================="

if [ -f .bedrock_agentcore.yaml ]; then
    AGENT_ARN=$(python3 -c "
import yaml
with open('.bedrock_agentcore.yaml') as f:
    cfg = yaml.safe_load(f)
for agent in cfg.get('agents', {}).values():
    arn = agent.get('bedrock_agentcore', {}).get('agent_arn', '')
    if arn:
        print(arn)
        break
")
    if [ -n "$AGENT_ARN" ]; then
        ENCODED_ARN=$(python3 -c "import urllib.parse; print(urllib.parse.quote('$AGENT_ARN', safe=''))")
        MCP_ENDPOINT="https://bedrock-agentcore.${REGION}.amazonaws.com/runtimes/${ENCODED_ARN}/invocations?qualifier=DEFAULT"

        echo ""
        echo "--- Configure in Amazon Quick Suite ---"
        echo ""
        echo "  MCP Server Endpoint:"
        echo "    $MCP_ENDPOINT"
        echo ""
        echo "  Authentication:  Service Authentication"
        echo "  Client ID:       $CLIENT_ID"
        echo "  Client Secret:   (see cognito_output.json)"
        echo "  Token URL:       $TOKEN_URL"
        echo ""

        # Save endpoint info
        python3 -c "
import json
data = {
    'mcp_endpoint': '$MCP_ENDPOINT',
    'agent_arn': '$AGENT_ARN',
    'client_id': '$CLIENT_ID',
    'token_url': '$TOKEN_URL'
}
with open('deploy_output.json', 'w') as f:
    json.dump(data, f, indent=2)
print('Saved to deploy_output.json')
"
    fi
else
    echo "WARNING: .bedrock_agentcore.yaml not found."
    echo "Run 'agentcore status' to check deployment."
fi
