"""
Skill promotion gate: validates skills in `skills/custom/<user>/_pending/` and
moves accepted ones to `skills/custom/<user>/_vetted/`.

Usage:
    python scripts/promote-skill.py            # one-shot scan
    python scripts/promote-skill.py --watch    # poll forever (default 10s)

Rejected skills are moved to `skills/custom/<user>/_rejected/<timestamp>/` with
a sibling `<name>.audit.json` for forensic review.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUSTOM_ROOT = ROOT / "skills" / "custom"
VALIDATOR = ROOT / "scripts" / "validate-skill.py"


def now_ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def list_user_dirs() -> list[Path]:
    if not CUSTOM_ROOT.is_dir():
        return []
    user_dirs: list[Path] = []
    try:
        for p in CUSTOM_ROOT.iterdir():
            try:
                if p.name.startswith("."):
                    continue
                if p.is_dir():
                    user_dirs.append(p)
            except OSError as exc:
                print(f"[skill-gate] skip entry {p}: {exc}", file=sys.stderr)
                continue
    except OSError as exc:
        print(f"[skill-gate] cannot read {CUSTOM_ROOT}: {exc}", file=sys.stderr)
        return []
    return user_dirs


def process_user(user_dir: Path) -> int:
    user = user_dir.name
    pending = user_dir / "_pending"
    vetted = user_dir / "_vetted"
    rejected_root = user_dir / "_rejected"
    pending.mkdir(parents=True, exist_ok=True)
    vetted.mkdir(parents=True, exist_ok=True)

    moved = 0
    for skill in sorted(pending.glob("*.md")):
        cmd = [
            sys.executable,
            str(VALIDATOR),
            str(skill),
            "--owner",
            user,
            "--json",
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        report_text = result.stdout.strip()
        try:
            report = json.loads(report_text) if report_text else {}
        except json.JSONDecodeError:
            report = {"decision": "reject", "issues": [{"severity": "error", "code": "validator", "message": "non-json output"}]}

        decision = report.get("decision", "reject")
        if decision == "accept":
            target = vetted / skill.name
            shutil.move(str(skill), str(target))
            print(f"[{user}] PROMOTE {skill.name} -> _vetted/")
            moved += 1
        else:
            ts = now_ts()
            dest_dir = rejected_root / ts
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(skill), str(dest_dir / skill.name))
            (dest_dir / f"{skill.stem}.audit.json").write_text(
                json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            issues = report.get("issues") or []
            reason = "; ".join(f"{i.get('code')}:{i.get('message')}" for i in issues if i.get("severity") == "error")
            print(f"[{user}] REJECT  {skill.name} :: {reason or 'see audit'}")
    return moved


def main() -> int:
    ap = argparse.ArgumentParser(description="Promote validated skills.")
    ap.add_argument("--watch", action="store_true", help="poll forever")
    ap.add_argument("--interval", type=int, default=10)
    args = ap.parse_args()

    while True:
        total = 0
        for user_dir in list_user_dirs():
            total += process_user(user_dir)
        if not args.watch:
            print(f"done ({total} promoted).")
            return 0
        time.sleep(max(1, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
