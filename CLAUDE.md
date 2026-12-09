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
