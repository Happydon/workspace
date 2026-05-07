"""
Парсинг логов/трейсов OpenClaw (формат trajectory JSONL).

Использование:
    python scripts/parse-openclaw.py
    python scripts/parse-openclaw.py --sessions-dir config/openclaw/agents/main/sessions
    python scripts/parse-openclaw.py --json

Читает *.trajectory.jsonl и общие *.jsonl сессий, собирает краткую сводку:
    сессии, промпты, вызовы инструментов, ошибки, модель.

Пишет опционально: workspace/logs/openclaw-parsed-summary.json (--write)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SESSIONS = ROOT / "config" / "openclaw" / "agents" / "main" / "sessions"


def relative_to_repo(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return [{"_parse_error": str(e), "_file": str(path)}]
    for line_no, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            rows.append({"_parse_error": str(e), "_file": str(path), "_line": line_no})
    return rows


def is_trajectory(row: dict[str, Any]) -> bool:
    if row.get("traceSchema") == "openclaw-trajectory":
        return True
    return "traceId" in row and bool(row.get("type"))


def summarize_file(path: Path) -> dict[str, Any]:
    rows = load_jsonl(path)
    traj = [r for r in rows if isinstance(r, dict) and is_trajectory(r)]
    types = defaultdict(int)
    user_prompts: list[str] = []
    assistant_snips: list[str] = []
    tools: list[str] = []
    errors: list[str] = []

    for r in traj:
        t = r.get("type") or "?"
        types[str(t)] += 1

        data = r.get("data") if isinstance(r.get("data"), dict) else {}
        if t == "prompt.submitted" and isinstance(data.get("prompt"), str):
            p = data["prompt"]
            if len(p) > 500:
                p = p[:500] + "…"
            user_prompts.append(p)

        if ".tool." in str(t) or str(t).startswith("tool"):
            name = data.get("tool") or data.get("name") or data.get("toolName")
            if name:
                tools.append(str(name))
        if t == "model.completed" and data.get("assistantTexts"):
            for x in data.get("assistantTexts") or []:
                if isinstance(x, str) and x.strip():
                    assistant_snips.append(x[:500] + ("…" if len(x) > 500 else ""))
        if t == "session.ended":
            if data.get("status") and str(data["status"]).lower() not in ("success", "ok", "completed"):
                errors.append(f"session.ended status={data.get('status')}")
        if str(t).endswith(".error") or data.get("error"):
            err = data.get("error") or data.get("message") or str(data)
            if err and err != "{}":
                errors.append(str(err)[:800])

        if r.get("_parse_error"):
            errors.append(str(r["_parse_error"]))

    trace_ids = sorted({str(r.get("traceId")) for r in traj if r.get("traceId")})

    model_hint = None
    for r in traj:
        d = r.get("data") if isinstance(r.get("data"), dict) else {}
        if isinstance(d.get("modelId"), str):
            model_hint = d["modelId"]
            break

    return {
        "file": relative_to_repo(path),
        "lines": len(rows),
        "trajectory_events": len(traj),
        "trace_ids": trace_ids[:20],
        "more_trace_ids": max(0, len(trace_ids) - 20),
        "model_hint": model_hint,
        "type_counts": dict(types),
        "user_prompts_preview": user_prompts[-10:],
        "assistant_preview": assistant_snips[-10:],
        "tools_seen": sorted(set(tools))[:50],
        "errors_preview": errors[-5:],
    }


def scan_sessions(base: Path) -> list[Path]:
    if not base.is_dir():
        return []
    paths: list[Path] = []
    for p in sorted(base.rglob("*.jsonl")):
        if p.name == "sessions.json":
            continue
        paths.append(p)
    return paths


def main() -> int:
    ap = argparse.ArgumentParser(description="Parse OpenClaw trajectory JSONL files.")
    ap.add_argument(
        "--sessions-dir",
        type=Path,
        default=DEFAULT_SESSIONS,
        help="Directory with session / trajectory jsonl (default: agents/main/sessions)",
    )
    ap.add_argument("--json", action="store_true", help="Print one JSON object to stdout")
    ap.add_argument(
        "--write",
        action="store_true",
        help=f"Write {ROOT / 'workspace' / 'logs' / 'openclaw-parsed-summary.json'}",
    )
    args = ap.parse_args()

    base = args.sessions_dir.resolve()
    files = scan_sessions(base)
    if not files:
        msg = {"ok": False, "error": f"No jsonl files under {base}"}
        print(json.dumps(msg, ensure_ascii=False, indent=2))
        return 1

    summaries = [summarize_file(f) for f in files]
    out = {
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sessions_dir": str(base),
        "files_scanned": len(summaries),
        "summaries": summaries,
    }

    if args.json or not sys.stdout.isatty():
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"Scanned {len(summaries)} file(s) under {base}\n")
        for s in summaries:
            print(s["file"])
            print(f"  events: {s['trajectory_events']}, user prompts (preview): {len(s['user_prompts_preview'])}, tools: {s['tools_seen'][:8]}…")
            if s["errors_preview"]:
                print(f"  errors: {s['errors_preview'][-1][:120]}…")

    if args.write:
        out_dir = ROOT / "workspace" / "logs"
        out_dir.mkdir(parents=True, exist_ok=True)
        outp = out_dir / "openclaw-parsed-summary.json"
        outp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nWritten {outp}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
