#!/usr/bin/env python3
"""Generate canonical decomposition and case-folding tables for archive paths."""

from pathlib import Path
import unicodedata as unicode


def mapping(name, convert):
    values = []
    rows = []
    for code in range(0x110000):
        if 0xAC00 <= code <= 0xD7A3:  # Hangul decomposes algorithmically.
            continue
        text = convert(chr(code))
        if text != chr(code):
            rows.append(f"    {{0x{code:x}, {len(values)}, {len(text)}}},")
            values.extend(f"0x{ord(ch):x}" for ch in text)
    if len(values) >= 65536 or any(len(convert(chr(code))) > 4 for code in range(0x110000)):
        raise ValueError("archive Unicode mapping exceeds its representation")
    return [
        f"static const TJArchiveMap {name}[] = {{", *rows, "};",
        f"static const uint32_t {name}_values[] = {{",
        *("    " + ", ".join(values[i:i + 10]) + "," for i in range(0, len(values), 10)), "};",
    ]


def main():
    output = ["// clang-format off",
              f"/* Generated Unicode {unicode.unidata_version} archive tables. */"]
    output += [
        "typedef struct { uint32_t code; uint16_t offset; uint8_t count; } TJArchiveMap;",
        "typedef struct { uint32_t code; uint8_t combining; } TJArchiveClass;",
    ]
    output += mapping("tj_archive_nfd", lambda text: unicode.normalize("NFD", text))
    output += mapping("tj_archive_fold", lambda text: unicode.normalize("NFD", text.casefold()))
    output += ["static const TJArchiveClass tj_archive_classes[] = {"]
    for code in range(0x110000):
        combining = unicode.combining(chr(code))
        if combining:
            output.append(f"    {{0x{code:x}, {combining}}},")
    output += ["};", "// clang-format on"]
    target = Path(__file__).resolve().parents[2] / "runtime/generated/archive_unicode.inc"
    target.write_text("\n".join(output) + "\n")


if __name__ == "__main__":
    main()
