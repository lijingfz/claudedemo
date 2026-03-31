# Licensed under the Apache License, Version 2.0
"""
Doris MCP Server for Amazon Bedrock AgentCore Runtime.

Exposes Apache Doris database tools via MCP (Model Context Protocol),
designed to be deployed on AgentCore Runtime and accessed by Amazon Quick Suite.

Usage:
    python doris_mcp_server.py                     # Local development
    agentcore deploy --auto-update-on-conflict     # Deploy to AgentCore
"""

import json
import os
import logging
from contextlib import contextmanager

import pymysql
import pymysql.cursors
from mcp.server.fastmcp import FastMCP

# ---------- Logging ----------

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("doris-mcp")

# ---------- FastMCP Server ----------
# host="0.0.0.0"      : required for AgentCore Runtime container networking
# stateless_http=True  : required for AgentCore Runtime session isolation

mcp = FastMCP(
    name="doris-mcp-server",
    host="0.0.0.0",
    stateless_http=True,
)

# ---------- Doris Connection ----------

DORIS_CONFIG = {
    "host": os.environ.get("DORIS_HOST", "localhost"),
    "port": int(os.environ.get("DORIS_PORT", "9030")),
    "user": os.environ.get("DORIS_USER", "root"),
    "password": os.environ.get("DORIS_PASSWORD", ""),
    "database": os.environ.get("DORIS_DATABASE", "information_schema"),
    "charset": "utf8",
    "connect_timeout": int(os.environ.get("DORIS_CONNECT_TIMEOUT", "10")),
    "read_timeout": int(os.environ.get("DORIS_READ_TIMEOUT", "50")),
}

DEFAULT_DB = DORIS_CONFIG["database"]


@contextmanager
def doris_cursor(dict_cursor=True):
    """Context manager for Doris database connections."""
    cursor_class = pymysql.cursors.DictCursor if dict_cursor else pymysql.cursors.Cursor
    conn = pymysql.connect(**DORIS_CONFIG)
    try:
        with conn.cursor(cursor_class) as cur:
            yield cur
    finally:
        conn.close()


# ---------- SQL Security ----------

BLOCKED_KEYWORDS = [
    kw.strip().upper()
    for kw in os.environ.get(
        "BLOCKED_KEYWORDS",
        "DROP,CREATE,ALTER,TRUNCATE,DELETE,INSERT,UPDATE,GRANT,REVOKE,EXEC,EXECUTE,SHUTDOWN,KILL",
    ).split(",")
    if kw.strip()
]

INJECTION_PATTERNS = [
    "UNION SELECT", "UNION ALL SELECT",
    "OR 1=1", "OR '1'='1'",
    "; DROP ", "; DELETE ", "; UPDATE ",
    "SLEEP(", "WAITFOR DELAY", "BENCHMARK(",
    "/*", "--",
]

MAX_RESULT_ROWS = int(os.environ.get("MAX_RESULT_ROWS", "10000"))


def validate_sql(sql: str) -> tuple[bool, str]:
    """Validate SQL for security risks. Returns (is_safe, message)."""
    sql_upper = sql.strip().upper()

    # Check blocked keywords at statement start
    first_word = sql_upper.split()[0] if sql_upper.split() else ""
    if first_word in BLOCKED_KEYWORDS:
        return False, f"Blocked operation: {first_word}"

    # Check injection patterns
    for pattern in INJECTION_PATTERNS:
        if pattern in sql_upper:
            return False, f"Potential SQL injection detected: {pattern}"

    # Check stacked queries
    stripped = sql.strip().rstrip(";")
    if ";" in stripped:
        return False, "Multiple statements (stacked queries) are not allowed"

    return True, "OK"


def _error(msg: str) -> str:
    return json.dumps({"error": msg}, ensure_ascii=False)


def _success(data: dict) -> str:
    return json.dumps(data, default=str, ensure_ascii=False)


# ---------- MCP Tools: Query Execution ----------


@mcp.tool()
def exec_query(sql: str, db_name: str = "", max_rows: int = 0) -> str:
    """Execute a read-only SQL query on Apache Doris and return results.

    Args:
        sql: The SQL query to execute (SELECT only).
        db_name: Optional database name. Uses default if not specified.
        max_rows: Maximum number of rows to return. Default uses server config.
    """
    ok, msg = validate_sql(sql)
    if not ok:
        return _error(msg)

    limit = min(max_rows, MAX_RESULT_ROWS) if max_rows > 0 else MAX_RESULT_ROWS

    try:
        with doris_cursor() as cur:
            if db_name:
                cur.execute(f"USE `{db_name}`")
            cur.execute(sql)
            rows = cur.fetchmany(limit)
            columns = [d[0] for d in cur.description] if cur.description else []
            return _success({
                "columns": columns,
                "rows": rows,
                "row_count": len(rows),
                "truncated": cur.rowcount > limit if cur.rowcount >= 0 else False,
            })
    except Exception as e:
        logger.error("exec_query failed: %s", e)
        return _error(str(e))


@mcp.tool()
def get_sql_explain(sql: str, db_name: str = "") -> str:
    """Get the SQL execution plan (EXPLAIN) for query optimization analysis.

    Args:
        sql: The SQL query to analyze.
        db_name: Optional database name.
    """
    ok, msg = validate_sql(sql)
    if not ok:
        return _error(msg)

    try:
        with doris_cursor() as cur:
            if db_name:
                cur.execute(f"USE `{db_name}`")
            cur.execute(f"EXPLAIN {sql}")
            plan = cur.fetchall()
            return _success({"explain": plan})
    except Exception as e:
        logger.error("get_sql_explain failed: %s", e)
        return _error(str(e))


# ---------- MCP Tools: Metadata ----------


@mcp.tool()
def get_db_list(catalog_name: str = "internal") -> str:
    """Get list of all databases in Apache Doris.

    Args:
        catalog_name: Catalog name. Default is 'internal'.
    """
    try:
        with doris_cursor() as cur:
            cur.execute("SHOW DATABASES")
            dbs = cur.fetchall()
            return _success({"catalog": catalog_name, "databases": dbs})
    except Exception as e:
        logger.error("get_db_list failed: %s", e)
        return _error(str(e))


@mcp.tool()
def get_db_table_list(db_name: str = "") -> str:
    """Get list of all tables in the specified database with row counts and comments.

    Args:
        db_name: Database name. Uses default if not specified.
    """
    db = db_name or DEFAULT_DB
    try:
        with doris_cursor() as cur:
            cur.execute("""
                SELECT TABLE_NAME, TABLE_COMMENT, TABLE_ROWS, ENGINE, TABLE_TYPE
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = %s
                ORDER BY TABLE_NAME
            """, (db,))
            tables = cur.fetchall()
            return _success({"database": db, "table_count": len(tables), "tables": tables})
    except Exception as e:
        logger.error("get_db_table_list failed: %s", e)
        return _error(str(e))


@mcp.tool()
def get_table_schema(table_name: str, db_name: str = "") -> str:
    """Get detailed table structure including column types, nullability, defaults, and comments.

    Args:
        table_name: Name of the table.
        db_name: Database name. Uses default if not specified.
    """
    db = db_name or DEFAULT_DB
    try:
        with doris_cursor() as cur:
            # Column details
            cur.execute("""
                SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE,
                       COLUMN_DEFAULT, COLUMN_COMMENT, ORDINAL_POSITION,
                       COLUMN_KEY, EXTRA
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
                ORDER BY ORDINAL_POSITION
            """, (db, table_name))
            columns = cur.fetchall()

            # Table info
            cur.execute("""
                SELECT TABLE_COMMENT, TABLE_ROWS, DATA_LENGTH,
                       ENGINE, CREATE_TIME, UPDATE_TIME
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
            """, (db, table_name))
            info = cur.fetchall()

            return _success({
                "table_name": table_name,
                "database": db,
                "table_info": info[0] if info else {},
                "column_count": len(columns),
                "columns": columns,
            })
    except Exception as e:
        logger.error("get_table_schema failed: %s", e)
        return _error(str(e))


@mcp.tool()
def get_table_comment(table_name: str, db_name: str = "") -> str:
    """Get table comment/description.

    Args:
        table_name: Name of the table.
        db_name: Database name. Uses default if not specified.
    """
    db = db_name or DEFAULT_DB
    try:
        with doris_cursor() as cur:
            cur.execute("""
                SELECT TABLE_NAME, TABLE_COMMENT
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
            """, (db, table_name))
            result = cur.fetchall()
            return _success({"table_name": table_name, "comment": result})
    except Exception as e:
        logger.error("get_table_comment failed: %s", e)
        return _error(str(e))


@mcp.tool()
def get_table_column_comments(table_name: str, db_name: str = "") -> str:
    """Get comment information for all columns in a table.

    Args:
        table_name: Name of the table.
        db_name: Database name. Uses default if not specified.
    """
    db = db_name or DEFAULT_DB
    try:
        with doris_cursor() as cur:
            cur.execute("""
                SELECT COLUMN_NAME, COLUMN_COMMENT, COLUMN_TYPE
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
                ORDER BY ORDINAL_POSITION
            """, (db, table_name))
            columns = cur.fetchall()
            return _success({"table_name": table_name, "columns": columns})
    except Exception as e:
        logger.error("get_table_column_comments failed: %s", e)
        return _error(str(e))


@mcp.tool()
def get_table_indexes(table_name: str, db_name: str = "") -> str:
    """Get index information for the specified table.

    Args:
        table_name: Name of the table.
        db_name: Database name. Uses default if not specified.
    """
    db = db_name or DEFAULT_DB
    try:
        with doris_cursor() as cur:
            cur.execute(f"SHOW INDEX FROM `{db}`.`{table_name}`")
            indexes = cur.fetchall()
            return _success({"table_name": table_name, "indexes": indexes})
    except Exception as e:
        logger.error("get_table_indexes failed: %s", e)
        return _error(str(e))


@mcp.tool()
def get_catalog_list() -> str:
    """Get list of all available catalogs in Apache Doris."""
    try:
        with doris_cursor() as cur:
            cur.execute("SHOW CATALOGS")
            catalogs = cur.fetchall()
            return _success({"catalogs": catalogs})
    except Exception as e:
        logger.error("get_catalog_list failed: %s", e)
        return _error(str(e))


@mcp.tool()
def get_table_data_size(db_name: str = "", table_name: str = "") -> str:
    """Get table data size information.

    Args:
        db_name: Database name. Shows all databases if not specified.
        table_name: Table name. Shows all tables in database if not specified.
    """
    try:
        with doris_cursor() as cur:
            conditions = []
            params = []
            if db_name:
                conditions.append("TABLE_SCHEMA = %s")
                params.append(db_name)
            if table_name:
                conditions.append("TABLE_NAME = %s")
                params.append(table_name)

            where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
            cur.execute(f"""
                SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_ROWS,
                       DATA_LENGTH, INDEX_LENGTH,
                       ROUND((DATA_LENGTH + INDEX_LENGTH) / 1024 / 1024, 2) AS total_size_mb
                FROM information_schema.TABLES
                {where}
                ORDER BY DATA_LENGTH DESC
                LIMIT 100
            """, params)
            sizes = cur.fetchall()
            return _success({"tables": sizes})
    except Exception as e:
        logger.error("get_table_data_size failed: %s", e)
        return _error(str(e))


@mcp.tool()
def get_recent_audit_logs(days: int = 7, limit: int = 100) -> str:
    """Get recent audit log records from Doris.

    Args:
        days: Number of days to look back. Default is 7.
        limit: Maximum number of records. Default is 100.
    """
    try:
        with doris_cursor() as cur:
            cur.execute(f"""
                SELECT *
                FROM __internal_schema.audit_log
                WHERE timestamp >= DATE_SUB(NOW(), INTERVAL {int(days)} DAY)
                ORDER BY timestamp DESC
                LIMIT {int(limit)}
            """)
            logs = cur.fetchall()
            return _success({"days": days, "count": len(logs), "logs": logs})
    except Exception as e:
        logger.error("get_recent_audit_logs failed: %s", e)
        return _error(f"Audit logs may not be available: {e}")


# ---------- Entrypoint ----------

if __name__ == "__main__":
    logger.info("Starting Doris MCP Server (Streamable HTTP)")
    logger.info("Doris target: %s:%s/%s", DORIS_CONFIG["host"], DORIS_CONFIG["port"], DORIS_CONFIG["database"])
    mcp.run(transport="streamable-http")
