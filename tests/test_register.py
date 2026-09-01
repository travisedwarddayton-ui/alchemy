#!/usr/bin/env python3
"""The register and the feed. The product's own promise, so it gets its own suite.

The behaviour under test is the sentence the Molist proposal sells:

    "One feed of warnings at 90, 30 and 7 days for every date that costs money
     when it passes."

Three properties matter more than the rest, and each has a failure that kills the
product rather than annoying someone:

  * a proposed date NEVER alerts, or the feed cries wolf and gets muted
  * a threshold fires ONCE, or the feed repeats itself and gets muted
  * a date this system asserts carries the rule that produced it

    python3 tests/test_register.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["LAKE_ROOT"] = tempfile.mkdtemp(prefix="alchemy-register-test-")

from app import db, lake, ledger, register                            # noqa: E402

PASS, FAIL = [], []


def ck(name, cond, got=None):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else f"   got: {got!r}"))


TODAY = date(2026, 9, 1)
def days(n): return (TODAY + timedelta(days=n)).isoformat()


with lake.acting_for("molist"):
    db.connect()

    print("\n--- a date this system asserts carries its rule ---")
    d = register.derive_expiry("energy_certificate", "2026-06-10")
    ck("an energy certificate runs ten years", d["due_date"] == "2036-06-10", d)
    ck("and says so", "ten years" in d["basis"], d["basis"])
    g = register.derive_expiry("energy_certificate_g", "2026-06-10")
    ck("a G rating runs five, not ten", g["due_date"] == "2031-06-10", g)
    c = register.derive_expiry("cedula_segunda_ocupacion", "2026-06-10")
    ck("a second occupancy cedula runs fifteen", c["due_date"] == "2041-06-10", c)
    try:
        register.derive_expiry("made_up_rule", "2026-06-10")
        ok = False
    except ValueError:
        ok = True
    ck("an unknown rule fails rather than inventing a date", ok)

    print("\n--- the feed only acts on what a person confirmed ---")
    proposed = register.add("property_document", "Cedula, Carrer Gran 12",
                            days(20), state="proposed")
    s = register.sweep(TODAY)
    ck("a proposed item does not alert", s["count"] == 0, s)
    register.set_state(proposed["item_id"], "open", why="checked against the deed")
    s = register.sweep(TODAY)
    ck("once confirmed it alerts", s["count"] > 0, s)
    ck("and it fires the thresholds it has already crossed",
       sorted(a["threshold"] for a in s["alerts"]) == [30, 90],
       [a["threshold"] for a in s["alerts"]])

    print("\n--- a threshold fires once, whatever happens next ---")
    again = register.sweep(TODAY)
    ck("a second sweep the same day is silent", again["count"] == 0, again)
    later = register.sweep(TODAY + timedelta(days=15))     # 5 days remaining
    ck("crossing the next threshold fires exactly that one",
       [a["threshold"] for a in later["alerts"]] == [7], later["alerts"])
    ck("and not again", register.sweep(TODAY + timedelta(days=16))["count"] == 0)

    print("\n--- overdue is said once, and said plainly ---")
    over = register.sweep(TODAY + timedelta(days=40))       # 20 days past due
    ck("an overdue item alerts", over["count"] == 1, over["alerts"])
    ck("as overdue rather than as a threshold",
       over["alerts"][0]["threshold"] == -1 and over["alerts"][0]["days"] < 0,
       over["alerts"][0])
    ck("and only once", register.sweep(TODAY + timedelta(days=41))["count"] == 0)

    print("\n--- done and dismissed leave the feed ---")
    x = register.add("subscription", "Adobe, annual", days(3))
    register.set_state(x["item_id"], "dismissed", why="cancelled")
    ck("a dismissed item never alerts",
       all(a["item_id"] != x["item_id"] for a in register.sweep(TODAY)["alerts"]))

    print("\n--- every alert is evidence ---")
    entries = ledger.entries(limit=200, action_prefix="register.")
    kinds = {e["action"] for e in entries}
    ck("the alert is on the chain", "register.alert" in kinds, sorted(kinds))
    ck("so is the confirmation", "register.open" in kinds, sorted(kinds))
    ck("so is the dismissal", "register.dismissed" in kinds, sorted(kinds))
    ck("and the chain still verifies", ledger.verify_chain()["intact"])

    print("\n--- the register refuses nonsense at the door ---")
    for bad in (lambda: register.add("nonsense", "x", days(5)),
                lambda: register.add("other", "x", "not-a-date"),
                lambda: register.set_state("nope", "banana")):
        try:
            bad(); ok = False
        except (ValueError, KeyError):
            ok = True
        ck("bad input raises rather than storing", ok)

    print("\n--- an ambiguous date is refused, not guessed ---")
    ck("ISO is read", register._as_iso("2027-03-04") == "2027-03-04")
    ck("a written date is read", register._as_iso("4 March 2027") == "2027-03-04")
    ck("a bare number is not a date", register._as_iso("12345") is None)
    ck("nothing is not a date", register._as_iso("") is None)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
