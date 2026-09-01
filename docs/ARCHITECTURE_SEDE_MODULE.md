# Sede as a module, Cl@ve as the front door

**Decided by Travis, 2026-09-01:** *"Sede graphs become a module for the Alchemy
to use. We have a 'connect with Cl@ve' and then data comes in. We need to keep
the Holded connector as well. Alchemy is the production version of Sede."*

This closes the question left open in `STATE_20260901_ALCHEMY.md`. What follows
is the ground truth on both sides, where the boundary falls and why, and the
three things that have to be true before any of it is built.

## What is actually there, on each side

**Sede** (`/mnt/projects/dev/sede`, TypeScript, deployed at sede.realtimedata.ai,
five container compose stack) is much further along than a connector library:

| Piece | Where | State |
|---|---|---|
| Certificate login | `src/core/cert-login`, `src/core/aeat/mtls-client.ts` | FNMT and DNIe, validated end to end against a real certificate |
| Ontology build | `src/agents/sede/ontology/graph.ts` | A real LangGraph. Eleven projectors, idempotent, fail soft per projector |
| Obligations | `project_calendar_obligations` | `:Obligation` per calendario item |
| Notifications | `project_aeat_notifications` | `:Notification` per mailbox item |
| The calendar itself | `src/agents/aeat/calendario/catalog.ts` | Fourteen modelos with a recurrence engine: quarterly, monthly, annual, annual-range, and per month day overrides, because Q4 is due on the 30th of January and not the 20th |
| Grounding | `link_tax_kb_rules` | Every obligation linked into `spain_tax_corpus`, 39,733 nodes, via `DEFINED_BY` and `GROUNDED_IN` |
| Sources | `src/agents/{aeat,dehu,segsocial,dgt,extranjeria,ajuntament}` | A login graph each |
| Holded | `src/agents/holded/{graph,ingestion-graph,login-graph}.ts`, `src/core/agentic-login/holded.ts`, `src/mcp-servers/holded/server.ts` | Agentic login that collects the API key from Holded's own Developers page, a manual key path, an ingestion graph, and an MCP server |
| Connector catalog | `src/integrations/registry.ts` | With credential schemas and a sync loop |

**Alchemy** (this repo, Python) is the governed record: ingest anything, classify
against a compiled policy, promote only what passes, hash chained ledger as the
system of record, DuckDB views, MCP out to Claude.

**They are not the same shape and they are not in the same language.** Sede is
Node and TypeScript with Mongo, FalkorDB and Redis. Alchemy is Python with
SQLite, DuckDB and MinIO in one container.

## The two facts that decide the boundary

1. **Sede's certificate is session only, by Travis's own call.** The PKCS#12 is
   held in process memory while the user is signed in and dropped on logout.
   There is no cron, no unattended AEAT or DEHú refresh, and nothing survives a
   container recreate. **A product whose promise is "we keep you from missing
   dates" cannot have its clock inside that session.**
2. **Alchemy needs no credential to keep a clock.** It watches a record it
   already holds. That part runs unattended by construction.

So the boundary is not a matter of taste:

    Sede    owns the authenticated session, the portals, the projectors.
            It READS the state and materialises it.
    Alchemy owns the record, the register, the thresholds, the alerts and the
            governed answer. It KEEPS the clock.

## The module boundary, and the three that were rejected

**Chosen: Alchemy reads the materialised graph, and asks Sede to refresh it.**
The graph is the interface. Sede writes `:Obligation`, `:Notification`,
`:Filing`, `:Counterparty`, `:IncomeLine`, `:ExpenseLine`, `:FiscalQuarter` and
the rest per tenant; Alchemy reads them, keeps the register, and issues the
alert. Refresh is a call to Sede, which needs a live session, and the freshness
of the answer is carried with it.

Rejected, with reasons:

* **Port the graphs to Python.** Eleven projectors, a recurrence engine and a
  tax corpus resolver, rewritten in a second language, then maintained twice.
  The drift starts on day one and lands in the one place drift is unacceptable,
  which is a due date.
* **Alchemy drives the portals itself.** That means a second certificate
  implementation and a second mTLS client. Sede's took real work to get right,
  including OCSP, and there is no version of "we have two" that is better.
* **Sede absorbs Alchemy.** It is the wrong direction. The ledger, the policy
  compiler and the governed views are the part that makes an answer defensible,
  and Sede has no equivalent. It also puts the clock back inside the session.

### The mechanical detail nobody will remember later

Sede's FalkorDB **publishes no host port**. Its compose exposes only
`sede-sede-1` on 3201, and the graph is reachable as `falkordb` inside that
network. Alchemy therefore reaches it one of two ways, and this is a real
decision, not a footnote:

* join Sede's compose network as an `external` network in Alchemy's compose, or
* have Sede expose the graph as an MCP server, which is a shape it already ships
  eight of.

The second is better and it costs Sede one small server: it keeps the schema
behind an interface, it audits every read on the way through, and it means
Alchemy consumes Sede exactly the way Claude consumes Alchemy. Take the first
only as a stopgap, and never as the shipped design.

### Where each thing lands in Alchemy's three stores

The rule here is already written: anything non deterministic or paid for is
evidence and lives in the ledger; anything deterministic and recomputable lives
in DuckDB; MinIO holds bytes and is never authoritative.

| Thing | Store | Why |
|---|---|---|
| The projected graph, read from Sede | DuckDB side | Deterministic and recomputable from Sede. It is a cache with an `as_of`, never a source of truth |
| A due date register entry | DuckDB side | Derived from an obligation and a recurrence rule |
| **An alert issued to a person** | **Ledger** | It happened once, to someone, at a time. That is evidence, and it is the thing a client will one day ask us to prove |
| A document that arrived from a portal | MinIO plus the normal pipeline | It is a file. It gets classified and governed like any other |

## Cl@ve: not built, and one question to settle before it is

**Correction to the brief, stated plainly.** There is no "connect with Cl@ve"
today. What exists is certificate login. The only occurrences of Cl@ve in Sede
are in `src/core/login/types.ts`, where the login result records whether the
portal *redirected to Cl@ve*, which is how it detects the certificate was
rejected, plus one Carpeta Ciudadana URL in `server.ts`.

Building it is a real piece of work: Cl@ve is an identity federation, so it is a
redirect out, an authentication at the identity provider, and a return with an
assertion, not a credential we hold.

**And the question that has to be answered first, because it can invalidate the
whole front door for this buyer:** Cl@ve identifies **natural persons**. A
Spanish company acting as itself generally acts through a *certificado de
representante*, not through the personal Cl@ve of a director. Our buyer is a
*foreign-run Spanish company*, so the person connecting may be a non resident
director who cannot obtain Cl@ve at all, and the entity may need a representative
certificate regardless.

**Do not build the button until this is verified against the AEAT and Cl@ve
documentation** for the specific procedures we need: the notification mailbox,
the census, and the filing history, for a legal entity. The answer decides
whether the front door is Cl@ve, a representative certificate, or both with the
correct one offered per procedure. `sede`'s certificate path already covers the
certificate case, which is an argument for verifying before writing anything new.

## Holded stays where it is

"Keep the Holded connector" is satisfied by not touching it. It stays in Sede,
which already has the agentic login, the manual key path, the ingestion graph and
an MCP server, and Alchemy consumes it through the same boundary as everything
else. It is registered in `app/integrations.py` as mode `service`, status
`available`, node `sede:agents/holded`, which is the honest description: the
extractor exists, in another service, and the work here is consumption.

## The gap this exposes, and it is the important one

Sede is built for **personas**. Its own state notes carry a hard rule that it
must scale to about a thousand of them and that Travis's own situation is never
the spec. The calendario catalog is autónomo shaped.

**Our buyer is a company.** A company's obligation set is not an autónomo's:
corporate tax and its instalments, the annual accounts deposit at the Registro
Mercantil, the libro de actas, and payroll on a different footing. None of that
is in the fourteen modelos.

So the first build is not the Cl@ve button and not the graph reader. It is the
**company obligation catalog**, in the same shape as
`src/agents/aeat/calendario/catalog.ts`, grounded the same way in the tax corpus,
because without it the product knows every date a sole trader owes and none of
the ones its actual buyer owes.

## Work items, in the order they should happen

1. **Verify the Cl@ve and representative certificate question** for a legal
   entity, against the regulators' own documentation. It gates the front door.
2. **Author the company obligation catalog.** Same shape as the autónomo one, in
   Sede, because that is where the recurrence engine and the corpus link live.
3. **Give Sede an MCP server for the graph**, read only, one tool to read a
   tenant's obligations and notifications with their `as_of`, one to request a
   refresh. Eight of its siblings already exist.
4. **Alchemy reads it**: a `sede` connector in the pipeline, the graph landing on
   the DuckDB side with its freshness, never presented as live.
5. **The register and the watch.** Thresholds, and an alert that commits to the
   ledger when it is issued. This is the product's promise and it is last on the
   list on purpose: every item above it is a precondition.
6. **Only then, the front door**, in whichever form step 1 says is correct.

Until step 5 lands, the README says dates are captured and not watched, and it
keeps saying it.
