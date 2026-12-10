# Working on httpx with Blast Radius

The `blast-radius` MCP server (see `.mcp.json`) exposes a Relate graph of the httpx 0.28.1 repository
(`data/httpx.rl`): functions, CALLS edges, tests, git history, co-change and ownership.

Before proposing or making a change to any httpx function:
1. Call `blast_radius` with the function name (or a description of the code) to get its transitive callers,
   the tests to run, hidden co-change coupling and suggested reviewers.
2. If `hidden_coupling` lists modules, inspect them: they historically change together with the target
   even though nothing imports them (e.g. `_transports/asgi.py` ↔ `_transports/wsgi.py`).
3. `tests_for` and `hidden_coupling` accept short names (`Response.json`); an unknown name returns `did_you_mean`.
4. Use `read_cypher` for anything else (history of a module, who wrote a class, …). Ready-made examples:
   `python -m blast_radius explore`.

In your answer, cite the call chains, tests and modules the graph returned.

Known limits of the graph (from `bench/results.json`, 413 functions): it finds the tests with 69% recall / 60%
precision overall, but a baseline beats it on 84 functions and it finds none on 60 — calls made only at run time
(injected transports, `b"".join(stream)` driving `__iter__`) have no CALLS edge. For transport methods such as
`ASGITransport.handle_async_request` (graph recall 17%), also search the tests by name.

An agent pilot (n = 3, `bench/agent/`) found that with this graph an agent spends 2–4× fewer tokens but is not
more accurate, and copies the graph's misses on weak functions — so treat the graph's test list as a starting
point and check it with Grep for transport and protocol methods.

Hidden coupling checked against history (`bench/coupling.py`, cut-off 2021-10-15): all 4 hidden pairs changed
together again after the cut-off (mean 2.75 co-changes) vs 11 of 19 baseline pairs (mean 1.11) — small sample.
