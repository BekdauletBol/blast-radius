"""MCP server: gives any coding agent (Claude Code, Cursor, Codex…) the Blast Radius graph as tools.

Each tool call opens the single-file Relate store read-only and closes it, so the `watch` writer agent
can update the same file between calls.
"""
from __future__ import annotations

from pathlib import Path

import relate
from mcp.server.mcpserver import MCPServer

from . import queries as Q
from .agent import analyze, compact, not_found, resolve_id
from .graph import DEFAULT_DB, connect, graph_stats, run

INSTRUCTIONS = (
    "Blast Radius is a Relate graph of a Python repository: functions, classes, modules, CALLS/IMPORTS edges, "
    "git commits, co-change history and git-blame ownership. Call `blast_radius` BEFORE editing a function to "
    "learn its transitive callers, the tests to run, modules that historically change with it although "
    "nothing imports them, and who to ask for review."
)


def build_server(db_path: Path = DEFAULT_DB) -> MCPServer:
    server = MCPServer("blast-radius", instructions=INSTRUCTIONS, version="0.1.0")

    def read(fn):
        db = connect(db_path, read_only=True)
        try:
            return fn(db)
        finally:
            db.close()

    @server.tool()
    def blast_radius(target: str, depth: int = 4) -> dict:
        """Change-impact report for one function: transitive callers with call chains, tests that reach it,
        hidden co-change coupling, reviewers, public API exposure, recent commits and a 0-100 risk score.
        `target` is a function id ("httpx._models.Response.json"), a short name ("Response.json") or a
        natural-language description ("parse a URL")."""
        return compact(analyze(target, db_path, max(1, min(depth, 8))))

    @server.tool()
    def find_code(description: str, k: int = 5) -> list[dict]:
        """Vector search: functions whose meaning matches a natural-language description."""
        from .indexer.embed import embed_query

        vec = embed_query(description)
        return read(lambda db: Q.find_code(db, vec, max(1, min(k, 20))))

    def resolved(target: str, fn) -> dict:
        def go(db):
            fid, others = resolve_id(db, target)
            if fid is None:
                return not_found(target, others)
            return {"target": fid, **({"other_matches": others} if others else {}), **fn(db, fid)}
        return read(go)

    @server.tool()
    def tests_for(target: str) -> dict:
        """Tests that reach the function `target` through the call graph, each with its call chain as evidence.
        `target` is a full id ("httpx._models.Response.json") or a short name ("Response.json")."""
        return resolved(target, lambda db, fid: {"tests": Q.tests_for(db, fid)})

    @server.tool()
    def hidden_coupling(target: str, min_count: int = 3) -> dict:
        """Modules that repeatedly changed together with the module of `target` although neither imports the
        other - likely places you must also edit. `target` is a full id or a short name."""
        return resolved(target, lambda db, fid: {"modules": Q.hidden_coupling(db, fid, min_count)})

    @server.tool()
    def read_cypher(statement: str) -> dict:
        """Run a read-only Cypher query on the graph (max 100 rows). Labels: Repo, Module, Class, Function,
        Commit, Author. Relationships: CONTAINS, DEFINES, HAS_METHOD, INHERITS, IMPORTS, CALLS {line,
        resolution}, AUTHORED, TOUCHED {added, removed}, CO_CHANGED {count, last_at}, OWNS {lines, share}."""
        try:
            rows = read(lambda db: run(db, statement))
        except relate.Error as e:  # Relate's message says what is wrong; hand it back so the agent can fix it
            return {"error": f"{type(e).__name__}: {e}", "fix": "Read-only Cypher only; see the schema in this "
                    "tool's description, or call graph_overview."}
        out = [{k: (str(v) if not isinstance(v, (str, int, float, bool, list, dict, type(None))) else v)
                for k, v in row.items()} for row in rows[:100]]
        return {"rows": out, "total_rows": len(rows)}

    @server.tool()
    def graph_overview() -> dict:
        """Node/relationship counts and the indexed repository + commit."""
        def go(db):
            stats = graph_stats(db)
            stats["repo"] = run(db, "MATCH (r:Repo) RETURN r.url AS url, r.head_sha AS head_sha")
            return stats
        return read(go)

    return server


def serve(db_path: Path = DEFAULT_DB) -> None:
    build_server(db_path).run("stdio")
