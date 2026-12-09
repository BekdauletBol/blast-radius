"""Blast Radius agent.

Layer 1 - `analyze()`: deterministic change-risk report built only from Relate queries (no API key needed).
Layer 2 - `ask()`: a Claude agent (Messages API Tool Runner) that explores the same graph through tools,
          deciding itself which traversals to run. Every tool call is traced for transparency.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import queries as Q
from .graph import DEFAULT_DB, connect, run

QUERY_LOG_KEYS = ("name", "rows")


@dataclass
class Trace:
    """What the agent read from the graph: queries, nodes and relationships used as evidence."""
    queries: list[dict] = field(default_factory=list)
    nodes: set[str] = field(default_factory=set)
    rels: dict[str, set] = field(default_factory=dict)

    def q(self, name: str, rows: list[dict]) -> list[dict]:
        self.queries.append({"name": name, "rows": len(rows)})
        return rows

    def chain(self, ids: list[str], rel: str = "CALLS") -> None:
        self.nodes.update(ids)
        edges = self.rels.setdefault(rel, set())
        edges.update(zip(ids, ids[1:]))

    def edge(self, rel: str, a: str, b: str) -> None:
        self.nodes.update((a, b))
        self.rels.setdefault(rel, set()).add((a, b))

    def summary(self) -> dict:
        return {"queries": self.queries, "nodes_used": len(self.nodes),
                "relationships_used": {k: len(v) for k, v in sorted(self.rels.items())}}


def _risk(impacted, tests, hidden, public) -> dict:
    factors = {
        "blast_radius": min(35, round(6 * math.sqrt(len(impacted)), 1)),
        "public_exposure": min(25, round(5 * math.sqrt(len(public)), 1)),
        "hidden_coupling": min(20, round(sum(h["together"] for h in hidden) / 3, 1)),
        "test_gap": 20 if not tests else 10 if len(tests) < 3 else 0,
    }
    score = round(sum(factors.values()))
    level = "HIGH" if score >= 60 else "MEDIUM" if score >= 30 else "LOW"
    return {"score": score, "level": level, "factors": factors}


def locate(db, query: str, trace: Trace, k: int = 5) -> tuple[str | None, list[dict], str]:
    """Symbol name -> exact match; anything else -> vector search over function embeddings."""
    hits = trace.q("resolve_target", Q.resolve_target(db, query.strip()))
    if hits:
        return hits[0]["id"], hits, "symbol"
    from .indexer.embed import embed_query

    cands = trace.q("find_code (vector)", Q.find_code(db, embed_query(query), k))
    return (cands[0]["id"] if cands else None), cands, "vector"


def looks_like_symbol(query: str) -> bool:
    q = query.strip()
    return bool(q) and " " not in q and all(part.isidentifier() for part in q.split("."))


def resolve_id(db, target: str) -> tuple[str | None, list[str]]:
    """Exact id or short name ("Response.json") -> full function id. Unknown name -> None + nearest names
    by meaning (vector index), so every caller can answer "did you mean …?" instead of an empty list."""
    hits = Q.resolve_target(db, target.strip())
    if hits:
        return hits[0]["id"], [h["id"] for h in hits[1:5]]
    from .indexer.embed import embed_query

    words = target.replace(".", " ").replace("_", " ")
    return None, [r["id"] for r in Q.find_code(db, embed_query(words), 5)]


def not_found(target: str, suggestions: list[str]) -> dict:
    return {"error": f"No function named {target!r} in the graph.", "did_you_mean": suggestions,
            "fix": "Retry with one of did_you_mean (full ids work everywhere), or call blast_radius / find_code "
                   "with a natural-language description."}


def analyze(query: str, db_path: Path = DEFAULT_DB, depth: int = 4) -> dict:
    trace = Trace()
    db = connect(db_path, read_only=True)
    try:
        target, candidates, how = locate(db, query, trace)
        if target is None:
            return {"error": f"nothing in the graph matches {query!r}. Fix: check the --db file "
                             "(python -m blast_radius stats) or describe the code in plain words."}
        info = Q.target_info(db, target)
        impacted = trace.q("impact (CALLS*1..%d)" % depth, Q.impact(db, target, depth))
        tests = trace.q("tests_for (shortestPath)", Q.tests_for(db, target))
        hidden = trace.q("hidden_coupling (CO_CHANGED, no IMPORTS)", Q.hidden_coupling(db, target))
        reviewers = trace.q("reviewers (OWNS)", Q.reviewers(db, target))
        public = trace.q("public_exposure", Q.public_exposure(db, target))
        commits = trace.q("recent_commits (TOUCHED)", Q.recent_commits(db, target))
    finally:
        db.close()

    trace.nodes.add(target)
    for row in impacted + tests:
        trace.chain(row["chain"])
    module = info["path"]
    for h in hidden:
        trace.edge("CO_CHANGED", module, h["path"])
    for r in reviewers:
        trace.edge("OWNS", r["author"], target)
    for c in commits:
        trace.edge("TOUCHED", c["sha"][:10], module)

    return {
        "query": query, "matched_by": how, "candidates": candidates[:5], "target": info,
        "impacted": impacted, "tests": tests, "hidden_coupling": hidden, "reviewers": reviewers,
        "public_api": public, "recent_commits": commits,
        "risk": _risk(impacted, tests, hidden, public), "provenance": trace.summary(),
    }


# ---------------------------------------------------------------------------------------------- LLM agent
MODEL = "claude-opus-5-5"
SYSTEM = """You are Blast Radius, a code-review agent for the Python repository indexed in a Relate graph.
The graph holds Function/Class/Module nodes with CALLS, IMPORTS, INHERITS, DEFINES, HAS_METHOD edges,
Commit/Author nodes with AUTHORED and TOUCHED edges, (Module)-[:CO_CHANGED {count}]-(Module) built from
git history, and (Author)-[:OWNS {share}]->(Function) built from git blame.

Answer the developer's question using the tools. Ground every claim in tool results: name the functions,
call chains, tests, co-changing modules and people the graph returned. Prefer `blast_radius` for any
"what happens if I change X" question; use `read_cypher` only for questions the other tools cannot answer.
Finish with a short, concrete checklist (tests to run, files to inspect, who to ask for review)."""


def compact(r: dict, top: int = 25) -> dict:
    """Report sized for an LLM context: full counts, the closest `top` items of every list."""
    if "error" in r:
        return r
    out = {k: v for k, v in r.items() if k not in ("candidates",)}
    out["target"] = {k: v for k, v in r["target"].items() if k != "snippet"}
    for key in ("impacted", "tests", "public_api"):
        out[f"{key}_total"] = len(r[key])
        out[key] = r[key][:top]
    out["test_files"] = sorted({t["path"] for t in r["tests"]})
    return out


def make_tools(db_path: Path, on_call: Callable[[str, dict, str], None]):
    from anthropic import beta_tool

    def _call(name: str, args: dict, fn) -> str:
        try:
            out = fn()
        except Exception as e:  # surface graph errors to the model instead of crashing the loop
            out = {"error": f"{type(e).__name__}: {e}"}
        text = json.dumps(out, default=str)
        if len(text) > 40000:  # never hand the model truncated (invalid) JSON
            if isinstance(out, list):
                text = json.dumps({"rows": out[:20], "total_rows": len(out), "note": "truncated to 20 rows"},
                                  default=str)
            else:
                text = json.dumps({"error": "result too large; narrow the query"})
        on_call(name, args, text)
        return text

    @beta_tool
    def find_code(description: str, k: int = 5) -> str:
        """Find functions in the repository whose meaning matches a natural-language description
        (vector search over function embeddings). Returns qualified ids with similarity scores.

        Args:
            description: What the code does, e.g. "follow HTTP redirects".
            k: Number of results (1-10).
        """
        def go():
            from .indexer.embed import embed_query
            db = connect(db_path, read_only=True)
            try:
                return Q.find_code(db, embed_query(description), max(1, min(k, 10)))
            finally:
                db.close()
        return _call("find_code", {"description": description, "k": k}, go)

    @beta_tool
    def blast_radius(target: str) -> str:
        """Full change-impact report for one function: transitive callers (with call chains), tests that
        reach it, modules that historically co-change with it but have no import path to it, suggested
        reviewers (git blame ownership), public API entry points, recent commits and a risk score.

        Args:
            target: A function id like "httpx._models.Response.raise_for_status", a short name like
                "Response.raise_for_status", or a description (resolved with vector search).
        """
        def go():
            return compact(analyze(target, db_path))
        return _call("blast_radius", {"target": target}, go)

    @beta_tool
    def read_cypher(statement: str) -> str:
        """Run a read-only Cypher query against the Relate graph and return up to 50 rows. Use for
        questions the other tools cannot answer (e.g. history of a module, authors of a class).

        Args:
            statement: A single read-only Cypher statement (MATCH ... RETURN ...). Writes are rejected.
        """
        def go():
            db = connect(db_path, read_only=True)
            try:
                return run(db, statement)[:50]
            finally:
                db.close()
        return _call("read_cypher", {"statement": statement}, go)

    return [find_code, blast_radius, read_cypher]


def ask(question: str, db_path: Path = DEFAULT_DB, on_call=lambda *a: None, effort: str = "medium") -> str:
    import anthropic

    client = anthropic.Anthropic()
    runner = client.beta.messages.tool_runner(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        thinking={"type": "adaptive"},
        output_config={"effort": effort},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        tools=make_tools(db_path, on_call),
        messages=[{"role": "user", "content": question}],
    )
    final = None
    for message in runner:
        final = message
    if final is None:
        return ""
    if final.stop_reason == "refusal":
        return "The model declined this request."
    return "\n".join(b.text for b in final.content if b.type == "text").strip()
