"""The tables, on Lance. DuckDB is the query engine, not a store.

WHAT CHANGED

DuckDB used to own a file and be the analytical half. It now owns nothing
durable: **every table is a Lance dataset, and DuckDB holds the current state in
memory as a materialised projection of it.** Travis, 2026-09-01: "migrate and
consolidate to lance, hard requirement is multitenant ready."

Why that shape rather than querying Lance directly: the ninety odd `q(...)` call
sites are SQL over joins and views, and rewriting them into a dataframe API would
be a rewrite of the whole application for no gain. So the SQL stays, DuckDB
evaluates it, and Lance is where the bytes actually live.

APPEND ONLY, AND WHAT THAT MEANS AT A CALL SITE

Nothing is updated in place. Every write appends a row carrying the FULL state of
that key plus `_event`, and the current state is the last event per key. So:

    insert(table, row)              appends _event='insert'
    update(table, key, changes)     reads current, merges, appends _event='update'
    delete(table, key)              appends _event='delete', a tombstone

`documents.status` overwritten in place cannot answer "when did this become
governed, and who did it". This can, and for an audit product that is the point
rather than a side effect.

THE PROJECTION

`reload()` replays a tenant's datasets into a fresh in memory DuckDB. It runs
once per tenant on first use, and after that the memory copy and the lake are
kept in step by every write going through both. A crash loses nothing: the lake
has every event and memory is rebuilt from it.

TENANCY

One DuckDB connection per tenant, one Lance directory per tenant, both keyed on
`lake.tenant()`. Connections are opened on demand and closed by LRU, because a
thousand idle tenants must not mean a thousand open engines.
"""
from __future__ import annotations

import json
import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

import duckdb
import pyarrow as pa

from . import lake, ledger

_LOCK = threading.RLock()

GENESIS = "0" * 64

# How many tenants keep an open engine. Idle tenants cost nothing but a
# directory; open ones cost a buffer pool, so the number is deliberate.
MAX_OPEN_TENANTS = int(__import__("os").getenv("MAX_OPEN_TENANTS", "32"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id          VARCHAR PRIMARY KEY,
    filename        VARCHAR,
    content_type    VARCHAR,
    modality        VARCHAR,
    extension       VARCHAR,
    size_bytes      BIGINT,
    sha256          VARCHAR,
    bucket          VARCHAR,
    object_key      VARCHAR,
    brand           VARCHAR,
    uploaded_by     VARCHAR,
    uploaded_at     TIMESTAMP,
    processed_at    TIMESTAMP,
    status          VARCHAR,
    error           VARCHAR
);

CREATE TABLE IF NOT EXISTS doc_technical (
    doc_id          VARCHAR,
    key             VARCHAR,
    value           VARCHAR
);

CREATE TABLE IF NOT EXISTS doc_chunks (
    chunk_id        VARCHAR PRIMARY KEY,
    doc_id          VARCHAR,
    seq             INTEGER,
    text            VARCHAR,
    n_chars         INTEGER
);

CREATE TABLE IF NOT EXISTS doc_classification (
    doc_id                  VARCHAR PRIMARY KEY,
    sensitivity             VARCHAR,
    contains_personal_data  BOOLEAN,
    personal_data_types     VARCHAR,
    business_category       VARCHAR,
    summary                 VARCHAR,
    language                VARCHAR,
    model                   VARCHAR,
    classified_at           TIMESTAMP
);

CREATE TABLE IF NOT EXISTS doc_entities (
    doc_id          VARCHAR,
    entity_type     VARCHAR,
    entity_value    VARCHAR,
    mentions        INTEGER
);

CREATE TABLE IF NOT EXISTS audit_log (
    seq             BIGINT,
    ts              TIMESTAMP,
    actor           VARCHAR,
    action          VARCHAR,
    doc_id          VARCHAR,
    detail          VARCHAR,
    outcome         VARCHAR,
    prev_hash       VARCHAR,
    hash            VARCHAR
);
"""

# Every table is keyed, because "the last event per key" needs a key. Two of
# them have no primary key in the DDL and several rows per document, so their
# key is the tuple that is actually unique. Getting this wrong does not error,
# it silently collapses rows on replay, which is why it is written out in full.
KEYS: dict[str, tuple[str, ...]] = {
    "documents": ("doc_id",),
    "doc_technical": ("doc_id", "key"),
    "doc_chunks": ("chunk_id",),
    "doc_classification": ("doc_id",),
    "doc_entities": ("doc_id", "entity_type", "entity_value"),
    "chunk_vectors": ("chunk_id",),
    "integrations": ("integration_id",),
    "oauth_clients": ("client_id",),
    "oauth_codes": ("code",),
    "oauth_tokens": ("token",),
    "policies": ("policy_id",),
    "policy_rules": ("rule_id",),
    "doc_access": ("doc_id",),
    "google_identities": ("sub",),
    "register_items": ("item_id",),
}


def _one_key(table: str) -> str:
    keys = KEYS[table]
    if len(keys) != 1:
        raise ValueError(f"{table} has a composite key {keys}; "
                         f"use delete_where and insert_values")
    return keys[0]

# Bookkeeping columns every dataset carries beside its own.
EVENT_COLS = [("_event", pa.string()), ("_ts", pa.string()), ("_id", pa.string())]

_ENGINES: "OrderedDict[str, duckdb.DuckDBPyConnection]" = OrderedDict()
_SCHEMAS: dict[str, pa.Schema] = {}
_LEDGER_AT: dict[str, int] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# Every module that owns tables registers its DDL here at import time. A tenant's
# engine is built from ALL of it, because a tenant created at request time cannot
# rely on a module's startup `ensure_schema()` having run for it: the first
# request for a new tenant used to fail with "Table doc_access does not exist".
_REGISTERED: "OrderedDict[str, str]" = OrderedDict()


def register_schema(owner: str, ddl: str) -> None:
    _REGISTERED[owner] = ddl
    with _LOCK:
        for con in _ENGINES.values():
            _apply_ddl(con, ddl)


def _apply_ddl(con: duckdb.DuckDBPyConnection, ddl: str) -> None:
    for stmt in ddl.strip().split(";\n\n"):
        if stmt.strip():
            con.execute(stmt)


def _new_engine() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("INSTALL json; LOAD json;")
    _apply_ddl(con, SCHEMA)
    for ddl in _REGISTERED.values():
        _apply_ddl(con, ddl)
    # The chain lives in the lake, not in a file DuckDB can ATTACH, so the two
    # things the governed views join against are projected into a `ledger`
    # schema and refreshed when the chain moves.
    con.execute("CREATE SCHEMA IF NOT EXISTS ledger")
    con.execute("""CREATE TABLE IF NOT EXISTS ledger.doc_exclusion (
        doc_id VARCHAR PRIMARY KEY, excluded INTEGER, reason VARCHAR,
        actor_id VARCHAR, actor_label VARCHAR, changed_at VARCHAR)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ledger.audit_log (
        seq BIGINT, ts VARCHAR, chain_version INTEGER, actor_kind VARCHAR,
        actor_id VARCHAR, actor_label VARCHAR, session_id VARCHAR, scope VARCHAR,
        action VARCHAR, doc_id VARCHAR, detail VARCHAR, outcome VARCHAR,
        prev_hash VARCHAR, hash VARCHAR)""")
    return con


def arrow_schema(table: str) -> pa.Schema:
    """The Arrow schema for a table, taken from DuckDB's own DDL rather than
    written twice. Two hand maintained copies of a schema drift, and the drift
    shows up as a column that silently stops being written."""
    if table not in _SCHEMAS:
        con = _engine()
        base = con.sql(f"SELECT * FROM {table} LIMIT 0").arrow().schema
        _SCHEMAS[table] = pa.schema(list(base) + [pa.field(n, t) for n, t in EVENT_COLS])
    return _SCHEMAS[table]


def _engine() -> duckdb.DuckDBPyConnection:
    """The engine for the current tenant, opened on demand, closed by LRU."""
    t = lake.tenant()
    with _LOCK:
        con = _ENGINES.get(t)
        if con is not None:
            _ENGINES.move_to_end(t)
            return con
        con = _new_engine()
        _ENGINES[t] = con
        while len(_ENGINES) > MAX_OPEN_TENANTS:
            _, old = _ENGINES.popitem(last=False)
            try:
                old.close()
            except Exception:                                    # noqa: BLE001
                pass
        _replay(con)
        return con


def _replay(con: duckdb.DuckDBPyConnection) -> None:
    """Rebuild current state from the lake: the last event per key, tombstones
    removed. This is the projection, and it is the only thing that makes an
    append only store queryable as if it were mutable."""
    for table, key in KEYS.items():
        rows = lake.rows(table)
        if not rows:
            continue
        latest: dict[tuple, dict[str, Any]] = {}
        for r in sorted(rows, key=lambda r: (r.get("_ts") or "", r.get("_id") or "")):
            latest[tuple(r[k] for k in key)] = r
        keep = [r for r in latest.values() if r.get("_event") != "delete"]
        if not keep:
            continue
        cols = [f.name for f in con.sql(f"SELECT * FROM {table} LIMIT 0").arrow().schema]
        tbl = pa.Table.from_pylist([{c: r.get(c) for c in cols} for r in keep])
        con.register("_replay", tbl)
        con.execute(f"INSERT INTO {table} SELECT * FROM _replay")
        con.unregister("_replay")
    _refresh_ledger(con, force=True)


def _refresh_ledger(con: duckdb.DuckDBPyConnection, force: bool = False) -> None:
    """Keep the projected `ledger` schema in step with the chain.

    The old design ATTACHed the ledger read only and a view saw another writer's
    rows immediately. Lance is not attachable, so freshness is explicit: the
    chain's dataset version is compared before every read, and the projection is
    rebuilt when it moves. A governance view that quietly stops filtering is
    worse than one that errors, so this is checked rather than scheduled.
    """
    t = lake.tenant()
    v = lake.version(ledger.AUDIT)
    if not force and _LEDGER_AT.get(t) == v:
        return
    _LEDGER_AT[t] = v
    rows = sorted(lake.rows(ledger.AUDIT), key=lambda r: r["seq"])
    con.execute("DELETE FROM ledger.audit_log")
    if rows:
        con.register("_audit", pa.Table.from_pylist(rows))
        con.execute("INSERT INTO ledger.audit_log SELECT * FROM _audit")
        con.unregister("_audit")
    excl = [e for e in ledger.exclusion_state().values() if e["excluded"]]
    con.execute("DELETE FROM ledger.doc_exclusion")
    for e in excl:
        con.execute("INSERT INTO ledger.doc_exclusion VALUES (?,?,?,?,?,?)",
                    [e["doc_id"], 1, e["reason"], e["actor_id"], e["actor_label"],
                     e["changed_at"]])


# ------------------------------------------------------------------- reading
def connect() -> duckdb.DuckDBPyConnection:
    with _LOCK:
        con = _engine()
        _refresh_ledger(con)
        return con


def q(sql: str, params: list | None = None) -> list[dict[str, Any]]:
    """Query returning a list of dicts. Reads the projection, never the lake."""
    with _LOCK:
        con = connect()
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description] if cur.description else []
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def execute(sql: str, params: list | None = None) -> None:
    """Run a statement against the PROJECTION ONLY.

    ⚠️ This does not reach the lake. It is for views, temporary tables and
    maintenance. Anything that must survive a restart goes through insert,
    update or delete.
    """
    with _LOCK:
        connect().execute(sql, params or [])


# ------------------------------------------------------------------- writing
def _write(table: str, row: dict[str, Any], event: str) -> dict[str, Any]:
    schema = arrow_schema(table)
    full = {f.name: row.get(f.name) for f in schema}
    full["_event"] = event
    full["_ts"] = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    full["_id"] = uuid.uuid4().hex
    lake.append(table, [full], schema)
    return full


def insert(table: str, row: dict[str, Any]) -> dict[str, Any]:
    full = _write(table, row, "insert")
    cols = [f.name for f in arrow_schema(table) if not f.name.startswith("_")]
    with _LOCK:
        con = connect()
        con.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES "
                    f"({', '.join('?' * len(cols))})", [full[c] for c in cols])
    return full


def columns(table: str) -> list[str]:
    """The table's own columns, in DDL order, without the bookkeeping ones."""
    return [f.name for f in arrow_schema(table) if not f.name.startswith("_")]


def insert_values(table: str, values: list[Any]) -> dict[str, Any]:
    """Positional insert, so `INSERT INTO t VALUES (?,?,?)` call sites convert
    mechanically instead of being rewritten by hand into dicts. The column order
    is DuckDB's own, taken from the DDL, so it cannot drift from the schema."""
    cols = columns(table)
    if len(values) != len(cols):
        raise ValueError(f"{table} takes {len(cols)} values, got {len(values)}: {cols}")
    return insert(table, dict(zip(cols, values)))


def update_where(table: str, where: str, params: list | None,
                 changes: dict[str, Any]) -> int:
    """Update every row a predicate selects, appending one full row each."""
    victims = q(f"SELECT * FROM {table} WHERE {where}", params or [])
    for v in victims:
        _write(table, {**v, **changes}, "update")
    sets = ", ".join(f"{c} = ?" for c in changes)
    with _LOCK:
        connect().execute(f"UPDATE {table} SET {sets} WHERE {where}",
                          list(changes.values()) + (params or []))
    return len(victims)


def current(table: str, key_value: Any) -> dict[str, Any] | None:
    key = _one_key(table)
    rows = q(f"SELECT * FROM {table} WHERE {key} = ?", [key_value])
    return rows[0] if rows else None


def update(table: str, key_value: Any, changes: dict[str, Any]) -> dict[str, Any] | None:
    """Read current, merge, append the FULL new state. No partial rows in the
    lake: a reader of the dataset alone must be able to see what was true."""
    cur = current(table, key_value)
    if cur is None:
        return None
    merged = {**cur, **changes}
    full = _write(table, merged, "update")
    key = _one_key(table)
    sets = ", ".join(f"{c} = ?" for c in changes)
    with _LOCK:
        connect().execute(f"UPDATE {table} SET {sets} WHERE {key} = ?",
                          list(changes.values()) + [key_value])
    return full


def delete(table: str, key_value: Any) -> bool:
    cur = current(table, key_value)
    if cur is None:
        return False
    _write(table, cur, "delete")
    key = _one_key(table)
    with _LOCK:
        connect().execute(f"DELETE FROM {table} WHERE {key} = ?", [key_value])
    return True


def delete_where(table: str, where: str, params: list | None = None) -> int:
    """Tombstone every row a predicate selects. Used where the old code deleted
    by something other than the key."""
    victims = q(f"SELECT * FROM {table} WHERE {where}", params or [])
    for v in victims:
        _write(table, v, "delete")
    with _LOCK:
        connect().execute(f"DELETE FROM {table} WHERE {where}", params or [])
    return len(victims)


def reload() -> None:
    """Drop the projection and rebuild it from the lake. The recovery path, and
    the thing that proves the lake really is the system of record."""
    t = lake.tenant()
    with _LOCK:
        old = _ENGINES.pop(t, None)
        if old is not None:
            try:
                old.close()
            except Exception:                                    # noqa: BLE001
                pass
        _LEDGER_AT.pop(t, None)
        _engine()


# --------------------------------------------------------------- audit logging
_KIND = {"claude": "assistant", "oauth": "system", "pipeline": "pipeline",
         "ui": "user", "admin": "user", "system": "system"}


def audit(action: str, actor: str, doc_id: str | None = None,
          detail: Any = None, outcome: str = "ok") -> str:
    """Append a chained audit entry to the LEDGER. Returns the new head hash.

    Kept at this call site so the forty odd existing callers did not have to
    change. The `actor` string is a fallback: when a real identity has been
    established for the request that wins, because the contract requires
    nominative access control and a hardcoded literal is not a name.
    """
    a = ledger.CURRENT_ACTOR.get()
    if a.id == "system" and actor:
        a = ledger.Actor(kind=_KIND.get(actor, "user"), id=actor, label=actor,
                         scope=a.scope)
    return ledger.append(action, doc_id, detail, outcome, actor=a)


def verify_audit_chain() -> dict[str, Any]:
    """Recompute the whole chain. This is the property that makes the log evidence."""
    return ledger.verify_chain()
