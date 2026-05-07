"""
Thin client for the OpenCode HTTP API used as the agent's "code generation" tool.

Usage:
    python scripts/opencode_run.py "<prompt>" \
        [--user <id>] [--register-as <name.py>] [--register-desc "..."]

The OpenCode service is reachable inside the docker network at
http://opencode:4096 (override via OPENCODE_BASE_URL). This script:

1. Creates a session at $OPENCODE_BASE_URL with cwd pinned to
   /workspace/users/<user>/scripts (which on the host is
   workspace/users/<user>/scripts — already mounted into the opencode service).
2. Sends a message and waits for completion.
3. If --register-as is given, appends an entry to workspace/users/<user>/scripts/registry.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
USERS_ROOT = ROOT / "workspace" / "users"

DEFAULT_BASE = os.environ.get("OPENCODE_BASE_URL", "http://opencode:4096")


def get_user(arg: str | None) -> str:
    user = arg or os.environ.get("OPENCLAW_USER_ID")
    if not user:
        raise SystemExit("OPENCLAW_USER_ID not set; pass --user")
    return user


def post(url: str, body: dict, timeout: float = 120.0) -> dict:
    r = requests.post(url, json=body, timeout=timeout)
    r.raise_for_status()
    return r.json()


def get(url: str, timeout: float = 30.0) -> dict:
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    return r.json()


def run_prompt(base: str, cwd: str, prompt: str, model: str | None) -> dict:
    sess = post(f"{base}/sessions", {"cwd": cwd})
    sid = sess.get("id") or sess.get("sessionId") or sess.get("session", {}).get("id")
    if not sid:
        raise SystemExit(f"could not parse session id from response: {sess}")
    msg_body: dict = {"text": prompt}
    if model:
        msg_body["model"] = model
    msg = post(f"{base}/sessions/{sid}/messages", msg_body, timeout=600)
    deadline = time.time() + 600
    while time.time() < deadline:
        state = get(f"{base}/sessions/{sid}")
        if state.get("status") in {"completed", "done", "stopped", "errored", "failed"}:
            return {"session": sid, "state": state, "last_message": msg}
        time.sleep(2)
    return {"session": sid, "state": {"status": "timeout"}, "last_message": msg}


def append_registry(user: str, name: str, desc: str | None) -> None:
    reg = USERS_ROOT / user / "scripts" / "registry.json"
    reg.parent.mkdir(parents=True, exist_ok=True)
    if reg.exists():
        data = json.loads(reg.read_text(encoding="utf-8"))
    else:
        data = {"owner": user, "scripts": []}
    entry = {
        "name": name,
        "description": desc or "",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    data.setdefault("scripts", []).append(entry)
    reg.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"registered: {name} in {reg.relative_to(ROOT)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt")
    ap.add_argument("--user")
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--model")
    ap.add_argument("--register-as")
    ap.add_argument("--register-desc")
    args = ap.parse_args()

    user = get_user(args.user)
    cwd = f"/workspace/users/{user}/scripts"
    if not cwd.startswith("/workspace/users/"):
        raise SystemExit("cwd must be under /workspace/users/")
    result = run_prompt(args.base, cwd, args.prompt, args.model)
    print(json.dumps({"session": result["session"], "status": result["state"].get("status")}, indent=2))

    if args.register_as:
        append_registry(user, args.register_as, args.register_desc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
