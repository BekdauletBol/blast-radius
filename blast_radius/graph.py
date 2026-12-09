"""Relate storage: connection, schema, bulk loads and the transactional incremental update."""
from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import relate

from .indexer.ast_parser import CodeGraph, parse_repo
from .indexer.embed import DIMENSIONS, embed_documents, function_text
from .indexer.git_history import Commit, History, _git, read_history

def project_root() -> Path:
    """Repo checkout when installed editable / run from source; otherwise the current directory."""
    env = os.environ.get("BR_HOME")
    if env:
        return Path(env).resolve()
    src = Path(__file__).resolve().parent.parent
    return src if (src / "pyproject.toml").exists() else Path.cwd()


ROOT = project_root()
DEMO_REPO_URL = "https://github.com/encode/httpx"
DEMO_REV = "0.28.1"


def ensure_checkout(url: str = DEMO_REPO_URL, rev: str = DEMO_REV) -> Path:
    """Clone `url` into .cache/ (once) and check out `rev`. The committed graph was built from httpx 0.28.1."""
    import subprocess

    dest = ROOT / ".cache" / url.rstrip("/").split("/")[-1]
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", url, str(dest)], check=True)
    subprocess.run(["git", "-C", str(dest), "checkout", "-q", rev], check=True)
    return dest
DEFAULT_DB = Path(os.environ.get("BR_DB", ROOT / "data" / "httpx.rl"))
INCLUDE = ["httpx", "tests"]  # the demo repository; other repositories are auto-detected
NOT_CODE = {"docs", "doc", "examples", "scripts", "build", "dist", "benchmarks", "site"}


def detect_include(root: Path) -> list[str]:
    """Top-level Python packages (src/ layout too) plus the test folder."""
    dirs = [p for p in [*root.iterdir(), *((root / "src").iterdir() if (root / "src").is_dir() else [])]
            if p.is_dir() and (p / "__init__.py").exists() and p.name not in NOT_CODE and not p.name.startswith(".")]
    include = sorted(p.relative_to(root).as_posix() for p in dirs if p.name not in ("tests", "test"))
    include += [t for t in ("tests", "test") if (root / t).is_dir()]
    return include
BATCH = 500


class GraphNotFound(FileNotFoundError):
    """The .rl file to read does not exist - almost always: the command ran outside the repository folder."""


def connect(path: Path | str = DEFAULT_DB, read_only: bool = False, retries: int = 20):
    """Open the single-file store. A writer holds an exclusive lock on a .rl file, so retry briefly."""
    if read_only and not Path(path).exists():
        raise GraphNotFound(
            f"Graph file not found: {path}\n"
            "Fix: run the command from the blast-radius folder (the graph ships as data/httpx.rl), "
            "or point at a graph with --db <file.rl> or the BR_DB environment variable. "
            "To build a new one: python -m blast_radius index")
    for attempt in range(retries):
        try:
            return relate.connect(str(path), read_only=read_only)
        except relate.Error as e:
            if "locked" not in str(e) or attempt == retries - 1:
                raise
            time.sleep(0.25)


def run(db, query: str, params: dict | None = None) -> list[dict]:
    return db.execute(query, params or {}).fetchall()


def _batched(db, query: str, rows: list[dict]) -> None:
    for i in range(0, len(rows), BATCH):
        db.execute(query, {"rows": rows[i:i + BATCH]})


SCHEMA = [
    "CREATE INDEX module_id IF NOT EXISTS FOR (n:Module) ON (n.id)",
    "CREATE INDEX class_id IF NOT EXISTS FOR (n:Class) ON (n.id)",
    "CREATE INDEX function_id IF NOT EXISTS FOR (n:Function) ON (n.id)",
    "CREATE INDEX commit_sha IF NOT EXISTS FOR (n:Commit) ON (n.sha)",
    "CREATE INDEX author_name IF NOT EXISTS FOR (n:Author) ON (n.name)",
    "CREATE VECTOR INDEX fn_embedding IF NOT EXISTS FOR (f:Function) ON (f.embedding) WITH [f.kind] "
    f"OPTIONS {{indexConfig: {{`vector.dimensions`: {DIMENSIONS}, `vector.similarity_function`: 'cosine'}}}}",
]


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


# ------------------------------------------------------------------ row builders (shared by full + incremental)
def module_rows(g: CodeGraph, mids) -> list[dict]:
    return [{"id": m.id, "path": m.id, "dotted": m.dotted, "loc": m.loc, "is_test": m.is_test}
            for m in (g.modules[i] for i in mids)]


def class_rows(g: CodeGraph, mids) -> list[dict]:
    return [{"id": c.id, "name": c.name, "module": c.module, "lineno": c.lineno}
            for c in g.classes.values() if c.module in mids]


def function_rows(g: CodeGraph, mids, reuse: dict[str, tuple[str, list]] | None = None, log=None) -> list[dict]:
    """Rows for every function in `mids`; embeddings are reused when the source hash is unchanged.

    Tests get no embedding: natural-language search targets product code, tests are reached by traversal.
    """
    reuse = reuse or {}
    fns = [f for f in g.functions.values() if f.module in mids]
    rows, to_embed = [], []
    for f in fns:
        text = function_text(f)
        h = _hash(text)
        row = {"id": f.id, "name": f.name, "kind": f.kind, "path": f.module, "class_id": f.class_id,
               "signature": f.signature, "doc": f.doc, "snippet": f.source, "lineno": f.lineno,
               "end_lineno": f.end_lineno, "loc": f.end_lineno - f.lineno + 1,
               "is_public": f.id in g.public, "source_hash": h, "embedding": None}
        old = reuse.get(f.id)
        if f.kind == "test":
            pass
        elif old and old[0] == h and old[1]:
            row["embedding"] = old[1]
        else:
            to_embed.append((row, text))
        rows.append(row)
    if to_embed:
        for (row, _), vec in zip(to_embed, embed_documents([t for _, t in to_embed], log)):
            row["embedding"] = vec
    return rows


def structure_edge_rows(g: CodeGraph, mids) -> dict[str, list[dict]]:
    fids = {f.id for f in g.functions.values() if f.module in mids}
    return {
        "defines": [{"m": f.module, "s": f.id} for f in g.functions.values() if f.module in mids and not f.class_id]
                   + [{"m": c.module, "s": c.id} for c in g.classes.values() if c.module in mids],
        "has_method": [{"c": f.class_id, "f": f.id} for f in g.functions.values() if f.module in mids and f.class_id],
        # either side inside the changed modules (re-created nodes lose both directions)
        "inherits": [{"a": c.id, "b": b} for c in g.classes.values() for b in c.bases
                     if c.module in mids or g.classes[b].module in mids],
        "imports": [{"a": m, "b": t} for m in mids for t in sorted(g.modules[m].imports)],
        # Any call edge with at least one endpoint inside the changed modules.
        "calls": [{"a": a, "b": b, **p} for (a, b), p in g.calls.items() if a in fids or b in fids],
    }


def owns_rows(ownership: dict[str, Counter], fids) -> list[dict]:
    rows = []
    for fid in fids:
        counter = ownership.get(fid) or Counter()
        total = sum(counter.values()) or 1
        rows += [{"a": a, "f": fid, "lines": n, "share": round(n / total, 3)} for a, n in counter.items()]
    return rows


# ------------------------------------------------------------------ writes
def write_structure(db, g: CodeGraph, mids: set[str], reuse=None, log=None) -> None:
    fn_rows = function_rows(g, mids, reuse, log)  # embed first: no write lock held while the model runs
    # MERGE keeps an existing module node, and with it its history edges (TOUCHED, CO_CHANGED, incoming IMPORTS)
    _batched(db, "UNWIND $rows AS r MERGE (m:Module {id: r.id}) SET m += r", module_rows(g, mids))
    _batched(db, "UNWIND $rows AS r CREATE (c:Class) SET c = r", class_rows(g, mids))
    plain = [{k: v for k, v in r.items() if k != "embedding"} for r in fn_rows]
    _batched(db, "UNWIND $rows AS r CREATE (f:Function) SET f = r", plain)
    _batched(db, "UNWIND $rows AS r MATCH (f:Function {id: r.id}) "
                 "SET f.embedding = vector(r.embedding, %d, FLOAT32)" % DIMENSIONS,
             [{"id": r["id"], "embedding": r["embedding"]} for r in fn_rows if r["embedding"]])
    e = structure_edge_rows(g, mids)
    _batched(db, "UNWIND $rows AS r MATCH (m:Module {id: r.m}) MATCH (s {id: r.s}) "
                 "WHERE s:Class OR s:Function CREATE (m)-[:DEFINES]->(s)", e["defines"])
    _batched(db, "UNWIND $rows AS r MATCH (c:Class {id: r.c}), (f:Function {id: r.f}) "
                 "CREATE (c)-[:HAS_METHOD]->(f)", e["has_method"])
    _batched(db, "UNWIND $rows AS r MATCH (a:Class {id: r.a}), (b:Class {id: r.b}) "
                 "MERGE (a)-[:INHERITS]->(b)", e["inherits"])
    _batched(db, "UNWIND $rows AS r MATCH (a:Module {id: r.a}), (b:Module {id: r.b}) "
                 "MERGE (a)-[:IMPORTS]->(b)", e["imports"])
    _batched(db, "UNWIND $rows AS r MATCH (a:Function {id: r.a}), (b:Function {id: r.b}) "
                 "MERGE (a)-[c:CALLS]->(b) SET c.line = r.line, c.resolution = r.resolution", e["calls"])


def write_commits(db, commits: list[Commit], known: set[str]) -> None:
    authors = Counter(c.author for c in commits)
    _batched(db, "UNWIND $rows AS r MERGE (a:Author {name: r.name}) "
                 "ON CREATE SET a.commits = r.n ON MATCH SET a.commits = a.commits + r.n",
             [{"name": a, "n": n} for a, n in authors.items()])
    _batched(db, "UNWIND $rows AS r MERGE (c:Commit {sha: r.sha}) "
                 "SET c.subject = r.subject, c.authored_at = r.at, c.files_changed = r.n "
                 "WITH c, r MATCH (a:Author {name: r.author}) MERGE (a)-[:AUTHORED]->(c)",
             [{"sha": c.sha, "subject": c.subject, "at": c.authored_at, "n": len(c.files), "author": c.author}
              for c in commits])
    _batched(db, "UNWIND $rows AS r MATCH (c:Commit {sha: r.sha}), (m:Module {id: r.path}) "
                 "MERGE (c)-[t:TOUCHED]->(m) SET t.added = r.add, t.removed = r.rem",
             [{"sha": c.sha, "path": p, "add": a, "rem": r}
              for c in commits for p, (a, r) in c.files.items() if p in known])


def write_cochange(db, pairs: dict[tuple[str, str], dict]) -> None:
    _batched(db, "UNWIND $rows AS r MATCH (a:Module {id: r.a}), (b:Module {id: r.b}) "
                 "MERGE (a)-[c:CO_CHANGED]->(b) SET c.count = r.count, c.last_at = r.last_at",
             [{"a": a, "b": b, **v} for (a, b), v in pairs.items()])


def write_owns(db, ownership, fids) -> None:
    rows = owns_rows(ownership, fids)
    _batched(db, "UNWIND $rows AS r MERGE (a:Author {name: r.a}) ON CREATE SET a.commits = 0", rows)
    _batched(db, "UNWIND $rows AS r MATCH (a:Author {name: r.a}), (f:Function {id: r.f}) "
                 "MERGE (a)-[o:OWNS]->(f) SET o.lines = r.lines, o.share = r.share", rows)


# ------------------------------------------------------------------ full build
def build(repo_root: Path, db_path: Path, repo_url: str, rev: str = "HEAD", log=print,
          include: list[str] | None = None) -> dict:
    t0 = time.time()
    include = include or (INCLUDE if (repo_root / "httpx").is_dir() else detect_include(repo_root))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    g = parse_repo(repo_root, include)
    log(f"parsed {include}: {len(g.modules)} modules, {len(g.functions)} functions, {len(g.calls)} calls")
    h: History = read_history(repo_root, set(g.modules), list(g.functions.values()), rev)
    log(f"read {len(h.commits)} commits, {len(h.cochange)} co-change pairs")
    head = _git(repo_root, "rev-parse", rev).strip()
    db = connect(db_path)
    try:
        for stmt in SCHEMA:
            db.execute(stmt)
        db.execute("CREATE (:Repo {name: $name, url: $url, head_sha: $head, indexed_at: $at, include: $include})",
                   {"name": repo_root.name, "url": repo_url, "head": head, "include": include,
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        mids = set(g.modules)
        cache = _load_embed_cache()
        write_structure(db, g, mids, reuse=cache, log=log)
        _save_embed_cache(db)
        db.execute("MATCH (r:Repo), (m:Module) CREATE (r)-[:CONTAINS]->(m)")
        log(f"wrote structure + embeddings ({time.time() - t0:.0f}s)")
        write_commits(db, h.commits, mids)
        log(f"wrote commits ({time.time() - t0:.0f}s)")
        write_cochange(db, h.cochange)
        write_owns(db, h.ownership, list(g.functions))
        log(f"wrote co-change + ownership ({time.time() - t0:.0f}s)")
        stats = graph_stats(db)
    finally:
        db.close()
    stats["seconds"] = round(time.time() - t0, 1)
    return stats


EMBED_CACHE = ROOT / ".cache" / "embeddings.json"


def _load_embed_cache() -> dict[str, tuple[str, list]]:
    if not EMBED_CACHE.exists():
        return {}
    return {k: tuple(v) for k, v in json.loads(EMBED_CACHE.read_text()).items()}


def _save_embed_cache(db) -> None:
    rows = run(db, "MATCH (f:Function) WHERE f.embedding IS NOT NULL "
                   "RETURN f.id AS id, f.source_hash AS h, f.embedding AS e")
    cache = {k: list(v) for k, v in _load_embed_cache().items()}  # merge: never drop another repo's vectors
    cache.update({r["id"]: [r["h"], list(r["e"].values)] for r in rows})
    EMBED_CACHE.parent.mkdir(parents=True, exist_ok=True)
    EMBED_CACHE.write_text(json.dumps(cache))


def graph_stats(db) -> dict:
    nodes = {r["label"]: r["n"] for r in run(db, "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n")}
    rels = {r["type"]: r["n"] for r in run(db, "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n")}
    return {"nodes": nodes, "relationships": rels}
