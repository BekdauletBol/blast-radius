"""Hidden coupling, checked against history (README "Why a graph").

Rule fixed before looking at results: the cut-off T splits the commit history 70% / 30% by commit count.
CO_CHANGED is rebuilt only from commits before T (same rules as the indexer: .py files, commits touching
2..30 known modules). "Hidden" pairs = non-test modules with >= 3 co-changes before T and no directed IMPORTS path
of 1..4 hops in either direction (the same definition as queries.HIDDEN_COUPLING; IMPORTS from data/httpx.rl).
After T we count how often each pair changed together, and compare with a baseline of all other non-test module
pairs with no import path (both modules changed at least once before T).

    .venv/bin/python bench/coupling.py      # needs the httpx clone in .cache/httpx (created by `demo-watch`/`bench`)
"""
import itertools, json, pathlib, statistics, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from blast_radius.graph import connect, ensure_checkout, run  # noqa: E402
from blast_radius.indexer.git_history import MAX_FILES_FOR_COCHANGE, read_commits  # noqa: E402

MIN_COUNT, MAX_HOPS, SPLIT = 3, 4, 0.7


def reach(adj: dict, src: str) -> set:
    seen, frontier = set(), {src}
    for _ in range(MAX_HOPS):
        frontier = {n for f in frontier for n in adj.get(f, ())} - seen - {src}
        seen |= frontier
    return seen


def summary(pairs: list, co_after: dict, touched_after: dict) -> dict:
    co = [co_after.get(p, 0) for p in pairs]
    rate = [co_after.get(p, 0) / max(1, min(touched_after.get(p[0], 0), touched_after.get(p[1], 0))) for p in pairs]
    return {"pairs": len(pairs), "changed_together_after_T": sum(c > 0 for c in co),
            "share_changed_together": round(sum(c > 0 for c in co) / len(pairs), 3) if pairs else None,
            "mean_co_changes_after_T": round(statistics.mean(co), 2) if co else None,
            "mean_co_change_rate": round(statistics.mean(rate), 3) if rate else None}


def main() -> None:
    repo = ensure_checkout()
    db = connect(ROOT / "data" / "httpx.rl", read_only=True)
    modules = {r["p"] for r in run(db, "MATCH (m:Module) WHERE m.is_test = false RETURN m.path AS p")}
    adj = {}
    for r in run(db, "MATCH (a:Module)-[:IMPORTS]->(b:Module) RETURN a.path AS a, b.path AS b"):
        adj.setdefault(r["a"], set()).add(r["b"])
    connected = {m: reach(adj, m) for m in modules}

    commits = sorted(read_commits(repo, "0.28.1"), key=lambda c: c.authored_at)
    cut = int(len(commits) * SPLIT)
    T = commits[cut].authored_at
    before, after = commits[:cut], commits[cut:]

    def files(c):
        f = sorted(x for x in c.files if x in modules)
        return f if 2 <= len(f) <= MAX_FILES_FOR_COCHANGE else [], sorted(x for x in c.files if x in modules)

    co_before, existed = {}, set()
    for c in before:
        pf, allf = files(c); existed |= set(allf)
        for p in itertools.combinations(pf, 2):
            co_before[p] = co_before.get(p, 0) + 1
    co_after, touched_after = {}, {}
    for c in after:
        pf, allf = files(c)
        for m in allf:
            touched_after[m] = touched_after.get(m, 0) + 1
        for p in itertools.combinations(pf, 2):
            co_after[p] = co_after.get(p, 0) + 1

    no_import = [p for p in itertools.combinations(sorted(existed), 2)
                 if p[1] not in connected[p[0]] and p[0] not in connected[p[1]]]
    hidden = [p for p in no_import if co_before.get(p, 0) >= MIN_COUNT]
    baseline = [p for p in no_import if co_before.get(p, 0) < MIN_COUNT]
    imported_cochange = [p for p in itertools.combinations(sorted(existed), 2)
                         if co_before.get(p, 0) >= MIN_COUNT and p not in set(no_import)]
    res = {
        "cutoff_T": T, "rule": f"T splits {len(commits)} commits {int(SPLIT*100)}/{100-int(SPLIT*100)} by count",
        "commits_before_T": len(before), "commits_after_T": len(after), "min_cochange_before_T": MIN_COUNT,
        "hidden_pairs": summary(hidden, co_after, touched_after),
        "baseline_no_import_pairs": summary(baseline, co_after, touched_after),
        "reference_imported_cochange_pairs": summary(imported_cochange, co_after, touched_after),
        "hidden_pair_details": sorted(({"a": a, "b": b, "co_before": co_before[(a, b)], "co_after": co_after.get((a, b), 0)}
                                       for a, b in hidden), key=lambda x: -x["co_before"]),
    }
    out = ROOT / "bench" / "coupling_results.json"
    out.write_text(json.dumps(res, indent=2))
    print(json.dumps({k: v for k, v in res.items() if k != "hidden_pair_details"}, indent=2))
    for d in res["hidden_pair_details"][:12]:
        print(d)


if __name__ == "__main__":
    main()
