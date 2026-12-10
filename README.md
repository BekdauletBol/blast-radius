# Blast Radius

[![ci](https://github.com/BekdauletBol/blast-radius/actions/workflows/ci.yml/badge.svg)](https://github.com/BekdauletBol/blast-radius/actions/workflows/ci.yml)
&nbsp;Relate `relate-db` 1.6.0 · single-file store · Python 3.10–3.13 · no API key

> **This Blast Radius is the measured one:** graph traversal vs vector RAG vs grep, scored against independent
> per-test coverage of 413 httpx functions, plus **hidden coupling** mined from git history (modules that change
> together with no import path between them).

**Try it in the browser, nothing to install:** https://bekdauletbol.github.io/blast-radius/ — real impact reports and the call graph for 7 httpx functions, generated from `data/httpx.rl` by [`scripts/build_site.py`](scripts/build_site.py).

## One-line pitch

**Before a coding agent edits a function, Blast Radius tells it — from one Relate graph file of the code's
call graph, git history and ownership — who calls it, which tests to run, which "unrelated" files always
change with it, and who to ask for review.**

**Measured against real test coverage, not claimed:** for 413 httpx functions, graph traversal finds the tests
that exercise a function with **69% recall / 60% precision**, against 55% / 27% for vector RAG and 18% / 20% for
grep. It also surfaces **hidden coupling**: files that always change together although nothing imports them.

| Retriever: "which tests exercise function X?" (413 functions, ground truth = per-test coverage) | Recall | Precision |
|---|---|---|
| grep for the function name (agent without memory) | 18% | 20% |
| vector RAG over test code (same number of results) | 55% | 27% |
| **Blast Radius graph traversal (Relate)** | **69%** | **60%** |

**One change, before and after** (all numbers from `bench/results.json` and the command below):

> An agent is asked to change `BaseClient._merge_cookies`. The httpx test suite has **194 tests that execute
> it**. *With grep context* the agent finds **0** of them — no test mentions the name. *With vector RAG* it gets
> 186 "similar" tests, of which 102 are relevant. *With Blast Radius* it gets **186 tests, 185 of them right**,
> each with the call chain that proves it, plus the 29 functions that call it (out to the public `httpx.get`,
> 4 hops away) and the reviewers who own that code: Tom Christie, Kar Petrosyan, Felix Hildén.

![impact report for BaseClient._merge_cookies](media/gallery/02.png)

**Try it in one minute** (no server, no account, no API key; the graph ships in the repo as `data/httpx.rl`):

```bash
git clone https://github.com/BekdauletBol/blast-radius && cd blast-radius
python3 -m venv .venv && .venv/bin/pip install .
.venv/bin/python -m blast_radius impact "BaseClient._merge_cookies"
```

## Use case

**The user:** a developer or reviewer who lets a coding agent (Claude Code, Cursor, Codex) change code in a
large repository, and has to trust that the agent knew what the change touches.

Coding agents read code through text search and embeddings. That finds code that *looks like* the code you are
changing — not the code that *depends* on it. So agents (and people) ship changes that break a caller four hops
away, run the wrong tests, and forget the sibling file that always needs the same fix.

Blast Radius gives the agent connected context instead:

| Question before a change | Why flat RAG can't answer it | Graph answer |
|---|---|---|
| Who transitively calls `BaseClient._merge_cookies`? | callers don't look like the callee | `CALLS*1..4`: 29 functions, incl. public `httpx.get` 4 hops away |
| Which tests must I run? | tests rarely mention internal names | `shortestPath(test)-[:CALLS*]->(fn)` with the chain as evidence |
| What else usually changes with this file? | no text similarity, no import edge | `CO_CHANGED` with **no** import path: `asgi.py` ↔ `wsgi.py` changed together in 12 commits |
| Who should review? | not in the code at all | `git blame` → `(Author)-[:OWNS {share}]->(Function)` over the blast radius |

**Measured, not claimed.** The benchmark above scores each retriever against the **real per-test line coverage**
of the httpx test suite, which is independent of the graph. The graph has the best recall on 329 of 413 functions
and found 9,731 relevant (function, test) pairs that neither baseline found. See
[Reproduce the benchmark](#reproduce-the-benchmark).

## Why a graph (and why Relate)

Four questions from the report above. Each is **one Cypher pattern** here; with grep, embeddings or SQL joins
each is a multi-step script or not possible at all. Run all four on the committed file yourself:
`.venv/bin/python -m blast_radius explore` (about 1 s, plus a one-time 67 MB model download for query 4; the outputs below are condensed from it).

**1 · Variable-length paths: how does the public API reach a private helper?**

```cypher
MATCH p = (api:Function {is_public: true})-[:CALLS*1..4]->(:Function {id: 'httpx._client.BaseClient._merge_cookies'})
WHERE api.path = 'httpx/_api.py'
RETURN [n IN nodes(p) | n.name] AS chain, length(p) AS hops ORDER BY hops, chain[0] LIMIT 4
```
```text
request → request → build_request → _merge_cookies             3 hops
stream  → stream  → build_request → _merge_cookies             3 hops
delete  → request → request → build_request → _merge_cookies   4 hops
get     → request → request → build_request → _merge_cookies   4 hops
```

**2 · `shortestPath`: why does a test that never mentions the function still exercise it?**

```cypher
MATCH (t:Function {id: 'tests.test_api.test_get'}), (f:Function {id: 'httpx._client.BaseClient._merge_cookies'})
MATCH p = shortestPath((t)-[:CALLS*..8]->(f))
RETURN [n IN nodes(p) | n.name] AS chain, length(p) AS hops
```
```text
test_get → get → request → request → build_request → _merge_cookies   5 hops
```

**3 · Hidden coupling: `CO_CHANGED` from git history, minus every import path (`NOT EXISTS`)**

```cypher
MATCH (a:Module)-[c:CO_CHANGED]-(b:Module)
WHERE c.count >= 5 AND a.path < b.path AND a.is_test = false AND b.is_test = false
  AND NOT EXISTS { MATCH (a)-[:IMPORTS*1..4]->(b) }
  AND NOT EXISTS { MATCH (b)-[:IMPORTS*1..4]->(a) }
RETURN a.path AS module, b.path AS partner, c.count AS commits_together ORDER BY commits_together DESC
```
```text
httpx/_transports/asgi.py   httpx/_transports/wsgi.py   12
httpx/_transports/mock.py   httpx/_transports/wsgi.py    6
httpx/_transports/asgi.py   httpx/_transports/mock.py    6
httpx/__version__.py        httpx/_config.py             5
```
No text similarity and no import edge links these files, so RAG and static analysis both miss them. Only the
history in the graph does.

**Does hidden coupling predict the future? Checked against history** ([`bench/coupling.py`](bench/coupling.py),
[`bench/coupling_results.json`](bench/coupling_results.json)). We rebuilt `CO_CHANGED` only from commits before a
cut-off T = 2021-10-15 (rule fixed in advance: T splits the 1,458 commits 70% / 30%), took the hidden pairs
(≥ 3 co-changes before T, no import path), and counted co-changes after T:

| Module pairs with no import path (both existed before T) | Pairs | Changed together after T | Mean co-changes after T |
|---|---|---|---|
| **Hidden pairs** (co-changed ≥ 3× before T) | 4 | **4 of 4** | **2.75** |
| Baseline: all other pairs | 19 | 11 of 19 (58%) | 1.11 |

All 4 hidden pairs kept changing together (e.g. `asgi.py` ↔ `wsgi.py`: 9 co-changes before T, 3 after). This
points the right way, but **n = 4 is too small to call it proven**: httpx moved to its current module layout
late, so few pairs exist on both sides of T.

**4 · Vector search + traversal in one query: natural language in, blast radius out**

```cypher
MATCH (f:Function)
SEARCH f IN (VECTOR INDEX fn_embedding FOR $question LIMIT 3) SCORE AS score
MATCH (caller:Function)-[:CALLS*1..4]->(f)
WITH f, score, count(DISTINCT caller) AS transitive_callers
RETURN f.id AS entry_point, round(score, 3) AS score, transitive_callers ORDER BY score DESC
```
```text
$question = "decode gzip compressed response body"   (embedded locally with bge-small)
httpx._decoders.GZipDecoder.decode   0.883   173 transitive callers
httpx._models.Response.iter_text     0.870     8
httpx._decoders.GZipDecoder.flush    0.869   173
```

**Relate features this project depends on** (in the hackathon's own words):

| Relate feature | Where Blast Radius uses it |
|---|---|
| **Query the graph in process**: traverse relationships and run vector searches without network calls | Every answer: `CALLS*1..4`, `shortestPath`, `EXISTS {}` subqueries and `SEARCH … VECTOR INDEX` run inside the CLI / MCP process ([`queries.py`](blast_radius/queries.py)). The full `impact` report, process start-up included, takes about 0.6 s on a laptop. |
| **Store each graph in one file** | `data/httpx.rl` (7.1 MB) is committed. Clone the repo and the graph is there; no ingestion step. |
| **Share graph state safely**: transactions let multiple agents update the same graph | The writer agent `watch` applies each commit in **one ACID transaction**, and a crash mid-sync leaves the file untouched (tested). Readers (CLI, MCP server) open the file read-only per request. |
| **Get agent-ready results**: JSON, errors that explain how to fix them | MCP tools return JSON. An unknown function name returns `did_you_mean` from the vector index, and a bad Cypher query returns Relate's own error message for the agent to fix. |
| **Connected to the ecosystem through Cypher and MCP** | Plain Cypher everywhere; an MCP server with 6 tools for Claude Code or any MCP client. |

## Explore the graph yourself

```bash
.venv/bin/python -m blast_radius explore                       # the four queries above, with live results
.venv/bin/python -m blast_radius explore hidden-coupling       # just one of them
.venv/bin/python -m blast_radius cypher "MATCH (a:Author)-[:AUTHORED]->(c:Commit)-[:TOUCHED]->(m:Module {path: 'httpx/_urls.py'}) RETURN a.name AS author, count(c) AS commits ORDER BY commits DESC LIMIT 5"
```

Schema: `Repo, Module, Class, Function, Commit, Author` nodes; `CONTAINS, DEFINES, HAS_METHOD, INHERITS, IMPORTS,
CALLS, AUTHORED, TOUCHED, CO_CHANGED, OWNS` relationships (details under *What the graph models*). The file is
opened read-only, so you cannot damage it.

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

The four queries in [Why a graph](#why-a-graph-and-why-relate) show these relationships in use.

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

## Limitations

Honest numbers from the same benchmark ([`bench/results.json`](bench/results.json), 413 functions):

- **The graph does not always win.** It has the best (or tied best) recall on 329 functions; on the other **84**
  a baseline beats it (vector RAG on 74 of them), and on **60** functions graph recall is 0%.
- **Example:** `ASGITransport.handle_async_request` — 12 tests execute it; the graph finds 17% of them (precision
  20%), vector RAG 75%. The client picks its transport at run time (`_transport_for_url()` returns an injected
  `AsyncBaseTransport`), so static analysis sees a call to the abstract base class and reaches the concrete
  `ASGITransport` only through a few typed paths. The same happens with `MockTransport.handle_async_request` (graph 6% vs vector 15%).
- **Why:** calls that only happen at run time are invisible to a static call graph — dependency injection and
  dynamic dispatch, implicit iteration that the parser does not treat as a call (e.g. `b"".join(self.stream)` drives
  `MultipartStream.__iter__`: graph recall 0% vs vector 100%), and callbacks invoked by code outside the repository.
- **Not measured:** one repository only (httpx 0.28.1) and Python only. Hidden coupling was checked against
  history only on a tiny sample: 4 hidden pairs vs 19 baseline pairs (see "Why a graph") — suggestive, not proof.
- **Agent pilot (n = 3, preliminary — not a result we lean on):** Claude Code (Sonnet) was asked which tests to
  run before changing a function, with and without the Blast Radius MCP server, scored against the same coverage
  ground truth. With the graph it used **2–4× fewer tokens** (55,857 vs 135,721; 18,882 vs 70,584; 68,499 vs
  135,509) and fewer turns, but its test lists were **not more accurate**, and on functions where the graph is weak
  it repeated the graph's mistakes (`ASGITransport.handle_async_request`: recall 17% with the graph vs 100%
  without). Protocol, raw runs and scores: [`bench/agent/`](bench/agent/PROTOCOL.md).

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

**5 · Tests** (17 tests, about 8 s: a synthetic repo end to end, the committed `data/httpx.rl`, and the MCP
server over stdio with all 6 tools; the same suite runs in CI on Python 3.10–3.13)

```bash
.venv/bin/pip install pytest && .venv/bin/python -m pytest -q tests
```

### Reproduce the benchmark

```bash
.venv/bin/python -m blast_radius bench
```

It takes about 2 minutes on a laptop for the first run (1 min 48 s measured on Apple Silicon). That run clones
httpx 0.28.1 into `.cache/` and embeds the 539 test functions for the vector baseline; later runs reuse the cache.
It prints the recall/precision table above and rewrites [`bench/results.json`](bench/results.json) with
per-function scores (for example, the `_merge_cookies` before/after at the top of this README). Ground truth is
[`bench/ground_truth.json`](bench/ground_truth.json): for each function, the tests that executed its body
under coverage.py.

**Rebuild / index another repository (optional)**

```bash
.venv/bin/python -m blast_radius index                                     # rebuilds data/httpx.rl
.venv/bin/python -m blast_radius index --repo https://github.com/<org>/<python-repo> --rev main --db data/other.rl
```

Optional, with an Anthropic API key (`ant auth login` or `ANTHROPIC_API_KEY`):
`python -m blast_radius ask "What breaks if I change Headers.raw?"`

## Where the data lives

The web page [`docs/index.html`](docs/index.html) reads [`docs/data.js`](docs/data.js); regenerate it from the graph with `.venv/bin/python scripts/build_site.py`.

| Path | What | In git |
|---|---|---|
| [`data/httpx.rl`](data/httpx.rl) | **The Relate graph (single-file store)** — open it with `relate.connect("data/httpx.rl", read_only=True)`, with this CLI, or with the Relate CLI (separate install, see [relatedb.ai](https://relatedb.ai/docs/get-started/install/)): `relate --database data/httpx.rl --read-only "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n"` | yes |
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
