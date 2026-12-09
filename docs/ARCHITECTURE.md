# Blast Radius — Architecture (Step 2)

Verified against `relate-db==1.6.0` (Python, macOS, Python 3.13) on 2026-12-09.
Every Cypher construct below was executed in a smoke test before being written down.

## 1. What the graph models

One Python repository (demo target: `encode/httpx`, pinned tag `0.28.1`), fused from three sources
that no single tool combines today:

| Source | Tool | Gives us |
|---|---|---|
| Static structure | Python `ast` | modules, classes, functions, tests, `CALLS`, `IMPORTS`, `INHERITS` |
| History | `git log --numstat` | commits, authors, file-level `CO_CHANGED` coupling |
| Ownership | `git blame --line-porcelain` | who wrote which lines of each function → `OWNS {share}` |
| Semantics | `fastembed` (`BAAI/bge-small-en-v1.5`, 384-d, local, no API key) | `Function.embedding` for natural-language entry points |

> Prior art: the Neo4j blog post *"Your Coding Agent Can Read the Code. Give It the History"*
> builds a **history-only** graph (Person/Commit/File/CO_CHANGED). Blast Radius differs by being
> **function-level**, fusing the static call graph + tests + ownership + vector entry, and by
> having a writer agent that keeps the graph transactionally in sync with commits.

## 2. Schema

### Nodes

| Label | Key | Properties | Embedding |
|---|---|---|---|
| `Repo` | `name` | `url, head_sha, indexed_at` | — |
| `Module` | `id` (= path, `httpx/_client.py`) | `path, loc, is_test` | — |
| `Class` | `id` (= qualname) | `name, module, lineno` | — |
| `Function` | `id` (= qualname, `httpx._client.Client.send`) | `name, kind ('function'\|'method'\|'test'), signature, doc, path, lineno, end_lineno, loc, is_public` | **`embedding: VECTOR(384, FLOAT32)`** |
| `Commit` | `sha` | `subject, authored_at, files_changed` | — |
| `Author` | `name` | `commits` | — |

Tests are `Function {kind:'test'}` (one label → one vector index; `kind` is a pre-filter in `SEARCH`).

### Relationships

| Pattern | Properties | Built from |
|---|---|---|
| `(Repo)-[:CONTAINS]->(Module)` | | fs walk |
| `(Module)-[:DEFINES]->(Class\|Function)` | | ast |
| `(Class)-[:HAS_METHOD]->(Function)` | | ast |
| `(Class)-[:INHERITS]->(Class)` | | ast |
| `(Module)-[:IMPORTS]->(Module)` | | ast |
| `(Function)-[:CALLS]->(Function)` | `line, resolution ('exact'\|'self'\|'name')` | ast + symbol table |
| `(Author)-[:AUTHORED]->(Commit)` | | git log |
| `(Commit)-[:TOUCHED]->(Module)` | `added, removed` | git log --numstat |
| `(Module)-[:CO_CHANGED]->(Module)` | `count, last_at` | derived from TOUCHED (commits with ≤ 30 files) |
| `(Author)-[:OWNS]->(Function)` | `lines, share` | git blame at HEAD |

### Indexes

```cypher
CREATE VECTOR INDEX fn_embedding IF NOT EXISTS
FOR (f:Function) ON (f.embedding) WITH [f.kind]
OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}}
```

## 3. Queries that prove "Context, connected"

### Q1 — Natural language → code → transitive blast radius (vector + traversal in one query)

```cypher
MATCH (f:Function)
SEARCH f IN (VECTOR INDEX fn_embedding FOR $question LIMIT 3) SCORE AS score
MATCH p = (caller:Function)-[:CALLS*1..4]->(f)
WHERE caller.kind <> 'test'
RETURN f.id AS target, score, caller.id AS impacted,
       min(length(p)) AS hops
ORDER BY score DESC, hops
```

> Relate 1.6 note: a `WHERE` inside `SEARCH` only accepts equality / range predicates on properties listed in
> the index's `WITH [...]` (no `<>`). Tests therefore carry no embedding at all, so the index holds product code only.

### Q2 — Exactly which tests to run, with the call chain as evidence

```cypher
MATCH p = shortestPath((t:Function {kind:'test'})-[:CALLS*1..6]->(f:Function {id: $target}))
RETURN t.id AS test, length(p) AS hops, [n IN nodes(p) | n.name] AS chain
ORDER BY hops
```

### Q3 — Hidden coupling: modules that keep changing together although neither depends on the other

Invisible to RAG (no text similarity) *and* to static analysis (no directed import chain either way).
Undirected paths are useless here: every httpx module reaches every other one through `__init__.py`.
On httpx this finds e.g. `_transports/asgi.py` ↔ `_transports/wsgi.py` (12 commits together, no import).

```cypher
MATCH (m:Module)-[:DEFINES|HAS_METHOD*1..2]->(:Function {id: $target})
MATCH (m)-[c:CO_CHANGED]-(other:Module)
WHERE c.count >= 3 AND other.is_test = false
  AND NOT EXISTS { MATCH (m)-[:IMPORTS*1..4]->(other) }
  AND NOT EXISTS { MATCH (other)-[:IMPORTS*1..4]->(m) }
RETURN other.path AS hidden_dependency, c.count AS times_changed_together
ORDER BY times_changed_together DESC
```

### Q4 — Reviewers: who owns the code inside the blast radius

```cypher
MATCH (caller:Function)-[:CALLS*0..3]->(:Function {id: $target})
MATCH (a:Author)-[o:OWNS]->(caller)
RETURN a.name AS reviewer, count(DISTINCT caller) AS functions_owned,
       round(sum(o.share), 2) AS ownership_weight
ORDER BY ownership_weight DESC LIMIT 3
```

### Q5 — Public-API exposure: does the change leak to users?

```cypher
MATCH p = (api:Function {is_public: true})-[:CALLS*0..5]->(:Function {id: $target})
RETURN api.id AS public_entrypoint, length(p) AS hops ORDER BY hops
```

The agent combines Q1–Q5 into a **risk report** (impacted functions, tests to run, hidden couplings,
reviewers, public API exposure) and prints every node/relationship it used as provenance.

## 4. Storage mode: single file (`data/httpx.rl`)

**Why single file**
1. Judges get one committed artifact: `git clone` → open `data/httpx.rl`. No ingestion, no API keys.
2. Portable like SQLite: the same file is opened by the Python agent, our MCP server and the `relate` CLI
   (`relate --database data/httpx.rl --read-only "MATCH (n) RETURN labels(n), count(*)"`).
3. Embeddings are precomputed and stored in the file, so name-based queries need no model at all.

**Trade-off we accept:** a `.rl` file is locked by an open writer. The writer agent (`watch`) therefore
uses short transactions (`autocommit=False` → delete stale nodes of changed files → re-insert → `commit()`)
and closes the connection immediately; readers retry on the `retryable` lock error.
A directory store would allow concurrent readers during writes, but it is a folder of Parquet/WAL files —
worse for "open the file straight from the repo".

## 5. Components

```
blast_radius/
  indexer/ast_parser.py     # modules, classes, functions, calls (exact/self/typed/name), imports, public API
  indexer/git_history.py    # commits, authors, co-change, blame ownership
  indexer/embed.py          # fastembed bge-small, 384-d vectors (tests not embedded)
  graph.py                  # Relate connection, schema, UNWIND/MERGE bulk loads, shared row builders
  queries.py                # Q1–Q5 + helpers, single source of truth
  agent.py                  # analyze(): deterministic risk report + provenance; ask(): Claude Tool Runner agent
  mcp_server.py             # MCP tools: blast_radius, find_code, tests_for, hidden_coupling, read_cypher, graph_overview
  watch.py                  # writer agent: incremental re-index of changed modules in ONE transaction
  demo.py                   # reproducible writer-agent demo (real commit to the httpx checkout)
  bench.py                  # grep vs vector RAG vs graph, scored against per-test coverage
  cli.py                    # `python -m blast_radius index|stats|impact|ask|cypher|mcp|watch|demo-watch|bench`
bench/ground_truth.json     # per-test coverage of httpx 0.28.1 → which tests execute each function
data/httpx.rl               # committed, prebuilt graph
```
