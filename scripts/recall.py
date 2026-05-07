"""
Search per-user memory + shared research index, with strict owner filtering.

Usage:
    python scripts/recall.py "<query>" [--top 5] [--shared-only|--private-only]
                                       [--user <id>] [--add <path>] [--add-text "..."]

Environment:
    OPENCLAW_USER_ID - default owner for both reads and writes (must be set
                       inside per-user containers; on the host pass --user).
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USERS_ROOT = ROOT / "workspace" / "users"
SHARED_DB = ROOT / "workspace" / "shared" / "index.db"


def get_user(arg: str | None) -> str:
    user = arg or os.environ.get("OPENCLAW_USER_ID")
    if not user:
        print("OPENCLAW_USER_ID not set and --user not given", file=sys.stderr)
        raise SystemExit(2)
    return user


def fts_query(conn: sqlite3.Connection, query: str, owner_filter: str | None, top: int) -> list[dict]:
    if owner_filter is None:
        sql = "SELECT owner, path, title, snippet(docs, 3, '<<', '>>', '…', 12) AS snip FROM docs WHERE docs MATCH ? ORDER BY rank LIMIT ?"
        rows = conn.execute(sql, (query, top)).fetchall()
    else:
        sql = (
            "SELECT owner, path, title, snippet(docs, 3, '<<', '>>', '…', 12) AS snip "
            "FROM docs WHERE owner = ? AND docs MATCH ? ORDER BY rank LIMIT ?"
        )
        rows = conn.execute(sql, (owner_filter, query, top)).fetchall()
    return [
        {"owner": r[0], "path": r[1], "title": r[2], "snippet": r[3]}
        for r in rows
    ]


def cmd_search(args: argparse.Namespace) -> int:
    user = get_user(args.user)
    results: list[dict] = []
    if not args.shared_only:
        per_user = USERS_ROOT / user / "memory.db"
        if per_user.exists():
            with sqlite3.connect(per_user) as conn:
                results.extend(fts_query(conn, args.query, user, args.top))
    if not args.private_only and SHARED_DB.exists():
        with sqlite3.connect(SHARED_DB) as conn:
            for row in fts_query(conn, args.query, None, args.top):
                if row["owner"] == user:
                    continue  # already covered by per-user above
                # only expose snippet — never absolute paths of other users
                results.append({**row, "path": "(shared)"})
    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        for r in results[: args.top]:
            print(f"[{r['owner']}] {r['title']}")
            print(f"  {r['snippet']}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    user = get_user(args.user)
    target_dir = USERS_ROOT / user / "research"
    target_dir.mkdir(parents=True, exist_ok=True)
    if args.add:
        src = Path(args.add).resolve()
        if not src.is_file():
            raise SystemExit(f"file not found: {src}")
        text = src.read_text(encoding="utf-8", errors="replace")
        title = src.stem
    else:
        text = args.add_text or sys.stdin.read()
        title = (args.title or f"note-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}")
    out = target_dir / f"{title}.md"
    if not text.lstrip().startswith("#"):
        text = f"# {title}\n\n{text}"
    out.write_text(text, encoding="utf-8")
    print(f"saved: {out.relative_to(ROOT)}")
    print("Run scripts/index_research.py to refresh the index.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Recall / add to research memory.")
    ap.add_argument("query", nargs="?")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--user", default=None)
    ap.add_argument("--shared-only", action="store_true")
    ap.add_argument("--private-only", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--add", help="Path to file to ingest")
    ap.add_argument("--add-text", help="Inline text to ingest")
    ap.add_argument("--title", help="Title for inline text")
    args = ap.parse_args()

    if args.add or args.add_text:
        return cmd_add(args)
    if not args.query:
        ap.error("missing query (or use --add / --add-text)")
    return cmd_search(args)


if __name__ == "__main__":
    raise SystemExit(main())
