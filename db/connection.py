"""Neon connection pool and the query helpers the rest of the app uses.

Every round trip to Neon costs real time, so:
  * connections are autocommit (no extra BEGIN/COMMIT trips per query)
  * connections are only health-checked after the app has been idle
  * reads marked cache=True are kept in memory until the next write
"""

import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import streamlit as st
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

Params = Sequence[Any] | dict[str, Any] | None
Row = dict[str, Any]

_IDLE_BEFORE_CHECK = 60  # seconds; Neon drops connections when it goes to sleep
_last_used = 0.0


@st.cache_resource(show_spinner=False)
def get_pool() -> ConnectionPool:
    """One pool for the whole app, shared across reruns and sessions."""
    return ConnectionPool(
        conninfo=st.secrets["database"]["url"],
        min_size=1,
        max_size=5,
        max_idle=280,
        timeout=30,  # leaves room for Neon to wake up
        kwargs={
            "autocommit": True,
            "row_factory": dict_row,
            "prepare_threshold": None,  # safe with Neon's pooled endpoint
            "connect_timeout": 15,
        },
        open=True,
    )


@contextmanager
def _connection() -> Iterator[Connection]:
    global _last_used
    pool = get_pool()
    if time.monotonic() - _last_used > _IDLE_BEFORE_CHECK:
        pool.check()
    with pool.connection() as conn:
        yield conn
    _last_used = time.monotonic()


@contextmanager
def transaction() -> Iterator[Connection]:
    """Several statements that must all succeed or all roll back."""
    try:
        with _connection() as conn, conn.transaction():
            yield conn
    finally:
        clear_cache()


@st.cache_data(ttl=300, max_entries=200, show_spinner=False)
def _cached_rows(query: str, params: Params) -> list[Row]:
    with _connection() as conn:
        return conn.execute(query, params).fetchall()


def clear_cache() -> None:
    _cached_rows.clear()


def _is_read(query: str) -> bool:
    return query.lstrip().upper().startswith("SELECT")


def fetch_all(query: str, params: Params = None, *, cache: bool = False) -> list[Row]:
    if cache:
        return _cached_rows(query, params)
    with _connection() as conn:
        rows = conn.execute(query, params).fetchall()
    if not _is_read(query):
        clear_cache()
    return rows


def fetch_one(query: str, params: Params = None, *, cache: bool = False) -> Row | None:
    rows = fetch_all(query, params, cache=cache)
    return rows[0] if rows else None


def fetch_bytes(query: str, params: Params = None) -> bytes | None:
    """One bytea value, sent in binary. The default text format is twice the size."""
    with _connection() as conn, conn.cursor(binary=True) as cur:
        row = cur.execute(query, params).fetchone()
    return bytes(row["data"]) if row else None


def execute(query: str, params: Params = None) -> int:
    """Run an INSERT/UPDATE/DELETE and return the number of rows affected."""
    with _connection() as conn:
        count = conn.execute(query, params).rowcount
    clear_cache()
    return count