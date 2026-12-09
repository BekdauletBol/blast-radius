"""End-to-end tests on a tiny synthetic git repository: index -> query -> transactional update -> rollback."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import relate

from blast_radius import queries as Q
from blast_radius import watch
from blast_radius.agent import analyze
from blast_radius.graph import build, connect, run

FILES = {
    "pkg/__init__.py": "from .api import fetch\n__all__ = ['fetch']\n",
    "pkg/core.py": "def helper(x):\n    return x * 2\n",
    "pkg/api.py": "from .core import helper\n\n\ndef fetch(x):\n    return helper(x) + 1\n",
    "pkg/client.py": ("from .api import fetch\n\n\nclass Client:\n    def get(self, x):\n        return self._send(x)\n\n"
                      "    def _send(self, x):\n        return fetch(x)\n"),
    "pkg/twin_a.py": "def encode_a(v):\n    return str(v)\n",
    "pkg/twin_b.py": "def encode_b(v):\n    return repr(v)\n",
    "tests/test_api.py": ("import pkg\nfrom pkg.client import Client\n\n\ndef test_fetch():\n    assert pkg.fetch(1) == 3\n\n\n"
                          "def test_client():\n    c = Client()\n    assert c.get(1) == 3\n"),
}


def git(repo: Path, *args: str, author: str = "Ada") -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": "a@example.com",
           "GIT_COMMITTER_NAME": author, "GIT_COMMITTER_EMAIL": "a@example.com"}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "demo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    for path, text in FILES.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "initial")
    for i in range(3):  # twins change together, but neither imports the other
        for twin in ("twin_a", "twin_b"):
            p = root / "pkg" / f"{twin}.py"
            p.write_text(p.read_text() + f"# rev {i}\n")
        git(root, "commit", "-q", "-am", f"keep encoders in sync {i}", author="Grace")
    return root


@pytest.fixture()
def db_path(repo: Path, tmp_path: Path) -> Path:
    path = tmp_path / "graph.rl"
    build(repo, path, "file://demo", log=lambda *_: None)
    return path


def test_graph_answers_multi_hop_questions(db_path: Path):
    db = connect(db_path, read_only=True)
    try:
        impacted = {r["id"] for r in Q.impact(db, "pkg.core.helper")}
        assert {"pkg.api.fetch", "pkg.client.Client._send", "pkg.client.Client.get"} <= impacted
        tests = {r["id"] for r in Q.tests_for(db, "pkg.core.helper")}
        assert tests == {"tests.test_api.test_fetch", "tests.test_api.test_client"}
        hidden = {r["path"]: r["together"] for r in Q.hidden_coupling(db, "pkg.twin_a.encode_a")}
        assert hidden.get("pkg/twin_b.py", 0) >= 3
        # Grace only appended comments after the function; blame of the function body says Ada owns it
        assert {r["author"] for r in Q.reviewers(db, "pkg.twin_a.encode_a")} == {"Ada"}
        assert {r["id"] for r in Q.public_exposure(db, "pkg.core.helper")} == {"pkg.api.fetch"}
    finally:
        db.close()


def test_vector_entry_point_and_report(db_path: Path):
    report = analyze("multiply a number by two", db_path)
    assert report["matched_by"] == "vector"
    assert report["target"]["id"] == "pkg.core.helper"
    assert report["provenance"]["relationships_used"]["CALLS"] >= 3


def test_read_only_connection_rejects_writes(db_path: Path):
    db = connect(db_path, read_only=True)
    try:
        with pytest.raises(relate.Error):
            db.execute("CREATE (:Intruder)")
    finally:
        db.close()


def test_watch_applies_commit_in_one_transaction(repo: Path, db_path: Path):
    core = repo / "pkg" / "core.py"
    core.write_text(core.read_text() + "\n\ndef triple(x):\n    return helper(x) + x\n")
    git(repo, "commit", "-q", "-am", "add triple")
    summary = watch.sync(db_path, repo)
    assert summary["functions_added"] == ["pkg.core.triple"]
    db = connect(db_path, read_only=True)
    try:
        assert run(db, "MATCH (:Function {id: 'pkg.core.triple'})-[:CALLS]->(:Function {id: 'pkg.core.helper'}) "
                       "RETURN count(*) AS n")[0]["n"] == 1
        # history edges of the re-indexed module survived, the new commit was added
        assert run(db, "MATCH (c:Commit)-[:TOUCHED]->(:Module {id: 'pkg/core.py'}) RETURN count(c) AS n")[0]["n"] == 2
        # callers in untouched modules still point at the re-created function
        assert run(db, "MATCH (:Function {id: 'pkg.api.fetch'})-[:CALLS]->(:Function {id: 'pkg.core.helper'}) "
                       "RETURN count(*) AS n")[0]["n"] == 1
    finally:
        db.close()
    assert watch.sync(db_path, repo) is None  # already at HEAD


def test_watch_rolls_back_on_failure(repo: Path, db_path: Path, monkeypatch):
    def snapshot():
        db = connect(db_path, read_only=True)
        try:
            return (run(db, "MATCH (r:Repo) RETURN r.head_sha AS sha")[0]["sha"],
                    run(db, "MATCH (n) RETURN count(n) AS n")[0]["n"],
                    run(db, "MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"])
        finally:
            db.close()

    before = snapshot()
    core = repo / "pkg" / "core.py"
    core.write_text(core.read_text() + "\n\ndef broken(x):\n    return x\n")
    git(repo, "commit", "-q", "-am", "add broken")

    def boom(*_a, **_k):
        raise RuntimeError("simulated crash mid-transaction")

    monkeypatch.setattr(watch, "write_commits", boom)
    with pytest.raises(RuntimeError):
        watch.sync(db_path, repo)
    assert snapshot() == before  # functions were already deleted + re-created inside the txn: all undone
