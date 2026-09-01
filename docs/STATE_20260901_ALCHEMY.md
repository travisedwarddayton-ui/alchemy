# State, 1 September 2026: Alchemy exists

Cloned from `pfg-governance-poc` at `12441dd` and rebranded the same day. Running
locally, not deployed anywhere, no public hostname.

## What it is

One Docker container that takes any file a business has, extracts it, classifies
it against a policy compiled from that business's own written policy, promotes
only what passes, and serves the governed result to Claude over MCP. A hash
chained SQLite ledger is the system of record. It **is** the warehouse, which is
what makes a company with no warehouse a qualified buyer.

## The value proposition, in Travis's words

Stated first as the general case:

> Small businesses miss dates and lose track of who can reach what, because the
> record is spread across tools nobody owns, and the cost lands as fines, lapsed
> documents, and decisions made blind.

Then narrowed, the same day, and this one is the positioning:

> We keep foreign-run Spanish companies from missing the dates their gestor
> doesn't cover.

The narrow version is better in the way that matters: it names a buyer, it names
the incumbent, and it says exactly where the incumbent stops. A gestor files what
the engagement lists. The unowned set is everything else, and for a company run
from outside Spain it is larger and it arrives in a language and a post box the
owner is not watching.

**Do not assume that boundary.** What a gestor covers differs per engagement, so
the first diagnostic question is what the engagement letter actually lists.

Three of the four failures are built today. **Dates are captured, not watched**:
every date in every document is extracted as an entity and is queryable, and
there is no register, no threshold, no alert and no notification inbox. That gap
is now the product's own headline promise, which makes naming it honestly more
important rather than less. It is named twice in the README, kept out of the
masthead, and it is the next build.

## Sede, and the decision that is open

`sede` already reads the Spanish administration: FNMT and DNIe certificate login,
ingest from AEAT, DEHú, Seguridad Social, DGT, Extranjería and the Ajuntament,
fourteen AEAT modelos modelled per persona in
`src/agents/aeat/calendario/catalog.ts`, deployed at sede.realtimedata.ai. Its
`docs/INFORMATION_NEEDS.md` is already organised as filing deadlines, clocks
already running, thresholds easy to miss, and life events with their own
deadlines. That is the same subject as this positioning.

Two facts decide how these fit, and neither is a preference:

1. **Sede's certificate is session only, by design and by Travis's own call.**
   The PKCS#12 is held in process memory while the user is signed in and dropped
   on logout, so there is no cron and no unattended AEAT or DEHú refresh. A
   promise to watch dates unattended cannot be built on that as it stands.
2. **Alchemy needs no certificate.** It watches a record the company hands it,
   documents plus the connectors in `app/integrations.py`, and that part can run
   unattended.

Sede is also scoped to **personas**, an individual and their obligations, with a
hard rule that it must scale to about a thousand of them and that Travis's own
situation is never the spec. This positioning is about **companies**.

**SETTLED the same day, and then corrected the same day.** Travis first: "Sede
graphs become a module for the Alchemy to use. Alchemy is the production version
of Sede." Then, on a draft that had described two products talking to each other:
**"This is not a TWO app solution. Alchemy is PFG app PLUS sede."**

So: one product, one repo, one deployment, one console, one system of record, one
MCP surface. Sede is a component inside this app, like MinIO, with no hostname and
no UI of its own, and `sede.realtimedata.ai` retires into it. One app, two runtimes, and
**one Docker container**: 52,473 lines of certificate handling, OCSP and portal
automation do not get rewritten in Python to satisfy a diagram, and they do not
arrive as five extra containers either. The Node engine, `mongod`, FalkorDB and
a Chromium join MinIO and the app as supervisord programs on loopback. Checked
rather than assumed: it needs no code change in Sede, only four environment
variables, because Sede uses no Mongo transactions or replica set and reaches its
browser through `connectOverCDP` on an env driven URL. Everything it
fetches goes through this pipeline and commits to this ledger. Full design in
`docs/ARCHITECTURE_SEDE_MODULE.md`.

⚠️ Two corrections recorded there rather than carried forward silently: there is
**no Cl@ve login today**, only certificates, and Cl@ve identifies natural persons
so it may not be a legal entity's front door at all. And Sede's calendario is
**autónomo shaped**, so the first build is a company obligation catalog, not the
button and not the graph reader.

## What was deliberately left behind

`docs/analysis/` did not come across, and the history is fresh rather than a
fork so it is not recoverable from this repo either. Those nineteen pains and
twenty one requirements quote a named client's corpus: directorate audits, a
signed engagement with its fees, quotations with day rates. `tests/verify_analysis.py`
went with them, since its whole subject was that corpus.

Also removed: the client's brand list, their two internal applications, the
French terms of art out of the Skill, their staff names out of the preview UI,
and the tunnel id and token path out of the README.

## The decision that shaped the rebrand

Identity is **configuration**, not a find and replace to a second hard coded
name. `PRODUCT_NAME`, `PRODUCT_TAGLINE`, `ORG_NAME`, `ORG_DESCRIPTION`,
`ORG_MARK`, `PARTITION_LABEL`, `PARTITIONS`, `TENANT_CATEGORIES` and
`TENANT_ENTITY_TYPES` are all environment data, so a second client is a different
environment rather than a fork. This is the rule `vocabulary.py` already argued
for itself, applied to the rest of the product.

`ORG_NAME` is EMPTY by default and `config.org_clause()` returns nothing when it
is unset, so the classifier prompt names no organisation at all. A default there
would put an invented client into every classification decision.

## Three defects the rebrand exposed, all fixed at the class level

1. **`_canonical` did not check that a synonym's target exists.** With the tenant
   vocabulary now empty, `club` still resolved to `club_site` and would have
   written a value into the database that no rule could match: the exact failure
   the vocabulary module exists to prevent. It falls back now.
2. **`reconcile_types` ranked an unlisted type at -99**, below `other`, so a
   tenant label lost a tie to the escape hatch. Ranking is a function now and an
   unlisted label sits just above `other`.
3. **The app would not boot from a clone of its own tracked files.** `app/static`
   was an empty, untracked directory, so a fresh clone had no such path and
   `StaticFiles` raised on a mount holding zero files. The mount is conditional
   now. Worth knowing: this defect was invisible in the source repo because the
   untracked directory existed on that disk.

## Verified, not assumed

- `tests/test_vocabulary_and_partition.py`: **70 of 70** pass, including four new
  checks that a tenant vocabulary set in the environment reaches the model
  prompt, the synonym table and the reconciler.
- Container built and running: `/health` returns `ok: true`, `llm: true` against
  `qwen3-30b`, audit chain intact.
- `/mcp/` answers 401 unauthenticated, advertising scope `alchemy:read`.
- The console renders as Alchemy, mark `AL`, partition column labelled from
  configuration.

## Where it runs

| | |
|---|---|
| Container | `alchemy`, image `alchemy:0.1.0` |
| Ports | **8124** UI and MCP, **9102** MinIO console |
| Volume | `alchemy_alchemy-data` |
| Model | host vLLM on `:8000`, `qwen3-30b` |

Ports and volume are deliberately not 8123, 9101 and `pfg-data`, so this runs
beside the PoC it came from and neither touches the other's state.

## Open

- **The dates lane.** A due date register, thresholds, and something that tells a
  person a certificate lapses in three weeks. Named as the next build.
- **No deployment.** No hostname, no tunnel, no systemd unit. The README says
  what shape that takes when it is wanted.
- **The container side and HTTP side test suites** need a running instance and
  were not run against this one yet: exclusion contract, ledger contract, chain
  concurrency, DuckDB attach, mobile layout.
- **`OAUTH_PASSPHRASE` defaults to `change-me`.** Fine on localhost, not fine the
  moment this has a public hostname.
