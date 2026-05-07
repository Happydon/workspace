"""
Open URL in a real (non-headless) Chromium running in the `browser` container.

Usage:
    python scripts/browse.py <url> [--out <file.html>] [--screenshot <file.png>]
                              [--wait <seconds>] [--user <id>] [--proxy <url>]

The browser is reached via Selenium WebDriver remote at $BROWSER_REMOTE_URL
(default http://browser:4444/wd/hub) and the session is configured with a real
window (Xvfb-backed), no `--headless`. The noVNC viewer is exposed on
localhost:7900 if you need to watch the session.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
except ImportError:
    print("selenium is required. pip install selenium", file=sys.stderr)
    raise SystemExit(2)


def resolve_out_paths(user: str, url: str, out: str | None, screenshot: str | None) -> tuple[Path, Path | None]:
    base = ROOT / "workspace" / "users" / user / "cache"
    base.mkdir(parents=True, exist_ok=True)
    slug = "".join(c if c.isalnum() else "-" for c in url)[:80].strip("-") or "page"
    html_path = Path(out) if out else base / f"{slug}.html"
    if not html_path.is_absolute():
        html_path = ROOT / html_path
    shot_path: Path | None = None
    if screenshot:
        shot_path = Path(screenshot)
        if not shot_path.is_absolute():
            shot_path = ROOT / shot_path
    return html_path, shot_path


def build_driver(remote_url: str, proxy: str | None) -> webdriver.Remote:
    opts = Options()
    # Explicit non-headless: --headless is NOT set anywhere.
    opts.add_argument("--start-maximized")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument("--lang=ru-RU,ru")
    opts.set_capability("acceptInsecureCerts", True)
    if proxy:
        opts.add_argument(f"--proxy-server={proxy}")
    return webdriver.Remote(command_executor=remote_url, options=opts)


def main() -> int:
    ap = argparse.ArgumentParser(description="Browse a URL with a real Chromium.")
    ap.add_argument("url")
    ap.add_argument("--out")
    ap.add_argument("--screenshot")
    ap.add_argument("--wait", type=float, default=2.0)
    ap.add_argument("--user", default=os.environ.get("OPENCLAW_USER_ID") or "shared")
    ap.add_argument("--proxy", default=os.environ.get("SQUID_PROXY"))
    ap.add_argument("--remote", default=os.environ.get("BROWSER_REMOTE_URL", "http://browser:4444/wd/hub"))
    args = ap.parse_args()

    html_path, shot_path = resolve_out_paths(args.user, args.url, args.out, args.screenshot)

    driver = build_driver(args.remote, args.proxy)
    try:
        driver.get(args.url)
        time.sleep(args.wait)
        html = driver.page_source or ""
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(html, encoding="utf-8")
        print(f"saved html: {html_path.relative_to(ROOT)} ({len(html)} chars)")
        if shot_path is not None:
            shot_path.parent.mkdir(parents=True, exist_ok=True)
            driver.save_screenshot(str(shot_path))
            print(f"saved screenshot: {shot_path.relative_to(ROOT)}")
    finally:
        driver.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
