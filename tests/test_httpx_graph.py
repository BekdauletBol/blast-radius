"""Smoke tests on the committed graph data/httpx.rl: the exact examples the README promises a judge."""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys

import pytest

from blast_radius import queries as Q
from blast_radius.agent import analyze, resolve_id
from blast_radius.graph import DEFAULT_DB, ROOT, GraphNotFound, connect, graph_stats, run

MERGE_COOKIES = "httpx._client.BaseClient._merge_cookies"
ASGI = "httpx._transports.asgi.ASGITransport.handle_async_request"


@pytest.fixture(scope="module")
def db():
    conn = connect(DEFAULT_DB, read_only=True)
    yield conn
    conn.close()


def test_committed_graph_counts(db):
    s = graph_stats(db)
    assert s["nodes"] == {"Repo": 1, "Module": 60, "Class": 95, "Function": 1037, "Author": 230, "Commit": 1458}
    assert s["relationships"]["CALLS"] == 2639 and s["relationships"]["CO_CHANGED"] == 809


def test_impact_merge_cookies(db):
    callers = {r["id"]: r["hops"] for r in Q.impact(db, MERGE_COOKIES)}
    assert len(callers) == 29
    assert callers["httpx._api.get"] == 4  # the public API, four hops away
    assert len(Q.tests_for(db, MERGE_COOKIES)) == 186


def test_hidden_coupling_asgi_wsgi(db):
    hidden = {r["path"]: r["together"] for r in Q.hidden_coupling(db, ASGI)}
    assert hidden["httpx/_transports/wsgi.py"] == 12


def test_short_names_and_typos_resolve(db):
    assert resolve_id(db, "BaseClient._merge_cookies")[0] == MERGE_COOKIES
    fid, suggestions = resolve_id(db, "BaseClient._merge_cookiez")
    assert fid is None and MERGE_COOKIES in suggestions


def test_report_by_short_name():
    r = analyze("BaseClient._merge_cookies")
    assert r["matched_by"] == "symbol" and r["reviewers"][0]["author"] == "Tom Christie"


@pytest.mark.parametrize("example", Q.SHOWCASE, ids=lambda s: s["name"])
def test_readme_showcase_queries(db, example):
    params = dict(example["params"])
    if example.get("embed"):
        from blast_radius.indexer.embed import embed_query
        params[example["embed"]] = embed_query(params[example["embed"]])
    assert run(db, example["cypher"], params)


def test_missing_graph_explains_fix(tmp_path):
    with pytest.raises(GraphNotFound, match="--db"):
        connect(tmp_path / "nope.rl", read_only=True)


def test_mcp_server_exposes_six_working_tools():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    calls = {
        "graph_overview": {},
        "blast_radius": {"target": "BaseClient._merge_cookies"},
        "tests_for": {"target": "BaseClient._merge_cookies"},
        "hidden_coupling": {"target": "ASGITransport.handle_async_request"},
        "read_cypher": {"statement": "MATCH (m:Module) RETURN count(m) AS n"},
        "find_code": {"description": "decode gzip compressed response body", "k": 3},
    }

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "blast_radius", "mcp"], cwd=str(ROOT))
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                assert {t.name for t in (await s.list_tools()).tools} == set(calls)
                out = {}
                for name, args in calls.items():
                    res = await s.call_tool(name, args)
                    assert not res.is_error, name
                    out[name] = res.structured_content or json.loads(res.content[0].text)
                return out

    out = asyncio.run(go())
    assert len(out["tests_for"]["tests"]) == 186
    assert out["hidden_coupling"]["modules"][0]["path"] == "httpx/_transports/wsgi.py"
    assert out["read_cypher"]["rows"] == [{"n": 60}]


def test_cli_quickstart_command():
    p = subprocess.run([sys.executable, "-m", "blast_radius", "impact", "BaseClient._merge_cookies"],
                       capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert p.returncode == 0 and "29 functions transitively call it" in p.stdout
