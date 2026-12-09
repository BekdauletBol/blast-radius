# Blast Radius

## One-line pitch

**Before a coding agent edits a function, Blast Radius tells it — from one Relate graph file of the code's
call graph, git history and ownership — who calls it, which tests to run, which "unrelated" files always
change with it, and who to ask for review.**

## Use case

Coding agents (Claude Code, Cursor, Codex) read code through text search and embeddings. That finds code that
*looks like* the code you are changing — not the code that *depends* on it. So agents (and people) ship
changes that break a caller four hops away, run the wrong tests, and forget the sibling file that always needs
the same fix.

Blast Radius gives the agent connected context instead:

| Question before a change | Why flat RAG can't answer it | Graph answer |
|---|---|---|
| Who transitively calls `BaseClient._merge_cookies`? | callers don't look like the callee | `CALLS*1..4`: 29 functions, incl. public `httpx.get` 4 hops away |
| Which tests must I run? | tests rarely mention internal names | `shortestPath(test)-[:CALLS*]->(fn)` with the chain as evidence |
| What else usually changes with this file? | no text similarity, no import edge | `CO_CHANGED` with **no** import path: `asgi.py` ↔ `wsgi.py` changed together in 12 commits |
| Who should review? | not in the code at all | `git blame` → `(Author)-[:OWNS {share}]->(Function)` over the blast radius |

**Measured, not claimed.** For 413 httpx functions we asked *"which tests exercise this function?"* and scored
each retriever against the **real per-test line coverage** of the httpx test suite (independent of the graph):

| Retriever | Recall | Precision |
|---|---|---|
| grep for the function name (agent without memory) | 18% | 20% |
| vector RAG over test code (same number of results) | 55% | 27% |
| **Blast Radius graph traversal (Relate)** | **69%** | **60%** |

The graph has the best recall on 329 of 413 functions and found 9,731 relevant (function, test) pairs that
neither baseline found. Reproduce with `python -m blast_radius bench` (details in [bench/](bench/)).

## How it uses Relate

### Mode

**Single file**: [`data/httpx.rl`](data/httpx.rl) (7 MB, committed to this repository), opened in-process with
`relate.connect("data/httpx.rl")` from the `relate-db` 1.6.0 Python package.

### Why this mode

- **Zero setup for anyone who clones the repo.** The graph is a single artifact next to the code — no
  server, no ingestion step, no API key. Every command below works on it immediately.
- **One file, three consumers.** The same file is opened by the CLI, by the MCP server that Claude Code talks
  to, and by the writer agent that updates it — like SQLite for agent memory.
- **Safe concurrent use.** Readers open it read-only per request (writes are rejected by Relate:
  `WriteOnReadOnlyAccessDatabase`). The writer agent (`watch`) applies each sync in **one ACID transaction**
  (`autocommit=False` → `commit()`, `rollback()` on any error — covered by a test) and releases the file lock
  immediately; readers retry while it is held. A directory store would allow readers during a write, but it
  is a folder of Parquet/WAL files — worse for "open the file straight from the repo".

### What the graph models

One real repository — [`encode/httpx`](https://github.com/encode/httpx) at tag `0.28.1` — fused from four
sources that no single tool combines:

```
(:Repo)-[:CONTAINS]->(:Module)-[:DEFINES]->(:Class)-[:HAS_METHOD]->(:Function)
(:Module)-[:IMPORTS]->(:Module)          (:Class)-[:INHERITS]->(:Class)
(:Function)-[:CALLS {line, resolution}]->(:Function)        ← static analysis (Python ast)
(:Author)-[:AUTHORED]->(:Commit)-[:TOUCHED {added, removed}]->(:Module)   ← git log
(:Module)-[:CO_CHANGED {count, last_at}]->(:Module)          ← derived from history
(:Author)-[:OWNS {lines, share}]->(:Function)                ← git blame
Function.embedding : VECTOR(384, FLOAT32)  + VECTOR INDEX fn_embedding   ← local fastembed model
```

| Nodes | | Relationships | |
|---|---|---|---|
| Function | 1,037 (539 tests) | CALLS | 2,639 |
| Commit | 1,458 | OWNS | 2,084 |
| Author | 230 | TOUCHED | 1,879 |
| Class | 95 | AUTHORED | 1,458 |
| Module | 60 | CO_CHANGED | 809 |
| | | DEFINES · HAS_METHOD · IMPORTS · INHERITS · CONTAINS | 751 · 381 · 122 · 61 · 60 |

`CALLS` edges come from a small type-inference engine (imports and re-exports, `self`, annotated and inferred
local/instance types, `@property` access, dunder protocols such as `x[k]` → `__getitem__`, and Class Hierarchy
Analysis for overrides). Every edge records how it was resolved.

**One query = vector search + traversal.** Natural language finds the entry point, the graph finds the impact:

```cypher
MATCH (f:Function)
SEARCH f IN (VECTOR INDEX fn_embedding FOR $question LIMIT 3) SCORE AS score
MATCH p = (caller:Function)-[:CALLS*1..4]->(f)
RETURN f.id, score, caller.id, min(length(p)) AS hops
```

**Hidden coupling** — invisible to both RAG and static analysis:

```cypher
MATCH (m:Module)-[:DEFINES|HAS_METHOD*1..2]->(:Function {id: $target})
MATCH (m)-[c:CO_CHANGED]-(other:Module)
WHERE c.count >= 3 AND other.is_test = false
  AND NOT EXISTS { MATCH (m)-[:IMPORTS*1..4]->(other) }
  AND NOT EXISTS { MATCH (other)-[:IMPORTS*1..4]->(m) }
RETURN other.path, c.count ORDER BY c.count DESC
```

All queries live in [`blast_radius/queries.py`](blast_radius/queries.py); the design is in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

**Agents on top of the graph**

- **Reader agent — Claude Code via MCP** (no API key: uses your Claude Code login). [`.mcp.json`](.mcp.json)
  registers the `blast-radius` MCP server with tools `blast_radius`, `find_code`, `tests_for`,
  `hidden_coupling`, `read_cypher`, `graph_overview`; [`CLAUDE.md`](CLAUDE.md) tells the agent to consult the
  graph before every edit.
- **Writer agent — `watch`**: follows a git checkout; for each new commit it re-indexes only the changed
  modules inside one transaction (module nodes and their history edges survive, embeddings are reused when a
  function's source is unchanged), adds the commit, bumps `CO_CHANGED` counts, then reports the blast radius
  of what was just changed.
- **Optional built-in agent — `ask`**: a Claude (`claude-opus-5-5`) Tool Runner agent over the same tools, for
  people with an Anthropic API key.

## Setup and run

Requirements: Python ≥ 3.10, git. No API keys. The first natural-language query downloads the local embedding
model (`BAAI/bge-small-en-v1.5`, ~67 MB) once; queries by function name need no model at all.

```bash
git clone https://github.com/BekdauletBol/blast-radius && cd blast-radius
python3 -m venv .venv
.venv/bin/pip install .                      # Windows: .venv\Scripts\pip install .
```

**1 · Look inside the graph file (5 s)**

```bash
.venv/bin/python -m blast_radius stats
.venv/bin/python -m blast_radius cypher "MATCH (a:Author)-[o:OWNS]->(f:Function {id: 'httpx._client.Client.send'}) RETURN a.name AS author, o.share AS share ORDER BY share DESC"
```

**2 · Change-impact report (no key, no network for symbol queries)**

```bash
.venv/bin/python -m blast_radius impact "BaseClient._merge_cookies"
.venv/bin/python -m blast_radius impact "ASGITransport.handle_async_request"     # hidden coupling → wsgi.py
.venv/bin/python -m blast_radius impact "decode gzip compressed response body"  # natural language → vector entry
```

Each report ends with a **Provenance** panel listing the Cypher queries, nodes and relationship types the
answer was built from.

**3 · Use it from Claude Code (the agent)**

```bash
claude            # in this folder; approve the "blast-radius" MCP server when asked
```

Then ask, e.g.: *"I want to change how ASGITransport builds the ASGI scope. What will this affect?"* Claude Code
calls `blast_radius`, cites the call chains and tests, and points at `httpx/_transports/wsgi.py`.
Any other MCP client: `python -m blast_radius mcp` (stdio).

**4 · Writer agent: a real commit, one transaction**

```bash
.venv/bin/python -m blast_radius demo-watch
```

Clones httpx 0.28.1 into `.cache/` (first run), commits a refactor (extract `_build_scope()` in
`_transports/asgi.py`) on a throwaway branch, syncs a **copy** of the graph (`.cache/live.rl`) in one
transaction (~3 s) and prints what changed and its blast radius. `data/httpx.rl` is never modified.
To follow your own commits: `python -m blast_radius watch --repo <checkout> --db <graph.rl>`.

**5 · Benchmark and tests**

```bash
.venv/bin/python -m blast_radius bench      # grep vs vector RAG vs graph; first run embeds 539 tests (a few min)
.venv/bin/pip install pytest && .venv/bin/python -m pytest -q tests
```

**Rebuild / index another repository (optional)**

```bash
.venv/bin/python -m blast_radius index                                     # rebuilds data/httpx.rl
.venv/bin/python -m blast_radius index --repo https://github.com/<org>/<python-repo> --rev main --db data/other.rl
```

Optional, with an Anthropic API key (`ant auth login` or `ANTHROPIC_API_KEY`):
`python -m blast_radius ask "What breaks if I change Headers.raw?"`

## Where the data lives

| Path | What | In git |
|---|---|---|
| [`data/httpx.rl`](data/httpx.rl) | **The Relate graph (single-file store)** — open it with `relate.connect("data/httpx.rl", read_only=True)`, with this CLI, or with the Relate CLI: `relate --database data/httpx.rl --read-only "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n"` | yes |
| [`bench/ground_truth.json`](bench/ground_truth.json) | function → tests that executed it (coverage.py dynamic contexts, httpx 0.28.1 suite) | yes |
| [`bench/results.json`](bench/results.json) | per-function benchmark scores | yes |
| `.cache/httpx/` | clone of httpx (created by `index`, `demo-watch`, `bench`) | no |
| `.cache/live.rl` | copy of the graph updated by `demo-watch` | no |
| `.cache/embeddings.json` | embedding cache that makes `index` re-runs fast | no |

To regenerate the ground truth: run the httpx test suite under coverage with `dynamic_context = test_function`,
then `python -m blast_radius bench --coverage-db <path/to/.coverage>`.

---

Built for the [Relate by Neo4j Hackathon 2026](https://relate.devpost.com/) — theme *Context, Connected*.
Indexed code: [encode/httpx](https://github.com/encode/httpx) (BSD-3-Clause).
