"""Score the agent pilot runs (bench/agent/runs/*.json) exactly as PROTOCOL.md defines."""
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from blast_radius.graph import connect, run  # noqa: E402
from bench.agent.run_pilot import FUNCTIONS  # noqa: E402

GOLD = json.loads((ROOT / "bench" / "ground_truth.json").read_text())


def all_tests() -> dict:
    db = connect(ROOT / "data" / "httpx.rl", read_only=True)
    rows = run(db, "MATCH (f:Function {kind: 'test'}) RETURN f.id AS id, f.path AS path")
    by_file = {}
    for r in rows:
        by_file.setdefault(r["path"], set()).add(r["id"])
    return by_file


def parse_tests(text: str, by_file: dict) -> set:
    m = re.findall(r"```tests\s*\n(.*?)```", text, re.S)
    if not m:
        return set()
    out = set()
    for line in m[-1].splitlines():
        line = line.strip().strip("`").split()[0] if line.strip() else ""
        if not line:
            continue
        path, _, rest = line.partition("::")
        path = path.lstrip("./")
        if not rest:
            out |= by_file.get(path, set())
            continue
        name = re.sub(r"\[.*\]$", "", rest.split("::")[-1])
        out.add(path[:-3].replace("/", ".") + "." + name)
    return out


def main() -> None:
    by_file = all_tests()
    rows = []
    for task, fn in FUNCTIONS.items():
        gold = set(GOLD[fn])
        for cond in ("baseline", "graph"):
            p = ROOT / "bench" / "agent" / "runs" / f"{task}_{cond}.json"
            if not p.exists():
                continue
            d = json.loads(p.read_text())
            text = d.get("result", "") or ""
            pred = parse_tests(text, by_file)
            hit = len(pred & gold)
            u = d.get("usage", {})
            tokens = sum(u.get(k, 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
            rows.append({
                "task": task, "condition": cond, "gold": len(gold), "predicted": len(pred), "correct": hit,
                "recall": round(hit / len(gold), 3) if gold else None,
                "precision": round(hit / len(pred), 3) if pred else 0.0,
                "hidden_coupling_mentioned": ("wsgi.py" in text) if task.startswith("t2") else None,
                "tokens_total": tokens, "output_tokens": u.get("output_tokens"), "turns": d.get("num_turns"),
                "seconds": round((d.get("duration_ms") or 0) / 1000, 1), "cost_usd": d.get("total_cost_usd"),
                "model": ",".join(d.get("modelUsage", {}) or []), "status": d.get("subtype", d.get("error", "?")[:80]),
            })
    (ROOT / "bench" / "agent" / "results.json").write_text(json.dumps(rows, indent=2))
    hdr = ["task", "condition", "gold", "predicted", "correct", "recall", "precision", "hidden_coupling_mentioned", "tokens_total", "turns", "seconds", "status"]
    print(" | ".join(hdr))
    for r in rows:
        print(" | ".join(str(r[h]) for h in hdr))


if __name__ == "__main__":
    main()
