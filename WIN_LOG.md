# WIN_LOG: Blast Radius → Relate by Neo4j Hackathon

## Summary (2026-12-10)

**Code and README are done and merged into `main` (CI green on Python 3.10–3.13 and macOS).**

**One step remains, and only the owner can do it: Devpost.** The edit page requires a login, and I do not log in (brief rule 4). Two ways to finish it:
1. The owner signs in to Devpost in the Claude browser pane, and I paste the fields; or
2. The owner pastes them by hand from [`docs/DEVPOST.md`](docs/DEVPOST.md). Only two fields change:
   - **Tagline:** "Graph memory for coding agents: before an edit, find the right tests (69% recall vs 55% for vector RAG, measured on real coverage) and files that change together with no import." (177 chars)
   - **About:** insert the new "Measured, not claimed" section (benchmark table + the `_merge_cookies` before/after) right after "Inspiration". Everything else in About stays the same.
   - The gallery order and captions need no change: no number moved after re-measurement.

**Video:** the owner handles it (the owner's instruction on 2026-12-09). If the link is still missing near the deadline, add it on Devpost (must be 1–2 min).

**Ready for the owner to press Submit**, after the two Devpost fields above are updated.

### What changed (`main`, commits 257b715 → 48b08bf)
- **Errors that say how to fix them.**
  - A missing graph file (command run outside the repo) now prints one line with the fix (`cd`, `--db`, `BR_DB`).
  - Bad Cypher prints Relate's message plus the schema.
  - A misspelled function says "No function is named …; showing the closest match by meaning".
- **MCP tools.**
  - `tests_for` and `hidden_coupling` now accept short names. An unknown name returns `did_you_mean`, taken from the vector index.
  - `read_cypher` returns Relate's error to the agent instead of failing.
- **New `explore` command.** It runs the four "Why a graph" Cypher queries on `data/httpx.rl` and shows query + result. This is the "explore it yourself" path judges are asked to take.
- **Tests: 5 → 17.** New smoke tests cover the committed graph (counts, `_merge_cookies` 29 callers / 186 tests, asgi↔wsgi 12, typo → suggestion, all four showcase queries). One test starts the real MCP server over stdio and calls all 6 tools.
- **GitHub Actions CI and badge.** CI runs the README quickstart character for character, then `explore`, then pytest, on Ubuntu 3.10/3.11/3.12/3.13 and macOS 3.13.
- **README.**
  - First screen: CI badge, the measured headline, the benchmark table, a before/after for `_merge_cookies`, the picture (`media/gallery/02.png`) and a 3-line quickstart.
  - A clear user statement.
  - A new **Why a graph (and why Relate)** section with 4 queries and their real outputs.
  - A **Relate features** table in the hackathon's own words.
  - **Explore the graph yourself**, and **Reproduce the benchmark** (one command, about 2 min).
  - Template headings unchanged.
- **Docs.** `docs/DEVPOST.md` leads with the benchmark. `CLAUDE.md` mentions short names and `explore`.

### Every number, and where it came from (all identical in README, `docs/DEVPOST.md`, gallery captions and `CLAUDE.md`)
- **Benchmark (`bench`, re-run 2026-12-10):** 69%/60% graph, 55%/27% vector, 18%/20% grep; 413 functions; 329/413 best recall; 9,731 graph-only pairs.
- **`_merge_cookies` (`bench/results.json`):**
  - 194 gold tests.
  - grep recall 0.
  - vector: 186 returned, 102 relevant.
  - graph: 186 returned, 185 relevant.
- **`impact`:** 29 callers; `httpx.get` is 4 hops away; reviewers Tom Christie, Kar Petrosyan, Felix Hildén.
- **`explore`:**
  - The output of all 4 queries is quoted in the README.
  - GZipDecoder.decode score 0.883, 173 transitive callers.
- **Timings:**
  - `impact`: 0.6 s, measured 3×.
  - `bench`: 1 min 48 s (cold).
  - `demo-watch`: 3.4 s.
  - pytest: 17 passed in about 8 s.
  - Clean clone → first result: 69 s on Python 3.10.
- **Historical (not re-measurable, unchanged):** the early call graph scored "38% vs 45%" in the Challenges section of Devpost.

### "After" score (same method as the "before" score)
| Criterion | Before | After | Why |
|---|---|---|---|
| Relate & connected context (30) | 25 | 27 | Queries are now shown with real output and can be re-run with one command; Relate features are named. |
| Functionality (25) | 21 | 23 | The MCP short-name gap and the tracebacks are fixed. 17 tests and CI cover the committed graph and the MCP server. |
| Usefulness (20) | 15 | 17 | The user is named, and the concrete before/after (0 vs 185 of 194 tests) is on the first screen. |
| Docs & reproducibility (15) | 12 | 14 | Picture, quickstart, CI badge, and a benchmark command with its runtime. |
| Creativity (10) | 7 | 8 | The headline now leads with the measured graph-vs-RAG result and hidden coupling. |
| **Total** | **80** | **89** | **+9** |

### Not done (and why)
- **Relate CLI command in "Where the data lives"** was not verified. It needs `curl … relatedb.ai/install.sh | bash`, a remote installer, and I did not run it without the owner's OK. The README now marks the CLI as a separate install. Everything else uses only `pip install .`.
- **Web dashboard (like Midair's):** too large for the freeze window.
- **New same-niche entries** found in the `relate` topic: `nagabhuvanesh/blast-radius` (routes ↔ SQL columns, directory mode) and `jaimejarauta/relate-blast` (lockfile dependencies + MCP). Neither shows a measured comparison against RAG or ground truth, so that stays our clearest edge.

---

## Step 1: judge audit (2026-12-09/10)

### Clean-clone test
I cloned fresh into an empty directory and created a new venv. The README commands were run as written:
`git clone … && python3 -m venv .venv && .venv/bin/pip install . && .venv/bin/python -m blast_radius impact "BaseClient._merge_cookies"`.

| Python | Result | Install → first result |
|---|---|---|
| 3.10 | ✅ exit 0 | 230 s (4 installs in parallel on one machine) |
| 3.11 | ✅ exit 0 with `uv venv` | Homebrew's 3.11 `ensurepip` is broken on this Mac, so `python3.11 -m venv` itself fails. This is a machine problem, not a project problem. |
| 3.12 | ✅ exit 0 | 139 s |
| 3.13 | ✅ exit 0 | 60 s (install alone); `impact` takes ~2 s |

- The only warning was the pip "new release available" notice. No warnings came from the project.

### README and CLAUDE.md commands
| Command | Result |
|---|---|
| `stats` | ✅ 2.4 s; counts identical to brief §3 (see below) |
| `cypher "… OWNS … Client.send"` | ✅ Tom Christie 0.62, Felix Hildén 0.24, … |
| `impact "BaseClient._merge_cookies"` | ✅ 29 callers, 186 tests, reviewers Tom Christie / Kar Petrosyan / Felix Hildén |
| `impact "ASGITransport.handle_async_request"` | ✅ hidden coupling → `httpx/_transports/wsgi.py` (12) |
| `pytest -q tests` | ✅ 5 passed in 8.4 s |
| MCP server (`python -m blast_radius mcp`) | ✅ A real stdio MCP client listed all 6 tools and called each one: `graph_overview`, `blast_radius`, `find_code`, `tests_for`, `hidden_coupling`, `read_cypher`. Each answered in ≤0.8 s. |
| `relate --database data/httpx.rl …` (Relate CLI) | ⚠️ Not verified. The CLI is a separate install (`curl -sSfL https://relatedb.ai/install.sh \| bash`) and is not included in `relate-db`. I did not download or run a remote installer without the owner's OK. The syntax matches the official docs. |

### Graph counts (`stats` on `data/httpx.rl`, 7.1 MB)
- **Nodes:** Function 1,037 · Commit 1,458 · Author 230 · Class 95 · Module 60 · Repo 1.
- **Edges:** CALLS 2,639 · OWNS 2,084 · TOUCHED 1,879 · AUTHORED 1,458 · CO_CHANGED 809 · DEFINES 751 · HAS_METHOD 381 · IMPORTS 122 · INHERITS 61 · CONTAINS 60.
- These are **identical** to brief §3.

### Benchmark re-run (`python -m blast_radius bench`, 1 min 48 s on Apple Silicon, cold embedding cache)
- grep: 18% recall / 20% precision.
- vector RAG: 55% / 27%.
- graph: 69% / 60%.
- Graph has the best recall on 329/413 functions. 9,731 pairs were found only by the graph.
- **Identical** to the README. `bench/results.json` is byte-identical after the re-run.

### Problems a judge could hit
1. Running a command outside the repo folder prints a long Relate traceback (`database not found: /private/tmp/data/httpx.rl`) instead of telling the user to `cd` into the repo or pass `--db`.
2. Invalid Cypher in `cypher` prints a Python traceback.
3. The MCP tools `tests_for` and `hidden_coupling` need the full id. With a short name such as `Response.json` they silently return `[]`. A judge testing in Claude Code would conclude it does not work.
4. There is no CI or badge. The tests run only on a synthetic repo; nothing checks the committed `data/httpx.rl`.
5. The README's first screen has no picture and no 3-line quickstart. The before/after story ("grep finds 0 of 194 tests") is not there.
6. The Relate features used are scattered across the text, not named with the hackathon's own words.

### "Before" score (honest)
| Criterion | Score | Why |
|---|---|---|
| Relate & connected context (30) | 25 | Deep use: variable-length paths, shortestPath, EXISTS subqueries, vector SEARCH + traversal, single file, ACID writer. But the README does not *show* query outputs, and the Relate features are not named. |
| Functionality (25) | 21 | Everything in the README works. The MCP short-name gap and the tracebacks outside the repo dir cost points. |
| Usefulness (20) | 15 | Clear problem. The benefit is shown as averages, not as one concrete story a reviewer can feel. |
| Docs & reproducibility (15) | 12 | Template followed, clean-clone works. Missing: no picture or quickstart above the fold, no CI badge, no bench runtime. |
| Creativity (10) | 7 | Measured graph-vs-RAG against independent ground truth, plus hidden coupling, are genuinely new, but they are not the headline. |
| **Total** | **80** | |

## Step 2: competition (gallery: 337 entries on 2026-12-10)

| Entry | What it does | Relate features | Measured? | Where we are stronger / where they are stronger |
|---|---|---|---|---|
| **Midair** | Catches merge collisions between parallel coding-agent branches (changed signature × new call) before merge; MCP `check_before_edit`, `verify` by real merge + tests, dashboard | Directory mode for concurrent readers + writer, variable-length CALLS paths, MCP | Yes: 87 real psf/requests PRs, 17 blind merges, 23 tests | **Closest rival, same niche.** We are stronger on independent ground-truth recall/precision vs RAG and on vector+graph in one query. They are stronger on the vivid hook (CrowdStrike), multi-agent concurrency shown live, a dashboard, and "try it in one minute" at the top. |
| **PII Trail** | Column-level PII lineage from SQL to exits; leak paths with file:line; PR check; MCP | Directory + JSON snapshot codec, `ALL()` path predicates, Relate CLI, **Relate's own MCP server**, read-only opens | Demo company (2 leaks found) | We are stronger: real-world repo, quantified benchmark. They are stronger: an explicit "Relate capabilities used" list, use of the Relate CLI and the built-in MCP, "tested on 3.10 and 3.13". |
| **Linka** | Chrome extension → on-device Gemini Nano → Relate Wasm (OPFS) knowledge graph → hand to Claude Code via `relate serve --mcp` | Wasm + OPFS, CLI, built-in MCP | Small (2/10 Cypher by LLM, 13/21 judgments) | We are stronger: measured results on real data. They are stronger: browser/Wasm use (creativity), honest small evals. |
| **CiteWeave** | BibTeX/OpenAlex → citation graph, hybrid vector+fulltext RRF, heat-kernel ranking, web UI | Vector + full-text index, embedded Python | 81 tests | We are stronger: usefulness for agents, ground-truth benchmark. They are stronger: a web UI and a test count. |
| **Field Change Impact** | Field → downstream reports impact paths (Node) | In-memory, Cypher paths | 10 assertions, synthetic | We are clearly stronger (real data, persistent store, measured). |
| Pinhole | Not a Relate entry (Arm mobile AI, local CLIP search) | none | yes | Not a competitor. |

**What the strongest show that we do not, and that earns points (added to the plan):**
- A **"Relate capabilities used"** list in the hackathon's own words (Midair, PII Trail). → Section A.
- **"Try it in one minute"** at the very top (Midair). → Section D.
- A **concrete story** instead of averages (Midair's CrowdStrike hook). → Section C, using our own measured `_merge_cookies` case.
- **Test count + CI** (CiteWeave 81, Midair 23). → Section B.
- Skipped: a dashboard/web UI. It is too large for the freeze window, and a judge sees the CLI report in 10 s anyway.

## Decisions
- 2026-12-10: work on branch `win/judge-polish`; merge to `main` only after the clean-clone check.
- 2026-12-10: no Relate CLI install (remote installer; needs the owner's OK). The README keeps the CLI as optional and adds a pure-Python `explore` path that needs nothing extra.
