# Agent pilot protocol: Claude Code with and without the Blast Radius graph

Fixed **before** any run (committed before `bench/agent/runs/` has any output). Pilot only: 3 tasks × 2 conditions = 6 runs.

## Question

Does giving a real coding agent the Blast Radius MCP server change how well it finds the tests that a change must
run, and whether it notices hidden coupling, and at what cost in tokens, turns and time?

## Task wording (identical in both conditions; `{function}` is replaced)

Verbatim from [`prompt.txt`](prompt.txt):

````
You are working in the httpx repository (version 0.28.1). I am about to change the function `{function}`.
Before I edit it, tell me which tests I must run to check the change, and which other source files might need
the same change. Do not edit any files and do not run any commands.

End your answer with exactly two fenced blocks:
```tests
one pytest test per line, as path::test_function (or just a path to mean every test in that file)
```
```files
one source file path per line (may be empty)
```
````

## Functions (chosen before running, to span strong / weak / small cases for the graph)

| # | `{function}` | Ground truth (tests that execute it) | Why it is in the pilot |
|---|---|---|---|
| 1 | `httpx._client.BaseClient._merge_cookies` | 194 | graph strong in the retriever benchmark (95% recall) |
| 2 | `httpx._transports.asgi.ASGITransport.handle_async_request` | 12 | graph weak in the benchmark (17%); has hidden coupling (`_transports/wsgi.py`, 12 commits) |
| 3 | `httpx._decoders.GZipDecoder.decode` | 6 | small target |

## Conditions (otherwise identical)

Common to both: `claude -p --model sonnet --output-format json --max-turns 25 --no-session-persistence
--setting-sources "" --strict-mcp-config`, working directory = clean checkout of httpx `0.28.1`
(`.cache/httpx`), built-in tools limited to `Read,Grep,Glob` (`--tools`), `--allowedTools` for those tools.
`--setting-sources ""` and `--strict-mcp-config` keep user settings, plugins and other MCP servers out of both
conditions.

- **graph**: additionally `--mcp-config` with only the `blast-radius` MCP server (`python -m blast_radius mcp`,
  graph `data/httpx.rl`) and its 6 tools allowed.
- **baseline**: no MCP server.

The model is `sonnet` (the CLI alias; the exact model id is recorded from the JSON output).

## Metrics (fixed in advance)

- **Test recall / precision** against the coverage ground truth `bench/ground_truth.json` (the same ground truth
  as the retriever benchmark). Parsing: the ```` ```tests ```` block; `path::name` → `path.as.module.name`
  (parametrization `[...]` and class names dropped); a bare file path expands to every test function in that
  file (test functions = `Function {kind:'test'}` nodes in `data/httpx.rl`, which cover all 539 test functions).
  If the block is missing, recall = precision = 0.
- **Hidden coupling mentioned**: task 2 only — does the answer (whole text) mention `wsgi.py`? Tasks 1 and 3 have
  no hidden coupling in the graph → n/a.
- **Cost**: total tokens (input + cache creation + cache read + output), output tokens, `num_turns`,
  `duration_ms`, `total_cost_usd`, as reported by `--output-format json`.

Raw outputs are saved unedited to `bench/agent/runs/<task>_<condition>.json`; scores are computed by
`bench/agent/score.py` from those files only.

## Reading the result

n = 3 per condition. This is a pilot to decide whether a larger run (10 tasks × 2 conditions) is worth its
tokens, not evidence by itself. Any result is reported as is.
