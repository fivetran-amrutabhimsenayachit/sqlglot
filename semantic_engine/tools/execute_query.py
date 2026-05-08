"""
Execute a SQL file against any supported dialect and return results as JSON.

For dialects with an Engine class in sqlglot-integration-tests (DuckDB, Snowflake, BigQuery),
uses the native Arrow path — the same typed pa.Table pipeline used by the integration test suite.

DuckDB fallback: if the integration-tests submodule is not present, DuckDB execution falls back
to the `duckdb` Python package directly (no submodule required).

For other dialects without an Engine class (Spark, Databricks, TSQL, Trino, Redshift, Postgres),
use the CLI command from dialects.md instead of this script.

Usage:
    python3 semantic_engine/tools/execute_query.py --dialect duckdb    --sql-file /tmp/q.sql
    python3 semantic_engine/tools/execute_query.py --dialect snowflake  --sql-file /tmp/q.sql
    python3 semantic_engine/tools/execute_query.py --dialect bigquery   --sql-file /tmp/q.sql

Environment:
    INTEGRATION_TESTS_PATH  Path to sqlglot-integration-tests, relative to the repo root.
                            Defaults to sqlglot-integration-tests (the git submodule).
                            Not required for DuckDB — the duckdb Python package is used as fallback.

Output (stdout, JSON):
    Single-row:  {"col1": "2024-02-29", "col2": 3}
    Multi-row:   [{"col1": "2024-02-29"}, {"col1": "2024-03-01"}]

Exit codes:
    0  — success
    1  — SQL execution error (error JSON on stderr)
    2  — file not found
    3  — no engine available for the requested dialect
"""

import argparse
import json
import os
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path


# ---------------------------------------------------------------------------
# Locate the integration-tests repo
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[2]  # sqlglot/


def _integration_tests_path() -> Path:
    env = os.environ.get("INTEGRATION_TESTS_PATH")
    return (_REPO_ROOT / env).resolve() if env else (_REPO_ROOT / "sqlglot-integration-tests")


# ---------------------------------------------------------------------------
# Engine registry — dialects that have a native Arrow Engine class
# ---------------------------------------------------------------------------

_ENGINE_MODULE = {
    "duckdb":    ("src.db.duckdb",    "DuckDBEngine"),
    "snowflake": ("src.db.snowflake", "SnowflakeEngine"),
    "bigquery":  ("src.db.bigquery",  "BigQueryEngine"),
}


def _load_engine(dialect: str):
    """
    Import and instantiate the Engine for a given dialect.
    Returns None if the dialect has no Engine class or if integration-tests is unavailable.
    Never calls sys.exit — let the caller decide whether a native fallback exists.
    """
    if dialect not in _ENGINE_MODULE:
        return None

    it_path = _integration_tests_path()
    if not it_path.exists():
        return None  # integration-tests submodule not cloned; caller may use native fallback

    if str(it_path) not in sys.path:
        sys.path.insert(0, str(it_path))

    module_name, class_name = _ENGINE_MODULE[dialect]
    try:
        import importlib
        mod = importlib.import_module(module_name)
        return getattr(mod, class_name)()
    except Exception:
        return None  # import or instantiation failed; caller may use native fallback


# ---------------------------------------------------------------------------
# DuckDB native fallback — no integration-tests required
# ---------------------------------------------------------------------------

def _execute_duckdb_native(sql: str):
    """Execute SQL using the duckdb Python package directly."""
    try:
        import duckdb
    except ImportError:
        print(
            json.dumps({"error": "duckdb Python package not installed. Run: pip install duckdb"}),
            file=sys.stderr,
        )
        sys.exit(3)

    conn = duckdb.connect()
    try:
        return conn.execute(sql).to_arrow_table()
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Serialization — Arrow-sourced Python types → JSON-safe primitives
# ---------------------------------------------------------------------------

def _serialize(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        # Normalize TZ-aware datetimes to UTC-equivalent naive datetime
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        # Midnight timestamps collapse to date strings (avoids false counter-examples)
        if value.hour == 0 and value.minute == 0 and value.second == 0 and value.microsecond == 0:
            return value.strftime("%Y-%m-%d")
        frac = f".{value.microsecond:06d}".rstrip("0") if value.microsecond else ""
        return f"{value.strftime('%Y-%m-%d %H:%M:%S')}{frac}"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value.normalize())
    if isinstance(value, (list, tuple)):
        return [_serialize(v) for v in value]
    if isinstance(value, dict):
        return {k: _serialize(v) for k, v in value.items()}
    return value


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dialect", required=True, help="SQLGlot dialect name (duckdb, snowflake, bigquery, ...)")
    parser.add_argument("--sql-file", required=True, help="Path to the SQL file to execute")
    args = parser.parse_args()

    try:
        sql = Path(args.sql_file).read_text()
    except FileNotFoundError:
        print(json.dumps({"error": f"File not found: {args.sql_file}"}), file=sys.stderr)
        sys.exit(2)

    engine = _load_engine(args.dialect)

    if engine is not None:
        # Use integration-tests Engine (Arrow path with full type fidelity)
        try:
            arrow_table = engine.execute_query_arrow(sql)
        except Exception as exc:
            print(json.dumps({"error": str(exc)}), file=sys.stderr)
            sys.exit(1)
        finally:
            try:
                engine.close()
            except Exception:
                pass
    elif args.dialect == "duckdb":
        # Native DuckDB fallback — no integration-tests submodule required
        arrow_table = _execute_duckdb_native(sql)
    else:
        print(
            json.dumps({
                "error": (
                    f"No engine available for dialect '{args.dialect}'. "
                    "Clone the integration-tests submodule or set INTEGRATION_TESTS_PATH. "
                    "Use the CLI command from dialects.md for CLI-only dialects."
                )
            }),
            file=sys.stderr,
        )
        sys.exit(3)

    records = arrow_table.to_pylist()
    result = (
        {k: _serialize(v) for k, v in records[0].items()}
        if len(records) == 1
        else [{k: _serialize(v) for k, v in row.items()} for row in records]
    )
    print(json.dumps(result, default=str))


if __name__ == "__main__":
    main()
