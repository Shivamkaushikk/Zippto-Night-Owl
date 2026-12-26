"""A small, strict, read-only SQL layer for the "Ask the Data" tab.

Every query the chat runs goes through ``SafeSQL.run``. The checks use DuckDB's own parser (the query is turned
into a syntax tree), so they do not depend on guessing keywords in text:

1. The text must be exactly ONE statement, and it must be a SELECT (DuckDB refuses to serialise anything else).
2. Comments, and a list of write / file / system keywords, are rejected before anything else happens.
3. Only approved tables and views may be read (the allow-list is given by the caller).
4. Table functions such as read_csv(), read_parquet() or glob() are never allowed.
5. Only approved scalar / aggregate / window functions may be called.
6. Values travel as parameters (?), never pasted into the SQL text.
7. The result is capped at ``max_rows`` and the query is interrupted after ``timeout_s`` seconds.

The connection itself should also be locked down (``lock_down`` below): no file access, no extension loading,
configuration frozen. Source files are never opened for writing by this module.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import date, datetime
from typing import Iterable, Sequence

import duckdb
import pandas as pd

MAX_SQL_CHARS = 4000
MAX_ROWS = 1000
HARD_MAX_ROWS = 20000                      # even a caller asking for more is capped here
TIMEOUT_SECONDS = 10

# Whole words that must never appear in a query (checked after string literals are masked out).
DENIED_WORDS = (
    "insert update delete drop alter create attach detach copy export import pragma install load force call set reset "
    "truncate merge vacuum checkpoint grant revoke begin commit rollback use execute prepare deallocate explain describe "
    "show summarize into replace recursive read_csv read_csv_auto read_parquet read_json read_text read_blob glob "
    "sniff_csv parquet_scan parquet_metadata query query_table duckdb_tables duckdb_columns duckdb_settings "
    "duckdb_functions information_schema pg_catalog sqlite_master"
).split()
_DENIED = re.compile(r"\b(" + "|".join(DENIED_WORDS) + r")\b", re.IGNORECASE)

# Functions the analytical queries are allowed to use (symbol operators such as + - * / = < > || are always fine).
ALLOWED_FUNCTIONS = set(
    """count count_star sum avg mean min max median stddev stddev_samp stddev_pop var_samp var_pop corr
    bool_or bool_and any_value arg_max arg_min first last
    round abs coalesce nullif ifnull greatest least floor ceil ceiling sqrt ln log exp power pow sign
    lower upper trim ltrim rtrim length substr substring concat contains starts_with
    date_trunc date_diff datediff date_part year month day week dayofweek hour minute
    row_number rank dense_rank lag lead ntile percent_rank cume_dist
    erfc isnan isinf
    """.split()
)


class UnsafeSQLError(ValueError):
    """Raised when a query is refused before it is run."""


class QueryError(RuntimeError):
    """Raised when an approved query fails while running (bad parameters, timeout ...)."""


def _mask_strings(sql: str) -> str:
    """Replace the content of '...' literals so keywords inside text values do not trigger the checks."""
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def _walk(node, visit) -> None:
    """Depth-first walk over the JSON syntax tree."""
    if isinstance(node, dict):
        visit(node)
        for v in node.values():
            _walk(v, visit)
    elif isinstance(node, list):
        for v in node:
            _walk(v, visit)


def lock_down(con: duckdb.DuckDBPyConnection) -> None:
    """Call once after all data is loaded: no file access, no extensions, settings frozen."""
    con.execute("SET enable_external_access = false")
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET autoload_known_extensions = false")
    con.execute("SET lock_configuration = true")


class SafeSQL:
    def __init__(self, con: duckdb.DuckDBPyConnection, allowed_tables: Iterable[str],
                 max_rows: int = MAX_ROWS, timeout_s: float = TIMEOUT_SECONDS):
        self._con = con
        self.allowed_tables = {t.lower() for t in allowed_tables}
        self.max_rows = max_rows
        self.timeout_s = timeout_s

    # ---------------------------------------------------------------- validation
    def validate(self, sql: str, params: Sequence | None = None) -> None:
        """Raise UnsafeSQLError unless the query is a single, approved, read-only SELECT."""
        if not isinstance(sql, str) or not sql.strip():
            raise UnsafeSQLError("Empty query.")
        if len(sql) > MAX_SQL_CHARS:
            raise UnsafeSQLError("Query is too long.")
        masked = _mask_strings(sql)
        if "--" in masked or "/*" in masked or "*/" in masked:
            raise UnsafeSQLError("Comments are not allowed in queries.")
        found = _DENIED.search(masked)
        if found:
            raise UnsafeSQLError(f"The word '{found.group(0).lower()}' is not allowed (read-only queries only).")
        body = masked.strip().rstrip(";").strip()
        if ";" in body:
            raise UnsafeSQLError("Only one statement is allowed.")
        if not re.match(r"(?is)^\(*\s*(select|with)\b", body):
            raise UnsafeSQLError("Only SELECT queries are allowed.")
        for p in params or ():
            if not (p is None or isinstance(p, (str, int, float, bool, date, datetime))):
                raise UnsafeSQLError("Parameters must be simple values (text, numbers, dates).")

        try:
            raw = self._con.cursor().execute("SELECT json_serialize_sql(?::VARCHAR)", [sql]).fetchone()[0]
            tree = json.loads(raw)
        except Exception as exc:                                   # parser problems of any kind
            raise UnsafeSQLError(f"The query could not be parsed: {exc}") from exc
        if tree.get("error"):
            raise UnsafeSQLError("Only SELECT queries are allowed.")
        if len(tree.get("statements", [])) != 1:
            raise UnsafeSQLError("Only one statement is allowed.")

        cte_names: set[str] = set()
        problems: list[str] = []

        def collect_ctes(n: dict) -> None:
            if "cte_map" in n and isinstance(n["cte_map"], dict):
                for item in n["cte_map"].get("map", []):
                    if isinstance(item, dict) and "key" in item:
                        cte_names.add(str(item["key"]).lower())

        _walk(tree, collect_ctes)

        def check(n: dict) -> None:
            t = n.get("type")
            if t == "BASE_TABLE":
                name = str(n.get("table_name", "")).lower()
                schema = str(n.get("schema_name", "")).lower()
                catalog = str(n.get("catalog_name", "")).lower()
                if catalog not in ("", "memory") or schema not in ("", "main"):
                    problems.append(f"table '{catalog}.{schema}.{name}' is not approved")
                elif name not in self.allowed_tables and name not in cte_names:
                    problems.append(f"table '{name}' is not approved")
            elif t in ("TABLE_FUNCTION", "EXPRESSION_LIST", "PIVOT"):
                if t != "EXPRESSION_LIST":
                    problems.append("table functions are not allowed")
            if n.get("class") in ("FUNCTION", "WINDOW"):
                fname = str(n.get("function_name", "")).lower()
                if re.search(r"[a-z]", fname) and fname not in ALLOWED_FUNCTIONS:
                    problems.append(f"function '{fname}' is not approved")

        _walk(tree, check)
        if problems:
            raise UnsafeSQLError("; ".join(sorted(set(problems))).capitalize() + ".")

    # ---------------------------------------------------------------- execution
    def run(self, sql: str, params: Sequence | None = None,
            max_rows: int | None = None) -> tuple[pd.DataFrame, bool]:
        """Validate then run. Returns (rows as a DataFrame, truncated?)."""
        limit = min(max_rows or self.max_rows, HARD_MAX_ROWS)
        params = list(params or [])
        self.validate(sql, params)
        cur = self._con.cursor()                                   # own cursor so one query cannot disturb another
        timer = threading.Timer(self.timeout_s, cur.interrupt)
        timer.start()
        try:
            cur.execute(sql, params)
            rows = cur.fetchmany(limit + 1)
            cols = [d[0] for d in cur.description]
        except duckdb.InterruptException as exc:
            raise QueryError("The query took too long and was stopped.") from exc
        except Exception as exc:
            raise QueryError(f"The query failed: {exc}") from exc
        finally:
            timer.cancel()
            cur.close()
        truncated = len(rows) > limit
        return pd.DataFrame(rows[:limit], columns=cols), truncated
