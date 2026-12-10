# Devpost submission text

**Project name:** Blast Radius

**Tagline (≤ 200 chars):** Graph memory for coding agents: before an edit, find the right tests (69% recall vs 55% for vector RAG, measured on real coverage) and files that change together with no import.

**Built with:** relate-db, python, cypher, mcp, claude-code, fastembed, git, coverage.py, typer, rich

---

## Inspiration

Coding agents are great at reading the function they are asked to change and bad at knowing what depends on
it. Their context comes from grep and embeddings — both find code that *looks like* the target, not code
*connected* to it. The real context of a change lives in relationships: transitive callers, the tests that
exercise it, files that historically change with it, and the people who own it.

## Measured, not claimed

For 413 httpx functions we asked "which tests exercise this function?" and scored each retriever against the
real per-test line coverage of the httpx test suite (coverage.py dynamic contexts, independent of the graph):

| Retriever | Recall | Precision |
|---|---|---|
| grep for the function name (agent without memory) | 18% | 20% |
| vector RAG over test code (same number of results) | 55% | 27% |
| **Blast Radius graph traversal (Relate)** | **69%** | **60%** |

One function, before and after: 194 tests execute `BaseClient._merge_cookies`. grep finds 0 of them (no test
mentions the name); vector RAG returns 186 tests, 102 of them relevant; Blast Radius returns 186 tests, 185 of
them relevant, each with its call chain. Reproduce: `python -m blast_radius bench` (about 2 minutes).

## What it does

Blast Radius turns a Python repository into one persistent Relate graph (`data/httpx.rl`) and answers the
question every reviewer asks before a change: **what is the blast radius?**

- transitive callers with the exact call chain (`CALLS*1..4`), flagged when they reach the public API,
- the tests to run, each with its call chain as evidence (`shortestPath`),
- **hidden coupling** — modules that keep changing together although neither imports the other
  (`CO_CHANGED` + `NOT EXISTS` import path); e.g. httpx's ASGI and WSGI transports changed together in 12
  commits with no import between them,
- reviewers by `git blame` ownership across the blast radius, recent commits, and a risk score,
- natural-language entry points: vector search and graph traversal in the same Cypher query.

Agents use it three ways: **Claude Code** through an MCP server (no API key), a **writer agent** that keeps the
graph in sync with every commit in one ACID transaction, and an optional Claude Tool Runner agent.

## How we built it

- **Indexer** — Python `ast` with a small type-inference engine (imports and re-exports, `self`, annotated and
  inferred types, `@property` access, dunder protocols, Class Hierarchy Analysis), `git log --numstat` for
  commits and co-change, `git blame` for function-level ownership, `fastembed` (bge-small, local) for
  384-d embeddings stored on `Function` nodes with a Relate vector index.
- **Relate, single-file mode** — `UNWIND`/`MERGE` bulk loads (full build ≈ 10 s), Cypher variable-length paths,
  `shortestPath`, `EXISTS {}` subqueries, `SEARCH … VECTOR INDEX`, read-only connections for readers and
  explicit transactions for the writer.
- **Agents** — an MCP server (6 tools) + `CLAUDE.md` for Claude Code; `watch`, which re-indexes only the
  changed modules of each commit inside one transaction and rolls back on failure.
- **Proof** — we ran the real httpx test suite under coverage.py with per-test contexts and used it as
  independent ground truth: graph traversal reaches **69% recall / 60% precision** finding the tests that
  exercise a function, versus 55% / 27% for vector RAG and 18% / 20% for grep (413 functions).

## Challenges we ran into

- The first call graph lost to vector RAG (38% vs 45% recall). The benchmark showed why: properties, dunder
  methods, attribute types and polymorphism produce no visible call. Adding type inference and Class Hierarchy
  Analysis raised `CALLS` from 1,650 to 2,639 edges and recall to 69%.
- "Hidden coupling" with undirected import paths found nothing: every httpx module reaches every other one
  through `__init__.py`. Directed import chains in both directions made it precise.
- Relate's vector-search pre-filter accepts only equality/range predicates, so tests simply carry no
  embedding.

## Accomplishments that we're proud of

A measured, reproducible improvement against an independent ground truth; a graph file judges can open with
zero setup; and a writer agent whose updates are atomic (a crash mid-sync leaves the graph untouched, tested).

## What we learned

Connected context beats similar context for change impact — and an embedded, single-file graph makes it
cheap enough to ship inside every repository.

## What's next

Index more languages (tree-sitter), run `watch` as a pre-commit/CI hook that comments the blast radius on pull
requests, and learn risk weights from historical bug-fix commits.

## Changes to paste

Ready to copy into the Devpost edit form (field → new text).

**Project name** (54 characters)

```
Blast Radius: measured change impact for coding agents
```

**About the project → "Challenges we ran into"** — append this paragraph:

```
The graph does not always win. On 84 of the 413 benchmark functions a baseline has better recall, and on 60 the graph finds none of the tests: calls that only exist at run time (an injected transport, b"".join(stream) driving __iter__, callbacks from outside the repository) are invisible to a static call graph. For example, ASGITransport.handle_async_request: graph 17% recall vs vector RAG 75%. We measured one repository (httpx) in one language (Python), and hidden coupling is shown by example, not yet by a measured evaluation.
```

**"Try it out" links** — add this link (keep the GitHub link):

```
https://bekdauletbol.github.io/blast-radius/
```

**About the project → "Challenges we ran into"** — append after the previous paragraph:

```
We also ran a small agent pilot (n = 3 tasks, Claude Code with Sonnet, with and without our MCP server, scored against the same coverage ground truth). With the graph the agent used 2-4x fewer tokens and fewer turns, but its test lists were not more accurate, and where the graph is weak it repeated the graph's mistakes (ASGITransport.handle_async_request: 17% recall with the graph vs 100% without). Protocol and raw runs are in bench/agent/.
```

**About the project → "Challenges we ran into"** — the first appended paragraph above ends with "and hidden coupling is shown by example, not yet by a measured evaluation." Replace that last clause with:

```
and hidden coupling was checked against history only on a tiny sample (4 pairs).
```

**About the project → "Accomplishments that we're proud of"** — append:

```
We checked hidden coupling against the future: rebuilding CO_CHANGED only from commits before 2021-10-15 (a 70/30 split of 1,458 commits, fixed in advance), all 4 hidden pairs (co-changed 3+ times, no import path) changed together again afterwards (mean 2.75 co-changes), versus 11 of 19 baseline pairs with no import path (mean 1.11). It points the right way, but n = 4 is too small to call it proven.
```
