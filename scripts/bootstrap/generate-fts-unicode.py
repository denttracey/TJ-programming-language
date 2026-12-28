"""Extract compact tokenizer data using upstream SQLite as a build-time oracle."""
from array import array
from pathlib import Path
import sqlite3
import sys

SEPARATOR = -2147483648
JOIN_MARK = SEPARATOR + 1
LIMIT = 0x110000
BATCH = 32768


def oracle(mode):
    db = sqlite3.connect(":memory:")
    points = array("i", [SEPARATOR]) * LIMIT
    for start in range(0, LIMIT, BATCH):
        db.execute(f"CREATE VIRTUAL TABLE sample USING fts5(body, tokenize='unicode61 remove_diacritics {mode}')")
        db.execute("CREATE VIRTUAL TABLE vocab USING fts5vocab(sample, instance)")
        db.executemany("INSERT INTO sample(rowid,body) VALUES(?,?)",
                       ((i + 1, "a" + chr(i) + "z") for i in range(max(1, start), min(start + BATCH, LIMIT))
                        if not 0xD800 <= i <= 0xDFFF))
        for term, doc in db.execute("SELECT term,doc FROM vocab"):
            if term == "az":
                points[doc - 1] = JOIN_MARK
            elif term.startswith("a") and term.endswith("z") and len(term) == 3:
                points[doc - 1] = ord(term[1]) - (doc - 1)
            elif term not in {"a", "z"}:
                raise ValueError((mode, term, doc - 1))
        db.execute("DROP TABLE vocab")
        db.execute("DROP TABLE sample")
    db.close()
    return points


def generate(out):
    values = list(zip(*(oracle(mode) for mode in range(3))))
    lines = [
        "/* Unicode61 default category and diacritic tables.",
        f" * Generated against SQLite {sqlite3.sqlite_version} FTS5 tokenization.",
        " * Each mode stores a Unicode scalar delta, a separator, or a combining mark. */",
        "static const struct { uint32_t first, last; int32_t fold[3]; } tj_fts_unicode_runs[] = {",
    ]
    first = 0
    for last in range(1, LIMIT + 1):
        if last < LIMIT and values[last] == values[first]:
            continue
        row = values[first]
        if row != (SEPARATOR,) * 3:
            def field(value):
                if value == SEPARATOR:
                    return "INT32_MIN"
                if value == JOIN_MARK:
                    return "INT32_MIN+1"
                return str(value)
            lines.append(f"    {{0x{first:04x}, 0x{last-1:04x}, {{{', '.join(map(field, row))}}}}},")
        first = last
    lines.append("};")
    out.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
