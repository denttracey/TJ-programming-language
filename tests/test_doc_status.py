#!/usr/bin/env python3
"""Regression tests for local Markdown fragment validation."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "doc_status", Path(__file__).resolve().parents[1] / "scripts/test/check-doc-status.py")
doc_status = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(doc_status)


class AnchorTests(unittest.TestCase):
    def test_visible_heading_text(self):
        text = """## Core, math and randomness
## Hello  World! ##
## `foo_bar` and **bold**, _emphasis_
## [Link](elsewhere.md) &amp; café
## `only_code`
Setext heading
--------------
"""
        self.assertEqual(doc_status.markdown_anchors(text), {
            "core-math-and-randomness", "hello--world",
            "foo_bar-and-bold-emphasis", "link--café",
            "only_code", "setext-heading"})

    def test_duplicates_and_literal_suffix(self):
        text = "# Same\n# Same-1\n## Same\n### Same\n# Same-1\n"
        self.assertEqual(doc_status.markdown_anchors(text),
                         {"same", "same-1", "same-2", "same-3", "same-1-1"})

    def test_explicit_anchors_and_code(self):
        text = """<a id="CaseSensitive"></a>
<a name='historical'></a>
<A ID=unquoted name="other"></A>
`<a id="inline"></a>`
``example
<a id="multiline"></a>
# Not a heading
example``
```md
# Fenced heading
<a id="fenced"></a>
```
~~~markdown
## Tilde fence
<a name="tilde"></a>
~~~
<!-- <a name="comment"></a> -->
# Real
"""
        self.assertEqual(doc_status.markdown_anchors(text),
                         {"CaseSensitive", "historical", "unquoted", "other", "real"})

    def test_link_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in doc_status.DOCS | {"README.md", "CHANGELOG.md", "selfhost/README.md"}:
                f = root / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("# R56\n")
            (root / "README.md").write_text(
                "# R56\nLatest development revision R56\n"
                "[cross doc](docs/LIBRARIES.md#same-2)\n"
                "[encoded](docs/LIBRARIES.md#caf%C3%A9)\n"
                "[explicit](CHANGELOG.md#compiler-history)\n"
                "[local](#r56)\n"
                "[angle](<docs/LIBRARIES.md#same-1>)\n"
                '[title](#r56 "local title")\n'
                "[external](https://example.com/#missing)\n"
                "`[inline](#not-real)`\n"
                "``[inline\ncode](#not-real)``\n"
                "```md\n[code](#missing)\n```\n")
            (root / "docs/LIBRARIES.md").write_text(
                "# Same\n# Same\n# Same\n# Café\n")
            (root / "CHANGELOG.md").write_text(
                "# Phase 6 R56 preview\n<a id='compiler-history'></a>\n")
            (root / "docs/releases").mkdir()
            (root / "docs/releases/CONSOLIDATED_MANIFEST.json").write_text(
                json.dumps({"revision": "phase6-r56-preview"}))
            with patch.object(doc_status, "ROOT", root):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(doc_status.main(), 0)
                    self.assertIn("6 Markdown fragments", out.getvalue())
                with (root / "README.md").open("a") as f:
                    f.write("[broken same file](#unknown)\n"
                            "[broken other file](docs/LIBRARIES.md#same-3)\n"
                            "[broken file](docs/missing.md#unknown)\n")
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(doc_status.main(), 1)
                self.assertIn("README.md#unknown", err.getvalue())
                self.assertIn("docs/LIBRARIES.md#same-3", err.getvalue())
                self.assertIn("links to missing docs/missing.md", err.getvalue())


if __name__ == "__main__":
    unittest.main()
