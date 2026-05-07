"""
Switch Squid policy between `open` and `whitelist` by copying the matching
template into `config/squid/active.conf` (the file mounted into the container).

Usage:
    python scripts/squid_mode.py [open|whitelist]   # default: read SQUID_MODE / open
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "config" / "squid"
ACTIVE = SRC_DIR / "active.conf"


def main() -> int:
    mode = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SQUID_MODE", "open")).lower()
    if mode not in {"open", "whitelist"}:
        print(f"unknown mode {mode!r}; use 'open' or 'whitelist'", file=sys.stderr)
        return 2
    src = SRC_DIR / f"squid.{mode}.conf"
    if not src.exists():
        print(f"missing template: {src}", file=sys.stderr)
        return 1
    shutil.copyfile(src, ACTIVE)
    print(f"squid mode -> {mode} ({ACTIVE.relative_to(ROOT)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
