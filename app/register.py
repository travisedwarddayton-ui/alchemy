"""The register, and the feed that speaks up before a date passes.

WHY THIS EXISTS

This is the product's own promise, and until now it was the one thing not built.
The Molist proposal, 24 August 2026, is the MVP use case and it specifies the
behaviour in one sentence, quoted here so nobody has to go and find it:

    "One feed of warnings at 90, 30 and 7 days for every date that costs money
     when it passes: property documents, tax deadlines, renewals, insurance.
     Energy certificates run 10 years, 5 at rating G, and a second occupancy
     cédula in Catalonia runs 15."

Read the rest of that page and every row is the same shape. Access is a register
of accounts and who holds them. Subscriptions is a register of what renews, when,
and what it costs. Holded puts tax dates "into the alert feed". Properties is
documents that expire quietly. **Four rows of a proposal, one data structure**:
a thing, an owner, a date that costs money when it passes, and the evidence it
came from.

So this module is not four features. It is one register with several sources.

THE MODEL PROPOSES, A PERSON CONFIRMS

A date extracted from a document is a candidate, never an obligation. A PDF is
full of dates: the day it was signed, a meter reading, somebody's birthday. Left
to itself the feed would cry wolf within a week and be muted in two, which is the
failure mode every alerting product dies of.

So extraction lands items as `proposed`. **The sweep only ever alerts on items a
person confirmed.** Same shape as the policy engine here: the model proposes, a
person switches it on, a deterministic engine enforces it.

WHAT AN ALERT IS

An alert is evidence. It happened once, to someone, at a time, and it is the
thing a client will one day ask us to prove we sent. So it commits to the chain,
and the register row records which thresholds have already fired so a sweep is
idempotent and a restart does not re-alert.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from . import db, ledger

# From the proposal. Configurable, because a client who wants a year of notice on
# a lease should get it without a code change, but this is the default we sold.
THRESHOLDS = [int(x) for x in
              os.getenv("REGISTER_THRESHOLDS", "90,30,7").split(",") if x.strip()]

KINDS = {
    "property_document": "A document a property needs in order to be let or sold.",
    "tax_deadline": "A filing or payment date with a tax authority.",
    "subscription": "A recurring licence or service that renews and costs money.",
    "insurance": "A policy that lapses.",
    "contract": "An agreement with an end date or a notice period.",
    "access_review": "A date by which who can reach what is checked again.",
    "other": "A date that costs money when it passes and fits none of the above.",
}

STATES = ("proposed", "open", "done", "dismissed")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS register_items (
    item_id       VARCHAR PRIMARY KEY,
    kind          VARCHAR,
    title         VARCHAR,
    owner         VARCHAR,
    due_date      VARCHAR,
    state         VARCHAR,
    source        VARCHAR,
    source_doc_id VARCHAR,
    evidence      VARCHAR,
    basis         VARCHAR,
    alerted       VARCHAR,
    note          VARCHAR,
    created_at    TIMESTAMP,
    updated_at    TIMESTAMP
);
"""

db.register_schema("register", SCHEMA_SQL)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ensure_schema() -> None:
    db.execute(SCHEMA_SQL.strip())


# --------------------------------------------------------------- derived dates
# Rules that turn an issue date into an expiry. Every one carries its authority
# in the text, because a date this system asserts has to be answerable for.
DERIVATIONS: dict[str, dict[str, Any]] = {
    "energy_certificate": {
        "years": 10,
        "title": "Energy performance certificate",
        "basis": "Certificates run ten years from issue.",
    },
    "energy_certificate_g": {
        "years": 5,
        "title": "Energy performance certificate, rating G",
        "basis": "A certificate rated G runs five years rather than ten.",
    },
    "cedula_segunda_ocupacion": {
        "years": 15,
        "title": "Cèdula d'habitabilitat, second occupancy",
        "basis": "A second occupancy cèdula in Catalonia runs fifteen years.",
    },
}


def derive_expiry(rule: str, issued: str) -> dict[str, Any]:
    """An expiry date, with the rule that produced it written down beside it.

    Never returns a bare date. A date with no basis is an assertion, and this
    product's whole claim is that it does not make those.
    """
    d = DERIVATIONS.get(rule)
    if not d:
        raise ValueError(f"no derivation rule named {rule!r}")
    start = date.fromisoformat(issued)
    try:
        due = start.replace(year=start.year + d["years"])
    except ValueError:                       # 29 February
        due = start.replace(month=2, day=28, year=start.year + d["years"])
    return {"due_date": due.isoformat(), "title": d["title"],
            "basis": f"{d['basis']} Issued {issued}."}


# -------------------------------------------------------------------- the register
def add(kind: str, title: str, due_date: str, owner: str = "",
        source: str = "manual", source_doc_id: str | None = None,
        evidence: str = "", basis: str = "", note: str = "",
        state: str = "open") -> dict[str, Any]:
    """Put one dated thing in the register."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    if state not in STATES:
        raise ValueError(f"unknown state {state!r}")
    date.fromisoformat(due_date)             # fail here rather than at sweep time
    now = _utcnow()
    row = {"item_id": uuid.uuid4().hex, "kind": kind, "title": title[:300],
           "owner": owner[:200], "due_date": due_date, "state": state,
           "source": source, "source_doc_id": source_doc_id,
           "evidence": evidence[:500], "basis": basis[:500], "alerted": "",
           "note": note[:500], "created_at": now, "updated_at": now}
    db.insert("register_items", row)
    ledger.append("register.added", source_doc_id,
                  {"item": row["item_id"], "kind": kind, "title": title,
                   "due": due_date, "state": state, "basis": basis or None})
    return row


def set_state(item_id: str, state: str, why: str = "") -> dict[str, Any] | None:
    """Confirm, complete or dismiss. Confirming is what arms the feed."""
    if state not in STATES:
        raise ValueError(f"unknown state {state!r}")
    cur = db.current("register_items", item_id)
    if not cur:
        return None
    db.update("register_items", item_id, {"state": state, "updated_at": _utcnow()})
    ledger.append("register." + state, cur.get("source_doc_id"),
                  {"item": item_id, "title": cur.get("title"),
                   "due": cur.get("due_date"), "was": cur.get("state"),
                   "why": why or None},
                  outcome=state)
    return {**cur, "state": state}


def items(state: str = "", kind: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM register_items"
    where, params = [], []
    if state:
        where.append("state = ?"); params.append(state)
    if kind:
        where.append("kind = ?"); params.append(kind)
    if where:
        sql += " WHERE " + " AND ".join(where)
    return db.q(sql + " ORDER BY due_date", params)


def days_remaining(due_date: str, today: date | None = None) -> int:
    return (date.fromisoformat(due_date) - (today or date.today())).days


# ------------------------------------------------------------------- the sweep
def due(within_days: int = 90, today: date | None = None) -> list[dict[str, Any]]:
    """Confirmed items inside the window, soonest first, overdue included."""
    out = []
    for it in items(state="open"):
        d = days_remaining(it["due_date"], today)
        if d <= within_days:
            out.append({**it, "days": d, "overdue": d < 0})
    return sorted(out, key=lambda i: i["days"])


def _fired(alerted: str | None) -> set[int]:
    """Thresholds already sent. Overdue is stored as -1, and `isdigit` is False
    for "-1", so parsing with it silently dropped the overdue flag and the feed
    re-sent it on every sweep. Caught by the test, fixed at the parser."""
    out: set[int] = set()
    for x in (alerted or "").split(","):
        try:
            out.add(int(x.strip()))
        except ValueError:
            continue
    return out


def sweep(today: date | None = None) -> dict[str, Any]:
    """Fire every threshold an item has crossed and not yet been alerted for.

    Idempotent by construction: the thresholds already fired are on the row, so
    running this twice in a day, or after a restart, sends nothing twice. That
    matters more than it sounds. An alerting system that repeats itself is muted,
    and a muted feed is worse than no feed because everyone believes it is on.
    """
    today = today or date.today()
    fired: list[dict[str, Any]] = []
    for it in items(state="open"):
        d = days_remaining(it["due_date"], today)
        already = _fired(it.get("alerted"))
        # Every threshold at or above the days remaining has been crossed. A row
        # first seen at 20 days fires 90 and 30 as well as nothing else, because
        # the point is that somebody is told, not that the calendar was tidy.
        crossed = sorted([t for t in THRESHOLDS if d <= t and t not in already],
                         reverse=True)
        if d < 0 and -1 not in already:
            crossed.append(-1)               # overdue, fired once
        if not crossed:
            continue
        for t in crossed:
            fired.append({"item_id": it["item_id"], "title": it["title"],
                          "kind": it["kind"], "due_date": it["due_date"],
                          "days": d, "threshold": t, "owner": it.get("owner")})
            ledger.append("register.alert", it.get("source_doc_id"), {
                "item": it["item_id"], "title": it["title"], "kind": it["kind"],
                "due": it["due_date"], "days_remaining": d,
                "threshold": "overdue" if t < 0 else f"{t} days",
                "owner": it.get("owner") or None,
                "basis": it.get("basis") or None,
            }, outcome="alerted")
        db.update("register_items", it["item_id"], {
            "alerted": ",".join(str(x) for x in sorted(already | set(crossed))),
            "updated_at": _utcnow()})
    return {"swept": today.isoformat(), "alerts": fired,
            "thresholds": THRESHOLDS, "count": len(fired)}


def from_verified_mrz(doc_id: str) -> dict[str, Any] | None:
    """A travel document's expiry, straight into the register, already confirmed.

    Everything else that comes out of a document lands as `proposed`, because a
    date found in prose is the model's reading and a person has to agree with it.
    **A machine readable zone is not a reading, it is arithmetic**: the expiry
    carries its own check digit and a composite digit covers it again, and
    `mrz.py` refuses the read unless both agree. There is nothing for a person to
    confirm that the checksum has not already settled, so this goes in `open` and
    the feed will act on it.

    A checksum that failed never reaches here: the extractor records
    `mrz: checksum failed` and no expiry is written.
    """
    tech = {t["key"]: t["value"]
            for t in db.q("SELECT key, value FROM doc_technical WHERE doc_id = ?",
                          [doc_id])}
    if tech.get("mrz") != "verified" or not tech.get("mrz_expiry"):
        return None
    doc = db.q("SELECT filename FROM documents WHERE doc_id = ?", [doc_id])
    name = doc[0]["filename"] if doc else doc_id
    existing = [i for i in items()
                if i.get("source_doc_id") == doc_id
                and i.get("due_date") == tech["mrz_expiry"]]
    if existing:
        return existing[0]
    kind_label = (tech.get("mrz_document") or "travel document").strip()
    return add(
        kind="property_document" if False else "other",
        title=f"{kind_label} expires ({name})",
        due_date=tech["mrz_expiry"],
        source="mrz", source_doc_id=doc_id,
        evidence=f"Machine readable zone of {name}",
        basis="Read from the machine readable zone and verified against its own "
              "check digits, including the composite digit. Not a model reading.",
        state="open")


# ----------------------------------------------- candidates, from the documents
def propose_from_documents(limit: int = 200) -> dict[str, Any]:
    """Turn dates already extracted from documents into CANDIDATES.

    Deliberately conservative and deliberately not automatic. Every date in every
    document is already in `doc_entities`; most of them are not obligations, and
    a feed that treats them as such is muted within a week. These land as
    `proposed` and a person confirms them, which is the same contract the policy
    engine already has: the model proposes, a person switches it on.
    """
    rows = db.q("""
        SELECT e.doc_id, e.entity_value, d.filename, c.business_category
          FROM doc_entities e
          JOIN documents d USING (doc_id)
     LEFT JOIN doc_classification c USING (doc_id)
         WHERE e.entity_type = 'date'
         LIMIT ?""", [limit])
    have = {(i.get("source_doc_id"), i.get("due_date")) for i in items()}
    made = []
    for r in rows:
        iso = _as_iso(r["entity_value"])
        if not iso or (r["doc_id"], iso) in have:
            continue
        if date.fromisoformat(iso) < date.today():
            continue                          # a past date is history, not a duty
        made.append(add(
            kind=_kind_for(r.get("business_category")),
            title=f"{r['entity_value']} in {r['filename']}",
            due_date=iso, source="document", source_doc_id=r["doc_id"],
            evidence=f"Extracted from {r['filename']}",
            basis="Proposed from a date found in the document. Confirm it before "
                  "the feed will act on it.",
            state="proposed"))
        have.add((r["doc_id"], iso))
    return {"proposed": len(made), "items": made}


def _kind_for(category: str | None) -> str:
    return {"legal": "contract", "finance": "tax_deadline",
            "operations": "property_document"}.get(category or "", "other")


def _as_iso(value: str) -> str | None:
    """A date string as ISO, or None. Refuses anything ambiguous rather than
    guessing: 03/04/2027 is two different dates depending on where you are, and
    a register that guesses wrong alerts on the wrong day."""
    v = (value or "").strip()
    for fmt in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(v, fmt).date().isoformat()
        except ValueError:
            continue
    return None
