"""Every Cypher query the agent, CLI, MCP server and benchmark use. Single source of truth."""
from __future__ import annotations

from .graph import run

# Q0 — natural language -> functions (vector search only; also the "plain RAG" baseline).
# Tests carry no embedding, so the index only holds product code.
FIND_CODE = """
MATCH (f:Function)
SEARCH f IN (VECTOR INDEX fn_embedding FOR $vec LIMIT $k) SCORE AS score
RETURN f.id AS id, f.path AS path, f.lineno AS lineno, f.signature AS signature, f.doc AS doc, score
ORDER BY score DESC
"""

RESOLVE_TARGET = """
MATCH (f:Function)
WHERE f.id = $q OR f.id ENDS WITH ('.' + $q)
RETURN f.id AS id, f.kind AS kind
ORDER BY size(f.id) LIMIT 10
"""

# Q1 — transitive callers (blast radius), shortest chain per caller as evidence
IMPACT = """
MATCH p = (caller:Function)-[:CALLS*1..%d]->(t:Function {id: $target})
WHERE caller.kind <> 'test' AND NOT caller.path STARTS WITH 'tests/'
WITH caller, min(length(p)) AS hops, collect(p) AS paths
WITH caller, hops, [x IN paths WHERE length(x) = hops][0] AS p
RETURN caller.id AS id, caller.path AS path, caller.is_public AS is_public, hops,
       [n IN nodes(p) | n.id] AS chain
ORDER BY hops, id
"""

# Q2 — tests that reach the target through the call graph
TESTS = """
MATCH p = (t:Function {kind: 'test'})-[:CALLS*1..%d]->(f:Function {id: $target})
WITH t, min(length(p)) AS hops, collect(p) AS paths
WITH t, hops, [x IN paths WHERE length(x) = hops][0] AS p
RETURN t.id AS id, t.path AS path, hops, [n IN nodes(p) | n.id] AS chain
ORDER BY hops, id
"""

# Q3 — modules that keep changing with the target's module although neither depends on the other
# (no directed import chain either way): sibling implementations, config/version pairs, protocol twins.
HIDDEN_COUPLING = """
MATCH (m:Module)-[:DEFINES|HAS_METHOD*1..2]->(:Function {id: $target})
MATCH (m)-[c:CO_CHANGED]-(other:Module)
WHERE c.count >= $min_count AND other.is_test = false
  AND NOT EXISTS { MATCH (m)-[:IMPORTS*1..4]->(other) }
  AND NOT EXISTS { MATCH (other)-[:IMPORTS*1..4]->(m) }
OPTIONAL MATCH (cm:Commit)-[:TOUCHED]->(m), (cm)-[:TOUCHED]->(other)
WITH other, c, cm ORDER BY cm.authored_at DESC
RETURN other.path AS path, c.count AS together, c.last_at AS last_at,
       collect(cm.subject)[0..3] AS example_commits
ORDER BY together DESC LIMIT 8
"""

# Same, but including import-linked partners (used to score history in the benchmark)
COCHANGE_PARTNERS = """
MATCH (m:Module)-[:DEFINES|HAS_METHOD*1..2]->(:Function {id: $target})
MATCH (m)-[c:CO_CHANGED]-(other:Module)
WHERE c.count >= $min_count
RETURN other.path AS path, c.count AS together ORDER BY together DESC
"""

# Q4 — reviewers: who owns the code inside the blast radius (target counts double)
REVIEWERS = """
MATCH p = (f:Function)-[:CALLS*0..%d]->(:Function {id: $target})
WHERE f.kind <> 'test' AND NOT f.path STARTS WITH 'tests/'
WITH DISTINCT f, min(length(p)) AS hops
MATCH (a:Author)-[o:OWNS]->(f)
WITH a, f, o.share * (CASE hops WHEN 0 THEN 2.0 ELSE 1.0 / hops END) AS w
RETURN a.name AS author, count(DISTINCT f) AS functions, round(sum(w), 2) AS weight
ORDER BY weight DESC LIMIT $k
"""

# Q5 — public API entry points that end up executing the target
PUBLIC_EXPOSURE = """
MATCH p = (api:Function {is_public: true})-[:CALLS*0..%d]->(:Function {id: $target})
WITH api, min(length(p)) AS hops
RETURN api.id AS id, hops ORDER BY hops, id
"""

TARGET_INFO = """
MATCH (f:Function {id: $target})
OPTIONAL MATCH (a:Author)-[o:OWNS]->(f)
WITH f, a, o ORDER BY o.share DESC
RETURN f.id AS id, f.kind AS kind, f.path AS path, f.lineno AS lineno, f.signature AS signature,
       f.doc AS doc, f.snippet AS snippet, f.is_public AS is_public,
       collect({author: a.name, share: o.share})[0..3] AS owners
"""

RECENT_COMMITS = """
MATCH (m:Module)-[:DEFINES|HAS_METHOD*1..2]->(:Function {id: $target})
MATCH (a:Author)-[:AUTHORED]->(c:Commit)-[:TOUCHED]->(m)
RETURN c.sha AS sha, c.subject AS subject, c.authored_at AS at, a.name AS author
ORDER BY at DESC LIMIT $k
"""


# "Why a graph": four questions that are one Cypher pattern each here and a multi-step script (or impossible)
# with grep, embeddings or a relational join. `python -m blast_radius explore` runs them on data/httpx.rl.
SHOWCASE = [
    {
        "name": "chain-to-public-api",
        "question": "Which public httpx functions end up calling the private BaseClient._merge_cookies, and how?",
        "cypher": """MATCH p = (api:Function {is_public: true})-[:CALLS*1..4]->(:Function {id: $target})
WHERE api.path = 'httpx/_api.py'
RETURN [n IN nodes(p) | n.name] AS chain, length(p) AS hops
ORDER BY hops, chain[0] LIMIT 4""",
        "params": {"target": "httpx._client.BaseClient._merge_cookies"},
    },
    {
        "name": "test-to-function",
        "question": "Why does tests/test_api.py::test_get exercise _merge_cookies? (no test mentions that name)",
        "cypher": """MATCH (t:Function {id: 'tests.test_api.test_get'}), (f:Function {id: $target})
MATCH p = shortestPath((t)-[:CALLS*..8]->(f))
RETURN [n IN nodes(p) | n.name] AS chain, length(p) AS hops""",
        "params": {"target": "httpx._client.BaseClient._merge_cookies"},
    },
    {
        "name": "hidden-coupling",
        "question": "Which modules keep changing together although neither imports the other?",
        "cypher": """MATCH (a:Module)-[c:CO_CHANGED]-(b:Module)
WHERE c.count >= 5 AND a.path < b.path AND a.is_test = false AND b.is_test = false
  AND NOT EXISTS { MATCH (a)-[:IMPORTS*1..4]->(b) }
  AND NOT EXISTS { MATCH (b)-[:IMPORTS*1..4]->(a) }
RETURN a.path AS module, b.path AS partner, c.count AS commits_together
ORDER BY commits_together DESC""",
        "params": {},
    },
    {
        "name": "vector-plus-traversal",
        "question": "Natural language in, blast radius out - vector search and traversal in ONE query",
        "cypher": """MATCH (f:Function)
SEARCH f IN (VECTOR INDEX fn_embedding FOR $question LIMIT 3) SCORE AS score
MATCH (caller:Function)-[:CALLS*1..4]->(f)
WITH f, score, count(DISTINCT caller) AS transitive_callers
RETURN f.id AS entry_point, round(score, 3) AS score, transitive_callers
ORDER BY score DESC""",
        "params": {"question": "decode gzip compressed response body"},
        "embed": "question",  # this parameter is embedded locally (bge-small) before the query runs
    },
]


def find_code(db, vec: list[float], k: int = 5) -> list[dict]:
    return run(db, FIND_CODE, {"vec": vec, "k": k})


def resolve_target(db, q: str) -> list[dict]:
    return run(db, RESOLVE_TARGET, {"q": q})


def impact(db, target: str, depth: int = 4) -> list[dict]:
    return run(db, IMPACT % depth, {"target": target})


def tests_for(db, target: str, depth: int = 6) -> list[dict]:
    return run(db, TESTS % depth, {"target": target})


def hidden_coupling(db, target: str, min_count: int = 3) -> list[dict]:
    return run(db, HIDDEN_COUPLING, {"target": target, "min_count": min_count})


def cochange_partners(db, target: str, min_count: int = 3) -> list[dict]:
    return run(db, COCHANGE_PARTNERS, {"target": target, "min_count": min_count})


def reviewers(db, target: str, depth: int = 3, k: int = 3) -> list[dict]:
    return run(db, REVIEWERS % depth, {"target": target, "k": k})


def public_exposure(db, target: str, depth: int = 5) -> list[dict]:
    return run(db, PUBLIC_EXPOSURE % depth, {"target": target})


def target_info(db, target: str) -> dict | None:
    rows = run(db, TARGET_INFO, {"target": target})
    return rows[0] if rows else None


def recent_commits(db, target: str, k: int = 5) -> list[dict]:
    return run(db, RECENT_COMMITS, {"target": target, "k": k})
