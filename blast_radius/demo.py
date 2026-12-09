"""Reproducible demo of the writer agent (`br watch`).

1. copies the committed graph to .cache/live.rl (data/httpx.rl stays untouched),
2. makes a real commit in the httpx checkout on a throwaway branch `br-demo`
   (refactor: extract the ASGI scope construction into a new function `_build_scope`),
3. runs one transactional sync and prints what changed and its blast radius.

Usage:  python -m blast_radius demo-watch
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from rich.console import Console

from .graph import DEFAULT_DB, ROOT, connect, ensure_checkout, run
from .watch import sync

REPO = ROOT / ".cache" / "httpx"
LIVE = ROOT / ".cache" / "live.rl"
TARGET = REPO / "httpx" / "_transports" / "asgi.py"

OLD = '''        # ASGI scope.
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": request.method,
            "headers": [(k.lower(), v) for (k, v) in request.headers.raw],
            "scheme": request.url.scheme,
            "path": request.url.path,
            "raw_path": request.url.raw_path.split(b"?")[0],
            "query_string": request.url.query,
            "server": (request.url.host, request.url.port),
            "client": self.client,
            "root_path": self.root_path,
        }
'''
NEW = '''        scope = _build_scope(request, self.client, self.root_path)
'''
HELPER = '''

def _build_scope(
    request: Request, client: tuple[str, int], root_path: str
) -> dict[str, typing.Any]:
    """Build the ASGI HTTP connection scope for an outgoing request."""
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": request.method,
        "headers": [(k.lower(), v) for (k, v) in request.headers.raw],
        "scheme": request.url.scheme,
        "path": request.url.path,
        "raw_path": request.url.raw_path.split(b"?")[0],
        "query_string": request.url.query,
        "server": (request.url.host, request.url.port),
        "client": client,
        "root_path": root_path,
    }
'''


def git(*args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Blast Radius Demo", "GIT_AUTHOR_EMAIL": "demo@example.com",
           "GIT_COMMITTER_NAME": "Blast Radius Demo", "GIT_COMMITTER_EMAIL": "demo@example.com",
           "GIT_AUTHOR_DATE": "2026-12-10T12:00:00Z", "GIT_COMMITTER_DATE": "2026-12-10T12:00:00Z"}
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True,
                          text=True, env=env).stdout


def main() -> None:
    console = Console()
    ensure_checkout()
    db = connect(DEFAULT_DB, read_only=True)
    base = run(db, "MATCH (r:Repo) RETURN r.head_sha AS sha")[0]["sha"]
    db.close()
    shutil.copyfile(DEFAULT_DB, LIVE)
    git("checkout", "-q", "-B", "br-demo", base)
    src = TARGET.read_text()
    assert OLD in src, "asgi.py differs from httpx 0.28.1"
    TARGET.write_text(src.replace(OLD, NEW) + HELPER)
    git("commit", "-q", "-am", "Refactor: extract ASGI scope construction into _build_scope()")
    console.print(f"[dim]committed demo change on branch br-demo; syncing {LIVE.name}…[/]")

    s = sync(LIVE, REPO)
    console.print_json(data=s)
    db = connect(LIVE, read_only=True)
    rows = run(db, "MATCH (c:Function)-[:CALLS]->(f:Function {id: 'httpx._transports.asgi._build_scope'}) "
                   "MATCH (r:Repo) RETURN c.id AS caller, r.head_sha AS head")
    db.close()
    console.print(f"[green]graph now at {rows[0]['head'][:10]}; new edge:[/] {rows[0]['caller']} -[:CALLS]-> _build_scope")
    git("checkout", "-q", base)


if __name__ == "__main__":
    main()
