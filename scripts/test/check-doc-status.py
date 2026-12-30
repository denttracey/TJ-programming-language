#!/usr/bin/env python3
"""Check the authoritative document set, release markers, and prose links."""
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
RELEASE = r"R\d+(?:\.\d+)?"
LINK = re.compile(r"""\]\((?:<([^>]+)>|([^\s)]+))(?:[ \t]+(?:"[^"]*"|'[^']*'|\([^)]*\)))?[ \t]*\)""")


DOCS = {
    "docs/README.md", "docs/LANGUAGE_SPEC.md", "docs/COMPILER.md",
    "docs/RUNTIME.md", "docs/LIBRARIES.md", "docs/TESTING.md", "docs/BENCHMARKS.md",
}
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
BACKTICKS = re.compile(r"`+")
ATX = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+|$)")
SETEXT = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")


def inline_code_spans(text):
    """Yield matched backtick spans including their delimiters."""
    runs = list(BACKTICKS.finditer(text))
    i = 0
    while i < len(runs):
        start = runs[i]
        before = start.start()
        while before and text[before - 1] == "\\":
            before -= 1
        if (start.start() - before) % 2:
            i += 1
            continue
        j = i + 1
        while j < len(runs) and len(runs[j][0]) != len(start[0]):
            j += 1
        if j == len(runs):
            i += 1
            continue
        yield start.start(), start.end(), runs[j].start(), runs[j].end()
        i = j + 1


def mask_inline_code(text):
    """Blank matched backtick spans, preserving line breaks and link labels."""
    out = []
    pos = 0
    for start, _, _, end in inline_code_spans(text):
        out.append(text[pos:start])
        out.append(re.sub(r"[^\n]", " ", text[start:end]))
        pos = end
    out.append(text[pos:])
    return "".join(out)


def unfenced_lines(text):
    """Suppress fenced code without shifting line numbers."""
    lines = text.splitlines()
    fence = None
    for i, line in enumerate(lines):
        match = FENCE.match(line)
        if fence is not None:
            lines[i] = ""
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
        elif match and (match[1][0] == "~" or "`" not in match[2]):
            fence = match[1]
            lines[i] = ""
    return lines


def prose_lines(text):
    """Suppress Markdown fenced and inline code without shifting line numbers."""
    lines = unfenced_lines(text)
    start = 0
    # Inline code spans can cross a line but not a paragraph boundary.
    for i in range(len(lines) + 1):
        if i == len(lines) or not lines[i].strip():
            if i > start:
                lines[start:i] = mask_inline_code("\n".join(lines[start:i])).split("\n")
            start = i + 1
    return lines


class ExplicitAnchors(HTMLParser):
    """Recognize HTML anchors (including quoted and unquoted attributes)."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.anchors = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.anchors.update(value for key, value in attrs
                                if key in ("id", "name") and value)


def heading_text(markdown):
    """Extract heading text; code spans contribute literal visible text."""
    def prose(part):
        part = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", part)
        part = re.sub(r"!?\[([^\]]*)\]\[[^\]]*\]", r"\1", part)
        part = re.sub(r"<(?:/?[A-Za-z][^>]*|!--.*?--)>", "", part)
        # Emphasis delimiters are not visible, but identifier underscores are.
        part = re.sub(r"(?<!\w)(_+)(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", part)
        return unescape(part)

    out = []
    pos = 0
    for start, content, close, end in inline_code_spans(markdown):
        out.append(prose(markdown[pos:start]))
        out.append(markdown[content:close].strip())
        pos = end
    out.append(prose(markdown[pos:]))
    return "".join(out)


def heading_slug(markdown):
    """GitHub-style heading ID: lowercase, strip punctuation, hyphenate spaces."""
    text = heading_text(markdown).lower()
    return "".join("-" if ch == " " else ch for ch in text
                   if ch in " -_" or unicodedata.category(ch)[0] in "LMN")


def markdown_anchors(text):
    raw = unfenced_lines(text)
    visible = prose_lines(text)
    explicit = ExplicitAnchors()
    explicit.feed("\n".join(visible))
    explicit.close()
    headings = set()
    next_suffix = {}
    for i, line in enumerate(visible):
        match = ATX.match(raw[i]) if ATX.match(line) else None
        if match:
            heading = re.sub(r"[ \t]+#+[ \t]*$", "", raw[i][match.end():]).strip()
        elif (SETEXT.fullmatch(line) and i and visible[i - 1].strip()
              and not ATX.match(visible[i - 1])
              and not SETEXT.fullmatch(visible[i - 1])
              and not visible[i - 1].lstrip().startswith(("<", ">", "|", "- ", "* ", "+ "))):
            heading = raw[i - 1].strip()
        else:
            continue
        base = heading_slug(heading)
        slug = base
        suffix = next_suffix.get(base, 1)
        while slug in headings:
            slug = f"{base}-{suffix}"
            suffix += 1
        next_suffix[base] = suffix
        headings.add(slug)
    return headings | explicit.anchors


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
    actual_docs = {path.relative_to(ROOT).as_posix()
                   for path in (ROOT / "docs").rglob("*")
                   if path.is_file() and path.suffix.lower() == ".md"}
    if actual_docs != DOCS:
        errors.extend(f"Missing authoritative document {name}" for name in sorted(DOCS - actual_docs))
        errors.extend(f"Unexpected Markdown document {name}" for name in sorted(actual_docs - DOCS))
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

    anchor_cache = {}
    checked_fragments = 0
    for name in sorted(DOCS | {"README.md", "CHANGELOG.md", "selfhost/README.md"}):
        path = ROOT / name
        if not path.is_file():
            errors.append(f"Missing {name}")
            continue
        for line_number, line in enumerate(prose_lines(path.read_text(encoding="utf-8")), 1):
            for match in LINK.finditer(line):
                target = urlsplit(match[1] or match[2])
                if target.scheme or target.netloc or target.path.startswith("/"):
                    continue
                destination = (path.parent / unquote(target.path)).resolve() if target.path else path
                if not destination.exists():
                    errors.append(f"{name}:{line_number} links to missing {target.path}")
                    continue
                if target.fragment and destination.suffix.lower() == ".md" and destination.is_file():
                    if destination not in anchor_cache:
                        anchor_cache[destination] = markdown_anchors(destination.read_text(encoding="utf-8"))
                    checked_fragments += 1
                    if unquote(target.fragment) not in anchor_cache[destination]:
                        errors.append(f"{name}:{line_number} links to missing anchor "
                                      f"{target.path or path.name}#{target.fragment}")

    if errors:
        print("Documentation status check failed", *errors, sep="\n  ", file=sys.stderr)
        return 1
    print(f"Documentation status: {expected}, exactly {len(DOCS)} authoritative Markdown files and local prose links verified ({checked_fragments} Markdown fragments)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
