"""Automatically bump semantic version across app, installer, i18n, and README."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read_current_version() -> str:
    init_text = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"(\d+\.\d+\.\d+)"', init_text)
    if not m:
        raise RuntimeError("Could not find __version__ in app/__init__.py")
    return m.group(1)


def compute_next_version(current: str, part: str) -> str:
    major, minor, patch = [int(x) for x in current.split(".")]
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def apply_version(old_ver: str, new_ver: str, dry_run: bool = False) -> list[str]:
    targets = [
        ROOT / "app" / "__init__.py",
        ROOT / "app" / "i18n.py",
        ROOT / "installer.iss",
        ROOT / "README.md",
    ]
    old_win = f"{old_ver}.0"
    new_win = f"{new_ver}.0"
    updated: list[str] = []

    for path in targets:
        text = path.read_text(encoding="utf-8")
        new_text = text.replace(old_win, new_win).replace(old_ver, new_ver)
        if new_text != text:
            updated.append(str(path.relative_to(ROOT)))
            if not dry_run:
                path.write_text(new_text, encoding="utf-8")
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-bump ONC Caption Studio version.")
    parser.add_argument("--part", choices=["patch", "minor", "major"], default="patch")
    parser.add_argument("--set", dest="exact", help="Explicitly set X.Y.Z version")
    parser.add_argument("--dry-run", action="store_true", help="Preview without modifying files")
    args = parser.parse_args()

    cur = read_current_version()
    nxt = args.exact if args.exact else compute_next_version(cur, args.part)
    if not re.fullmatch(r"\d+\.\d+\.\d+", nxt):
        raise SystemExit(f"Invalid version format: {nxt}")

    changed = apply_version(cur, nxt, dry_run=args.dry_run)
    print(f"{'[DRY-RUN] ' if args.dry_run else ''}Version: {cur} -> {nxt}")
    print("Updated files:", changed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
