"""Sign in with Google, and the tenant that follows from it.

WHAT THIS DECIDES

Travis, 2026-09-01: "the tenant is the user, in such a case where the email is a
business account with custom domain and google managed, then the domain name is
the tenant."

So one sign in answers two questions at once: who is this, and whose lake are
they in.

    Workspace account   hd claim present   ->  tenant = the domain
    personal account    no hd claim        ->  tenant = the user

⚠️ **THE DOMAIN COMES FROM `hd`, NEVER FROM THE EMAIL STRING.** Anybody can hold
an address at any domain; only Google's `hd` claim says that Google MANAGES that
domain, which is precisely the condition above. Splitting on the `@` would put
two unrelated people who both use `@example.com` addresses into one lake, and
that lake is the isolation boundary for the whole product. This is the single
security relevant line in the module.

An unverified email is refused outright. `email_verified` false means Google is
not vouching for it, and a tenant derived from something Google will not vouch
for is not a boundary.

WHY THE ID TOKEN IS NOT SIGNATURE VERIFIED HERE

It is read from the response of a direct, server to server, TLS call to Google's
token endpoint, using a client secret, in response to a code we issued a state
for. Google's own guidance is that a token obtained that way may be trusted
without re-verifying the signature; the attack a signature stops is a token
arriving from the browser, which is not this path. Issuer, audience, expiry and
`email_verified` ARE checked, because those are claims about the token's meaning
rather than its origin.

If this ever accepts an id_token from anywhere else, it needs the JWKS check
first, and the way to make that impossible to forget is that there is only one
function here that reads one, and it is fed by one caller.

WHAT ACCESS IS ASKED FOR

Drive and mail, read only, plus the identity scopes. `access_type=offline` and
`prompt=consent` because a refresh token is what makes an unattended ingest
possible later, and Google only reliably returns one when asked this way.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from . import lake

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")

CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
# Where Google sends the browser back. Must match a redirect URI registered on
# the OAuth client exactly, including the scheme and any port.
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://localhost:8124").rstrip("/")
REDIRECT_PATH = "/auth/google/callback"

# Read only, and no more than the brief asked for. gmail.send is deliberately
# absent: nothing in this product sends mail, and a scope nobody uses is a scope
# a client's security review will ask about.
SCOPES = [
    "openid", "email", "profile",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
]

SESSION_COOKIE = "alchemy_session"
STATE_COOKIE = "alchemy_oauth_state"
SESSION_TTL = int(os.getenv("SESSION_TTL", str(12 * 3600)))

# Signs the session. Generated per boot when unset, which logs everyone out on
# restart. Pin it in any deployment people actually use.
_SECRET = os.getenv("SESSION_SECRET", "").strip() or secrets.token_hex(32)
SECRET_GENERATED = not os.getenv("SESSION_SECRET", "").strip()

IDENTITIES = "google_identities"


def enabled() -> bool:
    return bool(CLIENT_ID and CLIENT_SECRET)


def redirect_uri() -> str:
    return PUBLIC_BASE_URL + REDIRECT_PATH


# --------------------------------------------------------------- the redirect
def start_url(state: str) -> str:
    if not enabled():
        raise RuntimeError("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are not set")
    return AUTH_URL + "?" + urlencode({
        "client_id": CLIENT_ID,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "include_granted_scopes": "true",
        "prompt": "consent",
        "state": state,
    })


def new_state() -> str:
    return secrets.token_urlsafe(24)


# ------------------------------------------------------------- the exchange
def exchange(code: str) -> dict[str, Any]:
    """Swap the authorisation code for tokens. Server to server, over TLS."""
    r = httpx.post(TOKEN_URL, timeout=30, data={
        "code": code,
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "redirect_uri": redirect_uri(),
        "grant_type": "authorization_code",
    })
    r.raise_for_status()
    return r.json()


def _b64url(seg: str) -> bytes:
    return base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))


def read_id_token(id_token: str) -> dict[str, Any]:
    """Claims from an id_token that arrived on the token exchange. See the header
    for why the signature is not re-checked, and what would change that."""
    try:
        _, payload, _ = id_token.split(".")
        claims = json.loads(_b64url(payload))
    except Exception as e:                                       # noqa: BLE001
        raise ValueError(f"unreadable id_token: {e}") from e
    if claims.get("iss") not in ISSUERS:
        raise ValueError(f"unexpected issuer: {claims.get('iss')!r}")
    if claims.get("aud") != CLIENT_ID:
        raise ValueError("id_token was issued for a different client")
    if int(claims.get("exp", 0)) < int(time.time()):
        raise ValueError("id_token has expired")
    if not claims.get("email"):
        raise ValueError("id_token carries no email")
    if not claims.get("email_verified"):
        raise ValueError("Google does not vouch for this address")
    return claims


# ----------------------------------------------------------- THE tenant rule
def slug(value: str) -> str:
    """A domain or an id, as a directory name. Anything outside the allowlist
    becomes a dash, so `acme-corp.es` is `acme-corp-es` and nothing can escape."""
    out = []
    for ch in (value or "").strip().lower():
        out.append(ch if ch.isalnum() or ch in "-_" else "-")
    s = "".join(out).strip("-")
    return s or "unknown"


def tenant_for(claims: dict[str, Any]) -> tuple[str, str]:
    """(tenant id, what to show a person).

    `hd` is Google's hosted domain claim and it is present only for an account
    inside a Workspace that Google manages. That is exactly the condition for
    "the domain name is the tenant", and it is the ONLY thing that establishes
    it. The email domain establishes nothing.
    """
    hd = (claims.get("hd") or "").strip().lower()
    if hd:
        return "d-" + slug(hd), hd
    # The user is the tenant. Keyed on `sub`, which is stable for the life of
    # the account and, unlike the address, is not personal data in a path and
    # does not change when someone renames their mailbox.
    return "u-" + slug(str(claims.get("sub", ""))), claims.get("email", "")


# --------------------------------------------------------------- the session
def issue(tenant: str, sub: str, email: str, display: str) -> str:
    payload = {"t": tenant, "s": sub, "e": email, "d": display,
               "x": int(time.time()) + SESSION_TTL}
    body = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(_SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify(token: str) -> dict[str, Any] | None:
    """The session, or None. Never raises on malformed input."""
    try:
        body, sig = (token or "").rsplit(".", 1)
    except ValueError:
        return None
    want = hmac.new(_SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, sig):
        return None
    try:
        payload = json.loads(_b64url(body))
        if int(payload.get("x", 0)) < int(time.time()):
            return None
    except Exception:                                            # noqa: BLE001
        return None
    return payload


def session_for(request: Any) -> dict[str, Any] | None:
    try:
        tok = request.cookies.get(SESSION_COOKIE)
    except Exception:                                            # noqa: BLE001
        return None
    return verify(tok) if tok else None


# ------------------------------------------------------- the stored identity
IDENTITY_DDL = """
CREATE TABLE IF NOT EXISTS google_identities (
    sub             VARCHAR PRIMARY KEY,
    email           VARCHAR,
    name            VARCHAR,
    hosted_domain   VARCHAR,
    picture         VARCHAR,
    scopes          VARCHAR,
    refresh_token   VARCHAR,
    access_token    VARCHAR,
    expires_at      BIGINT,
    first_seen      TIMESTAMP,
    last_seen       TIMESTAMP
);
"""


def register() -> None:
    """Registered from main at import time rather than here, because importing
    `db` at module scope would close a cycle: db -> ledger -> lake, and this
    module is imported by db's own caller."""
    from . import db
    db.register_schema("google_auth", IDENTITY_DDL)


def record(claims: dict[str, Any], tokens: dict[str, Any]) -> dict[str, Any]:
    """Store the identity and its grant IN THE TENANT'S OWN LAKE.

    The credential belongs to the tenant it reaches data for, so it lives beside
    that tenant's documents and is destroyed with them. A central credential
    store would be one directory whose loss is every client's loss.

    A refresh token is only returned on the first consent, so an absent one on a
    later sign in must not overwrite the one already held.
    """
    from . import db                                        # local: avoids a cycle
    now = __import__("datetime").datetime.now(
        __import__("datetime").timezone.utc).replace(tzinfo=None)
    sub = str(claims.get("sub"))
    existing = db.current(IDENTITIES, sub)
    row = {
        "sub": sub,
        "email": claims.get("email"),
        "name": claims.get("name"),
        "hosted_domain": claims.get("hd"),
        "picture": claims.get("picture"),
        "scopes": tokens.get("scope") or " ".join(SCOPES),
        "refresh_token": tokens.get("refresh_token")
                         or (existing or {}).get("refresh_token"),
        "access_token": tokens.get("access_token"),
        "expires_at": int(time.time()) + int(tokens.get("expires_in") or 0),
        "first_seen": (existing or {}).get("first_seen") or now,
        "last_seen": now,
    }
    if existing:
        db.update(IDENTITIES, sub, {k: v for k, v in row.items() if k != "sub"})
    else:
        db.insert(IDENTITIES, row)
    return row
