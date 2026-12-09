"""`br` - Blast Radius command line."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import relate
import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree

from .agent import looks_like_symbol
from .graph import DEFAULT_DB, DEMO_REPO_URL as DEFAULT_REPO, DEMO_REV as DEFAULT_REV, ROOT, GraphNotFound, build, \
    connect, ensure_checkout, graph_stats, run

app = typer.Typer(add_completion=False, help="Blast Radius: change-impact memory for coding agents, on Relate.")
console = Console()
LEVEL_STYLE = {"LOW": "green", "MEDIUM": "yellow", "HIGH": "bold red"}


def _short(fid: str) -> str:
    parts = fid.split(".")
    return ".".join(parts[-2:]) if len(parts) > 2 else fid


@app.command()
def index(repo: str = typer.Option(DEFAULT_REPO, help="Git URL of a Python repository."),
          rev: str = typer.Option(DEFAULT_REV, help="Tag/commit to index."),
          db: Path = typer.Option(DEFAULT_DB, help="Output .rl file (single-file Relate store).")):
    """Clone REPO at REV and build the graph (AST + git history + blame + embeddings)."""
    root = ensure_checkout(repo, rev)
    stats = build(root, db, repo, "HEAD", log=lambda m: console.print(f"[dim]{m}[/]"))
    console.print_json(data=stats)


@app.command()
def stats(db: Path = typer.Option(DEFAULT_DB)):
    """Node and relationship counts of the graph file."""
    conn = connect(db, read_only=True)
    try:
        s = graph_stats(conn)
        repo = run(conn, "MATCH (r:Repo) RETURN r.name AS name, r.url AS url, r.head_sha AS sha, r.indexed_at AS at")
    finally:
        conn.close()
    t = Table(title=f"{db.name}  ({db.stat().st_size / 1e6:.1f} MB)")
    t.add_column("kind"); t.add_column("label / type"); t.add_column("count", justify="right")
    for k, v in sorted(s["nodes"].items()):
        t.add_row("node", k, str(v))
    for k, v in sorted(s["relationships"].items()):
        t.add_row("rel", k, str(v))
    if repo:
        console.print(f"[bold]{repo[0]['url']}[/] @ {repo[0]['sha'][:10]}  indexed {repo[0]['at']}")
    console.print(t)


@app.command()
def cypher(statement: str, db: Path = typer.Option(DEFAULT_DB)):
    """Run a read-only Cypher query against the graph file."""
    conn = connect(db, read_only=True)
    try:
        rows = run(conn, statement)
    except relate.Error as e:
        console.print(f"[red]{type(e).__name__}:[/] {e}")
        console.print("[dim]Labels: Repo, Module, Class, Function, Commit, Author. Relationships: CONTAINS, DEFINES, "
                      "HAS_METHOD, INHERITS, IMPORTS, CALLS, AUTHORED, TOUCHED, CO_CHANGED, OWNS. The file is opened "
                      "read-only, so writes are rejected. Ready-made queries: python -m blast_radius explore[/]")
        raise typer.Exit(1)
    finally:
        conn.close()
    console.print_json(data=rows, default=str)


@app.command()
def explore(name: str = typer.Argument(None, help="Run only this example (see the list)."),
            db: Path = typer.Option(DEFAULT_DB)):
    """Run the 'why a graph' Cypher examples on the graph file and show query + real result."""
    from .queries import SHOWCASE

    picked = [s for s in SHOWCASE if name in (None, s["name"])]
    if not picked:
        console.print(f"[red]No example named {name!r}.[/] Available: {', '.join(s['name'] for s in SHOWCASE)}")
        raise typer.Exit(1)
    conn = connect(db, read_only=True)
    try:
        for s in picked:
            params = dict(s["params"])
            if s.get("embed"):
                from .indexer.embed import embed_query
                params[s["embed"]] = embed_query(params[s["embed"]])
            rows = run(conn, s["cypher"], params)
            shown = s["params"]
            console.print(Panel(f"[bold]{s['question']}[/]\n\n{s['cypher']}"
                                + (f"\n\n[dim]params: {json.dumps(shown)}[/]" if shown else ""),
                                title=f"explore {s['name']}", border_style="cyan", title_align="left"))
            console.print_json(data=rows, default=str)
    finally:
        conn.close()
    console.print("[dim]Your own query: python -m blast_radius cypher \"MATCH … RETURN …\"[/]")


def render_report(r: dict, limit: int = 12) -> None:
    if "error" in r:
        console.print(f"[red]{r['error']}[/]")
        raise typer.Exit(1)
    t, risk = r["target"], r["risk"]
    style = LEVEL_STYLE[risk["level"]]
    head = (f"[bold]{t['id']}[/]{t['signature']}\n[dim]{t['path']}:{t['lineno']}[/]   "
            f"matched by [cyan]{r['matched_by']}[/]"
            + ("   [magenta]public API[/]" if t["is_public"] else "")
            + f"\n\nRisk [{style}]{risk['level']} {risk['score']}/100[/]   "
            + "  ".join(f"{k}={v}" for k, v in risk["factors"].items()))
    console.print(Panel(head, title="Blast Radius", border_style=style))

    if r["matched_by"] == "vector" and looks_like_symbol(r["query"]):
        console.print(f"[yellow]No function is named {r['query']!r}; showing the closest match by meaning.[/]")
    if r["matched_by"] == "vector" and len(r["candidates"]) > 1:
        alts = ", ".join(f"{_short(c['id'])} ({c['score']:.2f})" for c in r["candidates"][1:4])
        console.print(f"[dim]other matches: {alts}[/]")

    tree = Tree(f"[bold]{len(r['impacted'])} functions transitively call it[/]  (CALLS*1..4)")
    by_hops: dict[int, list] = {}
    for row in r["impacted"]:
        by_hops.setdefault(row["hops"], []).append(row)
    for hops, rows in sorted(by_hops.items()):
        branch = tree.add(f"[cyan]{hops} hop{'s' if hops > 1 else ''}[/] ({len(rows)})")
        for row in rows[:limit]:
            chain = " → ".join(_short(x) for x in row["chain"])
            branch.add(("[magenta]● [/]" if row["is_public"] else "") + chain)
        if len(rows) > limit:
            branch.add(f"[dim]… {len(rows) - limit} more[/]")
    console.print(tree)

    tt = Table(title=f"Tests to run: {len(r['tests'])}", title_justify="left")
    tt.add_column("test"); tt.add_column("hops", justify="right"); tt.add_column("evidence (call chain)")
    for row in r["tests"][:limit]:
        tt.add_row(row["id"].split("tests.")[-1], str(row["hops"]), " → ".join(_short(x) for x in row["chain"][1:]))
    console.print(tt)
    if r["tests"]:
        files = sorted({row["path"] for row in r["tests"]})
        console.print(f"[dim]pytest {' '.join(files[:6])}{' …' if len(files) > 6 else ''}[/]")

    ht = Table(title="Hidden coupling: changes together, no import path (invisible to RAG and to static analysis)",
               title_justify="left")
    ht.add_column("module"); ht.add_column("together", justify="right"); ht.add_column("example commit")
    for h in r["hidden_coupling"]:
        ht.add_row(h["path"], str(h["together"]), (h["example_commits"] or [""])[0][:70])
    console.print(ht if r["hidden_coupling"] else "[dim]No hidden coupling found.[/]")

    rv = ", ".join(f"{x['author']} ({x['weight']})" for x in r["reviewers"])
    console.print(f"[bold]Reviewers:[/] {rv or '—'}")
    pub = ", ".join(_short(x["id"]) for x in r["public_api"][:8])
    console.print(f"[bold]Public API exposure:[/] {len(r['public_api'])} entry points  [dim]{pub}[/]")

    p = r["provenance"]
    lines = [f"{q['name']}: {q['rows']} rows" for q in p["queries"]]
    rels = ", ".join(f"{k} {v}" for k, v in p["relationships_used"].items())
    console.print(Panel("\n".join(lines) + f"\n\n[bold]{p['nodes_used']} nodes[/] · {rels}",
                        title="Provenance: what the answer was built from (Relate)", border_style="dim"))


@app.command()
def impact(query: str = typer.Argument(..., help="Function name/id, or a natural-language description."),
           db: Path = typer.Option(DEFAULT_DB), depth: int = typer.Option(4, min=1, max=8),
           as_json: bool = typer.Option(False, "--json")):
    """Deterministic change-risk report (no API key needed)."""
    from .agent import analyze

    r = analyze(query, db, depth)
    if as_json:
        console.print_json(data=r, default=str)
    else:
        render_report(r)


@app.command()
def ask(question: str, db: Path = typer.Option(DEFAULT_DB),
        effort: str = typer.Option("medium", help="low | medium | high | xhigh | max")):
    """Ask the Claude agent; it explores the graph with tools (needs `ant auth login` or ANTHROPIC_API_KEY)."""
    from .agent import ask as run_agent

    def on_call(name, args, out):
        arg = json.dumps(args)[:110]
        console.print(f"[cyan]⚙ {name}[/] [dim]{arg} → {len(out)} chars[/]")

    try:
        with console.status("agent is reading the graph…"):
            answer = run_agent(question, db, on_call=on_call, effort=effort)
    except TypeError as e:
        if "authentication" not in str(e):
            raise
        console.print(Panel(
            "No Anthropic credentials found, so the built-in agent cannot run.\n\n"
            "• No key needed: open Claude Code in this folder - it loads the [bold]blast-radius[/] MCP server from "
            ".mcp.json and uses the same graph tools.\n"
            "• Or authenticate: [bold]ant auth login[/] (or export ANTHROPIC_API_KEY).\n"
            "• The deterministic report needs nothing: [bold]python -m blast_radius impact \"<function>\"[/]",
            title="ask: no API credentials", border_style="yellow"))
        raise typer.Exit(2)
    console.print(Panel(Markdown(answer), title="Answer", border_style="green"))


@app.command()
def mcp(db: Path = typer.Option(DEFAULT_DB)):
    """Run the MCP server (stdio) so Claude Code / any MCP client can query the graph."""
    from .mcp_server import serve

    serve(db)


@app.command()
def watch(db: Path = typer.Option(DEFAULT_DB), repo: Path = typer.Option(None, help="Git checkout to follow."),
          once: bool = typer.Option(False, help="Sync once and exit.")):
    """Writer agent: after each new commit, update the graph incrementally in one transaction."""
    from .watch import follow

    default = ROOT / ".cache" / "httpx"
    follow(db, repo or (default if default.exists() else ensure_checkout()), once=once, log=console.print)


@app.command("demo-watch")
def demo_watch():
    """Reproducible writer-agent demo: commit a refactor to httpx, sync a copy of the graph in one transaction."""
    from .demo import main

    main()


@app.command()
def bench(db: Path = typer.Option(DEFAULT_DB), k: int = typer.Option(10, help="Minimum vector result size."),
          coverage_db: Path = typer.Option(None, help="Rebuild bench/ground_truth.json from this coverage file.")):
    """grep vs vector RAG vs graph traversal on 'which tests cover X', scored against real test coverage."""
    from .bench import GROUND_TRUTH, build_ground_truth, run_bench

    if coverage_db:
        gt = build_ground_truth(ROOT / ".cache" / "httpx", coverage_db)
        GROUND_TRUTH.parent.mkdir(exist_ok=True)
        GROUND_TRUTH.write_text(json.dumps(gt, indent=1))
        console.print(f"ground truth for {len(gt)} functions → {GROUND_TRUTH}")
    run_bench(db, k, console)


def main() -> None:
    """Entry point: known user errors become one readable message with the fix, not a traceback."""
    try:
        app()
    except GraphNotFound as e:
        console.print(f"[red]{e}[/]")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
