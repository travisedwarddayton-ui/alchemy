#!/usr/bin/env python3
"""The MRZ, and the check digits that make a read provable.

The specimen below is the ICAO 9303 part 3 worked example, the one the standard
itself uses to demonstrate the check digit calculation. If these assertions ever
fail, the arithmetic is wrong, not the passport.

The property that matters most is the last section: a single altered character
must fail. Without that this is optical character recognition with extra steps.

    python3 tests/test_mrz.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import mrz                                                  # noqa: E402

PASS, FAIL = [], []


def ck(name, cond, got=None):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else f"   got: {got!r}"))


# ICAO 9303 part 3, appendix B specimen.
L1 = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<"
L2 = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"

print("\n--- the arithmetic, from the standard's own worked examples ---")
ck("the 7 3 1 weighting", mrz.check_digit("L898902C3") == 6, mrz.check_digit("L898902C3"))
ck("a date field", mrz.check_digit("740812") == 2, mrz.check_digit("740812"))
ck("the filler counts as zero", mrz.char_value("<") == 0)
ck("A is ten", mrz.char_value("A") == 10)
ck("Z is thirty five", mrz.char_value("Z") == 35)
ck("an absent field with a filler digit is valid", mrz.verify("<<<<<<<<<<<<<<", "<"))
ck("an absent field with a real digit is not", not mrz.verify("<<<<<<<<<<<<<<", "4"))

print("\n--- the specimen parses, and every digit agrees ---")
r = mrz.parse([L1, L2])
ck("it parses", r["ok"] and r["format"] == "TD3", r)
ck("surname", r["surname"] == "ERIKSSON", r["surname"])
ck("given names", r["given_names"] == "ANNA MARIA", r["given_names"])
ck("number", r["number"] == "L898902C3", r["number"])
ck("issuer and nationality", (r["issuer"], r["nationality"]) == ("UTO", "UTO"), r["issuer"])
ck("sex", r["sex"] == "F", r["sex"])
ck("every check digit agrees", all(r["checks"].values()), r["checks"])
ck("so the read is verified", r["verified"] is True)

print("\n--- the dates, and the century the MRZ does not carry ---")
ck("expiry 120415 reads as 2012, not 1912", r["expiry_date"] == "2012-04-15", r["expiry_date"])
ck("birth 740812 reads as 1974, not 2074", r["birth_date"] == "1974-08-12", r["birth_date"])
# A specimen expiring in the past is what the standard ships. The rule that
# matters for us is that a FUTURE expiry resolves forward.
future = mrz.expiry_date("340415")
ck("a two digit year in the future resolves forward", future == "2034-04-15", future)
# The most valuable thing this feature can find is a document that has ALREADY
# lapsed, so an expiry in the past must parse rather than be rejected.
ck("an expiry already behind us still parses", r["expired"] is True, r.get("expired"))
ck("and one ahead of us does not read as expired",
   mrz.expired("2034-04-15") is False)
ck("a year that would run absurdly far ahead falls back a century",
   mrz.expiry_date("990415") == "1999-04-15", mrz.expiry_date("990415"))

print("\n--- ONE ALTERED CHARACTER MUST FAIL ---")
bad_number = L2[:3] + ("9" if L2[3] != "9" else "8") + L2[4:]
b = mrz.parse([L1, bad_number])
ck("a changed passport number breaks its own digit", not b["checks"]["number"], b["checks"])
ck("and breaks the composite", not b["checks"]["composite"], b["checks"])
ck("so the read is NOT verified", b["verified"] is False)

bad_exp = L2[:21] + "121215" + L2[27:]
e = mrz.parse([L1, bad_exp])
ck("a changed expiry breaks its own digit", not e["checks"]["expiry_date"], e["checks"])
ck("and the read is not verified", e["verified"] is False)

print("\n--- finding it in a page of OCR ---")
page = ("REPUBLIC OF UTOPIA\nPASSPORT\nSurname ERIKSSON\nGiven names ANNA MARIA\n"
        "Some scanner noise 12 . 04 . 15\n" + L1 + "\n" + L2 + "\nend of page\n")
f = mrz.from_text(page)
ck("the MRZ is found among prose", f["ok"] and f["number"] == "L898902C3", f.get("why"))
ck("and still verifies", f["verified"] is True)
ck("spaces the scanner invented are removed",
   mrz.from_text(page.replace(L2, " ".join(L2)))["number"] == "L898902C3")
ck("a page with no MRZ says so, rather than guessing",
   mrz.from_text("just an invoice, 1,240 euros")["ok"] is False)
ck("empty input says so", mrz.from_text("")["ok"] is False)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
