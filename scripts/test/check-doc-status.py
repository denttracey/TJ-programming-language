#!/usr/bin/env python3
"""Check the current release markers and local file links in the main docs."""
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
RELEASE = r"R\d+(?:\.\d+)?"
LINK = re.compile(r"\]\((?:<([^>]+)>|([^\s)#]+)(?:#[^)]*)?)\)")


def release_marker(text):
    match = re.search(rf"\b({RELEASE})\b", text, re.IGNORECASE)
    return match[1].upper() if match else None


def main():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    manifest = json.loads((ROOT / "docs/releases/CONSOLIDATED_MANIFEST.json").read_text())
    latest = re.search(rf"^# Phase 6 ({RELEASE})(?=\s|$)", changelog, re.MULTILINE)
    if not latest:
        print("CHANGELOG.md is missing a Phase 6 release heading", file=sys.stderr)
        return 1
    expected = latest[1]
    errors = []
    latest_lines = re.findall(r"^\s*Latest development revision\b[^\n]*", readme, re.MULTILINE)
    markers = {
        "README.md opening release": release_marker(readme),
        "README.md latest development revision": (
            release_marker(latest_lines[0]) if len(latest_lines) == 1 else None
        ),
        "Source manifest revision": release_marker(manifest.get("revision", "")),
    }
    for name, actual in markers.items():
        if actual != expected:
            errors.append(f"{name} declares {actual or 'no unique revision'}, expected {expected}")

    for name in ("README.md", "CHANGELOG.md", "docs/README.md"):
        path = ROOT / name
        if not path.is_file():
            errors.append(f"Missing {name}")
            continue
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in LINK.finditer(line):
                target = urlsplit(match[1] or match[2])
                if (target.scheme or target.netloc or not target.path
                        or target.path.startswith("/")):
                    continue
                if not (path.parent / unquote(target.path)).exists():
                    errors.append(f"{name}:{line_number} links to missing {target.path}")

    if errors:
        print("Documentation status check failed", *errors, sep="\n  ", file=sys.stderr)
        return 1
    print(f"Documentation status: {expected} and local file links verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
