# Doris MCP Server on AWS AgentCore Runtime

将 Apache Doris 数据库通过 MCP (Model Context Protocol) 暴露给 Amazon Quick Suite，部署在 Amazon Bedrock AgentCore Runtime 上。

## 架构

```
Amazon Quick Suite
       |
       | 1. client_credentials 获取 JWT
       v
Amazon Cognito
       |
       | 2. Bearer JWT
       v
AgentCore Runtime
  /runtimes/{arn}/invocations
       |
       | 3. 验证 JWT，转发 MCP 协议
       v
Doris MCP Server (FastMCP, Streamable HTTP)
       |
       | 4. MySQL 协议 (TCP 9030)
       v
Apache Doris FE
  ├── 公网访问
  └── 或 VPC 内部访问
```

### 组件说明

| 组件 | 作用 |
|------|------|
| **doris_mcp_server.py** | MCP Server 主体，基于 FastMCP，实现 11 个 Doris 工具 |
| **AgentCore Runtime** | 无服务器容器运行时，托管 MCP Server，暴露 HTTPS 端点 |
| **Cognito** | OAuth 2.0 认证，Quick Suite 通过 client_credentials 获取 JWT |
| **Quick Suite** | MCP 客户端，连接 AgentCore 端点，调用 Doris 工具 |

### 可用的 MCP 工具

| 工具 | 说明 |
|------|------|
| `exec_query` | 执行 SQL 查询（仅 SELECT） |
| `get_sql_explain` | 获取 SQL 执行计划 |
| `get_db_list` | 列出所有数据库 |
| `get_db_table_list` | 列出指定数据库的所有表 |
| `get_table_schema` | 获取表结构（列、类型、注释） |
| `get_table_comment` | 获取表注释 |
| `get_table_column_comments` | 获取所有列注释 |
| `get_table_indexes` | 获取表索引信息 |
| `get_catalog_list` | 列出所有 Catalog |
| `get_table_data_size` | 获取表数据大小 |
| `get_recent_audit_logs` | 获取最近审计日志 |

## 前提条件

- AWS 账号，区域 `us-east-1`（或其他 AgentCore 支持的区域）
- Python 3.12+
- Apache Doris 实例（已知 Host、Port、User、Password）
- Amazon Quick Suite Enterprise 订阅
- AWS CLI 已配置 (`aws configure`)

## 项目结构

```
doris-mcp-agentcore/
├── doris_mcp_server.py        # MCP Server 主程序
├── requirements.txt           # Python 依赖
├── .env.example               # 环境变量模板
├── .gitignore
├── README.md
└── scripts/
    ├── setup_cognito.py       # 创建 Cognito 认证资源
    ├── setup_iam_role.py      # 创建 IAM 执行角色
    ├── deploy.sh              # 一键部署到 AgentCore
    ├── configure_vpc.py       # 配置 VPC 网络（可选）
    └── test_connection.py     # 测试连接
```

## 部署步骤

### Step 1: 准备环境

```bash
# 克隆项目
cd doris-mcp-agentcore

# 安装 AgentCore CLI
pip install bedrock-agentcore-starter-toolkit==0.2.10

# 安装项目依赖（本地开发用）
pip install -r requirements.txt

# 复制环境变量文件
cp .env.example .env
```

编辑 `.env`，填入你的 Doris 连接信息和 AWS 配置：

```bash
# .env
DORIS_HOST=your-doris-host.com
DORIS_PORT=9030
DORIS_USER=mcp_user
DORIS_PASSWORD=your_password
DORIS_DATABASE=your_database

AWS_REGION=us-east-1
COGNITO_DOMAIN_PREFIX=doris-mcp-auth    # 必须全局唯一
```

### Step 2: (可选) 本地测试

先在本地验证 MCP Server 能正确连接 Doris：

```bash
# 加载环境变量
source .env

# 启动本地 MCP Server
python doris_mcp_server.py

# 另一个终端，运行测试
python scripts/test_connection.py --local
```

如果看到工具列表和 `get_db_list` 返回结果，说明 Doris 连接正常。

### Step 3: 创建 IAM 执行角色

```bash
source .env
python scripts/setup_iam_role.py
```

输出示例：
```
[1/3] Creating IAM Role: DorisMCPAgentCoreRole ...
      Role ARN: arn:aws:iam::123456789012:role/DorisMCPAgentCoreRole
[2/3] Attaching CloudWatch Logs permissions...
[3/3] Attaching Secrets Manager permissions...

IAM Role setup complete.
  Role Name: DorisMCPAgentCoreRole
  Role ARN:  arn:aws:iam::123456789012:role/DorisMCPAgentCoreRole
```

### Step 4: 创建 Cognito 认证资源

```bash
python scripts/setup_cognito.py
```

输出示例：
```
[1/4] Creating Cognito User Pool...
[2/4] Creating Cognito Domain: doris-mcp-auth...
[3/4] Creating Resource Server with scope...
[4/4] Creating App Client...

=============================================================
Cognito setup complete. Save the following values:
=============================================================
  Pool ID:        us-east-1_AbCdEfGhI
  Client ID:      1a2b3c4d5e6f7g8h9i
  Client Secret:  xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
  Token URL:      https://doris-mcp-auth.auth.us-east-1.amazoncognito.com/oauth2/token
  Discovery URL:  https://cognito-idp.us-east-1.amazonaws.com/us-east-1_AbCdEfGhI/.well-known/openid-configuration
=============================================================
```

> 这些值会自动保存到 `cognito_output.json`，供后续脚本使用。

### Step 5: 部署到 AgentCore Runtime

```bash
bash scripts/deploy.sh
```

部署过程约 3-5 分钟。完成后输出：

```
--- Configure in Amazon Quick Suite ---

  MCP Server Endpoint:
    https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/arn%3Aaws%3A.../invocations?qualifier=DEFAULT

  Authentication:  Service Authentication
  Client ID:       1a2b3c4d5e6f7g8h9i
  Client Secret:   (see cognito_output.json)
  Token URL:       https://doris-mcp-auth.auth.us-east-1.amazoncognito.com/oauth2/token
```

### Step 6: 测试远程部署

```bash
python scripts/test_connection.py --remote
```

### Step 7: 在 Quick Suite 中配置

1. 打开 Amazon Quick 控制台
2. 进入 **Integrations** > **Add**
3. 填入以下信息：

| 字段 | 值 |
|------|-----|
| **Name** | Doris MCP Server |
| **Description** | Apache Doris database tools via MCP |
| **MCP Server Endpoint** | `deploy.sh` 输出的 HTTPS URL |

4. 点击 **Next**，选择 **Service Authentication**
5. 填入：

| 字段 | 值 |
|------|-----|
| **Client ID** | Cognito App Client ID（见 `cognito_output.json`） |
| **Client Secret** | Cognito App Client Secret |
| **Token URL** | `https://{domain}.auth.{region}.amazoncognito.com/oauth2/token` |

6. 点击 **Create and continue**
7. Quick Suite 自动发现所有 11 个工具，确认并启用

## Doris 网络连接方案

### 方案 A: Doris 通过公网访问

最简单的方式，适用于 Doris 有公网 IP 或域名的场景。

只需在 `.env` 中配置公网地址即可，AgentCore Runtime 默认有公网出口：

```bash
DORIS_HOST=doris.your-company.com
DORIS_PORT=9030
```

**注意**：确保 Doris 端的防火墙/安全组允许来自 AWS IP 范围的入站 TCP 9030 连接。

### 方案 B: Doris 在 VPC 内部

适用于 Doris 部署在 AWS VPC 内（如 EC2、EMR），不暴露公网。

部署完成后，运行 VPC 配置脚本：

```bash
python scripts/configure_vpc.py \
    --subnet-ids subnet-private-1a,subnet-private-1b \
    --security-group-ids sg-allow-doris
```

**要求**：
- 至少 2 个**私有子网**，分布在不同可用区
- 安全组出站规则允许 TCP 9030 到 Doris FE
- 子网能路由到 Doris（同 VPC、VPC Peering、或 Transit Gateway）
- 如需访问公网（如 Secrets Manager）：私有子网需配置 NAT Gateway

```
AgentCore Runtime
    └── ENI (Private Subnet)
          └── VPC 内部路由 → Doris FE (:9030)
```

### 方案 C: Doris 在其他云/IDC（通过 VPN/专线）

组合使用：
1. AgentCore 配置 VPC 模式（方案 B）
2. VPC 通过 Site-to-Site VPN 或 Direct Connect 连接到 Doris 所在网络
3. 路由表配置 Doris 网段指向 VPN/DX Gateway

## 安全配置

### 认证层（谁能访问 MCP Server）

三层防护：

1. **Cognito OAuth** — 只有持有正确 client_id + client_secret 的客户端才能获取 JWT
2. **AgentCore JWT Authorizer** — `allowedClients` 限定只接受指定 client_id 签发的 JWT
3. **IAM Policy** — 可通过 `aws:SourceIp` 条件限制调用方 IP

```json
{
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Deny",
            "Action": "bedrock-agentcore:InvokeAgent",
            "Resource": "*",
            "Condition": {
                "NotIpAddress": {
                    "aws:SourceIp": ["198.51.100.0/24"]
                }
            }
        }
    ]
}
```

### SQL 安全层（MCP Server 内部）

- **关键字拦截** — 默认拦截 DROP/CREATE/ALTER/DELETE/INSERT/UPDATE 等破坏性操作
- **注入检测** — 检测 UNION SELECT、OR 1=1、SLEEP() 等注入模式
- **堆叠查询拦截** — 禁止分号分隔的多语句执行
- **行数限制** — `MAX_RESULT_ROWS` 限制返回行数，默认 10000

通过环境变量配置：

```bash
BLOCKED_KEYWORDS=DROP,CREATE,ALTER,TRUNCATE,DELETE,INSERT,UPDATE
MAX_RESULT_ROWS=10000
```

### Doris 用户权限（最小权限原则）

为 MCP Server 创建只读专用账号：

```sql
-- 在 Doris 中执行
CREATE USER 'mcp_user'@'%' IDENTIFIED BY 'secure_password';

-- 授予只读权限
GRANT SELECT_PRIV ON your_database.* TO 'mcp_user'@'%';
GRANT SELECT_PRIV ON information_schema.* TO 'mcp_user'@'%';
```

## Quick Suite 使用限制

| 限制 | 说明 |
|------|------|
| **60 秒超时** | MCP 操作超过 60 秒返回 HTTP 424，大查询需注意 |
| **工具列表静态** | 注册后不自动刷新，修改工具后需删除重建 Integration |
| **不支持 Custom Headers** | 认证只能走 OAuth，不能自定义 Header |
| **不支持 VPC 直连 MCP** | Quick Suite 只走公网 HTTPS 访问 MCP Server |
| **需要 Enterprise 订阅** | MCP 功能需要 Amazon Quick Enterprise 版 |

## 故障排查

### Doris 连接失败

```bash
# 从本地测试 Doris 连接
mysql -h <DORIS_HOST> -P 9030 -u <DORIS_USER> -p

# 检查 AgentCore 日志
agentcore status
```

### OAuth Token 获取失败

```bash
# 手动测试 Cognito token 获取
curl -X POST https://<domain>.auth.<region>.amazoncognito.com/oauth2/token \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "grant_type=client_credentials&client_id=<CLIENT_ID>&client_secret=<CLIENT_SECRET>&scope=doris-mcp/access"
```

### Quick Suite 工具发现失败

- 确认 MCP endpoint URL 正确（注意 ARN 需要 URL 编码）
- 确认认证信息（Client ID / Secret / Token URL）与 Cognito 输出一致
- 检查 AgentCore 部署状态：`agentcore status`

### 查询超时

Quick Suite 有 60 秒硬限制。优化建议：
- 在 SQL 中加 `LIMIT` 限制返回行数
- 减小 `MAX_RESULT_ROWS`
- 对大表查询使用 `get_sql_explain` 先分析执行计划

## 参考资料

- [Apache Doris MCP Server (官方)](https://github.com/apache/doris-mcp-server)
- [Amazon Quick Suite MCP 集成文档](https://docs.aws.amazon.com/quick/latest/userguide/mcp-integration.html)
- [Amazon Bedrock AgentCore 文档](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/)
- [AWS 官方 MCP + AgentCore 样例](https://aws-samples.github.io/sample-amazon-quick-suite-knowledge-hub/integration/actions/MCP/custom-mcp-server-agentcore-runtime/)
