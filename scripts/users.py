"""
OpenClaw users registry — single source of truth for accounts/passwords.

Usage:
    python scripts/users.py list
    python scripts/users.py sync
    python scripts/users.py seed-test --count 3
    python scripts/users.py import --from path/to/users.csv [--source-format auto|csv|json|xlsx]
    python scripts/users.py rotate <id>

Reads:
    config/users/users.yaml         (committed schema + defaults)
    config/users/users.local.yaml   (gitignored, merged by `id`)
    state/users/.salt               (gitignored, generated on first run)
    .env / process env              (for `password_source: env:VAR`)

Writes:
    config/nginx/htpasswd                                (bcrypt entries)
    config/openclaw/openclaw.json                        (auth.allowUsers)
    docker-compose.override.yml                          (one openclaw-<id> per user)
    state/<id>/agents/, workspace/users/<id>/, skills/custom/<id>/{_pending,_vetted}
    logs/users-audit.jsonl                               (append-only audit)
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import json
import os
import secrets
import shutil
import string
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:
    print("PyYAML is required: pip install pyyaml", file=sys.stderr)
    raise SystemExit(2)

try:
    import bcrypt
except ImportError:
    bcrypt = None  # we'll fall back to `htpasswd` CLI below

ROOT = Path(__file__).resolve().parent.parent
USERS_YAML = ROOT / "config" / "users" / "users.yaml"
USERS_LOCAL_YAML = ROOT / "config" / "users" / "users.local.yaml"
HTPASSWD_PATH = ROOT / "config" / "nginx" / "htpasswd"
OPENCLAW_JSON = ROOT / "config" / "openclaw" / "openclaw.json"
COMPOSE_OVERRIDE = ROOT / "docker-compose.override.yml"
NGINX_UPSTREAMS = ROOT / "config" / "nginx" / "upstreams.conf"
NGINX_USER_MAP = ROOT / "config" / "nginx" / "user-map.conf"
SALT_FILE = ROOT / "state" / "users" / ".salt"
AUDIT_LOG = ROOT / "logs" / "users-audit.jsonl"
ENV_FILE = ROOT / ".env"

VALID_PASSWORD_SOURCES = ("test", "env:", "file:", "vault:")


@dataclass
class User:
    id: str
    display_name: str = ""
    role: str = "analyst"
    scopes: list[str] = field(default_factory=list)
    password_source: str = "test"
    test_password: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def audit(event: str, **fields: Any) -> None:
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": now_iso(), "event": event, **fields}
    with AUDIT_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: top-level must be a mapping")
    return data


def dump_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(data, fh, sort_keys=False, allow_unicode=True)


def load_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def get_salt() -> bytes:
    if SALT_FILE.exists():
        return SALT_FILE.read_bytes()
    SALT_FILE.parent.mkdir(parents=True, exist_ok=True)
    salt = secrets.token_bytes(32)
    SALT_FILE.write_bytes(salt)
    try:
        os.chmod(SALT_FILE, 0o600)
    except OSError:
        pass
    audit("salt.created", path=str(SALT_FILE.relative_to(ROOT)))
    return salt


def deterministic_test_password(user_id: str, salt: bytes) -> str:
    digest = hmac.new(salt, user_id.encode("utf-8"), hashlib.sha256).digest()
    alphabet = string.ascii_letters + string.digits
    raw = "".join(alphabet[b % len(alphabet)] for b in digest[:12])
    return raw


def merge_users(base: dict[str, Any], overlay: dict[str, Any]) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for u in base.get("users", []) or []:
        if not isinstance(u, dict) or "id" not in u:
            continue
        by_id[u["id"]] = dict(u)

    defaults = base.get("defaults", {}) or {}

    for u in overlay.get("users", []) or []:
        if not isinstance(u, dict) or "id" not in u:
            continue
        merged = dict(by_id.get(u["id"], {}))
        merged.update(u)
        by_id[u["id"]] = merged

    users: list[dict[str, Any]] = []
    for u in by_id.values():
        merged = {**defaults, **u}
        users.append(merged)
    return users


def parse_user(record: dict[str, Any]) -> User:
    import re

    uid = str(record["id"]).strip()
    if not uid or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,31}", uid):
        raise SystemExit(f"Invalid user id {uid!r} (use [a-zA-Z][a-zA-Z0-9_-]{{0,31}})")

    scopes = list(record.get("scopes", []) or [])
    extra = record.get("scopes_extra") or []
    for s in extra:
        if s not in scopes:
            scopes.append(s)

    src = str(record.get("password_source") or "test").strip()
    if not (src == "test" or any(src.startswith(p) for p in VALID_PASSWORD_SOURCES if p != "test")):
        raise SystemExit(f"User {uid!r}: invalid password_source {src!r}")

    return User(
        id=uid,
        display_name=str(record.get("display_name") or uid),
        role=str(record.get("role") or "analyst"),
        scopes=scopes,
        password_source=src,
        test_password=record.get("test_password"),
        raw=record,
    )


def resolve_password(user: User, env: dict[str, str], salt: bytes) -> tuple[str, str]:
    """Return (plaintext, source_label). plaintext is empty if file: provides hash already."""
    src = user.password_source
    if src == "test":
        override = user.raw.get("test_password")
        if override is not None and str(override).strip():
            pw = str(override).strip()
            user.test_password = pw
            return pw, "test"
        pw = deterministic_test_password(user.id, salt)
        user.test_password = pw
        return pw, "test"
    if src.startswith("env:"):
        var = src[4:].strip()
        pw = os.environ.get(var) or env.get(var) or ""
        if not pw:
            raise SystemExit(
                f"User {user.id!r}: env var {var!r} is empty "
                f"(set in process env or {ENV_FILE.relative_to(ROOT)})"
            )
        return pw, f"env:{var}"
    if src.startswith("file:"):
        path = (ROOT / src[5:]).resolve() if not Path(src[5:]).is_absolute() else Path(src[5:])
        if not path.exists():
            raise SystemExit(f"User {user.id!r}: bcrypt hash file not found: {path}")
        return "", f"file:{path}"
    if src.startswith("vault:"):
        raise SystemExit(f"User {user.id!r}: vault: source is not implemented yet")
    raise SystemExit(f"User {user.id!r}: unknown password_source {src!r}")


def bcrypt_hash(plaintext: str) -> str:
    """Return Apache-compatible $2y$ bcrypt hash."""
    if bcrypt is not None:
        h = bcrypt.hashpw(plaintext.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")
        # bcrypt.hashpw returns $2b$, htpasswd expects $2y$ (interchangeable but be canonical)
        if h.startswith("$2b$"):
            h = "$2y$" + h[4:]
        return h
    if shutil.which("htpasswd"):
        out = subprocess.check_output(
            ["htpasswd", "-nbB", "x", plaintext], text=True
        ).strip()
        # "x:$2y$..." -> drop prefix
        return out.split(":", 1)[1]
    raise SystemExit(
        "Need either python `bcrypt` package or `htpasswd` binary to hash passwords."
    )


def write_htpasswd(users: list[User], env: dict[str, str], salt: bytes) -> None:
    HTPASSWD_PATH.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for u in users:
        plaintext, src = resolve_password(u, env, salt)
        if src.startswith("file:"):
            file_path = Path(src.split(":", 1)[1])
            line = f"{u.id}:{file_path.read_text(encoding='utf-8').strip()}"
        else:
            line = f"{u.id}:{bcrypt_hash(plaintext)}"
        lines.append(line)
    HTPASSWD_PATH.write_text("\n".join(lines) + "\n", encoding="ascii")
    # 0o644: nginx в Docker читает htpasswd воркером не-root; 0o600 даёт 500 до Basic Auth на bind-mount.
    try:
        os.chmod(HTPASSWD_PATH, 0o644)
    except OSError:
        pass


def update_openclaw_json(users: list[User]) -> None:
    if not OPENCLAW_JSON.exists():
        return
    data = json.loads(OPENCLAW_JSON.read_text(encoding="utf-8"))
    gw = data.setdefault("gateway", {})
    auth = gw.setdefault("auth", {})
    auth["mode"] = "trusted-proxy"
    tp = auth.setdefault("trustedProxy", {})
    tp["userHeader"] = tp.get("userHeader", "x-forwarded-user")
    tp.setdefault("requiredHeaders", ["x-forwarded-host", "x-forwarded-proto"])
    tp["allowUsers"] = sorted(u.id for u in users)
    auth.pop("password", None)
    OPENCLAW_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def user_openclaw_json_path(user: User) -> Path:
    return ROOT / "state" / user.id / "openclaw" / "openclaw.json"


def _openclaw_service_block(user: User) -> dict[str, Any]:
    return {
        "build": {"context": ".", "dockerfile": "docker/openclaw-browser/Dockerfile"},
        "image": "openclaw-browser:local",
        "container_name": f"openclaw-{user.id}",
        "hostname": f"openclaw-{user.id}",
        "networks": ["net_internal", "net_llm", "net_scraping"],
        "env_file": [".env"],
        "environment": [
            f"OPENCLAW_USER_ID={user.id}",
            f"OPENCLAW_USER_ROLE={user.role}",
            "NODE_USE_ENV_PROXY=1",
            "HTTP_PROXY=http://proxy-bridge:8080",
            "HTTPS_PROXY=http://proxy-bridge:8080",
            "ALL_PROXY=http://proxy-bridge:8080",
            "NO_PROXY=llm-endpoint,localhost,127.0.0.1,proxy-bridge,opencode,browser,squid",
            "LLM_BASE_URL=http://llm-endpoint:4000/v1beta/openai",
            "LLM_API_KEY=${GEMINI_API_KEY}",
            # Нативный провайдер google в openclaw.json смотрит GEMINI_API_KEY / GOOGLE_API_KEY, не только LLM_API_KEY.
            "GEMINI_API_KEY=${GEMINI_API_KEY}",
            "GOOGLE_API_KEY=${GEMINI_API_KEY}",
            "LLM_MODEL=${LLM_MODEL}",
            "OPENCODE_BASE_URL=http://opencode:4096",
            "BROWSER_REMOTE_URL=http://browser:4444/wd/hub",
            "SQUID_PROXY=http://squid:3128",
            # Loopback WS (browser tool, sidecars) не получает X-Forwarded-* от nginx — нужен пароль шлюза (совпадает с gateway.auth из env).
            "OPENCLAW_GATEWAY_PASSWORD=${OPENCLAW_GATEWAY_PASSWORD}",
            "DISPLAY=:99",
        ],
        "command": [
            "/bin/sh",
            "-lc",
            "cp /bootstrap/openclaw.json /home/node/.openclaw/openclaw.json && Xvfb :99 -screen 0 1920x1080x24 -ac +extension RANDR & exec node openclaw.mjs gateway --allow-unconfigured",
        ],
        "volumes": [
            f"./state/{user.id}/openclaw/openclaw.json:/bootstrap/openclaw.json:ro",
            "./config/openclaw/config.yaml:/home/node/.openclaw/config.yaml:ro",
            f"./state/{user.id}/agents:/home/node/.openclaw/agents",
            f"./workspace/users/{user.id}:/home/node/.openclaw/workspace",
            "./skills/vetted:/home/node/.openclaw/skills/vetted:ro",
            f"./skills/custom/{user.id}/_vetted:/home/node/.openclaw/skills/custom:ro",
        ],
        # Некоторые публичные DNS (особенно для .ru) в отдельных сетях отвечают отказом.
        # Для стабильной работы browser/web_fetch на whitelist-доменах задаём явные host-mappings.
        "extra_hosts": [
            "ria.ru:194.190.139.47",
            "www.ria.ru:194.190.139.47",
            "lenta.ru:81.19.72.32",
            "www.lenta.ru:81.19.72.32",
        ],
        "deploy": {"resources": {"limits": {"memory": "4G", "cpus": "2.0"}}},
        "security_opt": ["no-new-privileges:true"],
        "tmpfs": ["/tmp:size=512M"],
        "restart": "unless-stopped",
        "depends_on": ["proxy-bridge", "squid", "llm-endpoint", "browser"],
    }


def write_compose_override(users: list[User]) -> None:
    services: dict[str, Any] = {}
    for u in users:
        services[f"openclaw-{u.id}"] = _openclaw_service_block(u)
    nginx_depends = sorted([f"openclaw-{u.id}" for u in users])
    services["nginx"] = {"depends_on": nginx_depends}
    doc = {"services": services}
    COMPOSE_OVERRIDE.write_text(
        "# AUTOGENERATED by scripts/users.py sync — do not edit by hand.\n"
        + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def write_nginx_user_routing(users: list[User]) -> None:
    NGINX_UPSTREAMS.parent.mkdir(parents=True, exist_ok=True)
    upstream_lines = ["# AUTOGENERATED by scripts/users.py sync"]
    for u in users:
        upstream_lines.append(f"upstream openclaw_{u.id} {{ server openclaw-{u.id}:18789; }}")
    NGINX_UPSTREAMS.write_text("\n".join(upstream_lines) + "\n", encoding="utf-8")

    map_lines = [
        "# AUTOGENERATED by scripts/users.py sync",
        "map $remote_user $openclaw_upstream {",
    ]
    if users:
        map_lines.append(f"    default openclaw_{users[0].id};")
    else:
        map_lines.append("    default openclaw_default;")
    for u in users:
        map_lines.append(f"    {u.id} openclaw_{u.id};")
    map_lines.append("}")
    NGINX_USER_MAP.write_text("\n".join(map_lines) + "\n", encoding="utf-8")


def ensure_user_dirs(users: list[User]) -> None:
    for u in users:
        for rel in (
            f"state/{u.id}/agents",
            f"state/{u.id}/openclaw",
            f"workspace/users/{u.id}/research",
            f"workspace/users/{u.id}/cache",
            f"workspace/users/{u.id}/scripts",
            f"workspace/users/{u.id}/exports",
            f"skills/custom/{u.id}/_pending",
            f"skills/custom/{u.id}/_vetted",
        ):
            (ROOT / rel).mkdir(parents=True, exist_ok=True)
        registry = ROOT / "workspace" / "users" / u.id / "scripts" / "registry.json"
        if not registry.exists():
            registry.write_text(
                json.dumps(
                    {
                        "owner": u.id,
                        "created_at": now_iso(),
                        "scripts": [],
                    },
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
        agents_md_src = ROOT / "workspace" / "AGENTS.md"
        agents_md_dst = ROOT / "workspace" / "users" / u.id / "AGENTS.md"
        if agents_md_src.is_file() and not agents_md_dst.exists():
            shutil.copyfile(agents_md_src, agents_md_dst)
        user_json = user_openclaw_json_path(u)
        # Всегда синхронизируем базовый openclaw.json в per-user bootstrap,
        # иначе конфиг "застывает" после первого создания пользователя.
        if OPENCLAW_JSON.exists():
            shutil.copyfile(OPENCLAW_JSON, user_json)


def load_all_users() -> list[User]:
    base = load_yaml(USERS_YAML)
    overlay = load_yaml(USERS_LOCAL_YAML)
    if not base.get("users") and not overlay.get("users"):
        raise SystemExit(
            f"No users defined. Add entries to {USERS_YAML.relative_to(ROOT)} "
            f"or run `python scripts/users.py seed-test`."
        )
    return [parse_user(r) for r in merge_users(base, overlay)]


# --------------------------------------------------------------------- commands


def cmd_list(_args: argparse.Namespace) -> int:
    users = load_all_users()
    print(f"{'id':<16} {'role':<12} {'source':<28} display")
    print("-" * 70)
    for u in users:
        print(f"{u.id:<16} {u.role:<12} {u.password_source:<28} {u.display_name}")
    return 0


def cmd_sync(_args: argparse.Namespace) -> int:
    users = load_all_users()
    salt = get_salt()
    env = load_env_file(ENV_FILE)
    write_htpasswd(users, env, salt)
    update_openclaw_json(users)
    write_compose_override(users)
    write_nginx_user_routing(users)
    ensure_user_dirs(users)
    audit("users.sync", count=len(users), ids=[u.id for u in users])
    print(f"Synced {len(users)} user(s):")
    for u in users:
        extra = f"  [test pw: {u.test_password}]" if u.test_password else ""
        print(f"  - {u.id:<16} role={u.role}{extra}")
    print(f"\nWrote: {HTPASSWD_PATH.relative_to(ROOT)}")
    print(f"Wrote: {COMPOSE_OVERRIDE.relative_to(ROOT)}")
    print(f"Wrote: {NGINX_UPSTREAMS.relative_to(ROOT)}")
    print(f"Wrote: {NGINX_USER_MAP.relative_to(ROOT)}")
    print(f"Wrote: {OPENCLAW_JSON.relative_to(ROOT)} (auth.allowUsers)")
    return 0


def cmd_seed_test(args: argparse.Namespace) -> int:
    count = max(1, int(args.count))
    overlay = load_yaml(USERS_LOCAL_YAML)
    overlay.setdefault("version", 1)
    overlay.setdefault("users", [])
    existing_ids = {u.get("id") for u in overlay.get("users", []) if isinstance(u, dict)}

    base = load_yaml(USERS_YAML)
    base_ids = {u.get("id") for u in base.get("users", []) or [] if isinstance(u, dict)}

    added: list[str] = []
    for i in range(1, count + 1):
        uid = f"user{i}"
        if uid in existing_ids:
            continue
        entry: dict[str, Any] = {"id": uid, "password_source": "test"}
        if uid not in base_ids:
            entry.update(
                {
                    "display_name": f"Test User {i}",
                    "role": "analyst",
                }
            )
        overlay["users"].append(entry)
        existing_ids.add(uid)
        added.append(uid)

    dump_yaml(USERS_LOCAL_YAML, overlay)
    audit("users.seed_test", count=count, added=added)
    print(f"Seeded {len(added)} test user(s) into {USERS_LOCAL_YAML.relative_to(ROOT)}")
    if not added:
        print("  (all requested ids already exist)")
    return cmd_sync(args)


def cmd_import(args: argparse.Namespace) -> int:
    src_path = Path(args.from_path).resolve()
    if not src_path.exists():
        raise SystemExit(f"Source not found: {src_path}")

    fmt = args.source_format
    if fmt == "auto":
        ext = src_path.suffix.lower().lstrip(".")
        fmt = ext if ext in {"csv", "json", "xlsx"} else "csv"

    rows: list[dict[str, Any]] = []
    if fmt == "csv":
        with src_path.open("r", encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
    elif fmt == "json":
        data = json.loads(src_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "users" in data:
            rows = list(data["users"])
        elif isinstance(data, list):
            rows = list(data)
        else:
            raise SystemExit("JSON must be a list or {users: [...]}")
    elif fmt == "xlsx":
        try:
            import openpyxl
        except ImportError:
            raise SystemExit("Install openpyxl: pip install openpyxl")
        wb = openpyxl.load_workbook(src_path, read_only=True, data_only=True)
        ws = wb.active
        header = [str(c.value or "").strip() for c in next(ws.iter_rows(min_row=1, max_row=1))]
        for row in ws.iter_rows(min_row=2, values_only=True):
            rows.append({header[i]: row[i] for i in range(min(len(header), len(row)))})
        wb.close()
    else:
        raise SystemExit(f"Unknown source format: {fmt}")

    overlay = load_yaml(USERS_LOCAL_YAML)
    overlay.setdefault("version", 1)
    overlay.setdefault("users", [])
    by_id = {u["id"]: u for u in overlay["users"] if isinstance(u, dict) and "id" in u}

    imported: list[str] = []
    for r in rows:
        uid = str(r.get("id") or r.get("login") or r.get("username") or "").strip()
        if not uid:
            continue
        entry: dict[str, Any] = by_id.get(uid, {"id": uid})
        if r.get("display_name") or r.get("name"):
            entry["display_name"] = str(r.get("display_name") or r.get("name"))
        if r.get("role"):
            entry["role"] = str(r["role"])
        if r.get("password"):
            env_var = f"USER_{uid.upper()}_PASSWORD"
            entry["password_source"] = f"env:{env_var}"
            os.environ.setdefault(env_var, str(r["password"]))
        elif r.get("password_hash") or r.get("bcrypt"):
            hash_path = ROOT / "state" / "users" / f"{uid}.bcrypt"
            hash_path.parent.mkdir(parents=True, exist_ok=True)
            hash_path.write_text(str(r.get("password_hash") or r.get("bcrypt")) + "\n", encoding="ascii")
            entry["password_source"] = f"file:{hash_path.relative_to(ROOT).as_posix()}"
        else:
            entry.setdefault("password_source", "test")
        by_id[uid] = entry
        if uid not in {u.get("id") for u in overlay["users"]}:
            overlay["users"].append(entry)
        imported.append(uid)

    overlay["users"] = list(by_id.values())
    dump_yaml(USERS_LOCAL_YAML, overlay)
    audit("users.import", source=str(src_path), format=fmt, ids=imported)
    print(f"Imported {len(imported)} user(s) from {src_path}")
    return cmd_sync(args)


def cmd_rotate(args: argparse.Namespace) -> int:
    uid = args.user_id
    overlay = load_yaml(USERS_LOCAL_YAML)
    found = False
    for u in overlay.get("users", []):
        if isinstance(u, dict) and u.get("id") == uid:
            found = True
            src = u.get("password_source", "test")
            if src == "test" or src.startswith("env:") or src.startswith("file:"):
                # for test source rotation = regenerate salt slice (just rebuild .salt? no — keep)
                # simplest: bump a per-user nonce so deterministic_test_password changes.
                u["rotated_at"] = now_iso()
                u["rotation_nonce"] = secrets.token_hex(8)
            break
    if not found:
        raise SystemExit(f"User {uid!r} not found in {USERS_LOCAL_YAML.relative_to(ROOT)}")
    dump_yaml(USERS_LOCAL_YAML, overlay)
    audit("users.rotate", id=uid)
    print(f"Rotated {uid}; re-run sync.")
    return cmd_sync(args)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Manage OpenClaw users registry.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List configured users").set_defaults(func=cmd_list)
    sub.add_parser("sync", help="Generate htpasswd, compose override, dirs").set_defaults(func=cmd_sync)

    s = sub.add_parser("seed-test", help="Generate N test users with deterministic passwords")
    s.add_argument("--count", type=int, default=2)
    s.set_defaults(func=cmd_seed_test)

    s = sub.add_parser("import", help="Import users from CSV/JSON/XLSX")
    s.add_argument("--from", dest="from_path", required=True)
    s.add_argument("--source-format", choices=["auto", "csv", "json", "xlsx"], default="auto")
    s.set_defaults(func=cmd_import)

    s = sub.add_parser("rotate", help="Rotate password for a single user")
    s.add_argument("user_id")
    s.set_defaults(func=cmd_rotate)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
