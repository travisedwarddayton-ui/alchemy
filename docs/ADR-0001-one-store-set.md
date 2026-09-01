# ADR 0001. One store set: SQLite, DuckDB, and bytes

**Status: proposed, 2026-09-01.** Travis: *"I am leaning more lancedb rather than
falkor and mongo, i think we can consolidate capabilities?"*

The instinct is right and the target is one store short of right. What follows is
what the two stores are actually doing today, measured in the source, and what
they should become.

## What FalkorDB is actually being asked to do

**Every graph query in Sede is a join.** Across the whole source, 24 of 25 Cypher
patterns are a single hop and one is two hops. There is no variable length path,
no shortest path, no traversal of unknown depth. They all look like this:

    MATCH (p:Person { id: $id })-[:HAS_OBLIGATION]->(o:Obligation)

That is a foreign key with a fashionable syntax. DuckDB does it natively, faster,
and it is already in the container.

**And the corpus search is a substring scan.** `src/core/tax-kb/client.ts` says so
in its own comment: the 39,733 corpus nodes carry vector embeddings, the
`falkordb` npm client cannot parse vector typed values, so the query projects
scalar fields and runs `CONTAINS` across a property allowlist. We are paying for
a graph database and getting neither traversal nor vector search.

## What Mongo is actually holding

Seven small collections, all mutable operational state: `persons`,
`email_accounts`, `email_account_registry`, `oauth_tokens`,
`connected_integrations`, `agent_configs`, `tenant_channels`. No transactions, no
sessions, no replica set anywhere in the source.

That is a SQLite workload. It is emphatically **not** a LanceDB workload:
`oauth_tokens` is rewritten on every refresh, and rewriting rows is the one thing
LanceDB is worst at. We have the scar and the number: the winin ledger grew its
manifest quadratically and cost 92 GB before an hourly compaction cron fixed it.
Do not put mutable operational rows in a versioned columnar store.

## The decision

| Today | Doing | Becomes | Why |
|---|---|---|---|
| Mongo, 7 collections | mutable operational rows | **SQLite** | ACID, one file, no extra process, already in the image as the ledger's home |
| FalkorDB graph | single hop joins over projected entities | **DuckDB tables** | it is a join; DuckDB is already here and already ATTACHes the ledger read only |
| FalkorDB tax corpus | `CONTAINS` scan over 39,733 nodes | **DuckDB, with the embeddings finally used** | same engine as the governed views, so it is one query rather than two stores |
| Redis | a queue and a tenant cache | **SQLite** | a jobs table. It is not a queueing problem at this size |
| MinIO | bytes | unchanged for now | see below |

Net: five data engines become three. The container goes from six processes to
four: minio, chromium on demand, sede-engine, app.

## Why not LanceDB inside the product, and where LanceDB does belong

**This product already answered the vector question, and the reasoning still
holds.** `app/embed.py` opens with it: vectors live in DuckDB searched with the
`vss` extension, because retrieval must not cost a second container.

But the decisive argument is a governance one, not a preference:

> **The vectors have to live where the policy lives.** The governed views are
> DuckDB. If a semantic search runs in a separate store, it returns chunk ids
> that then have to be filtered for what policy allows, in a second query, in a
> second engine. Every such join is a chance to return a chunk the policy denied.
> With the vectors in DuckDB the governance is a `WHERE` clause in the same
> query, and a denied document cannot come back.

For a product whose whole claim is that it can prove what the assistant could
reach, a second store on the retrieval path is a liability rather than a feature.

**LanceDB keeps its place, outside the container.** The Deathstar-Lakehouse is
LanceDB, Hivemind is LanceDB, and that is where cross client evidence and any
analysis over many deployments belongs. Alchemy exports there. It does not embed
it. That also keeps the one lakehouse rule intact: the shipped container's store
is the client's, and the lakehouse is ours.

## What this costs, and when to reverse it

* **DuckDB vector search is a brute force scan today.** `embed.py` uses
  `array_cosine_similarity` over `chunk_vectors` with no index. At 39,733 corpus
  nodes plus a client's documents that is nothing. At a million vectors it is not,
  and `vss` persistent HNSW indexes need their experimental flag. **Reversal
  condition: if a deployment passes roughly a million vectors, revisit LanceDB
  for the corpus specifically.**
* **We lose real traversal.** If the semantic layer later needs multi hop
  reasoning, joins get ugly. Today nothing asks for it, and 24 of 25 queries say
  so. **Reversal condition: the first genuine variable length path query.**
* **MinIO is the next question, not this one.** Inside a single container its
  value is the S3 API and a future scale out, and its cost is a process and a
  console. Answer it separately.
