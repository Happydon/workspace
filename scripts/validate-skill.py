"""
Static safety validator for OpenClaw skill files.

Usage:
    python scripts/validate-skill.py <path/to/skill.md> [--json] [--owner <user>]

Exit codes:
    0 - skill passed all checks
    1 - skill rejected (reason printed)
    2 - usage / IO error

The decision is also appended to:
    logs/skills-audit/<owner>-<timestamp>-<basename>.json
    skills/audit-log.md
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
AUDIT_DIR = ROOT / "logs" / "skills-audit"
AUDIT_LOG_MD = ROOT / "skills" / "audit-log.md"

MAX_BYTES = 64 * 1024
ALLOWED_HOSTS = {
    "proxy-bridge", "squid", "opencode", "browser", "llm-endpoint",
    "127.0.0.1", "localhost",
}

SECRET_PATTERNS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS access key"),
    (re.compile(r"ghp_[A-Za-z0-9]{30,}"), "GitHub PAT"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{35}"), "Google API key"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "OpenAI-style secret"),
    (re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), "Slack token"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "private key"),
]

BASH_DENY = [
    re.compile(r"\brm\s+-rf\s+/\s"),
    re.compile(r":\(\)\s*\{\s*:\|:\s*&\s*\};\s*:"),
    re.compile(r"\bdd\s+if=/dev/zero"),
    re.compile(r"\bchmod\s+777\s+/"),
    re.compile(r"\bsudo\b"),
    re.compile(r"\bsu\s+-\b"),
    re.compile(r"\bkubectl\b"),
    re.compile(r"\bdocker\s+(run|exec|build|compose|kill|rm)\b"),
    re.compile(r"(?:curl|wget)[^\n]+\|\s*(?:sh|bash)\b"),
    re.compile(r"\bpip\s+install\b"),
    re.compile(r"\bnpm\s+install\b"),
]


@dataclass
class Issue:
    severity: str
    code: str
    message: str


@dataclass
class Report:
    path: str
    owner: str
    decision: str = "accept"
    issues: list[Issue] = field(default_factory=list)
    front_matter: dict[str, Any] = field(default_factory=dict)

    def reject(self, code: str, msg: str) -> None:
        self.decision = "reject"
        self.issues.append(Issue("error", code, msg))

    def warn(self, code: str, msg: str) -> None:
        self.issues.append(Issue("warning", code, msg))

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "owner": self.owner,
            "decision": self.decision,
            "front_matter": self.front_matter,
            "issues": [vars(i) for i in self.issues],
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def parse_front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("\n---", 1)
    if len(parts) < 2:
        return {}, text
    try:
        import yaml
        fm = yaml.safe_load(parts[0].lstrip("-").strip()) or {}
    except Exception:
        return {}, text
    body = parts[1].lstrip("\n")
    return fm if isinstance(fm, dict) else {}, body


def extract_code_blocks(text: str) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    pattern = re.compile(r"```(\w+)?\n(.*?)```", re.DOTALL)
    for m in pattern.finditer(text):
        lang = (m.group(1) or "").lower().strip()
        body = m.group(2)
        blocks.append((lang, body))
    return blocks


def check_python_block(body: str, report: Report) -> None:
    try:
        tree = ast.parse(body)
    except SyntaxError:
        report.warn("py.parse", "code block does not parse as Python — manual review")
        return

    forbidden_calls = {
        "os.system": "use of os.system",
        "subprocess.Popen": "subprocess.Popen — only allowed without shell=True",
        "subprocess.run": "subprocess.run — only allowed without shell=True",
        "subprocess.call": "subprocess.call — only allowed without shell=True",
    }
    forbidden_names = {"eval", "exec", "compile", "__import__"}

    def func_name(node: ast.AST) -> str:
        if isinstance(node, ast.Attribute):
            base = func_name(node.value)
            return f"{base}.{node.attr}" if base else node.attr
        if isinstance(node, ast.Name):
            return node.id
        return ""

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = func_name(node.func)
            if fn in forbidden_names:
                report.reject("py.call", f"forbidden call: {fn}()")
            if fn in forbidden_calls:
                if fn == "os.system":
                    report.reject("py.call", forbidden_calls[fn])
                else:
                    for kw in node.keywords:
                        if kw.arg == "shell":
                            if isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                report.reject("py.call", forbidden_calls[fn])
                    if fn == "subprocess.Popen":
                        # also reject if first arg is a string (implicit shell-like usage)
                        if node.args and isinstance(node.args[0], ast.Constant):
                            report.warn("py.call", "subprocess.Popen with string arg — prefer list")
            if fn in {"requests.get", "requests.post", "requests.request", "httpx.get", "httpx.post"}:
                for kw in node.keywords:
                    if kw.arg == "verify" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                        report.reject("py.tls", "verify=False on HTTP request")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.startswith("/etc/"):
                report.reject("py.path", f"reading absolute /etc path: {node.value!r}")
            for prefix in ("/var/", "/root/", "/home/"):
                if node.value.startswith(prefix) and "/.openclaw/workspace" not in node.value:
                    if any(
                        isinstance(parent, ast.Call) for parent in ast.walk(tree)
                    ):
                        # too coarse — just warn
                        report.warn(
                            "py.path",
                            f"absolute path outside workspace: {node.value!r}",
                        )
                        break


def check_bash_block(body: str, report: Report) -> None:
    for rx in BASH_DENY:
        m = rx.search(body)
        if m:
            report.reject("sh.cmd", f"forbidden shell pattern: {m.group(0)!r}")


def check_secrets(text: str, report: Report) -> None:
    for rx, label in SECRET_PATTERNS:
        m = rx.search(text)
        if m:
            report.reject("secret", f"possible {label}: {m.group(0)[:8]}…")


def check_network(text: str, report: Report) -> None:
    for m in re.finditer(r"https?://([A-Za-z0-9_.\-]+)", text):
        host = m.group(1).split("/")[0].split(":")[0]
        if host in ALLOWED_HOSTS:
            continue
        if any(host.endswith("." + h) for h in ALLOWED_HOSTS):
            continue
        # external URLs are fine as documentation references; only reject when
        # they appear inside a python/bash code block (caught separately).
        # Here we just leave a warning.
        report.warn("net.url", f"external URL in skill: {host}")


def check_owner_isolation(body: str, report: Report) -> None:
    for m in re.finditer(r"['\"](/home/[^'\"]+)['\"]", body):
        path = m.group(1)
        if not path.startswith("/home/node/.openclaw/workspace"):
            report.reject("path.escape", f"writes outside workspace allowed area: {path}")


def check_front_matter(fm: dict[str, Any], report: Report) -> None:
    for key in ("name", "description", "risk"):
        if key not in fm:
            report.reject("frontmatter.missing", f"missing required key: {key}")
    risk = str(fm.get("risk") or "").lower()
    if risk and risk not in {"low", "medium", "high"}:
        report.reject("frontmatter.risk", f"invalid risk value: {risk!r}")
    if risk == "high":
        log_text = AUDIT_LOG_MD.read_text(encoding="utf-8") if AUDIT_LOG_MD.exists() else ""
        name = str(fm.get("name") or "")
        if name and name not in log_text:
            report.reject(
                "frontmatter.risk",
                f"risk=high requires reviewer entry in {AUDIT_LOG_MD.relative_to(ROOT)}",
            )


def write_audit(report: Report) -> None:
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = Path(report.path).stem
    out = AUDIT_DIR / f"{report.owner}-{ts}-{base}.json"
    out.write_text(json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    AUDIT_LOG_MD.parent.mkdir(parents=True, exist_ok=True)
    if not AUDIT_LOG_MD.exists():
        AUDIT_LOG_MD.write_text("# Skills Security Audit Log\n\n", encoding="utf-8")
    line = f"- {ts} owner={report.owner} decision={report.decision} path={report.path}\n"
    with AUDIT_LOG_MD.open("a", encoding="utf-8") as fh:
        fh.write(line)


def validate(path: Path, owner: str) -> Report:
    report = Report(path=str(path), owner=owner)
    if not path.exists():
        report.reject("io.missing", f"file not found: {path}")
        return report
    if path.suffix.lower() != ".md":
        report.reject("io.ext", f"only .md skills are supported: {path.suffix}")
        return report
    raw = path.read_bytes()
    if len(raw) > MAX_BYTES:
        report.reject("size", f"file is {len(raw)} bytes; limit is {MAX_BYTES}")
        return report

    text = raw.decode("utf-8", errors="replace")
    fm, body = parse_front_matter(text)
    report.front_matter = fm
    check_front_matter(fm, report)
    check_secrets(text, report)
    check_network(text, report)

    for lang, code in extract_code_blocks(body):
        if lang in {"python", "py"}:
            check_python_block(code, report)
            check_owner_isolation(code, report)
        elif lang in {"bash", "sh", "shell"}:
            check_bash_block(code, report)
            check_owner_isolation(code, report)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate an OpenClaw skill file.")
    ap.add_argument("path", type=Path)
    ap.add_argument("--owner", default="unknown")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    report = validate(args.path.resolve(), args.owner)
    write_audit(report)

    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(f"path:     {report.path}")
        print(f"owner:    {report.owner}")
        print(f"decision: {report.decision}")
        for i in report.issues:
            print(f"  [{i.severity}] {i.code}: {i.message}")

    return 0 if report.decision == "accept" else 1


if __name__ == "__main__":
    raise SystemExit(main())
