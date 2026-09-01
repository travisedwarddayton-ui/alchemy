"""The machine readable zone, parsed and CHECKED.

WHY THIS IS NOT A MODEL

A passport's MRZ was designed in 1980 to be read by a machine that could not
think. Two lines of OCR-B in fixed columns, and, decisively, **check digits**:
the number, the birth date and the expiry each carry one, and a composite digit
covers them together. Every weight and value below is from ICAO 9303 part 3.

So a read here is not trusted, it is VERIFIED. A vision model gives a plausible
expiry date; this gives one whose checksum agrees. For a product whose whole
claim is that its evidence holds up, that difference is the entire argument, and
it is the same call already made twice in this estate: local OCR over a vision
API, deterministic segmentation over a VLM.

FAIL CLOSED

A field whose check digit disagrees is returned as `verified: false` and the
caller must not turn it into an obligation. A date nobody can prove is a date
that will wake somebody at the wrong time, or fail to.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

# ICAO 9303: digits are their value, letters are 10..35, the filler is 0, and the
# weights repeat 7, 3, 1 across the field.
WEIGHTS = (7, 3, 1)
FILLER = "<"

TD3_LINE = 44          # passport, two lines of 44
TD1_LINE = 30          # id card, three lines of 30
TD2_LINE = 36          # id card, two lines of 36


def char_value(ch: str) -> int:
    if ch.isdigit():
        return int(ch)
    if ch == FILLER:
        return 0
    if "A" <= ch <= "Z":
        return ord(ch) - 55        # A = 10
    raise ValueError(f"character outside the MRZ alphabet: {ch!r}")


def check_digit(field: str) -> int:
    return sum(char_value(c) * WEIGHTS[i % 3]
               for i, c in enumerate(field)) % 10


def verify(field: str, digit: str) -> bool:
    """A field agrees with its check digit. `<` in the digit position means the
    field is absent, which is valid and is not a failure."""
    if digit == FILLER:
        return field.strip(FILLER) == ""
    if not digit.isdigit():
        return False
    try:
        return check_digit(field) == int(digit)
    except ValueError:
        return False


def _century(yy: int, mm: int, dd: int, kind: str) -> str | None:
    """MRZ dates are YYMMDD with no century, and the right guess differs by field.

    A BIRTH date is in the past, always, so take the most recent reading that
    is not in the future.

    An EXPIRY is usually ahead but **may well be behind**, and an already expired
    document is the most valuable thing this whole feature can find. So the rule
    is not "must be future": it is that a travel document runs at most about ten
    years, so 20yy is right unless that would put the expiry further ahead than
    any passport ever runs, in which case it is 19yy.
    """
    today = date.today()
    for century in (2000, 1900):
        try:
            d = date(century + yy, mm, dd)
        except ValueError:
            continue
        if kind == "birth" and d <= today:
            return d.isoformat()
        if kind == "expiry" and (d - today).days <= 366 * 11:
            return d.isoformat()
    return None


def _yymmdd(v: str, kind: str) -> str | None:
    if not re.fullmatch(r"\d{6}", v or ""):
        return None
    yy, mm, dd = int(v[:2]), int(v[2:4]), int(v[4:6])
    if not (1 <= mm <= 12 and 1 <= dd <= 31):
        return None
    return _century(yy, mm, dd, kind)


def expiry_date(v: str) -> str | None:
    return _yymmdd(v, "expiry")


def birth_date(v: str) -> str | None:
    return _yymmdd(v, "birth")


def expired(iso: str | None) -> bool | None:
    """Whether a parsed expiry is already behind us. Returned rather than
    inferred by every caller, because an expired travel document is the finding,
    not an error."""
    if not iso:
        return None
    return date.fromisoformat(iso) < date.today()


def find_lines(text: str) -> list[str] | None:
    """The MRZ out of a page of OCR. Recognised by shape rather than position,
    because a scan is never square on the glass."""
    cand = []
    for raw in (text or "").splitlines():
        line = re.sub(r"[^A-Z0-9<]", "", raw.upper().replace(" ", ""))
        if len(line) >= TD1_LINE and line.count(FILLER) >= 2:
            cand.append(line)
    for size, count in ((TD3_LINE, 2), (TD2_LINE, 2), (TD1_LINE, 3)):
        run = [c for c in cand if abs(len(c) - size) <= 2]
        if len(run) >= count:
            return [c[:size].ljust(size, FILLER) for c in run[:count]]
    return None


def parse(lines: list[str]) -> dict[str, Any]:
    """Fields plus, for each one that has a check digit, whether it agreed."""
    if not lines:
        return {"ok": False, "why": "no MRZ found"}
    if len(lines[0]) == TD3_LINE and len(lines) >= 2:
        return _parse_td3(lines)
    return {"ok": False, "why": f"unsupported MRZ shape: "
                                f"{len(lines)} lines of {len(lines[0])}"}


def _names(field: str) -> tuple[str, str]:
    surname, _, given = field.partition("<<")
    clean = lambda s: " ".join(p for p in s.split(FILLER) if p).strip()
    return clean(surname), clean(given)


def _parse_td3(lines: list[str]) -> dict[str, Any]:
    l1, l2 = lines[0], lines[1]
    surname, given = _names(l1[5:])
    number, number_cd = l2[0:9], l2[9]
    nationality = l2[10:13]
    birth, birth_cd = l2[13:19], l2[19]
    sex = l2[20]
    exp, exp_cd = l2[21:27], l2[27]
    personal, personal_cd = l2[28:42], l2[42]
    composite_field = l2[0:10] + l2[13:20] + l2[21:43]
    checks = {
        "number": verify(number, number_cd),
        "birth_date": verify(birth, birth_cd),
        "expiry_date": verify(exp, exp_cd),
        "personal_number": verify(personal, personal_cd),
        "composite": verify(composite_field, l2[43]),
    }
    return {
        "ok": True, "format": "TD3",
        "document_type": l1[0:2].strip(FILLER),
        "issuer": l1[2:5].strip(FILLER),
        "surname": surname, "given_names": given,
        "number": number.strip(FILLER),
        "nationality": nationality.strip(FILLER),
        "sex": sex.strip(FILLER),
        "birth_date": birth_date(birth),
        "expiry_date": expiry_date(exp),
        "expired": expired(expiry_date(exp)),
        "personal_number": personal.strip(FILLER),
        "checks": checks,
        # The composite covers every field that matters, so it is the one a
        # caller should gate on. Named rather than buried in the dict.
        "verified": all(checks.values()),
    }


def from_text(text: str) -> dict[str, Any]:
    lines = find_lines(text)
    if not lines:
        return {"ok": False, "why": "no MRZ found"}
    out = parse(lines)
    out["lines"] = lines
    return out
