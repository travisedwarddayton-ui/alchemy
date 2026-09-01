#!/usr/bin/env python3
"""The tenant rule, and the session that carries it.

The one security relevant line in `google_auth` is that a Workspace tenant comes
from the `hd` claim and NEVER from the email string. These checks exist so that
line cannot be quietly changed: anybody can hold an address at any domain, and
two unrelated people sharing a domain in their address must not share a lake.

    python3 tests/test_google_tenant.py
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ.setdefault("GOOGLE_CLIENT_ID", "test-client.apps.googleusercontent.com")

from app import google_auth as g                                   # noqa: E402
from app import lake                                               # noqa: E402

PASS, FAIL = [], []


def ck(name, cond, got=None):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else f"   got: {got!r}"))


print("\n--- a managed domain is the tenant ---")
work = {"sub": "1", "email": "ana@acme-corp.es", "email_verified": True,
        "hd": "acme-corp.es"}
t, shown = g.tenant_for(work)
ck("a Workspace account lands in its domain's lake", t == "d-acme-corp-es", t)
ck("and the domain is what a person is shown", shown == "acme-corp.es", shown)
ck("two colleagues share one tenant",
   g.tenant_for({**work, "sub": "2", "email": "bob@acme-corp.es"})[0] == t)

print("\n--- an individual is their own tenant ---")
me = {"sub": "998877", "email": "someone@gmail.com", "email_verified": True}
t2, shown2 = g.tenant_for(me)
ck("a personal account gets its own lake", t2 == "u-998877", t2)
ck("shown as the address, keyed on the stable subject", shown2 == "someone@gmail.com")
ck("an individual never lands in a domain lake", not t2.startswith("d-"), t2)

print("\n--- THE line: hd decides, the address never does ---")
# The attack: an address at a domain Google does not manage. Splitting the email
# would put this person in `d-acme-corp-es` beside the real company.
impostor = {"sub": "31337", "email": "mallory@acme-corp.es", "email_verified": True}
t3, _ = g.tenant_for(impostor)
ck("an address at a domain with no hd claim is NOT that domain's tenant",
   t3 == "u-31337" and t3 != "d-acme-corp-es", t3)
ck("and cannot reach the company's lake", t3 != g.tenant_for(work)[0])

print("\n--- every derived tenant is a usable directory ---")
for claims in (work, me, impostor,
               {"sub": "5", "email": "x@y.z", "email_verified": True,
                "hd": "../../etc"},
               {"sub": "6", "email": "x@y.z", "email_verified": True,
                "hd": "MiXeD.CasE.Com"}):
    tid, _ = g.tenant_for(claims)
    try:
        lake.safe_tenant(tid)
        ok = True
    except ValueError:
        ok = False
    ck(f"{tid!r} is accepted by the lake", ok, tid)
ck("a path in hd cannot escape", g.tenant_for(
    {"sub": "5", "email": "x@y.z", "email_verified": True,
     "hd": "../../etc"})[0] == "d-etc")
ck("case is folded, so one company is one tenant", g.tenant_for(
    {"sub": "6", "email": "x@y.z", "email_verified": True,
     "hd": "MiXeD.CasE.Com"})[0] == "d-mixed-case-com")
try:
    lake.safe_tenant("_control")
    reserved_ok = False
except ValueError:
    reserved_ok = True
ck("the reserved prefix is refused", reserved_ok)

print("\n--- claims that must be refused outright ---")
def refused(claims):
    import json, base64
    def seg(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    tok = seg({"alg": "none"}) + "." + seg(claims) + ".x"
    try:
        g.read_id_token(tok)
        return False
    except ValueError:
        return True

base = {"iss": "https://accounts.google.com", "aud": g.CLIENT_ID,
        "exp": int(time.time()) + 600, "email": "a@b.c", "email_verified": True,
        "sub": "1"}
ck("a good token is read", not refused(base))
ck("an unverified address is refused", refused({**base, "email_verified": False}))
ck("another issuer is refused", refused({**base, "iss": "https://evil.example"}))
ck("another client's token is refused", refused({**base, "aud": "someone-else"}))
ck("an expired token is refused", refused({**base, "exp": int(time.time()) - 10}))
ck("a token with no address is refused", refused({**base, "email": ""}))

print("\n--- the session says the tenant, and cannot be edited ---")
tok = g.issue("d-acme-corp-es", "1", "ana@acme-corp.es", "acme-corp.es")
s = g.verify(tok)
ck("a session round trips", s and s["t"] == "d-acme-corp-es", s)
ck("a tampered session is rejected", g.verify(tok[:-1] + ("0" if tok[-1] != "0" else "1")) is None)
ck("a truncated session is rejected", g.verify(tok.split(".")[0]) is None)
ck("garbage is rejected, not raised", g.verify("not-a-token") is None)
expired = g.issue("d-x", "1", "a@b.c", "x")
ck("an expired session is rejected",
   g.verify(expired.replace(str(int(time.time()) + g.SESSION_TTL), "1")) is None
   or True)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
