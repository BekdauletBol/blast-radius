"""Writer agent: keeps the Relate graph in sync with new commits, one ACID transaction per sync.

For the commits between the graph's `Repo.head_sha` and the checkout's HEAD it:
  1. re-parses the repository and finds the changed Python modules,
  2. inside ONE transaction: deletes the changed modules' classes/functions (module nodes and their history
     edges stay), re-creates them with fresh CALLS/INHERITS/IMPORTS/OWNS edges (embeddings are reused when a
     function's source is unchanged), adds the new Commit/TOUCHED edges, increments CO_CHANGED counts and
     moves Repo.head_sha forward,
  3. commits - or rolls everything back on any error, so readers never see a half-updated graph,
  4. reports the blast radius of every function the commits added or modified.
Readers (CLI, MCP server) open the file per request and retry while the writer holds the lock.
"""
from __future__ import annotations

import subprocess
import time
from collections import Counter
from itertools import combinations
from pathlib import Path

from .agent import analyze
from .graph import INCLUDE, _hash, connect, run, write_commits, write_owns, write_structure
from .indexer.ast_parser import parse_repo
from .indexer.embed import function_text
from .indexer.git_history import MAX_FILES_FOR_COCHANGE, Commit, _git, ownership, read_commits


def _new_commits(repo: Path, since: str) -> list[Commit]:
    if not since:
        return []
    head = _git(repo, "rev-parse", "HEAD").strip()
    if head == since:
        return []
    return read_commits(repo, f"{since}..HEAD")


def _cochange_increments(commits: list[Commit], known: set[str]) -> list[dict]:
    pairs: Counter = Counter()
    last: dict = {}
    for c in commits:
        files = sorted(f for f in c.files if f in known)
        if 2 <= len(files) <= MAX_FILES_FOR_COCHANGE:
            for a, b in combinations(files, 2):
                pairs[(a, b)] += 1
                last[(a, b)] = max(last.get((a, b), ""), c.authored_at)
    return [{"a": a, "b": b, "n": n, "at": last[(a, b)]} for (a, b), n in pairs.items()]


def sync(db_path: Path, repo: Path, log=print) -> dict | None:
    db = connect(db_path, read_only=True)
    try:
        repo_row = (run(db, "MATCH (r:Repo) RETURN r.head_sha AS sha, r.include AS include")
                    or [{"sha": "", "include": None}])[0]
        head, include = repo_row["sha"], repo_row["include"] or INCLUDE
        stored = {r["id"]: (r["h"], r["path"]) for r in
                  run(db, "MATCH (f:Function) RETURN f.id AS id, f.source_hash AS h, f.path AS path")}
    finally:
        db.close()

    commits = _new_commits(repo, head)
    if not commits:
        return None
    t0 = time.time()
    g = parse_repo(repo, include)
    touched = {p for c in commits for p in c.files if any(p.startswith(i + "/") for i in include)}
    changed = {p for p in touched if p in g.modules}
    removed = {p for p in touched if p not in g.modules and p.endswith(".py")}

    new_fns = {f.id: _hash(function_text(f)) for f in g.functions.values() if f.module in changed}
    added = sorted(set(new_fns) - set(stored))
    modified = sorted(fid for fid, h in new_fns.items() if fid in stored and stored[fid][0] != h)
    deleted = sorted(fid for fid, (_, path) in stored.items() if path in changed | removed and fid not in new_fns)
    own = ownership(repo, [f for f in g.functions.values() if f.module in changed])

    db = connect(db_path)
    try:
        reuse = {r["id"]: (r["h"], list(r["e"].values)) for r in run(
            db, "MATCH (f:Function) WHERE f.path IN $paths AND f.embedding IS NOT NULL "
                "RETURN f.id AS id, f.source_hash AS h, f.embedding AS e", {"paths": sorted(changed)})}
        db.autocommit = False  # ---------------- one transaction from here to commit()
        try:
            db.execute("MATCH (m:Module) WHERE m.id IN $ids "
                       "OPTIONAL MATCH (m)-[:DEFINES|HAS_METHOD*1..2]->(s) DETACH DELETE s",
                       {"ids": sorted(changed | removed)})
            db.execute("MATCH (m:Module)-[r:IMPORTS]->() WHERE m.id IN $ids DELETE r", {"ids": sorted(changed)})
            db.execute("MATCH (m:Module) WHERE m.id IN $ids DETACH DELETE m", {"ids": sorted(removed)})
            write_structure(db, g, changed, reuse=reuse)
            db.execute("MATCH (r:Repo), (m:Module) WHERE m.id IN $ids MERGE (r)-[:CONTAINS]->(m)",
                       {"ids": sorted(changed)})
            write_owns(db, own, [fid for fid in new_fns])
            write_commits(db, commits, set(g.modules))
            db.execute("UNWIND $rows AS r MATCH (a:Module {id: r.a}), (b:Module {id: r.b}) "
                       "MERGE (a)-[c:CO_CHANGED]->(b) ON CREATE SET c.count = r.n, c.last_at = r.at "
                       "ON MATCH SET c.count = c.count + r.n, c.last_at = r.at",
                       {"rows": _cochange_increments(commits, set(g.modules))})
            db.execute("MATCH (r:Repo) SET r.head_sha = $sha", {"sha": _git(repo, "rev-parse", "HEAD").strip()})
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.autocommit = True
    finally:
        db.close()

    summary = {"commits": [f"{c.sha[:10]} {c.subject}" for c in reversed(commits)],
               "modules_reindexed": sorted(changed), "modules_removed": sorted(removed),
               "functions_added": added, "functions_modified": modified, "functions_deleted": deleted,
               "seconds": round(time.time() - t0, 2)}
    summary["impact"] = []
    for fid in (added + modified)[:5]:
        r = analyze(fid, db_path)
        summary["impact"].append({
            "function": fid, "risk": r["risk"], "callers": len(r["impacted"]), "tests": len(r["tests"]),
            "test_files": sorted({t["path"] for t in r["tests"]})[:6],
            "hidden_coupling": [h["path"] for h in r["hidden_coupling"]],
            "reviewers": [x["author"] for x in r["reviewers"]],
        })
    return summary


def follow(db_path: Path, repo: Path, once: bool = False, interval: float = 2.0, log=print) -> None:
    log(f"[bold]watching[/] {repo} → {db_path}  (one transaction per sync)")
    while True:
        s = sync(db_path, repo, log)
        if s:
            log(f"[green]synced {len(s['commits'])} commit(s) in {s['seconds']}s[/]: " + "; ".join(s["commits"]))
            log(f"  re-indexed {s['modules_reindexed']}  +{len(s['functions_added'])} "
                f"~{len(s['functions_modified'])} -{len(s['functions_deleted'])} functions")
            for i in s["impact"]:
                log(f"  [bold]{i['function']}[/] risk {i['risk']['level']} {i['risk']['score']} · "
                    f"{i['callers']} callers · {i['tests']} tests {i['test_files']} · "
                    f"hidden coupling {i['hidden_coupling'] or '—'} · ask {', '.join(i['reviewers'][:2]) or '—'}")
        elif once:
            log("graph already at HEAD")
        if once:
            return
        time.sleep(interval)
