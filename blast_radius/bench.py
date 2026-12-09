"""Benchmark: "which tests must I run if I change function X?"

Ground truth is independent of the graph: per-test line coverage of the real httpx test suite
(coverage.py, dynamic_context = test_function). A test is relevant to X if it executed X's body.

Three retrievers answer the same question for every product function that some test executes:
  grep   - tests whose source mentions X's name (what an agent without memory does)
  vector - plain RAG: tests most similar to X's code by embedding (same result size as the graph)
  graph  - Relate traversal: tests reaching X through CALLS*1..6
"""
from __future__ import annotations

import json
import re
import statistics
from pathlib import Path

from . import queries as Q
from .graph import DEFAULT_DB, INCLUDE, ROOT, connect, ensure_checkout
from .indexer.ast_parser import parse_repo
from .indexer.embed import embed_documents, function_text

BENCH = ROOT / "bench"
GROUND_TRUTH = BENCH / "ground_truth.json"
TEST_EMB = ROOT / ".cache" / "test_embeddings.json"


def build_ground_truth(repo: Path, coverage_db: Path) -> dict[str, list[str]]:
    from coverage import CoverageData

    data = CoverageData(basename=str(coverage_db))
    data.read()
    g = parse_repo(repo, INCLUDE)
    by_file: dict[str, dict[int, list[str]]] = {}
    for f in data.measured_files():
        rel = Path(f).resolve().relative_to(repo.resolve()).as_posix()
        by_file[rel] = data.contexts_by_lineno(f)
    gt: dict[str, list[str]] = {}
    for fn in g.functions.values():
        if fn.kind == "test" or fn.module.startswith("tests/"):
            continue
        lines = by_file.get(fn.module, {})
        tests = set()
        for ln in range(fn.lineno + 1, fn.end_lineno + 1):  # body only: `def` lines run at import time
            tests.update(c for c in lines.get(ln, []) if c)
        # coverage names methods "module.Class.test_x"; keep only ids the parser knows as tests
        tests = {t for t in tests if t in g.functions and g.functions[t].kind == "test"}
        if tests:
            gt[fn.id] = sorted(tests)
    return gt


def _test_embeddings(g) -> dict[str, list[float]]:
    cache = json.loads(TEST_EMB.read_text()) if TEST_EMB.exists() else {}
    tests = [f for f in g.functions.values() if f.kind == "test"]
    missing = [f for f in tests if f.id not in cache]
    if missing:
        for f, v in zip(missing, embed_documents([function_text(f) for f in missing])):
            cache[f.id] = v
        TEST_EMB.parent.mkdir(parents=True, exist_ok=True)
        TEST_EMB.write_text(json.dumps(cache))
    return cache


def _prf(pred: set, gold: set) -> tuple[float, float]:
    hit = len(pred & gold)
    return hit / len(gold), (hit / len(pred) if pred else 0.0)


def run_bench(db_path: Path = DEFAULT_DB, k: int = 10, console=None, repo: Path | None = None) -> dict:
    import numpy as np

    repo = repo or ensure_checkout()
    gt = json.loads(GROUND_TRUTH.read_text())
    g = parse_repo(repo, INCLUDE)
    tests = {f.id: f for f in g.functions.values() if f.kind == "test"}
    test_src = {tid: f.source for tid, f in tests.items()}
    emb = _test_embeddings(g)
    tids = sorted(emb)
    mat = np.array([emb[t] for t in tids], dtype=np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)

    db = connect(db_path, read_only=True)
    try:
        stored = {r["id"]: r["e"].values for r in Q.run(
            db, "MATCH (f:Function) WHERE f.embedding IS NOT NULL RETURN f.id AS id, f.embedding AS e")}
        per = []
        for fid, gold_list in sorted(gt.items()):
            if fid not in stored:
                continue
            gold = set(gold_list)
            graph = {r["id"] for r in Q.tests_for(db, fid)}
            name = fid.split(".")[-1]
            pattern = re.compile(rf"\b{re.escape(name)}\b")
            grep = {t for t, src in test_src.items() if pattern.search(src)} if not name.startswith("__") else set()
            n = max(len(graph), k)
            q = np.array(stored[fid], dtype=np.float32)
            sims = mat @ (q / np.linalg.norm(q))
            vector = {tids[i] for i in np.argsort(-sims)[:n]}
            per.append({"function": fid, "gold": len(gold),
                        **{f"{m}_{s}": v for m, p in (("grep", grep), ("vector", vector), ("graph", graph))
                           for s, v in zip(("recall", "precision"), _prf(p, gold))},
                        "graph_found_only": len((graph & gold) - grep - vector)})
    finally:
        db.close()

    mean = lambda key: round(statistics.mean(r[key] for r in per), 3)  # noqa: E731
    summary = {
        "functions_evaluated": len(per),
        "ground_truth": "per-test line coverage of the httpx 0.28.1 test suite (coverage.py dynamic contexts)",
        **{f"{m}_{s}": mean(f"{m}_{s}") for m in ("grep", "vector", "graph") for s in ("recall", "precision")},
        "functions_where_graph_has_best_recall": sum(
            r["graph_recall"] >= max(r["grep_recall"], r["vector_recall"]) for r in per),
        "relevant_tests_found_only_by_graph": sum(r["graph_found_only"] for r in per),
    }
    BENCH.mkdir(exist_ok=True)
    (BENCH / "results.json").write_text(json.dumps({"summary": summary, "per_function": per}, indent=1))
    if console:
        from rich.table import Table

        t = Table(title=f"Which tests cover function X?  ({len(per)} httpx functions, ground truth = coverage)")
        t.add_column("retriever"); t.add_column("recall", justify="right"); t.add_column("precision", justify="right")
        for m, label in (("grep", "grep for the name"), ("vector", "vector RAG (same #results)"),
                         ("graph", "Relate graph traversal")):
            t.add_row(label, f"{summary[m + '_recall']:.0%}", f"{summary[m + '_precision']:.0%}")
        console.print(t)
        console.print(f"graph has the best recall on {summary['functions_where_graph_has_best_recall']}/{len(per)} "
                      f"functions; {summary['relevant_tests_found_only_by_graph']} relevant (function, test) pairs "
                      f"were found by the graph and by neither baseline.")
    return summary
