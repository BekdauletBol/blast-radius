"""Run the agent pilot defined in PROTOCOL.md: 3 tasks x 2 conditions, raw JSON to bench/agent/runs/."""
import json, os, pathlib, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
HTTPX = ROOT / ".cache" / "httpx"
RUNS = ROOT / "bench" / "agent" / "runs"
FUNCTIONS = {
    "t1_merge_cookies": "httpx._client.BaseClient._merge_cookies",
    "t2_asgi_handle_async_request": "httpx._transports.asgi.ASGITransport.handle_async_request",
    "t3_gzip_decode": "httpx._decoders.GZipDecoder.decode",
}
PROMPT = (ROOT / "bench" / "agent" / "prompt.txt").read_text()
MCP_TOOLS = ["mcp__blast-radius__" + t for t in
             ("blast_radius", "find_code", "tests_for", "hidden_coupling", "read_cypher", "graph_overview")]


def run(task: str, condition: str) -> None:
    out = RUNS / f"{task}_{condition}.json"
    if out.exists():
        print("skip", out.name); return
    prompt = PROMPT.replace("{function}", FUNCTIONS[task])
    cmd = ["claude", "-p", prompt, "--model", "sonnet", "--output-format", "json", "--max-turns", "25",
           "--no-session-persistence", "--setting-sources", "", "--strict-mcp-config",
           "--tools", "Read,Grep,Glob", "--allowedTools", "Read", "Grep", "Glob"]
    if condition == "graph":
        cfg = {"mcpServers": {"blast-radius": {"command": str(ROOT / ".venv" / "bin" / "python"),
                                                "args": ["-m", "blast_radius", "mcp", "--db", str(ROOT / "data" / "httpx.rl")],
                                                "cwd": str(ROOT)}}}
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False); json.dump(cfg, f); f.close()
        cmd[cmd.index("--allowedTools") + 1:cmd.index("--allowedTools") + 1] = MCP_TOOLS
        cmd += ["--mcp-config", f.name]
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    print("run", task, condition, flush=True)
    p = subprocess.run(cmd, cwd=HTTPX, env=env, capture_output=True, text=True, timeout=1800)
    out.write_text(p.stdout if p.stdout.strip() else json.dumps({"error": p.stderr}))


if __name__ == "__main__":
    RUNS.mkdir(parents=True, exist_ok=True)
    for task in FUNCTIONS:
        for condition in ("baseline", "graph"):
            run(task, condition)
