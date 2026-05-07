"""
Generate Squid whitelist from Источники.xlsx.

Usage:
    python scripts/generate-whitelist.py

Reads:
    - ../tasks/backlog/openclaw/Источники.xlsx (if present)
    - ./Источники.xlsx (fallback)
Writes:
    - config/squid/whitelist.txt
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

try:
    import openpyxl
except ImportError:
    print("Install dependency first: pip install openpyxl")
    raise SystemExit(1)


ROOT = Path(__file__).resolve().parent.parent
EXCEL_PATHS = [
    ROOT.parent / "tasks" / "backlog" / "openclaw" / "Источники.xlsx",
    ROOT / "Источники.xlsx",
]
OUTPUT = ROOT / "config" / "squid" / "whitelist.txt"


def find_excel() -> Path | None:
    for path in EXCEL_PATHS:
        if path.exists():
            return path
    return None


def extract_domains(path: Path) -> list[str]:
    workbook = openpyxl.load_workbook(path, read_only=True)
    worksheet = workbook.active
    domains = set()

    for row in worksheet.iter_rows(min_row=2, values_only=True):
        for cell in row:
            if not cell or not isinstance(cell, str):
                continue

            urls = re.findall(r'https?://[^\s,;"\'<>]+', cell)
            if not urls and "." in cell and " " not in cell.strip():
                urls = [f"https://{cell.strip()}"]

            for url in urls:
                try:
                    host = urlparse(url).hostname
                    if host and "." in host:
                        domain = re.sub(r"^www\.", "", host.strip().lower())
                        domains.add(f".{domain}")
                except Exception:
                    continue

    workbook.close()
    return sorted(domains)


def main() -> None:
    excel_path = find_excel()
    if not excel_path:
        print("Источники.xlsx not found.")
        print("Searched in:")
        for candidate in EXCEL_PATHS:
            print(f" - {candidate}")
        return

    domains = extract_domains(excel_path)
    print(f"Found {len(domains)} domains in {excel_path.name}")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8") as file:
        file.write("# Squid whitelist domains\n")
        file.write(f"# Generated from {excel_path.name} ({len(domains)} domains)\n")
        file.write("# Update: python scripts/generate-whitelist.py\n")
        file.write("# Apply: docker compose restart squid\n\n")
        for domain in domains:
            file.write(f"{domain}\n")

    print(f"Saved to {OUTPUT}")


if __name__ == "__main__":
    main()
