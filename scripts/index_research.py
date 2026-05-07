"""
Index research/cache files into a per-user FTS5 SQLite DB plus a shared index.

Per-user DB:    workspace/users/<user>/memory.db
Shared DB:      workspace/shared/index.db

Both schemas use SQLite FTS5 — fast, zero-dependency, deterministic. Vector
embeddings can be layered later by switching the indexer to `sqlite-vec`; the
public API (`recall.py`) stays the same.

Usage:
    python scripts/index_research.py                  # one-shot for all users
    python scripts/index_research.py --user analyst   # one-shot for single user
    python scripts/index_research.py --watch --interval 900
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USERS_ROOT = ROOT / "workspace" / "users"
SHARED_DIR = ROOT / "workspace" / "shared"

INDEXED_EXT = {".md", ".txt", ".json", ".html", ".htm"}


def init_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(
            owner UNINDEXED,
            path UNINDEXED,
            title,
            body,
            tokenize = 'unicode61'
        );
        CREATE TABLE IF NOT EXISTS doc_meta (
            owner TEXT,
            path TEXT,
            mtime REAL,
            sha1 TEXT,
            PRIMARY KEY (owner, path)
        );
        """
    )
    return conn


def html_to_text(html: str) -> str:
    text = re.sub(r"<script[\s\S]*?</script>", " ", html, flags=re.IGNORECASE)
    text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize(path: Path) -> tuple[str, str]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() in {".html", ".htm"}:
        body = html_to_text(raw)
    elif path.suffix.lower() == ".json":
        body = re.sub(r"\s+", " ", raw)
    else:
        body = raw
    title = path.stem
    if path.suffix.lower() == ".md":
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("#"):
                title = line.lstrip("#").strip() or title
                break
    return title, body


def index_user(user: str, conn: sqlite3.Connection, root: Path) -> int:
    if not root.is_dir():
        return 0
    upserted = 0
    seen: set[tuple[str, str]] = set()
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in INDEXED_EXT:
            continue
        try:
            stat = p.stat()
        except OSError:
            continue
        rel = p.relative_to(ROOT).as_posix()
        seen.add((user, rel))
        sha = hashlib.sha1()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                sha.update(chunk)
        digest = sha.hexdigest()
        cur = conn.execute(
            "SELECT mtime, sha1 FROM doc_meta WHERE owner=? AND path=?",
            (user, rel),
        ).fetchone()
        if cur and cur[0] == stat.st_mtime and cur[1] == digest:
            continue
        title, body = normalize(p)
        if cur:
            conn.execute("DELETE FROM docs WHERE owner=? AND path=?", (user, rel))
        conn.execute(
            "INSERT INTO docs(owner, path, title, body) VALUES (?,?,?,?)",
            (user, rel, title, body[:1_000_000]),
        )
        conn.execute(
            "INSERT OR REPLACE INTO doc_meta(owner, path, mtime, sha1) VALUES (?,?,?,?)",
            (user, rel, stat.st_mtime, digest),
        )
        upserted += 1

    cur = conn.execute("SELECT path FROM doc_meta WHERE owner=?", (user,))
    for (rel,) in cur.fetchall():
        if (user, rel) in seen:
            continue
        conn.execute("DELETE FROM docs WHERE owner=? AND path=?", (user, rel))
        conn.execute("DELETE FROM doc_meta WHERE owner=? AND path=?", (user, rel))
    conn.commit()
    return upserted


def run_once(only_user: str | None) -> int:
    USERS_ROOT.mkdir(parents=True, exist_ok=True)
    SHARED_DIR.mkdir(parents=True, exist_ok=True)
    shared_conn = init_db(SHARED_DIR / "index.db")
    total = 0
    for user_dir in sorted(USERS_ROOT.iterdir()) if USERS_ROOT.is_dir() else []:
        if not user_dir.is_dir():
            continue
        user = user_dir.name
        if only_user and user != only_user:
            continue
        per_user_conn = init_db(user_dir / "memory.db")
        try:
            n_user = index_user(user, per_user_conn, user_dir)
            n_shared = index_user(user, shared_conn, user_dir / "research")
            total += n_user + n_shared
            print(f"[{datetime.now(timezone.utc).isoformat()}] {user}: indexed {n_user} (private), {n_shared} (shared)")
        finally:
            per_user_conn.close()
    shared_conn.close()
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user")
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--interval", type=int, default=900)
    args = ap.parse_args()
    while True:
        run_once(args.user)
        if not args.watch:
            return 0
        time.sleep(max(60, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
