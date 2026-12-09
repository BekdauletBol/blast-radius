# Brief for an AI agent: submit "Blast Radius" to the Relate by Neo4j Hackathon on Devpost

You are filling in the Devpost submission form for the project **Blast Radius**. Everything you need is in this
file. The project code is already on GitHub. Your job is only to **fill in the Devpost form and attach links and
images**. Do not change any code.

## 0. Ground rules (read first)

- **Signing in is the person's job.** If Devpost asks for a login, stop and ask the person to sign in. Never type
  passwords and never create accounts yourself.
- **Before pressing the final "Submit" button**, show the person a summary of every field and get a clear "yes".
  "Save draft" can be pressed without asking.
- If the form has a question that is not covered here, answer it only from the facts in this file. If the facts
  are not enough, ask the person. Never make up numbers.
- Deadline: **Friday, December 11, 2026, 6:00 PM Pacific time** (= Saturday, Dec 12, 02:00 UTC).
- Hackathon page: https://relate.devpost.com/ (rules: https://relate.devpost.com/rules)

## 1. What to fill in, and where

| Form field (Devpost) | What to enter | Why |
|---|---|---|
| Project name | `Blast Radius` | — |
| Elevator pitch / Tagline (≤ 200 characters) | `Change-impact memory for coding agents: call graph + git history + ownership in one Relate file, so an agent knows who calls a function, which tests to run and what else must change.` (182 characters) | Shown on the project card |
| Thumbnail / cover image (3:2) | `media/gallery/cover_3x2.png` | Devpost card image, 3:2 ratio |
| Image gallery | the 5 images from section 3, in order | Judges look at these before the video |
| Video demo link | **YouTube link from the person** (see section 2) | Required. Devpost only accepts YouTube/Vimeo/Youku links |
| "Try it out" links / Code repository | `https://github.com/BekdauletBol/blast-radius` | Required: public repository with README |
| Built with (tags) | `relate-db`, `python`, `cypher`, `mcp`, `claude-code`, `fastembed`, `git`, `coverage.py`, `typer`, `rich` | Technology tags |
| About the project (story, Markdown) | the full text of section 4 | Main description |
| Hackathon-specific questions, if any | answers from section 5 | — |

## 2. Video

- File: `media/blast_radius_demo.mp4` (1:43, 1080p) + subtitles `media/blast_radius_demo.srt`.
- The **person** uploads it to YouTube themselves and gives you the link (Public or Unlisted; it must open without
  a login).
- Paste the link into the "Video demo link" field. Check that Devpost shows a video preview.
- If you have no link yet, ask the person for it. Do not upload the video to YouTube yourself.

## 3. Gallery images (in this order)

Local paths are relative to the repository root. If you cannot read local files, download them from the GitHub
link and upload them to Devpost.

| # | File | Caption for Devpost |
|---|---|---|
| 1 | `media/gallery/01.png` · https://raw.githubusercontent.com/BekdauletBol/blast-radius/main/media/gallery/01.png | Blast Radius: context, connected. One Relate graph file, MCP for Claude Code, no API keys |
| 2 | `media/gallery/02.png` · https://raw.githubusercontent.com/BekdauletBol/blast-radius/main/media/gallery/02.png | Change-impact report: 29 transitive callers of a private helper, up to the public httpx.get API 4 hops away |
| 3 | `media/gallery/03.png` · https://raw.githubusercontent.com/BekdauletBol/blast-radius/main/media/gallery/03.png | Claude Code queries the graph over MCP and finds hidden coupling: asgi.py and wsgi.py changed together 12 times with no import |
| 4 | `media/gallery/04.png` · https://raw.githubusercontent.com/BekdauletBol/blast-radius/main/media/gallery/04.png | Benchmark against real test coverage of 413 functions: graph 69% recall / 60% precision vs vector RAG 55% / 27% vs grep 18% / 20% |
| 5 | `media/gallery/05.png` · https://raw.githubusercontent.com/BekdauletBol/blast-radius/main/media/gallery/05.png | The call graph around _merge_cookies, hop by hop |

Cover (3:2): `media/gallery/cover_3x2.png` · https://raw.githubusercontent.com/BekdauletBol/blast-radius/main/media/gallery/cover_3x2.png

## 4. "About the project" text (paste as-is; Devpost supports Markdown)

## Inspiration

Coding agents are great at reading the function they are asked to change and bad at knowing what depends on
it. Their context comes from grep and embeddings — both find code that *looks like* the target, not code
*connected* to it. The real context of a change lives in relationships: transitive callers, the tests that
exercise it, files that historically change with it, and the people who own it.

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

## 5. Facts for any extra questions

- **Relate storage mode:** single file — `data/httpx.rl` (7 MB) is committed to the repository and opened with `relate.connect("data/httpx.rl")` (`relate-db` 1.6.0). Not in-memory.
- **Why that mode:** zero setup for judges; one file shared by the CLI, the MCP server and the writer agent; readers open it read-only, and the writer updates it in one ACID transaction.
- **What the graph models:** httpx 0.28.1 — 1,037 functions, 95 classes, 60 modules, 1,458 commits, 230 authors; relationships CALLS 2,639, OWNS 2,084, TOUCHED 1,879, AUTHORED 1,458, CO_CHANGED 809, DEFINES 751, HAS_METHOD 381, IMPORTS 122, INHERITS 61, CONTAINS 60; 384-d embeddings with a vector index on Function.
- **AI / agents:** Claude Code uses the graph through an MCP server (6 tools: blast_radius, find_code, tests_for, hidden_coupling, read_cypher, graph_overview); a writer agent (`watch`) updates the graph per commit inside one transaction; an optional Claude Tool Runner agent (`ask`).
- **How to run:** `git clone https://github.com/BekdauletBol/blast-radius && cd blast-radius && python3 -m venv .venv && .venv/bin/pip install . && .venv/bin/python -m blast_radius impact "BaseClient._merge_cookies"` — no API keys needed.
- **Team:** solo project. **New work** made during the hackathon period.
- **License:** Apache-2.0. Indexed code: encode/httpx (BSD-3-Clause).

## 6. Final check before "Submit"

- [ ] All fields from section 1 are filled in; the video plays on the project page.
- [ ] The GitHub link opens the public repository (its README shows the sections One-line pitch, Use case, How it uses Relate, Setup and run, Where the data lives).
- [ ] The person has seen the summary and said "yes".
- [ ] After pressing Submit, the project status says **Submitted** (not Draft). Send the person the Devpost project link.
