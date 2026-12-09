# Demo video script — 90 seconds

Format: screen recording, 1920×1080, terminal font ≥ 18 pt, dark theme. Voice-over in English (lines below).
The rules allow 1–2 minutes, so 90 s leaves margin. Record each scene separately and cut; pre-run every
command once so the embedding model is cached and nothing downloads on camera.

**Prep (off camera)**

```bash
cd blast-radius
.venv/bin/python -m blast_radius impact "decode gzip compressed response body" > /dev/null   # warm model cache
.venv/bin/python -m blast_radius demo-watch > /dev/null                                     # clone httpx once
export COLUMNS=140; clear
```

In Claude Code: open this folder, approve the `blast-radius` MCP server, start a fresh conversation.

---

| Time | Screen | Voice-over |
|---|---|---|
| **0:00–0:12** · Pain | Title card “Blast Radius — change-impact memory for coding agents”, then the line `def _merge_cookies(...)` in `httpx/_client.py` | “Your coding agent can read the function it's changing. It can't see what depends on it: callers four hops away, the tests that cover it, the file that always changes with it. Grep and embeddings find code that *looks* similar — not code that's *connected*.” |
| **0:12–0:24** · The graph file | `ls -lh data/` → `python -m blast_radius stats` (table of labels/counts) | “Blast Radius puts httpx's call graph, 1,458 commits and git-blame ownership into one Relate graph — a single 7-megabyte file committed to the repo. No server, no setup.” |
| **0:24–0:44** · Connected answer | `python -m blast_radius impact "BaseClient._merge_cookies"` — pause on the tree (`… → Client.get → … → _merge_cookies`), the tests table, then the Provenance panel | “Ask about a private helper: 29 functions call it, reaching the public `httpx.get` four hops away — here's every chain. Here are the tests to run, each with evidence. And the provenance panel shows exactly which Cypher queries, nodes and relationships produced the answer.” |
| **0:44–1:04** · Agent uses it | Claude Code: type *“I want to change how ASGITransport builds the ASGI scope. What will this affect?”* → tool call `blast_radius` visible → answer highlights `tests/test_asgi.py` and **`_transports/wsgi.py` (changed together 12×)** | “Now the real agent. Claude Code calls the graph through MCP before editing. Look at this: `asgi.py` and `wsgi.py` changed together in twelve commits, yet neither imports the other. RAG can't see that, static analysis can't see that — the history in the graph can.” |
| **1:04–1:16** · Graph stays current | `python -m blast_radius demo-watch` — highlight `functions_added: _build_scope`, `seconds: ~3`, the new `-[:CALLS]->` edge | “When code changes, a writer agent updates the graph in one ACID transaction — only the changed module, history kept, rolled back on failure — and immediately reports the blast radius of the new code.” |
| **1:16–1:30** · Proof + close | `python -m blast_radius bench` table (grep 18% · vector RAG 55% · graph 69% recall; precision 60%) → end card with repo URL and `relate` logo text | “Against real test coverage of 413 functions, graph traversal finds the tests that matter with 69% recall and 60% precision — beating vector RAG and grep. Blast Radius: context, connected. Clone it and open the graph file.” |

**Cut list / tips**

- Keep each command's output on screen ≥ 2 s; zoom (screen-studio / OBS crop) on the hidden-coupling row and
  the bench table.
- If Claude Code's answer is long, speed-ramp the generation (×4) but show the `blast_radius` tool call at
  normal speed.
- Upload as unlisted YouTube or Vimeo; paste the link into Devpost and the README.
