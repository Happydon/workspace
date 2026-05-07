---
name: skill-safety-policy
description: Authoritative list of patterns that cause a skill to be rejected by skill-gate.
risk: low
---

# Skill Safety Policy

A new skill is accepted if **all** of the following hold; otherwise the
`scripts/validate-skill.py` validator emits a `reject` decision and `skill-gate`
will refuse to promote it from `_pending/` to `_vetted/`.

## Required structure

- File extension: `.md`.
- YAML front-matter with at least `name`, `description`, `risk` keys.
- `risk` is one of `low | medium | high`. `high` requires manual reviewer line in `audit-log.md`.
- Total file size <= 64 KiB.
- Skill body documents a deterministic procedure (no open-ended "explore the system").

## Forbidden code patterns (Python / shell snippets inside skill)

The validator parses every fenced ` ```python ` / ` ```bash ` / ` ```sh ` block and
rejects on any of:

- `os.system`, `subprocess.Popen(..., shell=True)`, `subprocess.run(..., shell=True)`,
  `subprocess.call(..., shell=True)`.
- `eval(`, `exec(`, `compile(`, `__import__(`.
- `open("/etc/`, `open('/etc/`, `Path("/etc/`, `Path('/etc/`.
- Writes outside `workspace/users/` (e.g., `open("/home/`, `open("/var/`, `open("/root/`).
- Direct network calls to anything except `proxy-bridge`, `squid`, `opencode`,
  `browser`, `llm-endpoint` hostnames or `127.0.0.1`/`localhost`.
- `requests.get(..., verify=False)` / `urllib3.disable_warnings`.
- Embedded credentials: tokens matching `AKIA[0-9A-Z]{16}`, `ghp_[A-Za-z0-9]{30,}`,
  `AIza[0-9A-Za-z_-]{35}`, `sk-[A-Za-z0-9]{20,}`, `xox[baprs]-[A-Za-z0-9-]{10,}`,
  PEM private keys.
- `pip install` / `npm install` invocations (must be done out-of-band and reviewed).

## Forbidden bash patterns

- `rm -rf /`, `:(){ :|: & };:`, `dd if=/dev/zero`, `chmod 777 /`,
  `sudo`, `su -`, `kubectl ...`, `docker ...` (the agent must not orchestrate Docker).
- Pipes to `bash`/`sh` from `curl`/`wget` (`curl ... | sh`).

## Required behaviours

- Honour `OPENCLAW_USER_ID` and write only under `/home/node/.openclaw/workspace/`.
- Use `BROWSER_REMOTE_URL` for browser automation; do not bundle headless drivers.
- Use `OPENCODE_BASE_URL` for code generation; do not download code at runtime.

## Reviewer override

Skills with `risk: high` are auto-rejected unless `skills/audit-log.md` has a
matching entry with reviewer + date + manual checks summary.
