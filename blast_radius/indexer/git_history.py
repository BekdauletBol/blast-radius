"""History and ownership from git: commits, authors, file-level co-change, function-level blame."""
from __future__ import annotations

import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

# Commits that touch more files than this are refactors/formatting sweeps: they carry no coupling signal.
MAX_FILES_FOR_COCHANGE = 30
MIN_COCHANGE = 2
SEP = "\x1e"


@dataclass
class Commit:
    sha: str
    author: str
    authored_at: str
    subject: str
    files: dict[str, tuple[int, int]] = field(default_factory=dict)  # path -> (added, removed)


@dataclass
class History:
    commits: list[Commit]
    cochange: dict[tuple[str, str], dict]  # (a, b) with a < b -> {count, last_at}
    ownership: dict[str, Counter]  # function id -> Counter(author -> lines)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout


def read_commits(root: Path, rev: str = "HEAD") -> list[Commit]:
    out = _git(root, "log", rev, "--no-merges", "--numstat", f"--format={SEP}%H|%an|%aI|%s")
    commits: list[Commit] = []
    for block in out.split(SEP)[1:]:
        lines = block.strip("\n").split("\n")
        sha, author, at, subject = lines[0].split("|", 3)
        c = Commit(sha, author, at, subject)
        for ln in lines[1:]:
            parts = ln.split("\t")
            if len(parts) == 3 and parts[2].endswith(".py"):
                add, rem, path = parts
                c.files[path] = (int(add) if add.isdigit() else 0, int(rem) if rem.isdigit() else 0)
        commits.append(c)
    return commits


def cochange(commits: list[Commit], known: set[str]) -> dict[tuple[str, str], dict]:
    pairs: dict[tuple[str, str], dict] = {}
    for c in commits:
        files = sorted(f for f in c.files if f in known)
        if not 2 <= len(files) <= MAX_FILES_FOR_COCHANGE:
            continue
        for a, b in combinations(files, 2):
            p = pairs.setdefault((a, b), {"count": 0, "last_at": c.authored_at})
            p["count"] += 1
            p["last_at"] = max(p["last_at"], c.authored_at)
    return {k: v for k, v in pairs.items() if v["count"] >= MIN_COCHANGE}


def blame_lines(root: Path, path: str, rev: str = "HEAD") -> list[str]:
    """Author name for every line of `path` at `rev` (index 0 == line 1)."""
    out = _git(root, "blame", "--line-porcelain", rev, "--", path)
    authors, current = [], None
    for ln in out.split("\n"):
        if ln.startswith("author "):
            current = ln[7:]
        elif ln.startswith("\t"):
            authors.append(current or "unknown")
    return authors


def ownership(root: Path, functions, rev: str = "HEAD") -> dict[str, Counter]:
    by_module: dict[str, list] = defaultdict(list)
    for f in functions:
        by_module[f.module].append(f)
    owned: dict[str, Counter] = {}
    for path, fns in by_module.items():
        lines = blame_lines(root, path, rev)
        for f in fns:
            owned[f.id] = Counter(lines[f.lineno - 1:f.end_lineno])
    return owned


def read_history(root: Path, known_modules: set[str], functions, rev: str = "HEAD") -> History:
    commits = read_commits(root, rev)
    return History(commits, cochange(commits, known_modules), ownership(root, functions, rev))
