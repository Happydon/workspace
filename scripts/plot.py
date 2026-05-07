"""
Plot charts from a JSON / CSV input. Saves PNG (and optional SVG) under the
caller's exports directory.

Usage:
    python scripts/plot.py --user analyst --in data.csv --kind line \
        --x date --y price --title "Цены ГК" --out workspace/users/analyst/exports/price.png

JSON input is expected to be either:
    [{"date":"2026-05-01","price":100}, ...]
or:
    {"x":["2026-05-01",...], "y":[100,...]}
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
USERS_ROOT = ROOT / "workspace" / "users"

os.environ.setdefault("MPLBACKEND", "Agg")


def now_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def load_rows(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".json"}:
        data = json.loads(text)
        if isinstance(data, dict) and "x" in data and "y" in data:
            return [{"x": x, "y": y} for x, y in zip(data["x"], data["y"])]
        return list(data)
    rows = list(csv.DictReader(text.splitlines()))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="Plot a chart from CSV/JSON.")
    ap.add_argument("--user", required=True)
    ap.add_argument("--in", dest="in_path", required=True)
    ap.add_argument("--kind", choices=["line", "bar", "scatter"], default="line")
    ap.add_argument("--x", default="x")
    ap.add_argument("--y", default="y")
    ap.add_argument("--title")
    ap.add_argument("--out")
    ap.add_argument("--also-svg", action="store_true")
    args = ap.parse_args()

    import matplotlib.pyplot as plt  # type: ignore

    rows = load_rows(Path(args.in_path))
    xs = [r.get(args.x) for r in rows]
    ys = [r.get(args.y) for r in rows]
    try:
        ys_num = [float(v) for v in ys]
    except (TypeError, ValueError):
        ys_num = ys

    fig, ax = plt.subplots(figsize=(9, 5))
    if args.kind == "line":
        ax.plot(xs, ys_num, marker="o")
    elif args.kind == "bar":
        ax.bar(xs, ys_num)
    elif args.kind == "scatter":
        ax.scatter(xs, ys_num)
    ax.set_xlabel(args.x)
    ax.set_ylabel(args.y)
    if args.title:
        ax.set_title(args.title)
    ax.grid(True, alpha=0.3)
    fig.autofmt_xdate(rotation=30)
    fig.tight_layout()

    out = Path(args.out) if args.out else USERS_ROOT / args.user / "exports" / f"plot-{now_slug()}.png"
    out = out if out.is_absolute() else ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=140)
    print(f"wrote: {out.relative_to(ROOT)}")
    if args.also_svg:
        svg = out.with_suffix(".svg")
        fig.savefig(svg)
        print(f"wrote: {svg.relative_to(ROOT)}")
    plt.close(fig)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
