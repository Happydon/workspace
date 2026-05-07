"""
Build dynamic reports from per-user research notes, memory index and session logs.

Usage:
    python scripts/build-report.py daily   --user analyst [--format md|html|pdf|csv]
    python scripts/build-report.py topic   --user analyst --topic "ferrosplav 2026Q1"
    python scripts/build-report.py custom  --user analyst --template templates/reports/custom.md.j2 \
        --data '{"foo": "bar"}'

Outputs go to:
    workspace/users/<user>/exports/<kind>-<UTC-timestamp>.<ext>
    workspace/users/<user>/exports/latest.<ext>      (symlink/copy)
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = ROOT / "templates" / "reports"
USERS_ROOT = ROOT / "workspace" / "users"

try:
    from jinja2 import Environment, FileSystemLoader, select_autoescape
except ImportError:
    print("Install Jinja2: pip install jinja2", file=sys.stderr)
    raise SystemExit(2)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def now_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def load_user_memory(user: str, query: str | None, top: int) -> list[dict]:
    db = USERS_ROOT / user / "memory.db"
    if not db.exists() or not query:
        return []
    with sqlite3.connect(db) as conn:
        try:
            rows = conn.execute(
                "SELECT title, path, snippet(docs, 3, '<<', '>>', '…', 12) "
                "FROM docs WHERE owner=? AND docs MATCH ? ORDER BY rank LIMIT ?",
                (user, query, top),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
    return [{"title": t, "path": p, "snippet": s} for t, p, s in rows]


def render_md(template_name: str, ctx: dict[str, Any]) -> str:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    return env.get_template(template_name).render(**ctx)


def to_html(md_text: str, title: str) -> str:
    try:
        import markdown  # type: ignore
        body = markdown.markdown(md_text, extensions=["extra", "toc"])
    except Exception:
        body = "<pre>" + md_text.replace("<", "&lt;") + "</pre>"
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{title}</title>"
        "<style>body{font:16px/1.5 system-ui,Segoe UI,Arial,sans-serif;max-width:820px;"
        "margin:24px auto;padding:0 16px;color:#222}h1,h2,h3{line-height:1.2}"
        "code,pre{background:#f4f4f8;border-radius:4px;padding:2px 4px}"
        "pre{padding:10px;overflow:auto}</style></head><body>" + body + "</body></html>"
    )


def to_pdf(html: str, out: Path) -> None:
    try:
        from weasyprint import HTML  # type: ignore
    except ImportError as e:
        raise SystemExit(f"PDF requires weasyprint: {e}")
    HTML(string=html, base_url=str(ROOT)).write_pdf(target=str(out))


def to_csv_from_hits(hits: list[dict], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["title", "path", "snippet"])
        writer.writeheader()
        for h in hits:
            writer.writerow({k: h.get(k, "") for k in ["title", "path", "snippet"]})


def write_outputs(user: str, kind: str, fmt: str, md: str, csv_data: list[dict] | None) -> Path:
    exports = USERS_ROOT / user / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    base = exports / f"{kind}-{now_slug()}"
    if fmt == "md":
        out = base.with_suffix(".md")
        out.write_text(md, encoding="utf-8")
    elif fmt == "html":
        out = base.with_suffix(".html")
        out.write_text(to_html(md, kind), encoding="utf-8")
    elif fmt == "pdf":
        out = base.with_suffix(".pdf")
        to_pdf(to_html(md, kind), out)
    elif fmt == "csv":
        if not csv_data:
            raise SystemExit("CSV format requires structured rows (use 'topic' kind).")
        out = base.with_suffix(".csv")
        to_csv_from_hits(csv_data, out)
    else:
        raise SystemExit(f"unknown format: {fmt}")

    latest = exports / f"latest.{fmt}"
    shutil.copyfile(out, latest)
    print(f"wrote: {out.relative_to(ROOT)}")
    print(f"alias: {latest.relative_to(ROOT)}")
    return out


def cmd_daily(args: argparse.Namespace) -> int:
    ctx = {
        "user": args.user,
        "title": args.title or "Дневной отчёт",
        "summary": args.summary or "",
        "items": json.loads(args.items) if args.items else [],
        "sources": json.loads(args.sources) if args.sources else [],
        "generated_at": now_iso(),
        "window_from": args.window_from,
        "window_to": args.window_to,
    }
    md = render_md("daily.md.j2", ctx)
    write_outputs(args.user, "daily", args.format, md, None)
    return 0


def cmd_topic(args: argparse.Namespace) -> int:
    hits = load_user_memory(args.user, args.topic, top=args.top)
    ctx = {
        "user": args.user,
        "title": args.title or f"Отчёт по теме: {args.topic}",
        "topic": args.topic,
        "context": args.context or "",
        "hits": hits,
        "conclusions": args.conclusions or "",
        "generated_at": now_iso(),
    }
    md = render_md("topic.md.j2", ctx)
    write_outputs(args.user, "topic", args.format, md, hits if args.format == "csv" else None)
    return 0


def cmd_custom(args: argparse.Namespace) -> int:
    template_path = Path(args.template).resolve()
    if not template_path.exists():
        raise SystemExit(f"template not found: {template_path}")
    env = Environment(
        loader=FileSystemLoader(str(template_path.parent)),
        autoescape=select_autoescape(),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    data = json.loads(args.data) if args.data else {}
    data.setdefault("user", args.user)
    data.setdefault("generated_at", now_iso())
    md = env.get_template(template_path.name).render(**data)
    write_outputs(args.user, "custom", args.format, md, None)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Build dynamic reports.")
    ap.add_argument("--user", required=True)
    ap.add_argument("--format", choices=["md", "html", "pdf", "csv"], default="md")
    sub = ap.add_subparsers(dest="kind", required=True)

    s = sub.add_parser("daily")
    s.add_argument("--title")
    s.add_argument("--summary")
    s.add_argument("--items", help='JSON list, e.g. \'[{"title":"...","summary":"..."}]\'')
    s.add_argument("--sources", help="JSON list of source URLs")
    s.add_argument("--window-from")
    s.add_argument("--window-to")
    s.set_defaults(func=cmd_daily)

    s = sub.add_parser("topic")
    s.add_argument("--topic", required=True)
    s.add_argument("--title")
    s.add_argument("--context")
    s.add_argument("--conclusions")
    s.add_argument("--top", type=int, default=10)
    s.set_defaults(func=cmd_topic)

    s = sub.add_parser("custom")
    s.add_argument("--template", required=True)
    s.add_argument("--data", help="JSON context")
    s.set_defaults(func=cmd_custom)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
