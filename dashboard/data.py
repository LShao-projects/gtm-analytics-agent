"""Read-only access to the local SQLite database: schema validation, reporting-month coverage and queries."""

from __future__ import annotations

import sqlite3
from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Sequence

import pandas as pd


DEFAULT_DATABASE = Path("tmp/maven-analysis/maven_fuzzy.db")

REQUIRED_COLUMNS = {
    "website_sessions": {
        "website_session_id", "created_at", "user_id", "is_repeat_session",
        "utm_source", "utm_campaign", "utm_content", "device_type", "http_referer",
    },
    "website_pageviews": {"website_pageview_id", "created_at", "website_session_id", "pageview_url"},
    "orders": {
        "order_id", "created_at", "website_session_id", "user_id", "primary_product_id",
        "items_purchased", "price_usd", "cogs_usd",
    },
    "order_items": {
        "order_item_id", "created_at", "order_id", "product_id", "is_primary_item",
        "price_usd", "cogs_usd",
    },
    "order_item_refunds": {
        "order_item_refund_id", "created_at", "order_item_id", "order_id", "refund_amount_usd",
    },
    "products": {"product_id", "created_at", "product_name"},
}


class DatabaseValidationError(RuntimeError):
    """Raised when the database file is missing or unreadable or lacks a required table or column."""
    pass


class DatabaseQueryError(RuntimeError):
    """Raised when a read-only query against the database fails."""
    pass


@dataclass(frozen=True)
class DatabaseMetadata:
    """The validated database's path, required-table count, first session time and each fact table's latest time."""

    path: Path
    table_count: int
    session_min: str | None
    session_max: str | None
    pageview_max: str | None
    order_max: str | None
    item_max: str | None
    refund_max: str | None


def _read_only_uri(path: Path) -> str:
    return f"file:{path.resolve()}?mode=ro"


def validate_database(path: str | Path = DEFAULT_DATABASE) -> DatabaseMetadata:
    """Check the required tables and columns and return the database's metadata, or raise DatabaseValidationError."""
    database_path = Path(path)
    if not database_path.is_file():
        raise DatabaseValidationError(
            f"Database not found at {database_path}. Run: python scripts/build_database.py"
        )
    try:
        with sqlite3.connect(_read_only_uri(database_path), uri=True) as connection:
            table_rows = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
            available = {row[0] for row in table_rows}
            missing_tables = set(REQUIRED_COLUMNS) - available
            if missing_tables:
                raise DatabaseValidationError(
                    "Database is missing required tables: " + ", ".join(sorted(missing_tables))
                )
            for table, required in REQUIRED_COLUMNS.items():
                actual = {
                    row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
                }
                missing_columns = required - actual
                if missing_columns:
                    raise DatabaseValidationError(
                        f"Table {table} is missing columns: {', '.join(sorted(missing_columns))}"
                    )
            session_min, session_max = connection.execute(
                "SELECT MIN(created_at), MAX(created_at) FROM website_sessions"
            ).fetchone()
            pageview_max = connection.execute(
                "SELECT MAX(created_at) FROM website_pageviews"
            ).fetchone()[0]
            order_max = connection.execute(
                "SELECT MAX(created_at) FROM orders"
            ).fetchone()[0]
            item_max = connection.execute(
                "SELECT MAX(created_at) FROM order_items"
            ).fetchone()[0]
            refund_max = connection.execute(
                "SELECT MAX(created_at) FROM order_item_refunds"
            ).fetchone()[0]
    except sqlite3.Error as exc:
        raise DatabaseValidationError(f"Unable to read database {database_path}: {exc}") from exc
    return DatabaseMetadata(
        path=database_path,
        table_count=len(REQUIRED_COLUMNS),
        session_min=session_min,
        session_max=session_max,
        pageview_max=pageview_max,
        order_max=order_max,
        item_max=item_max,
        refund_max=refund_max,
    )


def core_end(metadata: DatabaseMetadata) -> datetime | None:
    """The earliest of the session, pageview, order and item maxima."""
    maxima = [
        datetime.fromisoformat(value)
        for value in (metadata.session_max, metadata.pageview_max, metadata.order_max, metadata.item_max)
        if value is not None
    ]
    return min(maxima) if maxima else None


def reporting_months(metadata: DatabaseMetadata) -> tuple[str, ...]:
    """Complete calendar months from the first session to the core end; the date control offers these."""
    final_timestamp = core_end(metadata)
    if not metadata.session_min or not metadata.session_max or final_timestamp is None:
        return ()
    first_timestamp = datetime.fromisoformat(metadata.session_min)
    current = datetime(first_timestamp.year, first_timestamp.month, 1)
    final = datetime(final_timestamp.year, final_timestamp.month, 1)
    values = []
    while current <= final:
        values.append(current.strftime("%Y-%m"))
        index = current.year * 12 + current.month
        current = datetime(index // 12, index % 12 + 1, 1)
    if values and first_timestamp.day > 1:
        values = values[1:]
    if values and final_timestamp.day < monthrange(final_timestamp.year, final_timestamp.month)[1]:
        values = values[:-1]
    return tuple(values)


def partial_month_note(metadata: DatabaseMetadata) -> str | None:
    """The incomplete first and last source months that reporting excludes, or None."""
    final = core_end(metadata)
    if not metadata.session_min or not metadata.session_max or final is None:
        return None
    first = datetime.fromisoformat(metadata.session_min)
    excluded: list[str] = []
    if first.day > 1:
        excluded.append(f"{first.strftime('%b %Y')} (source starts {first.strftime('%b %d')})")
    if final.day < monthrange(final.year, final.month)[1]:
        excluded.append(f"{final.strftime('%b %Y')} (core facts end {final.strftime('%b %d')})")
    return "; ".join(excluded) or None


def query_df(
    path: str | Path,
    sql: str,
    params: Sequence[object] = (),
) -> pd.DataFrame:
    """Run a parameterized query on a read-only connection and return the rows; raise DatabaseQueryError on failure."""
    database_path = Path(path)
    try:
        with sqlite3.connect(_read_only_uri(database_path), uri=True) as connection:
            return pd.read_sql_query(sql, connection, params=list(params))
    except (sqlite3.Error, pd.errors.DatabaseError) as exc:
        raise DatabaseQueryError(
            f"Unable to query database {database_path}: {exc}"
        ) from exc

