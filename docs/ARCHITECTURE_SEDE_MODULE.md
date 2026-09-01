# One application: the governance container plus Sede

**Confirmed by Travis, 2026-09-01:** *"This is not a TWO app solution. Alchemy is
PFG app PLUS sede."*

So there is one product, one repo, one deployment, one front door, one console,
one system of record and one MCP surface. Sede is not a peer that Alchemy talks
to. **Sede is inside Alchemy**, the way MinIO is inside it today: a component,
with no hostname, no brand and no separate UI.

An earlier draft of this document described two products consuming each other
over MCP. That was wrong and it is corrected here rather than left to be found.

## What "one app" fixes in concrete terms

| | Before, two things | Now, one app |
|---|---|---|
| Repos | `alchemy` and `sede` | `alchemy`. Sede's engine moves in |
| Hostnames | `sede.realtimedata.ai` plus a future one | One. `sede.realtimedata.ai` retires into it |
| Console | Sede's UI and Alchemy's console | Alchemy's console. One place a person signs in |
| System of record | Sede's Mongo, Alchemy's ledger | **Alchemy's hash chained ledger.** Nothing else is authoritative |
| MCP to Claude | Sede's eight servers, Alchemy's server | Alchemy's server. One governed surface, one audit trail |
| Policy enforcement | Only on the Alchemy side | Everything, including everything Sede pulls in |

That last row is the one that matters commercially. Anything Sede fetches from a
portal is a document, so it lands in quarantine, gets classified, gets policy
applied, and is promoted or refused like any other file. Today Sede has no
equivalent of that and no ledger to write it to.

## The one fact that shapes the inside of the app

**Alchemy is 7,140 lines of Python. Sede is 52,473 lines of TypeScript across
202 files.** That is not an argument for two apps, it is a fact about how one app
gets built.

What lives in that TypeScript is the part that is expensive and already correct:
FNMT and DNIe certificate handling, an mTLS client with OCSP, browser automation
through browserless, per portal login graphs for AEAT, DEHú, Seguridad Social,
DGT, Extranjería and the Ajuntament, the Holded agentic login, and eleven
ontology projectors. Rewriting that in Python is not a rebrand, it is a rebuild,
and it would put a due date engine through a second implementation, which is the
one place a second implementation must never be.

**So one app, two runtimes, and ONE CONTAINER.** Travis, 2026-09-01: *"Alchemy
should be one docker container."* That is not a preference either, it is the
qualifying claim: a company with no warehouse qualifies because the container
ships one, and a product that arrives as six containers and a compose file is a
project rather than a product.

It already works this way. The image runs supervisord, and MinIO and the app are
two programs under it. Sede adds four more:

    supervisord
      minio          object store            :9000 / console :9001
      mongod         Sede's documents        :27017, loopback only
      falkordb       graph AND queue AND     :6379, loopback only
                     the tax corpus
      chromium       CDP endpoint for the    :3000, loopback only
                     agentic logins
      sede-engine    Node. Sessions, portals, projectors, Holded
      app            FastAPI, LangGraph, MCP, policy, ledger, DuckDB

Nothing but the app's own port leaves the container.

### And it takes no code change in Sede, only four environment variables

This was checked in Sede's source rather than assumed:

| Was | Becomes | Evidence |
|---|---|---|
| `MONGO_URI=mongodb://mongo:27017/sede` | `mongodb://127.0.0.1:27017/sede` | `src/core/db/mongo.ts` reads the env and already defaults to localhost |
| `FALKORDB_HOST=falkordb` | `127.0.0.1` | env driven |
| `REDIS_HOST=redis` | `127.0.0.1` | FalkorDB **is** Redis with a graph module, so one process serves the graph, the queue in `src/core/queue` and the tenant cache |
| `BROWSERLESS_URL=ws://browserless:3000` | `http://127.0.0.1:3000` | `src/core/browser-cloud/browserless.ts` calls `chromium.connectOverCDP(BROWSERLESS_URL)`, and a local Chromium with `--remote-debugging-port` serves exactly that |

Two facts that make this cheap and are worth keeping in mind:

* **Sede uses no Mongo transactions, sessions or replica set.** A grep for
  `startSession`, `withTransaction` and `replicaSet` returns nothing, so a plain
  single `mongod` is sufficient. A replica set inside one container would not
  have been.
* **The tax corpus is a third store today**, `spain-tax-falkor` on 6390 with
  39,733 nodes, reached by `SEDE_TAX_KB_URL`. FalkorDB holds many graphs in one
  process, so it moves in as a second graph key. That is a dump and restore, and
  it is the only data migration this consolidation needs.

### What one container costs, stated rather than discovered later

* **Image size.** Chromium, MongoDB, Node and Python in one image. Expect
  something in the low gigabytes against the current image, and a slower first
  build. Cache the layers in the order they change: system packages, then Node
  modules, then Python wheels, then the source.
* **Memory.** Chromium is the expensive one and it only needs to be up during an
  agentic login. Start it under supervisord with `autostart=false` and have the
  engine start it on demand, or accept the resident cost. Decide this
  deliberately, because on a box whose 4090 is committed to vLLM the headroom is
  not free.
* **One process dying is not one container dying.** supervisord already restarts
  per program, which is the existing design and the reason this shape holds at
  six programs.
* **One volume.** Everything persistent goes to `/data`: the ledger, DuckDB,
  MinIO objects, and now `mongod`'s dbpath and FalkorDB's dump. One volume is one
  backup, which is a real gain over five.

`sede-engine` is a component, so it does not get a brand, a login page, a
hostname or a connector of its own.

### What crosses the line, and in which direction

| Crossing | How |
|---|---|
| Alchemy asks for a refresh | HTTP on the internal network, with the tenant and the session it already holds |
| Documents fetched from a portal | Handed to Alchemy's pipeline: quarantine, classify, policy, promote. Never written straight to a governed store |
| The projected graph, obligations and notifications | Read by Alchemy into the DuckDB side, with an `as_of`. Deterministic and recomputable, so it is never a source of truth |
| An alert issued to a person | **Alchemy's ledger.** It happened once, to someone, at a time, and it is the thing a client will one day ask us to prove |

### The one piece worth porting, and only this one

The obligation catalog and its recurrence engine
(`src/agents/aeat/calendario/catalog.ts`) is pure data and one pure function. It
carries no session, no browser and no credential. It belongs beside the register
and the alerts, which are Python, so it ports and it is cheap to port.

Everything else stays where it works.

## Still true, and unaffected by the merge

Two corrections from the previous version stand, because they are facts about the
world rather than about the architecture:

* **There is no "connect with Cl@ve" today.** What exists is certificate login.
  Cl@ve appears in Sede in one place only, `src/core/login/types.ts`, where the
  login result records that the portal redirected to Cl@ve, which is how it
  detects a rejected certificate.
* **Cl@ve identifies natural persons.** A Spanish company generally acts through
  a *certificado de representante*, and our buyer is a foreign run company whose
  director may be a non resident who cannot obtain Cl@ve at all. Verify this
  against AEAT and Cl@ve's own documentation, for the notification mailbox, the
  census and the filing history, for a legal entity, **before** the button is
  built.

And the gap that reorders the work: **Sede's calendario is autónomo shaped**,
fourteen modelos. The buyer is a company, whose obligations are not those:
corporate tax and its instalments, the accounts deposit at the Registro
Mercantil, the libro de actas, payroll on a different footing.

## Order of work

1. **Verify the Cl@ve and representative certificate question.** It gates the
   front door and nothing else depends on it.
2. **Bring `sede-engine` into this repo and this compose**, internal only, and
   take its hostname and its console down. One app, one door, from that commit
   onward.
3. **Route everything it fetches through the pipeline**, so a portal document is
   classified and policed like any uploaded file and lands in the ledger.
4. **Port the obligation catalog** to Python, beside the register.
5. **Author the company obligation catalog**, which is the first thing the buyer
   actually needs.
6. **The register and the watch**: thresholds, and an alert that commits to the
   ledger when it is issued. This is the product's promise, and every item above
   it is a precondition.

Until step 6 lands, the README says dates are captured and not watched, and it
keeps saying it.
