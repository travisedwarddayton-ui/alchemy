"""The audit chain, on Lance.

WHAT THIS IS

A hash chained, append only record of every decision the system makes. It is the
system of record: anything non deterministic or paid for is evidence and lives
here, and everything else is recomputable from it plus the objects.

WHAT CHANGED, AND THE MEASUREMENT BEHIND IT

This was SQLite, whose `BEGIN IMMEDIATE` serialised writers as a property of the
database. The store consolidated to Lance, and **Lance does not give that
property**. Measured rather than assumed: two processes that both read version 1,
both build a row chaining onto that head, and both commit with `read_version=1`
BOTH SUCCEED. Lance rebases concurrent appends, and the chain forks.

So the serialisation is explicit now: `lake.chain_append` holds an `flock` across
read-head, compute-hash and commit. Same guarantee, stated in the open instead of
inherited from the storage engine. `tests/test_chain_concurrency.py` is the proof
and it is meant to be re run rather than believed.

ATOMICITY, WITHOUT TRANSACTIONS

Lance has no cross table transaction, so anything that had to commit *with* its
evidence is now **inside the evidence**. Manual exclusion is the case that
mattered: it used to be a row in `doc_exclusion` plus a chain entry, in one
SQLite transaction. It is now one chain entry, and the exclusion state is derived
from the chain. One append, atomic by construction, and the state can no longer
disagree with the record of how it got there.

TENANCY

Every dataset is under `lake.tenant()`. A tenant is a directory, so two tenants
never share a chain, never contend on a lock, and an erasure is a directory
removal. See `app/lake.py`.
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterator

import pyarrow as pa

from . import lake

GENESIS = "0" * 64
CHAIN_V1 = 1
CHAIN_V2 = 2

AUDIT = "audit_log"
OBJECT_OP = "object_op"
ERASURE = "erasure"

_S = pa.string()
AUDIT_SCHEMA = pa.schema([
    ("seq", pa.int64()), ("ts", _S), ("chain_version", pa.int32()),
    ("actor_kind", _S), ("actor_id", _S), ("actor_label", _S), ("session_id", _S),
    ("scope", _S), ("action", _S), ("doc_id", _S), ("detail", _S),
    ("outcome", _S), ("prev_hash", _S), ("hash", _S),
])

# Object storage cannot join a transaction, so the INTENT is recorded before the
# object is touched and `reconcile()` finishes or compensates afterwards. These
# are plumbing rather than decisions, which is why they are their own dataset and
# not entries in the chain: a chain that carries every PUT stops being readable.
OBJECT_OP_SCHEMA = pa.schema([
    ("event_id", _S), ("op_id", _S), ("intent", _S), ("bucket", _S),
    ("object_key", _S), ("dest_bucket", _S), ("doc_id", _S), ("sha256", _S),
    ("state", _S), ("error", _S), ("ts", _S),
])

ERASURE_SCHEMA = pa.schema([
    ("erasure_id", _S), ("doc_id", _S), ("filename", _S), ("sha256", _S),
    ("scope", _S), ("reason", _S), ("requested_by", _S), ("requested_at", _S),
    ("completed_at", _S), ("objects_removed", pa.int64()),
    ("rows_purged", pa.int64()), ("certificate", _S), ("chain_head", _S),
])


@dataclass
class Actor:
    """Who is acting. `scope` is the cloisonnement the contract requires."""
    kind: str = "system"
    id: str = "system"
    label: str = "system"
    session_id: str | None = None
    scope: str = "Group"


CURRENT_ACTOR: ContextVar[Actor] = ContextVar("alchemy_actor", default=Actor())


@contextmanager
def acting_as(actor: Actor) -> Iterator[Actor]:
    token = CURRENT_ACTOR.set(actor)
    try:
        yield actor
    finally:
        CURRENT_ACTOR.reset(token)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def ensure() -> None:
    """Nothing to create: a Lance dataset appears on first append. Kept because
    startup calls it and a no op with a reason beats a missing symbol."""
    return None


@contextmanager
def tx() -> Iterator[None]:
    """Serialise a group of writes against the chain.

    There is no transaction to roll back. What this gives is exclusion: no other
    writer touches the chain while the block runs, which is what the callers
    actually needed it for.
    """
    with lake.exclusive(AUDIT):
        yield None


def _payload(row: dict[str, Any]) -> str:
    """The bytes that are hashed. Identity and scope are inside the v2 payload on
    purpose: if they were outside it, an actor_id could be rewritten without
    breaking the chain, and a log that names the wrong person is worse than one
    that names nobody."""
    if row["chain_version"] == CHAIN_V1:
        return "|".join([str(row["seq"]), row["ts"], row["actor_id"], row["action"],
                         row["doc_id"] or "", row["detail"], row["outcome"],
                         row["prev_hash"]])
    return "|".join([str(row["seq"]), row["ts"], str(CHAIN_V2), row["actor_kind"],
                     row["actor_id"], row["session_id"] or "", row["scope"],
                     row["action"], row["doc_id"] or "", row["detail"],
                     row["outcome"], row["prev_hash"]])


def append(action: str, doc_id: str | None = None, detail: Any = None,
           outcome: str = "ok", actor: Actor | None = None) -> str:
    """Append one chained entry. Returns the new head hash."""
    a = actor or CURRENT_ACTOR.get()
    detail_s = detail if isinstance(detail, str) else json.dumps(
        detail, ensure_ascii=False, default=str, sort_keys=True)

    def build(head: dict[str, Any] | None) -> dict[str, Any]:
        row = {
            "seq": (head["seq"] + 1) if head else 1,
            "ts": _utcnow(),
            "chain_version": CHAIN_V2,
            "actor_kind": a.kind, "actor_id": a.id, "actor_label": a.label,
            "session_id": a.session_id, "scope": a.scope,
            "action": action, "doc_id": doc_id, "detail": detail_s,
            "outcome": outcome,
            "prev_hash": head["hash"] if head else GENESIS,
        }
        row["hash"] = hashlib.sha256(_payload(row).encode("utf-8")).hexdigest()
        return row

    return lake.chain_append(AUDIT, AUDIT_SCHEMA, build)["hash"]


def _append_locked(action: str, doc_id: str | None = None, detail: Any = None,
                   outcome: str = "ok", actor: Actor | None = None) -> str:
    """`append` for a caller that ALREADY holds the chain lock. flock is
    reentrant per process here because `exclusive` also takes a threading lock,
    but the head read must not be done twice, so this one builds inline."""
    a = actor or CURRENT_ACTOR.get()
    detail_s = detail if isinstance(detail, str) else json.dumps(
        detail, ensure_ascii=False, default=str, sort_keys=True)
    head = lake.last(AUDIT)
    row = {
        "seq": (head["seq"] + 1) if head else 1,
        "ts": _utcnow(), "chain_version": CHAIN_V2,
        "actor_kind": a.kind, "actor_id": a.id, "actor_label": a.label,
        "session_id": a.session_id, "scope": a.scope,
        "action": action, "doc_id": doc_id, "detail": detail_s,
        "outcome": outcome, "prev_hash": head["hash"] if head else GENESIS,
    }
    row["hash"] = hashlib.sha256(_payload(row).encode("utf-8")).hexdigest()
    lake.append(AUDIT, [row], AUDIT_SCHEMA)
    return row["hash"]


def verify_chain() -> dict[str, Any]:
    """Recompute every hash, in seq order."""
    rows = sorted(lake.rows(AUDIT), key=lambda r: r["seq"])
    prev, v1, v2 = GENESIS, 0, 0
    for d in rows:
        if d["prev_hash"] != prev:
            return {"intact": False, "broken_at": d["seq"], "why": "prev_hash",
                    "entries": len(rows)}
        if hashlib.sha256(_payload(d).encode("utf-8")).hexdigest() != d["hash"]:
            return {"intact": False, "broken_at": d["seq"], "why": "hash",
                    "entries": len(rows)}
        prev = d["hash"]
        v1 += d["chain_version"] == CHAIN_V1
        v2 += d["chain_version"] == CHAIN_V2
    return {"intact": True, "entries": len(rows), "head": prev,
            "imported_v1": v1, "native_v2": v2}


# ------------------------------------------------------- exclusion, from the chain
EXCLUDE_ACTIONS = ("document.excluded", "document.included")


def set_excluded(doc_id: str, excluded: bool, reason: str = "",
                 filename: str = "", status: str = "") -> dict[str, Any]:
    """Manual exclusion. ONE append, so the state and its evidence are the same row.

    They used to be a row in `doc_exclusion` plus a chain entry inside one SQLite
    transaction. Lance has no such transaction, so rather than reintroduce the
    two write window the state moved into the evidence: current exclusion is the
    latest `document.excluded` or `document.included` entry for the document.
    """
    a = CURRENT_ACTOR.get()
    append("document.excluded" if excluded else "document.included",
           doc_id, {"filename": filename, "status": status,
                    "reason": reason or None},
           outcome="excluded" if excluded else "included")
    return {"doc_id": doc_id, "excluded": excluded, "reason": reason or None,
            "actor": a.label}


def exclusion_state() -> dict[str, dict[str, Any]]:
    """Latest exclusion event per document. The derived current state."""
    out: dict[str, dict[str, Any]] = {}
    for r in sorted(lake.rows(AUDIT), key=lambda r: r["seq"]):
        if r["action"] not in EXCLUDE_ACTIONS or not r["doc_id"]:
            continue
        try:
            detail = json.loads(r["detail"]) if r["detail"] else {}
        except Exception:                                        # noqa: BLE001
            detail = {}
        out[r["doc_id"]] = {
            "doc_id": r["doc_id"],
            "excluded": r["action"] == "document.excluded",
            "reason": detail.get("reason"),
            "actor_id": r["actor_id"], "actor_label": r["actor_label"],
            "changed_at": r["ts"],
        }
    return out


def exclusion(doc_id: str) -> dict[str, Any] | None:
    s = exclusion_state().get(doc_id)
    return s if s and s["excluded"] else None


def excluded_ids() -> list[str]:
    return [d for d, s in exclusion_state().items() if s["excluded"]]


def clear_exclusions(note: str = "") -> int:
    """Include everything currently excluded, one event each. Used by the demo
    reset. Nothing is deleted: an exclusion that happened stays in the chain."""
    ids = excluded_ids()
    for doc_id in ids:
        append("document.included", doc_id,
               {"reason": note or "corpus reset"}, outcome="included")
    return len(ids)


# --------------------------------------------------------- transactional outbox
def _op_state() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in lake.rows(OBJECT_OP):
        cur = out.get(r["op_id"])
        if cur is None or r["ts"] >= cur["ts"]:
            attempts = (cur or {}).get("attempts", 0) + (1 if r["state"] == "failed" else 0)
            out[r["op_id"]] = {**r, "attempts": attempts}
    return out


def _op_event(op_id: str, state: str, **kw: Any) -> None:
    row = {"event_id": uuid.uuid4().hex, "op_id": op_id, "state": state,
           "ts": _utcnow(), "intent": kw.get("intent"), "bucket": kw.get("bucket"),
           "object_key": kw.get("object_key"), "dest_bucket": kw.get("dest_bucket"),
           "doc_id": kw.get("doc_id"), "sha256": kw.get("sha256"),
           "error": kw.get("error")}
    lake.append(OBJECT_OP, [row], OBJECT_OP_SCHEMA)


def begin_object_op(intent: str, bucket: str, object_key: str,
                    doc_id: str | None = None, sha256: str = "",
                    dest_bucket: str = "") -> str:
    """Record the INTENT to touch object storage, before touching it.

    No object store can join a transaction, so the intent is committed first. If
    the process dies mid operation the record still says what should exist and
    `reconcile()` finishes or compensates. Replay is safe because the object key
    is the content hash, so a repeated PUT of identical bytes is a no op.
    """
    op_id = uuid.uuid4().hex
    _op_event(op_id, "pending", intent=intent, bucket=bucket, object_key=object_key,
              dest_bucket=dest_bucket or None, doc_id=doc_id, sha256=sha256 or None)
    return op_id


def complete_object_op(op_id: str) -> None:
    prev = _op_state().get(op_id, {})
    _op_event(op_id, "done", **{k: prev.get(k) for k in
                                ("intent", "bucket", "object_key", "dest_bucket",
                                 "doc_id", "sha256")})


def fail_object_op(op_id: str, error: str) -> None:
    prev = _op_state().get(op_id, {})
    _op_event(op_id, "failed", error=str(error)[:500],
              **{k: prev.get(k) for k in
                 ("intent", "bucket", "object_key", "dest_bucket", "doc_id", "sha256")})


def pending_ops(limit: int = 200) -> list[dict[str, Any]]:
    ops = [o for o in _op_state().values() if o["state"] == "pending"]
    return sorted(ops, key=lambda o: o["ts"])[:limit]


def reconcile(storage_mod) -> dict[str, Any]:
    """Sweep intents that were never completed. Run at startup.

    A pending PUT whose object is present is marked done. A pending PUT whose
    object is absent is compensated: the intent is marked failed and said so in
    the chain, rather than left as a dangling promise.
    """
    done = failed = 0
    for op in pending_ops():
        present = False
        try:
            present = storage_mod.exists(op["bucket"], op["object_key"])
        except Exception:                                        # noqa: BLE001
            present = False
        if present:
            complete_object_op(op["op_id"]); done += 1
        else:
            fail_object_op(op["op_id"], "object absent at reconcile")
            failed += 1
    if done or failed:
        append("outbox.reconciled", None, {"completed": done, "compensated": failed},
               outcome="ok")
    return {"completed": done, "compensated": failed}


# ------------------------------------------------------------------- erasure
def record_erasure(doc_id: str, filename: str, sha256: str, scope: str,
                   reason: str, objects_removed: int, rows_purged: int,
                   retain_filename: bool = True) -> dict[str, Any]:
    """Certified destruction, with the proof retained.

    Erase the personal data, keep the evidence that you erased it. So the content
    goes and this row stays, carrying a certificate hash over what was destroyed
    and the chain head at the moment of destruction.

    The certificate binds to the chain head, so it cannot be presented later
    alongside a rewritten history: the head it names would no longer be reachable.

    `retain_filename=False` stores only a hash of the name, for the case where the
    file name is itself personal data.
    """
    a = CURRENT_ACTOR.get()
    eid = uuid.uuid4().hex
    shown = filename if retain_filename else "sha256:" + hashlib.sha256(
        filename.encode("utf-8")).hexdigest()[:32]
    # One lock around the head read, the certificate and both appends: the
    # certificate names a head, so nothing may extend the chain in between.
    with lake.exclusive(AUDIT):
        head = lake.last(AUDIT)
        head_hash = head["hash"] if head else GENESIS
        ts = _utcnow()
        cert = hashlib.sha256("|".join([
            eid, doc_id, shown, sha256 or "", str(objects_removed),
            str(rows_purged), ts, head_hash]).encode("utf-8")).hexdigest()
        lake.append(ERASURE, [{
            "erasure_id": eid, "doc_id": doc_id, "filename": shown,
            "sha256": sha256 or None, "scope": scope, "reason": reason,
            "requested_by": a.label, "requested_at": ts, "completed_at": ts,
            "objects_removed": int(objects_removed), "rows_purged": int(rows_purged),
            "certificate": cert, "chain_head": head_hash}], ERASURE_SCHEMA)
        _append_locked("document.erased", doc_id,
                       {"filename": shown, "reason": reason,
                        "objects_removed": objects_removed,
                        "rows_purged": rows_purged, "certificate": cert,
                        "chain_head_at_erasure": head_hash},
                       outcome="erased")
    return {"erasure_id": eid, "doc_id": doc_id, "certificate": cert,
            "chain_head_at_erasure": head_hash, "filename": shown,
            "objects_removed": objects_removed, "rows_purged": rows_purged,
            "completed_at": ts}


def erasures(limit: int = 200) -> list[dict[str, Any]]:
    return sorted(lake.rows(ERASURE), key=lambda r: r["ts"], reverse=True)[:limit]


# --------------------------------------------------------------------- reading
def entries(limit: int = 50, action_prefix: str = "", doc_id: str = "",
            actor_id: str = "", scope: str = "", since: str = "") -> list[dict[str, Any]]:
    """The 72 hour question: what was touched, by whom, in which partition, and
    since when. Every filter exists because a breach notification has to be
    answerable without reading prose.

    `since` was dropped in the port to Lance and a caller found it before anyone
    else did, as a 500 on the erasure check. Restored with the rest.
    """
    rows = sorted(lake.rows(AUDIT), key=lambda r: r["seq"], reverse=True)
    out = []
    for r in rows:
        if action_prefix and not (r["action"] or "").startswith(action_prefix):
            continue
        if doc_id and r["doc_id"] != doc_id:
            continue
        if actor_id and r["actor_id"] != actor_id:
            continue
        if scope and r["scope"] != scope:
            continue
        if since and (r["ts"] or "") < since:
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


def stats() -> dict[str, Any]:
    v = verify_chain()
    rows = lake.rows(AUDIT)
    actions: dict[str, int] = {}
    for r in rows:
        actions[r["action"]] = actions.get(r["action"], 0) + 1
    return {"entries": len(rows), "intact": v["intact"], "head": v.get("head"),
            "imported_v1": v.get("imported_v1", 0), "native_v2": v.get("native_v2", 0),
            "actions": dict(sorted(actions.items(), key=lambda kv: -kv[1])[:20]),
            "erasures": lake.count(ERASURE),
            "pending_ops": len(pending_ops())}


def record_incident(what: str, detail: dict) -> dict[str, Any]:
    append("incident." + what, None, detail, outcome="incident")
    return {"recorded": what}


def compact(older_than_versions: int = 20) -> dict[str, Any]:
    """Run this on a schedule. See lake.compact for why it is not optional."""
    return {t: lake.compact(t, older_than_versions=older_than_versions)
            for t in (AUDIT, OBJECT_OP, ERASURE)}
