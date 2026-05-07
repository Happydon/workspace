"""
Generic exporter for an analyst's workspace.

Usage:
    # Aggregate all research notes into a single PDF
    python scripts/export.py docs --user analyst --format pdf --out report.pdf

    # Export a CSV from a JSON / list-of-dicts
    python scripts/export.py table --user analyst --in data.json --out items.csv

    # Convert a markdown file to PDF
    python scripts/export.py md --user analyst --in research/note.md --format pdf
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USERS_ROOT = ROOT / "workspace" / "users"


def now_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def user_exports(user: str) -> Path:
    p = USERS_ROOT / user / "exports"
    p.mkdir(parents=True, exist_ok=True)
    return p


def md_to_pdf(text: str, out: Path) -> None:
    try:
        import markdown  # type: ignore
        from weasyprint import HTML  # type: ignore
    except ImportError as e:
        raise SystemExit(f"PDF export requires weasyprint+markdown: {e}")
    html = markdown.markdown(text, extensions=["extra", "toc"])
    HTML(
        string=f"<!doctype html><html><head><meta charset='utf-8'></head><body>{html}</body></html>",
        base_url=str(ROOT),
    ).write_pdf(target=str(out))


def cmd_md(args: argparse.Namespace) -> int:
    src = Path(args.in_path)
    if not src.is_absolute():
        src = (USERS_ROOT / args.user / src).resolve() if not src.exists() else src.resolve()
    text = src.read_text(encoding="utf-8")
    out = Path(args.out) if args.out else user_exports(args.user) / f"md-{now_slug()}.{args.format}"
    out = out if out.is_absolute() else ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.format == "md":
        out.write_text(text, encoding="utf-8")
    elif args.format == "pdf":
        md_to_pdf(text, out)
    elif args.format == "html":
        try:
            import markdown  # type: ignore
            html = markdown.markdown(text, extensions=["extra", "toc"])
        except Exception:
            html = "<pre>" + text.replace("<", "&lt;") + "</pre>"
        out.write_text(f"<!doctype html><html><body>{html}</body></html>", encoding="utf-8")
    else:
        raise SystemExit(f"unsupported format for `md`: {args.format}")
    print(f"wrote: {out.relative_to(ROOT)}")
    return 0


def cmd_table(args: argparse.Namespace) -> int:
    raw = Path(args.in_path).read_text(encoding="utf-8") if args.in_path else sys.stdin.read()
    data = json.loads(raw)
    if isinstance(data, dict):
        rows = data.get("rows") or data.get("items") or [data]
    elif isinstance(data, list):
        rows = data
    else:
        raise SystemExit("expected list or {rows:[...]}")
    if not rows:
        raise SystemExit("no rows to export")

    out = Path(args.out) if args.out else user_exports(args.user) / f"table-{now_slug()}.{args.format}"
    out = out if out.is_absolute() else ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)

    if args.format == "csv":
        try:
            import pandas as pd  # type: ignore
            pd.DataFrame(rows).to_csv(out, index=False, encoding="utf-8")
        except ImportError:
            keys: list[str] = []
            for r in rows:
                if isinstance(r, dict):
                    for k in r.keys():
                        if k not in keys:
                            keys.append(k)
            with out.open("w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=keys)
                w.writeheader()
                for r in rows:
                    w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in keys})
    elif args.format == "json":
        out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    elif args.format == "xlsx":
        import pandas as pd  # type: ignore
        pd.DataFrame(rows).to_excel(out, index=False)
    else:
        raise SystemExit(f"unsupported format for `table`: {args.format}")
    print(f"wrote: {out.relative_to(ROOT)}")
    return 0


def cmd_docs(args: argparse.Namespace) -> int:
    research = USERS_ROOT / args.user / "research"
    if not research.is_dir():
        raise SystemExit(f"no research/ for user {args.user}")
    parts: list[str] = [f"# Архив исследований {args.user}", ""]
    for p in sorted(research.rglob("*.md")):
        parts.append(f"\n\n---\n\n## {p.stem}\n")
        parts.append(p.read_text(encoding="utf-8"))
    text = "\n".join(parts)
    out = Path(args.out) if args.out else user_exports(args.user) / f"docs-{now_slug()}.{args.format}"
    out = out if out.is_absolute() else ROOT / out
    if args.format == "md":
        out.write_text(text, encoding="utf-8")
    elif args.format == "pdf":
        md_to_pdf(text, out)
    else:
        raise SystemExit(f"unsupported format for `docs`: {args.format}")
    print(f"wrote: {out.relative_to(ROOT)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Export research / tables / docs.")
    ap.add_argument("--user", required=True)
    sub = ap.add_subparsers(dest="kind", required=True)

    s = sub.add_parser("md", help="Convert one markdown file")
    s.add_argument("--in", dest="in_path", required=True)
    s.add_argument("--format", choices=["md", "html", "pdf"], default="pdf")
    s.add_argument("--out")
    s.set_defaults(func=cmd_md)

    s = sub.add_parser("table", help="Convert JSON list to CSV/XLSX/JSON")
    s.add_argument("--in", dest="in_path")
    s.add_argument("--format", choices=["csv", "xlsx", "json"], default="csv")
    s.add_argument("--out")
    s.set_defaults(func=cmd_table)

    s = sub.add_parser("docs", help="Bundle every research/*.md into one document")
    s.add_argument("--format", choices=["md", "pdf"], default="pdf")
    s.add_argument("--out")
    s.set_defaults(func=cmd_docs)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
