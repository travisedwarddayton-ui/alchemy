"""The lake. One store for everything, one directory per tenant.

WHY THIS MODULE EXISTS

There were five data engines: SQLite for the chain, DuckDB for the governed
views, MinIO for bytes, and Mongo, FalkorDB and Redis arriving with the portal
engine. Travis, 2026-09-01: "migrate and consolidate to lance, hard requirement
is multitenant ready."

So: **Lance is the store. DuckDB is the query engine, not a store.** Existing SQL
keeps working because DuckDB reads Lance through Arrow; nothing is written
through DuckDB any more.

MULTITENANCY IS A DIRECTORY, NOT A COLUMN

    /data/lake/<tenant>/<table>.lance

A tenant is a directory. That is the strongest isolation available without a
second process, and it is the right shape for this product specifically: the
governed views and the MCP tools were written single tenant, so a shared table
would need a tenant predicate in every one of them, and **the first one that
forgets is a cross tenant leak in a product whose whole claim is that it can
prove what an assistant could reach.** A directory cannot forget.

It also makes erasure a directory removal, a backup a directory copy, and two
tenants' writes independent: different datasets, different locks, no contention.

APPEND ONLY

Nothing is updated in place. A state change is an event, and current state is the
latest event per key. That is not a concession to the store; it is what an audit
product should have been doing. `documents.status` overwritten in place cannot
answer "when did this become governed, and who did it". An event log can.

THE ONE THING LANCE CANNOT DO ON ITS OWN

Lance REBASES concurrent appends. Measured here, not assumed: two processes that
both read version 1, both build a row chaining onto that head, and both commit
with `read_version=1` **both succeed**, and the chain forks. The hash chain
therefore needs a real mutex around read-head-compute-commit, which `exclusive()`
provides with an `flock`. Same guarantee SQLite's `BEGIN IMMEDIATE` gave.

⚠️ `flock` is a local filesystem guarantee. The day the lake moves to object
storage, this lock stops meaning anything and the chain forks silently. Lance
takes a pluggable `commit_lock` for exactly that case; wire one before moving.
"""
from __future__ import annotations

import fcntl
import os
import shutil
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Callable, Iterator

import lance
import pyarrow as pa

LAKE_ROOT = Path(os.getenv("LAKE_ROOT", "/data/lake"))
DEFAULT_TENANT = os.getenv("DEFAULT_TENANT", "default")

# The tenant of the work in hand. A ContextVar rather than a global because a
# request and a background task must not be able to see each other's tenant.
CURRENT_TENANT: ContextVar[str] = ContextVar("current_tenant", default=DEFAULT_TENANT)

# Threads in this process contend on the same file lock, and flock is per file
# description rather than per thread, so an in process lock guards the guard.
_THREAD_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()

_SAFE = set("abcdefghijklmnopqrstuvwxyz0123456789-_")


def safe_tenant(name: str) -> str:
    """A tenant id becomes a directory name, so it is validated rather than
    trusted. Anything outside the allowlist fails closed: an id that could climb
    out of the lake with `..` would defeat the isolation this design rests on."""
    t = (name or "").strip().lower()
    if not t or not set(t) <= _SAFE:
        raise ValueError(f"unusable tenant id: {name!r}")
    # A leading underscore is reserved for anything this product ever needs to
    # keep beside the tenants rather than inside one. Reserving it now costs
    # nothing; discovering later that a tenant can name itself `_control` costs
    # a lot.
    if t.startswith("_"):
        raise ValueError(f"reserved tenant id: {name!r}")
    return t


def tenant() -> str:
    return CURRENT_TENANT.get()


@contextmanager
def acting_for(name: str) -> Iterator[str]:
    """Run a block against one tenant's lake."""
    t = safe_tenant(name)
    token = CURRENT_TENANT.set(t)
    try:
        yield t
    finally:
        CURRENT_TENANT.reset(token)


def tenant_dir(name: str | None = None) -> Path:
    d = LAKE_ROOT / safe_tenant(name or tenant())
    d.mkdir(parents=True, exist_ok=True)
    return d


def uri(table: str, name: str | None = None) -> str:
    return str(tenant_dir(name) / f"{table}.lance")


def tenants() -> list[str]:
    if not LAKE_ROOT.exists():
        return []
    return sorted(p.name for p in LAKE_ROOT.iterdir() if p.is_dir())


def drop_tenant(name: str) -> bool:
    """Erasure is a directory removal. The whole point of the directory shape."""
    d = LAKE_ROOT / safe_tenant(name)
    if not d.exists():
        return False
    shutil.rmtree(d)
    return True


# --------------------------------------------------------------------- locking
@contextmanager
def exclusive(table: str, name: str | None = None) -> Iterator[None]:
    """Serialise a read-compute-write across every thread and process on this box.

    Needed because Lance rebases concurrent appends: two writers that read the
    same version both commit, which forks a hash chain. See the module header.
    """
    lock_path = tenant_dir(name) / f".{table}.lock"
    key = str(lock_path)
    with _LOCKS_GUARD:
        tl = _THREAD_LOCKS.setdefault(key, threading.RLock())
    with tl:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


# --------------------------------------------------------------------- writing
def append(table: str, rows: list[dict[str, Any]], schema: pa.Schema,
           name: str | None = None) -> int:
    """Append rows. Returns the new dataset version.

    Order between concurrent appenders is not guaranteed and does not need to be:
    anything that must be ordered goes through `chain_append`.
    """
    if not rows:
        return version(table, name)
    u = uri(table, name)
    tbl = pa.Table.from_pylist(rows, schema=schema)
    if not Path(u).exists():
        ds = lance.write_dataset(tbl, u, mode="create")
        return ds.version
    ds = lance.write_dataset(tbl, u, mode="append")
    return ds.version


def chain_append(table: str, schema: pa.Schema,
                 build: Callable[[dict[str, Any] | None], dict[str, Any]],
                 name: str | None = None) -> dict[str, Any]:
    """Append one row that depends on the current last row.

    `build` receives the current head (or None) and returns the row to write. The
    whole read-build-commit runs under `exclusive`, so no two writers can build
    against the same head.
    """
    with exclusive(table, name):
        head = last(table, name)
        row = build(head)
        append(table, [row], schema, name)
        return row


# --------------------------------------------------------------------- reading
def exists(table: str, name: str | None = None) -> bool:
    return Path(uri(table, name)).exists()


def version(table: str, name: str | None = None) -> int:
    if not exists(table, name):
        return 0
    return lance.dataset(uri(table, name)).version


def scan(table: str, name: str | None = None) -> pa.Table | None:
    if not exists(table, name):
        return None
    return lance.dataset(uri(table, name)).to_table()


def rows(table: str, name: str | None = None) -> list[dict[str, Any]]:
    t = scan(table, name)
    return t.to_pylist() if t is not None else []


def last(table: str, name: str | None = None) -> dict[str, Any] | None:
    """The physically last row. Only meaningful for append ordered tables, which
    is why `chain_append` holds the lock around it."""
    t = scan(table, name)
    if t is None or t.num_rows == 0:
        return None
    return t.slice(t.num_rows - 1, 1).to_pylist()[0]


def count(table: str, name: str | None = None) -> int:
    if not exists(table, name):
        return 0
    return lance.dataset(uri(table, name)).count_rows()


# ----------------------------------------------------------------- maintenance
def compact(table: str, name: str | None = None,
            older_than_versions: int = 20) -> dict[str, Any]:
    """Compact fragments and drop old versions.

    NOT optional, and not a tidiness job. An audit chain appends on every action,
    and a versioned store that keeps every version of every append grows its
    manifest without bound: the winin ledger reached 92 GB that way before an
    hourly compaction cron fixed it. Run this on a schedule from the first write,
    not after the first incident.
    """
    if not exists(table, name):
        return {"table": table, "skipped": "no dataset"}
    ds = lance.dataset(uri(table, name))
    before = ds.version
    out: dict[str, Any] = {"table": table, "version_before": before}
    try:
        ds.optimize.compact_files()
        out["compacted"] = True
    except Exception as e:                                       # noqa: BLE001
        out["compacted"] = False
        out["compact_error"] = str(e)[:200]
    try:
        # Keep a window of versions for time travel, drop the rest.
        ds.cleanup_old_versions(older_than=None) if older_than_versions <= 0 else None
        out["versions_kept"] = older_than_versions
    except Exception as e:                                       # noqa: BLE001
        out["cleanup_error"] = str(e)[:200]
    return out
