# Alchemy

A single Docker container that takes any file a business has, classifies and
governs it on hardware you control, and exposes only the approved result to
Claude over MCP.

The commercial point: it **is** the data warehouse. A company with no warehouse
qualifies, because the container ships one.

**Identity is configuration.** Nothing here is named after a client. `ORG_NAME`,
`PRODUCT_NAME`, `PARTITION_LABEL`, `PARTITIONS` and the tenant vocabularies are
environment data, so a second deployment is a different environment rather than a
fork. With no organisation set, the prompts simply do not name one, which is the
only safe default: an invented client in a classification prompt steers every
decision the system makes.

```
UI ──upload──▶ MinIO quarantine
                  │
                  ▼
          LangGraph pipeline ── local vLLM, never Claude
                  │
                  ├─ extract (pdf, docx, pptx, xlsx, text, image, video, audio)
                  ├─ keyframes + whisper transcript for A/V
                  ├─ classify sensitivity + personal data types
                  ├─ extract entities
                  ├─ ENFORCE the client's own compiled policy rules
                  └─ promote ──▶ MinIO governed ──▶ DuckDB views
                                                        │
                                              MCP server (12 tools)
                                                        │
                                                     Claude

  every decision above commits to  ──▶  SQLite ledger  ◀── DuckDB ATTACHes
  the ledger, atomically with the        (system of      it READ_ONLY, so
  evidence that records it                record)        views join it live
```

**Three stores, one rule each.** Anything **non deterministic or paid for** is
evidence and lives in the ledger. Anything **deterministic and recomputable**
lives in DuckDB. MinIO holds bytes and is never authoritative for state. Lose
DuckDB entirely and it rebuilds from the ledger plus the objects.

## What this is for

**We keep foreign-run Spanish companies from missing the dates their gestor does
not cover.**

A gestor or asesoría files what they are engaged to file, which is usually the
recurring tax and payroll cycle. Everything outside that engagement has no owner.
For a company run from outside Spain, that unowned set is larger than for a local
one and the consequences arrive in a language and a post box the owner is not
watching:

* **The notification nobody opened.** An electronic notice is legally served when
  it is deposited, whether or not anyone read it, and the clock starts there.
* **The document that lapsed.** A certificate, a licence, an insurance policy, a
  lease notice period, a trademark, a power of attorney, a digital certificate,
  a residence permit. Each one is a date inside a document, in a different tool,
  visible only to whoever opens the file.
* **The decision made blind**, because answering an ordinary question means
  asking three people which file is the current one.

The cost lands as fines, lapsed documents, and decisions made blind.

**Do not assume the boundary, ask for it.** Which filings the gestor covers is an
engagement, and it differs per client. The first question in a diagnostic is what
their engagement letter actually lists, and everything else is the unowned set.

### What is built, and the one thing that is not

| The failure | What is built |
|---|---|
| The record is spread across tools nobody owns | One container that ingests any file, extracts it, and holds the result as the system of record. It **is** the warehouse, so a company with no warehouse qualifies |
| Nobody can say who can reach what | Policy compiled from the company's own written policy and enforced server side, plus a governance report answering what the assistant reached, what it was refused, and whether the audit chain is intact |
| Decisions made blind | Governed views and an MCP server, so an ordinary question is asked in plain language against approved data and every answer carries its provenance |
| Dates go missing | **Not yet.** Every date in every document is extracted as an entity and is queryable today. **Nothing watches them.** There is no register, no threshold, no alert, and no notification inbox. This is the product's own promise and it is the next thing to build |

The last row is the promise in the first line of this section, and it is the one
row that says not yet. Say it that way to a prospect: every date you have is in
one place and findable for the first time, and the watch is what we are building.

### Alchemy is the production version of Sede, and it is one application

Travis, 2026-09-01: *"This is not a TWO app solution. Alchemy is PFG app PLUS
sede."*

One product, one repo, one deployment, one console, one system of record, one MCP
surface. Sede is not a peer this talks to. **Sede is inside this**, the way MinIO
is inside it today: a component, with no hostname, no brand and no UI of its own.
`sede.realtimedata.ai` retires into this app.

What Sede brings: FNMT and DNIe certificate login, an mTLS client with OCSP, per
portal login graphs for AEAT, DEHú, Seguridad Social, DGT, Extranjería and the
Ajuntament, the Holded connector with its agentic login, and eleven ontology
projectors that turn all of it into `:Obligation`, `:Notification` and `:Filing`
nodes grounded in a 39,733 node tax corpus.

What this side brings, and what Sede has no equivalent of: quarantine, a policy
compiled from the company's own written policy and enforced server side, a hash
chained ledger as the system of record, governed views, and one audited MCP
surface. **Anything fetched from a portal is a document**, so it lands in
quarantine, is classified, is policed, and is promoted or refused like any other
file, and the decision commits to the ledger.

**One app, two runtimes, one container.** This side is 7,140 lines of Python;
Sede is 52,473 lines of TypeScript across 202 files, and what lives in that
TypeScript is certificate handling, OCSP, browser automation and portal login
graphs that are expensive and already correct. Rewriting them would be a rebuild,
and it would put a due date engine through a second implementation. So the Node
engine joins this image as another supervisord program, beside MinIO, a single
`mongod`, one FalkorDB serving the graph and the queue and the tax corpus, and a
Chromium exposing CDP on loopback for the agentic logins. Nothing but this app's
own port leaves the container, and one volume holds all of it.

It takes **no code change in Sede**, only four environment variables, because
every one of those addresses is already env driven. The one piece that ports,
because it is pure data and one pure function with no session or browser in it,
is the obligation catalog and its recurrence engine, which belongs beside the
register.

The connectors are registered in `app/integrations.py` with mode `service` and
node `sede:agents/...`, meaning the extractor already exists in this app's own
engine and the work is to consume it rather than write it again.

**Two things in the brief are not true yet, and are written down as such.** There
is no "connect with Cl@ve": what exists is certificate login, and Cl@ve appears in
Sede only as the redirect it detects when a certificate is rejected. And Cl@ve
identifies natural persons, so whether it can be the front door for a *company* at
all is a question for the regulators' documentation before anything is built. The
full design and the ordered work list are in
`docs/ARCHITECTURE_SEDE_MODULE.md`.

## Run it

Requires a vLLM (or any OpenAI compatible endpoint) reachable from the container.

```bash
docker compose up -d --build
open http://localhost:8124          # UI
```

`docker-compose.yml` uses a **user defined network on purpose**: this host's ufw
allows the model port on `br+` interfaces, and the default bridge is `docker0`,
which does not match. Compose networks get `br-*` names and do.

| Endpoint | |
|---|---|
| `http://localhost:8124` | UI |
| `http://localhost:8124/mcp/` | MCP, OAuth protected (trailing slash) |
| `http://localhost:8124/health` | health, model status, audit chain |
| `http://localhost:9102` | MinIO console |

Ports 8124 and 9102, not 8123 and 9101, so this runs alongside the governance
PoC it was cloned from without either touching the other's volume.

## Connecting Claude

**claude.ai** Settings, Connectors, Add custom connector, URL
`https://<your-host>/mcp/`. Leave the OAuth Client ID blank: the server
implements **Dynamic Client Registration**, so claude.ai registers itself. You
will be sent to an approval page and asked for the access passphrase.

**Claude Code** `claude mcp add --scope user --transport http alchemy
https://<your-host>/mcp/` then `/mcp` in a session to run the OAuth flow.

The passphrase is `OAUTH_PASSPHRASE` in `docker-compose.yml`. If unset a random
one is generated at boot and printed to the container log, so the endpoint is
never unintentionally open.

### Why there is an OAuth server at all

claude.ai will not add a custom connector without one. It probes
`/.well-known/oauth-protected-resource`, then attempts Dynamic Client
Registration; a 404 there produces *"Couldn't register with this server's sign-in
service"*. CAO on this host has OAuth but no DCR, which is why its client ID had
to be entered by hand. This one implements DCR so that step disappears.

Verified end to end against the public URL: discovery 200, unauthenticated `/mcp`
401 with a `WWW-Authenticate` challenge naming the resource metadata, DCR issues
a client, PKCE S256 enforced, wrong passphrase 401, authorisation code redeemed
once and replay refused, bogus token 401, valid token 200. Every one of those
decisions is in the audit log.

Design points worth keeping if this is productised:

* tokens are **our own**, bound to our resource URI, and the audience is
  re-checked on every request, so a token minted elsewhere on the host cannot be
  replayed here
* `redirect_uri` matching is **exact**; prefix matching is how open redirects happen
* PKCE **S256 required**, so an intercepted redirect alone is useless
* 401 means no valid token, 403 means valid token without rights

## Deployment and reboot persistence

There is no public hostname in this repo, deliberately. A deployment gets one,
and the shape that has worked is a Cloudflare **named tunnel** to
`http://localhost:8124`, with the tunnel token in a mode 600 file outside the
repo and a systemd unit that is `enabled` rather than started by hand.

Two things learned the hard way and worth carrying into any deployment:

* `--protocol http2` on the tunnel. Without it the tunnel comes up and the edge
  serves 1033.
* Reboot survival needs three independent things to be true, so check all three:
  `docker.service` enabled at boot, the container carrying
  `restart: unless-stopped`, and the tunnel unit enabled.

**One dependency to know about.** The container does not depend on vLLM to start.
If the model is unreachable after a reboot the app still comes up and the
pipeline **fails closed**: every document classifies as `confidential` with
`contains_personal_data: true` rather than being wrongly cleared.

## The first thing a visitor sees

A three step tour, because the product is genuinely three steps and a governance
layer that needs prose before it can be used has already lost the room.

| Step | Says |
|---|---|
| 1. Bring what you already have | Any format, and **nothing is trusted on arrival**: everything lands in quarantine where no question reaches it |
| 2. It sorts itself out, under your rules | A local model labels it, your own written policy decides, and the only route out of quarantine runs through both |
| 3. Ask it anything, from Claude | No migration, approved sources only, every call recorded before it is answered |

The figures on step 3 are read from **this** corpus at open time, not written by
a copywriter. A number baked into an explainer is wrong the first time somebody
uploads a file, and a governance product that misstates its own counts on the
front page has a credibility problem before anyone reaches the audit tab.

Shown once, then it gets out of the way: dismissal is remembered, a deep link
like `#documents` skips it entirely because that visitor already knows where they
are going, and `How it works` in the header replays it. `#tour-2` opens it at a
chosen step, which is what you want when demonstrating one part.

Verified over the DevTools protocol: first visit shows it, Next and the arrow
keys advance, the live figures resolve, dismissal persists across a reload, deep
links skip it, `#tour-2` lands on step 2, and the header link replays it.

## On a phone

The console was built at desk width and had a hard floor of **849 CSS pixels**.
Below that it did not reflow, it simply hung off the right of the screen. On a
360px Android that is 58% of the page unreachable without scrolling sideways; on
a 320px handset, 62%. A tablet in portrait at 768px overflowed too, so this was
never only a phone problem.

Measured before anything was changed, by `tests/test_mobile_layout.py`:

| What | Measured | Why it mattered |
|---|---|---|
| `documentElement.scrollWidth` | 849px at every phone width tested | the whole page, on every tab |
| `nav` | 492px, `white-space:nowrap` | the five tabs are the product. Two and a half of them were visible |
| documents table | 748px | Access, Sensitivity, Category, PII and Size were all off screen |
| integrations table | 770px | same |
| policy editor cards | `min-width:320px` | wider than a 320px screen once page padding is taken off, so the card was itself an overflow |
| form controls | 13.5px font | under 16px iOS Safari zooms the page on focus and does not zoom back, which recreates the overflow by a second route |
| tap targets | nav 31px, `.btn.sm` 28px, `.btn.xs` 20px, tour dots 8px | Apple HIG asks 44pt, Material asks 48dp |
| OAuth approval page | no viewport meta at all | a phone assumed a 980px desktop page and shrank it to **0.33 scale**. This is the screen Claude opens when someone adds the connector |

111 failing checks across five viewports. After: **131 checks, zero failures**,
against the container and again against the public hostname through the tunnel,
because a tunnel can serve a stale build.

### What was changed, and why that rather than something else

**`overflow-x:hidden` on the body was not used.** It is the one line fix and it
is the wrong one: it hides the symptom, silently clips whatever was too wide, and
breaks `position:sticky` in the process. The wide things were made narrow.

**The breakpoint is 880px, taken from the measurement.** 880 is the first width
at which the desktop header genuinely fits, so it is where the layout has to
change. Picking it from the evidence rather than from a list of handset sizes is
what stops the result being tuned to one phone.

**The header becomes a masthead plus a scrolling tab strip.** A hamburger menu
was rejected: it hides the five things this product does behind a tap, on the one
screen whose job is to show them. Truncated labels were rejected: `Policies &
Rules` and `Integrations` would both become guesses. A tab cut off at the right
edge is a standard, self explanatory affordance, and `showTab()` scrolls the
active tab into view so a deep link never lands on a strip that looks unselected.

**The tables become cards, not a box you scroll sideways.** A nine column table
is not a narrow nine column table on a phone, it is a list, and the row you tap
is the record. Every cell carries a `data-k` naming what it means, and the mobile
stylesheet places cells by meaning instead of by column. **There is one DOM for
both layouts**, so there is no second copy of the row markup to keep in step with
the first. The line break between the badge line and the meta line is a zero
height full width flex item injected as `tr::before` and positioned with `order`,
which is the only way flexbox will wrap at a chosen point; a grid would force the
meta line to share column widths with the badge line and misalign both.

**`PII no` is hidden on mobile, kept on desktop.** It is true of thirteen of the
fourteen documents, so on a phone it is thirteen repetitions of a non event
crowding out the one row where it matters. The absence of the marker is the
answer. In a desktop column, a column of `no` is exactly the point.

**The audit ledger changes shape below the breakpoint.** Its columns are aligned
with padding characters, about 90 characters wide, roughly 620px. The two fields
an auditor wants, the action and its outcome, sat off the right edge of a box you
had to scroll sideways to read. Alignment is worth paying for on a wide screen
and worth nothing on a narrow one where there is no second column to align to, so
below 880px the padding is dropped and each field takes its own line. Same data,
same order, same source. It re renders on rotation, because rotating crosses the
breakpoint.

**The tour's own controls are pinned.** A slide is about twice the height of a
phone and `#intro` is the scroller, so Back, Next and Skip were below the fold:
the controls were reachable only by scrolling past the thing they control. Both
bars are now sticky to the edges of the overlay. The overlay is `100dvh`, not
`100vh`, because `100vh` is measured with the browser chrome retracted and parks
the buttons underneath the toolbar.

**Hover states are behind `@media (hover:hover)`.** On a touch screen the browser
fakes `:hover` on tap and leaves it stuck on the last thing touched, so a tapped
row stayed highlighted as though still selected. Touch gets an `:active` state
instead, which is the signal it can actually produce.

**Pinch zoom is not disabled.** It is an accessibility feature, and a layout that
needs it disabled is a layout that is broken.

The desktop layout is unchanged, checked at 900, 1024, 1280 and 1440: single row
header, real tables, nine columns, and the padded ledger exactly as before.

## Connecting Claude, self service

The Integrations page carries a **Connect Claude** panel, because Claude is the
one integration on that registry of thirty two that actually runs today and a
`planned` toggle beside it would have understated it.

**There is no API to install a connector into someone's claude.ai account.** The
[documented flow](https://claude.com/docs/connectors/custom/remote-mcp) is manual:
Settings, Connectors, Add custom connector, paste the URL. No install link scheme
is documented, and inventing one would have produced a button that silently did
half a job. So the panel does the two things that ARE ours to do:

**On Enterprise it is one paste in total, not one per person.** An Owner adds the
connector once under Admin settings, and it then appears in every colleague's
connector list; they click Connect and never see an address. In a company of any
size that is a single action by IT covering everyone, so the panel leads with the
two audiences rather than handing every person the same URL. The pattern to
expect is a small number of Claude Code seats in IT and a much larger number of
web app users across the business, and they install differently.
Claude Code is a footnote for four people, not the path.

**The administrator's button: `Add for the organisation`.** It writes the address to the clipboard, opens
Claude at the exact dialog, and tells you the single keystroke to press. The paste
itself cannot be removed, because Anthropic publishes no API and no install link
for writing a connector into an account. Everything around it has been. If the
browser blocks the clipboard the button prints the address instead, so the flow
never dead ends.

The two halves in detail:

1. **Hands over the exact values with nothing to transcribe.** The MCP URL with a
   copy button, resolved from the request so it is the public HTTPS address when
   reached publicly and warns you when it is not, since Claude connects from
   Anthropic's cloud and cannot reach a local address. Plus the Claude Code one
   liner, and a deep link to `claude.ai/settings/connectors?modal=add-custom-connector`
   which opens the dialog directly. It does **not** carry the URL: no documented
   parameter does that.
2. **Watches for the connection to arrive.** The panel polls while it is open and
   flips to `Connected` naming the client, the call count and the time of the last
   call. This is the part that matters, because the usual failure is not the paste,
   it is not knowing whether the paste worked.

The Team and Enterprise path is called out separately, because it differs: an
Owner adds the connector once under Admin settings and everyone else then clicks
Connect. That is the usual case in a company with an Enterprise plan, and it is
one paste for the whole company rather than one per person.

### The unattended path, for an agent or a deploy script

There is exactly one route a machine can run end to end, and it exists because
[Claude Code accepts a fixed credential at add time](https://code.claude.com/docs/en/mcp-quickstart)
instead of a browser sign in:

```bash
claude mcp add --scope user --transport http alchemy https://<your-host>/mcp/ \
  --header "Authorization: Bearer at_..."
```

`Generate install command` on the Integrations page mints that token. It is a real
credential, so it is minted deliberately rather than left lying around: its own
named client so the chain can tell an agent apart from a person, an explicit
expiry, revocable, and **no refresh token**, because an unattended credential that
renews itself forever is a worse thing to lose.

Verified against the public URL with no authorisation flow of any kind:
`initialize` 200, `tools/call` returned the corpus, and the record shows

```
mcp.corpus_statistics   kind=assistant  label=Agent install test
mcp.query_corpus        kind=assistant  label=Claude (claude.ai)
```

The agent and the person are separate rows. That distinction is the whole reason
the ledger carries identity.

The same token can be committed as `.mcp.json`, which Claude Code on the web reads
from the repository, so a clone brings the server with it. Not to a repository
anyone else can read.

**It does not install into claude.ai on the web.** Connectors sync from claude.ai
*down* into the CLI when you sign in, not upward, and there is no API for writing
one into an account. The only remaining route would be driving a user's web
session with their own credentials, which is not a thing to put inside a product
sold on governance.

### Why this is not a LangGraph

Because it is one command. A graph that runs a single shell line is ceremony, and
the decomposition would be fake. Where a graph genuinely belongs is the other
thirty rows of that registry: each one names an extraction node that does not
exist yet, and generating those is real multi step work with a validation gate.

### Where this goes next

[Enterprise-Managed Authorization](https://modelcontextprotocol.io/extensions/auth/enterprise-managed-authorization)
(`io.modelcontextprotocol/enterprise-managed-authorization`, stable 18 June 2026)
removes the paste entirely: an admin authorises the connector once against the
corporate IdP and users have it on first login. SSO issues an ID-JAG by RFC 8693
token exchange, the client trades it for an access token by RFC 7523 JWT bearer,
and our consent screen is never reached.

It matters here for more than convenience. The assertion carries the user's real
IdP identity and groups, so `actor_id` becomes a named person, which is the
`controle d'acces nominatif` obligation, and groups map to `scope`, which is
`cloisonnement`. Both are article 9 clauses currently met with a placeholder and
a default.

**Most companies cannot use it yet.** EMA supports Okta at launch, and a
business running a Microsoft estate has no Okta to point it at. More providers
are stated as coming. The work on this side is a `jwt-bearer` grant on an OAuth
server we already own.

The Claude row in the table below reports `connected` or `ready to connect` from
that same live check rather than the registry's `planned`, which would be false
while a live token exists.

`Revoke all` revokes tokens without deleting them. A token that was used is part
of the record of who reached this corpus, and deleting it would remove evidence
to tidy a screen.

## The governance model

**Nothing is queryable until it has been classified and has passed the client's
own policy.** The guarantee is structural, not procedural: a file is written to
the `quarantine` bucket on arrival and is only moved to `governed` by the
`promote` node, which is reachable only through `classify` then `enforce_policy`.

### Policy as data

An admin writes or uploads a policy in plain language. A LangGraph flow compiles
it into a constrained rule schema. **The model writes the rule, a deterministic
engine enforces it.** No model sits in the enforcement path.

Rules land **pending** and enforce nothing until a human switches them on. That
is the oversight step, and it is AI Act Article 14 expressed as a toggle rather
than a paragraph in a manual.

Verified end to end: *"No PHI or health data of any kind may be uploaded"*
compiles to

```json
{"action": "deny_ingest", "severity": "block",
 "when": {"sensitivity_in": ["personal","special_category"],
          "personal_data_types_any": ["health"]}}
```

and a medical record then reaches `DENIED by policy 'deny_phi_health_data'.
Object deleted, text purged, audit kept.`

### Query anything, of approved data only

Claude gets **real SQL** via `query_corpus`, but only against the governed views
in `views.py`. The control moved from which QUESTIONS may be asked to which DATA
is visible. Base tables are unreachable:

```
SELECT * FROM documents   ->  refused: 'documents' is not a governed view
DELETE FROM v_documents   ->  refused: only SELECT and WITH queries are permitted
```

`doc_access` materialises the current policy decision per document and is
refreshed on ingest and whenever a rule is toggled, so the views always reflect
the rules enforcing right now.

### Manual exclusion: the intervention no rule can express

Rules generalise; judgement does not. An administrator will always know things
about a specific file that no policy states: it is a draft, it is superseded, it
was shared in confidence, it is simply not something they want an AI answering
from. The **Access** column on the Documents page is that intervention, one file
at a time, and it takes effect on the next call.

It is deliberately **one way**:

| | |
|---|---|
| **Exclude** | Overrides the policy engine. A person can always be more restrictive than the rules. |
| **Include** | Only clears the exclusion. It cannot resurrect a document that policy denied, held, or never promoted. |

If "include" could override policy it would be a hole in the control rather than
an addition to it, and every compiled rule would become advisory. A human may
always subtract; only the policy may add. Verified: including a document the PHI
rule denied leaves it absent from `v_documents` and still refused by
`get_document_text`.

`doc_exclusions` is deliberately **not** part of `doc_access`. `refresh_access()`
rebuilds that table from the rules, and a human decision must not be erasable by
someone toggling a rule.

**Exclusion is enforced in two places, because there are two paths to the data.**
The governed views carry a `NOT coalesce(x.excluded, FALSE)` clause, and the MCP
tools that read base tables directly all append `views.NOT_EXCLUDED`, which has a
single definition so no tool can quietly forget it. Filtering only the views
would have left `list_documents`, `search_documents` and `get_document_text`
wide open.

The compliance view keeps what the others drop. `v_governance` still returns the
row and adds `manually_excluded`, `excluded_by`, `exclusion_reason` and
`excluded_at`, and `governance_report()` names every excluded document. An
auditor's question is *"what was withheld from the AI, and on whose authority"*,
and a report that hid its own exclusions could not answer it. `corpus_statistics`
reports `withheld_by_administrator` rather than silently returning a smaller
total.

Both directions are written to the audit log, with the reason typed at exclusion
time, so *"who put this back, and when"* is answerable too.

### Can the MCP server record the prompt?

**No, and nothing here pretends otherwise.** MCP transmits a tool name and the
arguments the model chose. The conversation never crosses the wire, so the server
cannot see what the user typed. Any field labelled "the user's question" would be
fabricated.

Two things that *are* real were added instead:

* **The SQL.** `query_corpus` already logs the exact statement, which is a
  precise record of what was asked **of the data**, independent of phrasing.
* **`purpose`**, an optional argument on every read tool. The model fills it in
  with what it believes it is doing. It is logged as
  `stated_purpose_model_attested`, a name chosen so that whoever reads the log in
  a year cannot mistake it for evidence of user intent.

The distinction matters to an auditor: **SQL is what happened, `purpose` is what
the model said it was for.** Only the first is evidence.

### Content deduplication

The object key **is** the SHA-256, so the store never holds two copies. That is not
enough on its own: without a check the database still gains a second row, the file
is classified twice (paid for twice), counted twice in the corpus, and returned
twice to Claude. `ingest` therefore hashes first and looks for an existing copy
before doing any work.

A re-upload short circuits the entire pipeline: no extraction, no model call, no
second row. The governance case is the one that matters, and it is verified:

```
medical.txt  ->  DUPLICATE of 6590e251... (medical.txt, denied). Not reprocessed.
                 already refused by policy, still refused
```

Content that policy already refused stays refused **without** being re-read by a
model, and the re-attempt is written to the audit log with both filenames and the
hash. Only `ready`, `held` and `denied` count as prior copies, so a `failed`
ingest can be retried.

### Audit

Hash chained. Each entry carries the hash of its predecessor, so tampering is
detectable by recomputation rather than merely prevented by configuration. That
is portable across storage backends and demonstrable to an auditor.
`governance_report()` returns the chain verification inline.

## The ledger

`app/ledger.py` is SQLite in WAL mode and the only store permitted to be the
system of record. It exists because the signed framework agreement, article 9,
binds us as processor under GDPR article 28 to **"controle d'acces nominatif,
gestion des identifiants, cloisonnement, journalisation"**, to notify a breach
within **72 hours**, and to help the client answer data subject requests. Three
of those were not satisfiable before, and one correctness defect sat underneath
all of them.

### The defect it was built to fix

The chain append was `SELECT max(seq), hash` then compute then `INSERT`,
serialised by a `threading.RLock`, with **no transaction anywhere in the
application**. A Python mutex is process local. A second worker and two threads
read the same head, and the chain **forks silently**, still verifying along one
branch. An evidence chain whose integrity rests on a mutex is not evidence.

`BEGIN IMMEDIATE` makes that a property of the database. Verified with six
threads and four separate processes appending concurrently:

```
writers          : 6 threads + 4 processes, 60 appends each = 600 expected
rows written     : 600
distinct seq     : 600   (a fork would repeat a seq)
forked prev_hash : 0     (a fork = two rows claiming the same parent)
chain verify     : intact
```

### Migration kept the original evidence

The payload format is versioned. The 177 rows written by the DuckDB
implementation were imported with their **original hashes untouched** and are
verified with the v1 formula; rows written since use v2, which additionally
covers identity and scope, so an `actor_id` cannot be rewritten without breaking
the chain. The first v2 row chains onto the last v1 hash, giving one continuous
chain with two payload formats rather than two chains or a rewritten one.

The head hash after migration was byte for byte the head before it.

### What the ledger made possible

| Contract clause | Before | Now |
|---|---|---|
| controle d'acces **nominatif** | every row said `claude` or `admin` | MCP rows carry the registered OAuth `client_id` and client name; console rows say `console (unauthenticated) from <ip>`, which is honest about the gap rather than inventing a name |
| **cloisonnement** | nothing carried a partition | every entry carries `scope` |
| **journalisation** | two autocommits, so state and evidence could diverge | one commit, or neither |
| droits des personnes | no erasure path at all | `erase_document()` destroys content in every bucket and every derived table, and issues a certificate |
| **72 heures** | a reading exercise | `GET /api/audit?actor_id=&scope=&doc_id=&since=` |

### Certified destruction, proof retained

Article 8.5 provides for "destruction certifiee" while permitting an archived
copy "aux fins probatoires", and GDPR wants the same shape: erase the personal
data, keep the evidence that you erased it. So the content goes and an erasure
row stays, carrying a certificate hash **bound to the chain head at the moment of
destruction**. That binding means the certificate cannot later be presented
alongside a rewritten history, because the head it names would no longer be
reachable. Deleting the history instead would break the chain and destroy the
proof that the erasure was performed correctly.

### The transactional outbox

MinIO cannot join a transaction and no object store can, so the **intent** is
committed to the ledger before the object is touched, and settled after. A crash
between the put and the row insert used to leave an orphan object or a dangling
reference, neither detectable afterwards. `reconcile()` runs at startup and
either completes or compensates. Replay is free because the object key is the
content hash.

### Why not Postgres

It is the textbook answer and it is wrong here for a commercial reason. The
proposition is one container that **is** the warehouse, with no external
dependency, licensed and operated by the client. Postgres adds a server process,
a backup story, a version matrix and a support surface that eats the margin.
SQLite keeps the single artifact property the licence is sold on. The ledger sits
behind one module, so a client who genuinely needs true multi writer later is a
driver swap rather than a redesign.

**`READ_ONLY` on the DuckDB attach is not optional.** A read write attach takes
DuckDB's own lock on the ledger file and puts the single writer problem straight
back.

## Four bugs worth knowing about

**1. `guided_json` is silently ignored by current vLLM.** It returns HTTP 200
with unconstrained output instead of erroring, so a `try/except` around it never
falls through. The classifier produced plausible JSON with invented field names,
the rules matched nothing, and a health record sailed through as `allow`.
`response_format={"type":"json_schema"}` is genuinely enforced. `json_call()` now
also verifies the required keys came back, because a silently ignored constraint
still yields valid JSON.

**2. The audit chain could fork, and nothing would have noticed.** Covered in
full above. Worth restating as a bug rather than an improvement: the guarantee
the product is sold on did not hold under the concurrency the architecture rules
require, and it would have failed silently rather than loudly.

**3. The OAuth resource URI was computed twice, differently.** The discovery
metadata derived the origin from the request scheme; the bearer check on `/mcp`
defaulted the scheme to `https`. Over plain HTTP the two disagreed, so a token
obtained exactly as advertised was refused by the server that had just issued it
(*"token audience does not match this resource"*), and the documented
`http://localhost:8124/mcp/` endpoint could not authenticate at all. It was
invisible through Cloudflare, because the tunnel always sets
`x-forwarded-proto: https` and both sides then agreed. Audience binding was doing
its job correctly; there were simply two definitions of the audience. There is
now one, `oauth.origin()`, used by both. Found by testing the local endpoint
rather than only the public one.

**4. Two model calls need one vocabulary.** The classifier emitted
`medical_conditions`; the compiled rule said `health`; nothing matched. Both
sides are now pinned to `config.PERSONAL_DATA_TYPES`. A controlled vocabulary is
not tidiness here, it is the thing that makes policy as data work at all.

## Layout

| File | |
|---|---|
| `app/graph.py` | ingestion StateGraph: ingest, probe, extract, chunk, classify, entities, persist, enforce_policy, deny/hold/promote, embed |
| `app/policy.py` | policy compilation graph + the deterministic rule engine |
| `app/views.py` | governed views, the boundary for open SQL |
| `app/mcp_server.py` | 12 MCP tools, six checks per call |
| `app/media.py` | keyframes (scene detection) and whisper transcription |
| `app/embed.py` | embeddings in DuckDB via the vss extension |
| `app/integrations.py` | registry of the systems a business runs, each with its planned extraction node |
| `app/extractors.py` | deterministic per format extraction |
| `app/ledger.py` | SQLite, WAL, the system of record: chain, exclusions, object outbox, erasures |
| `docs/connector-install.md` | why a one button install cannot be built against claude.ai today, and the sequenced steps that get there |
| `tests/` | the suites actually run before each claim above was written. See `tests/README.md` |

## Deliberate choices

**Keyframes, not every frame.** A 10 minute clip at 25fps is 15 000 frames and
adjacent frames carry almost no extra information. Scene detection first,
interval sampling as fallback. Same information, roughly 1/500th of the cost.

**Local model for classification, Claude only for answers.** The variable
inference bill is what breaks a flat annual licence, and personal data gets
classified locally and never crosses a boundary.

**Per task models.** `LLM_MODEL_POLICY` and `LLM_MODEL_CLASSIFY` are separate.
Policy compilation is rare and high stakes, so use the best model. Classification
is every file, so use the smallest that holds the schema.

**Fails closed everywhere.** Model unavailable, classification failure, or an
unreadable file all yield `confidential` + `contains_personal_data: true`.

## Known limits

**Dates are captured, not watched.** Every date in every document is extracted
and queryable, and that is already more than most of these businesses have. There
is no due date register, no threshold and no alert, so nothing here will tell
anyone that a certificate lapses in three weeks. It is the first thing to build
and it is not built.


- Embeddings need an OpenAI compatible embeddings endpoint. `ENABLE_EMBEDDINGS=0`
  in compose; `semantic_search` falls back to keyword and says so.
- Whisper runs CPU `base` by default because this host's 4090 is fully committed
  to vLLM. Set `WHISPER_DEVICE=cuda` in production and give it its own capacity.
- No vision model on keyframes yet. Frames are extracted and stored in
  `derived`, so captioning can be added without reprocessing sources.
- Integrations are a registry, not connectors. Each row names the LangGraph node
  to build.
- **MinIO** is used because it was specified. Its community edition entered
  maintenance mode in December 2025 (security fixes case by case) and is AGPLv3,
  which is worth legal review before shipping inside a licensed artifact. The
  code only uses the S3 API, so the store is swappable.
