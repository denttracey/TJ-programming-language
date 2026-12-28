#!/usr/bin/env python3
"""Run pure-TJ standard libraries against independent Python format oracles."""

import argparse
import bz2
import gzip
import hashlib
import io
import lzma
import os
from pathlib import Path
import random
import subprocess
import tarfile
import tempfile
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
LONG_NAME = "x" * 120
LIMIT = 1024 * 1024

def raw_deflate(data):
    compressor = zlib.compressobj(wbits=-15)
    return compressor.compress(data) + compressor.flush()


CODECS = {
    "gzip": (gzip.compress, gzip.decompress),
    "deflate": (raw_deflate, lambda data: zlib.decompress(data, -15)),
    "bzip": (bz2.compress, bz2.decompress),
    "xz": (lzma.compress, lzma.decompress),
}


def invoke(exe, *args, env, error=False):
    result = subprocess.run(
        [exe, *map(str, args)], env=env, capture_output=True, text=True, timeout=120, cwd=ROOT
    )
    if error:
        assert result.returncode != 0, (args, result.stdout, result.stderr)
    else:
        assert result.returncode == 0, (args, result.stdout, result.stderr)
    return result.stdout.strip()


def check_codecs(exe, work, env):
    source = work / "plain"
    stream = work / "stream"
    restored = work / "restored"
    expected = (b"compressible TJ UTF-8 data \xe9\x9b\xaa\x00\n" * 41) + bytes(range(256))
    random_bytes = random.Random(52).randbytes(1301)
    for kind, (pack, unpack) in CODECS.items():
        for payload in (b"", expected, random_bytes):
            source.write_bytes(payload)
            invoke(exe, "encode", kind, source, stream, env=env)
            encoded = stream.read_bytes()
            assert unpack(encoded) == payload, kind
            if payload == expected:
                assert len(encoded) < len(payload), (kind, len(encoded), len(payload))
            invoke(exe, "decode", kind, stream, restored, LIMIT, env=env)
            assert restored.read_bytes() == payload, kind
            stream.write_bytes(pack(payload))
            invoke(exe, "decode", kind, stream, restored, len(payload), env=env)
            assert restored.read_bytes() == payload, kind
        stream.write_bytes(pack(expected))
        invoke(exe, "decode", kind, stream, restored, len(expected) - 1, env=env, error=True)
        stream.write_bytes(pack(expected)[:-3])
        invoke(exe, "decode", kind, stream, restored, LIMIT, env=env, error=True)
        print(f"{kind}: both directions, real compression, bounds and truncation PASS", flush=True)

    for kind, data in (
        ("gzip", gzip.compress(expected, compresslevel=0) + gzip.compress(random_bytes)),
        ("bzip", bz2.compress(expected) + bz2.compress(random_bytes)),
        ("xz", lzma.compress(expected, check=lzma.CHECK_SHA256)
         + b"\0" * 4 + lzma.compress(random_bytes, check=lzma.CHECK_NONE)),
    ):
        stream.write_bytes(data)
        invoke(exe, "decode", kind, stream, restored, LIMIT, env=env)
        assert restored.read_bytes() == expected + random_bytes, kind
    filters = [{"id": lzma.FILTER_LZMA2, "dict_size": 4096, "lc": 0, "lp": 1, "pb": 0}]
    stream.write_bytes(lzma.compress(expected, filters=filters))
    invoke(exe, "decode", "xz", stream, restored, LIMIT, env=env)
    assert restored.read_bytes() == expected
    print("Concatenated streams, stored blocks and alternate XZ checks PASS", flush=True)

    # Both block encoders must preserve bytes across the 32 KiB boundary.
    large = b"a" * 35011 + b"different patterns in the second block" * 19
    for kind in ("bzip", "xz"):
        source.write_bytes(large)
        invoke(exe, "encode", kind, source, stream, env=env)
        assert CODECS[kind][1](stream.read_bytes()) == large
        invoke(exe, "decode", kind, stream, restored, len(large), env=env)
        assert restored.read_bytes() == large
    print("Multi-block bzip2 and multi-chunk XZ PASS", flush=True)


class Unseekable(io.BytesIO):
    def seek(self, *args):
        raise OSError("seeking unsupported")


def check_archives(exe, work, env):
    source = work / "member"
    payload = b"binary ZIP/TAR contents: \0\xff\n" * 24
    source.write_bytes(payload)
    names = ["samples", "samples/café.bin", "long-path-" + LONG_NAME]
    for kind in ("zip", "tar"):
        archive = work / f"archive.{kind}"
        invoke(exe, "archive-write", kind, source, archive, LONG_NAME, env=env)
        if kind == "zip":
            with zipfile.ZipFile(archive) as reader:
                assert reader.namelist() == [names[0] + "/", *names[1:]]
                assert reader.read(names[1]) == payload
                assert reader.read(names[2]) == b"pax"
                assert reader.testzip() is None
            stream = Unseekable()
            # A non-seekable destination makes zipfile use data descriptors.
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as writer:
                writer.writestr(names[0] + "/", b"")
                writer.writestr(names[1], payload)
                writer.writestr(names[2], b"pax")
            archive.write_bytes(stream.getvalue())
        else:
            with tarfile.open(archive) as reader:
                assert reader.getnames() == names
                assert reader.extractfile(names[1]).read() == payload
                assert reader.extractfile(names[2]).read() == b"pax"
            with tarfile.open(archive, "w", format=tarfile.PAX_FORMAT) as writer:
                root = tarfile.TarInfo("./")
                root.type = tarfile.DIRTYPE
                writer.addfile(root)
                directory = tarfile.TarInfo("./" + names[0])
                directory.type = tarfile.DIRTYPE
                writer.addfile(directory)
                for name, data in ((names[1], payload), (names[2], b"pax")):
                    info = tarfile.TarInfo("./" + name)
                    info.size = len(data)
                    writer.addfile(info, io.BytesIO(data))
        invoke(exe, "archive-read", kind, archive, source, LONG_NAME, env=env)
        damaged = archive.read_bytes()
        archive.write_bytes(damaged[: len(damaged) // 3])
        invoke(exe, "archive-read", kind, archive, source, LONG_NAME, env=env, error=True)
        print(f"{kind}: both directions, Unicode names, binary payloads and truncation PASS", flush=True)
    assert invoke(exe, "archive-conflicts", env=env) == "Archive conflict checks: PASS"
    print("ZIP and TAR: duplicate, conflicting and case-colliding paths rejected PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="+")
    parser.add_argument("--profile", default="O3", choices=("O0", "O3"))
    options = parser.parse_args()
    env = dict(os.environ, TJ_PATH=str(ROOT), TJ_COMPILER_BACKEND="strict", TJ_GC_STRESS_EVERY="0")
    with tempfile.TemporaryDirectory(prefix="tj-standard-libraries-") as directory:
        work = Path(directory)
        exe = work / "standard-libraries"
        for compiler in options.compilers:
            cc = Path(compiler).resolve(strict=True)
            subprocess.run(
                [cc, "build", "tests/standard_libraries_test.tj", "-" + options.profile, "-o", exe],
                cwd=ROOT, env=env, check=True, timeout=180,
            )
            for mode in ("full", "generational"):
                stress = dict(env, TJ_GC_MODE=mode, TJ_GC_STRESS_EVERY="512")
                assert invoke(exe, "vectors", env=stress) == "Native crypto and regex vectors: PASS"
                print(f"AES and regex vectors, {mode} GC with stress: PASS", flush=True)
            for payload in (b"", b"abc", bytes(range(256)) * 5 + b"end"):
                sample = work / "digest"
                sample.write_bytes(payload)
                expected = hashlib.md5(payload).hexdigest() + " " + hashlib.sha256(payload).hexdigest()
                assert invoke(exe, "hash", sample, env=env) == expected
            check_codecs(exe, work, env)
            check_archives(exe, work, env)
            print(f"{cc}: native standard libraries PASS", flush=True)


if __name__ == "__main__":
    main()
