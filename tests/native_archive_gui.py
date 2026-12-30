#!/usr/bin/env python3
"""Exercise the archive GUI example's file actions against Python's archive readers."""

import argparse
import io
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import tarfile
import tempfile
import time
import warnings
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FORMATS = {
    ".zip": None,
    ".tar": "w",
    ".tar.gz": "w:gz",
    ".tar.bz2": "w:bz2",
    ".tar.xz": "w:xz",
}
FILES = {
    "café notes.txt": "Archive GUI\n".encode() * 100,
    "bytes.bin": bytes(range(256)) * 3,
    "empty.txt": b"",
}


def invoke(exe, *args, reject=False, env=None, timeout=120):
    result = subprocess.run([exe, *args], capture_output=True, check=False,
                            cwd=ROOT, text=True, timeout=timeout, env=env)
    if (result.returncode != 0) != reject:
        raise RuntimeError(f"{args!r}: status {result.returncode}\n{result.stdout}{result.stderr}")
    return result.stdout.rstrip("\n")


def read_members(path, tar_mode):
    if tar_mode is None:
        with zipfile.ZipFile(path) as archive:
            return {name: archive.read(name) for name in archive.namelist()}
    with tarfile.open(path) as archive:
        return {item.name: archive.extractfile(item).read() for item in archive if item.isfile()}


def make_external(path, tar_mode):
    if tar_mode is None:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("nested/empty/", b"")
            archive.writestr("nested/café.txt", FILES["café notes.txt"])
    else:
        with tarfile.open(path, tar_mode) as archive:
            folder = tarfile.TarInfo("nested/empty")
            folder.type = tarfile.DIRTYPE
            archive.addfile(folder)
            data = FILES["café notes.txt"]
            entry = tarfile.TarInfo("nested/café.txt")
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_actions(exe, work):
    source = work / "source"
    source.mkdir()
    for name, data in FILES.items():
        (source / name).write_bytes(data)
    inputs = [source / name for name in FILES]
    output = work / "result"
    output.mkdir()
    extracted = work / "extracted"
    extracted.mkdir()
    env = dict(os.environ, TJ_GC_MODE="generational", TJ_GC_STRESS_EVERY="512")
    invoke(exe, "--test-create", output, "empty-argument", ".zip", inputs[0], "", inputs[1],
           reject=True, env=env)
    require(not (output / "empty-argument.zip").exists(), "Published a partial archive")
    print("Empty CLI path is rejected without truncating the input list PASS")

    for suffix, tar_mode in FORMATS.items():
        stem = "My custom archive"
        name = stem + suffix if suffix == ".zip" else stem
        result = invoke(exe, "--test-create", output, name, suffix, *inputs, env=env)
        archive = output / (stem + suffix)
        require(Path(result) == archive, f"Wrong archive name: {result}")
        original = archive.read_bytes()
        require(read_members(archive, tar_mode) == FILES, f"Wrong contents in {archive}")
        invoke(exe, "--test-create", output, name, suffix, *inputs, reject=True, env=env)
        require(archive.read_bytes() == original, f"Overwrote {archive}")

        nested = source / "nested"
        nested.mkdir(exist_ok=True)
        (nested / "empty").mkdir(exist_ok=True)
        (nested / "child.txt").write_bytes(b"nested data")
        tree = Path(invoke(exe, "--test-create", output, "tree", suffix, source, source, env=env))
        tree_target = Path(invoke(exe, "--test-extract", tree, extracted, env=env))
        require((tree_target / "source/nested/empty").is_dir(), "Missing created empty directory")
        require((tree_target / "source/nested/child.txt").read_bytes() == b"nested data", "Missing nested file")
        for filename, data in FILES.items():
            require((tree_target / "source" / filename).read_bytes() == data, "Missing tree file")
        link = source / "link"
        link.symlink_to(nested, target_is_directory=True)
        invoke(exe, "--test-create", output, "linked", suffix, source, reject=True, env=env)
        link.unlink()
        print(f"{suffix}: directory roundtrip, duplicate selection and symlink rejection PASS")
        listing = invoke(exe, "--test-browse", tree, extracted, env=env).splitlines()
        require("source/nested/child.txt" in listing, "Missing file in archive browser")
        target = Path(invoke(exe, "--test-extract", tree, extracted, "source/nested", env=env))
        require((target / "source/nested/empty").is_dir(), "Selected folder lost its empty child")
        require(not (target / "source/bytes.bin").exists(), "Extracted an unselected file")

        external = work / ("external" + suffix)
        make_external(external, tar_mode)
        names = invoke(exe, "--test-browse", external, extracted).splitlines()
        require("nested" in names, "Missing implicit folder in the archive browser")
        target = Path(invoke(exe, "--test-extract", external, extracted, env=env))
        require(target.parent == extracted, f"Wrong extraction root: {target}")
        require(stat.S_IMODE(target.stat().st_mode) == 0o700, f"Extraction folder is not private: {target}")
        require((target / "nested/empty").is_dir(), "Missing empty directory")
        require((target / "nested/café.txt").read_bytes() == FILES["café notes.txt"],
                "Wrong extracted data")
        print(f"{suffix}: multi-file creation, custom name, no overwrite and external extraction PASS")

    empty = work / "bad"
    empty.mkdir()
    invalid = work / "conflict.zip"
    with zipfile.ZipFile(invalid, "w") as archive:
        archive.writestr("conflict", "file")
        archive.writestr("conflict/child", "second file")
    invoke(exe, "--test-extract", invalid, empty, reject=True, env=env)
    require(not list(empty.iterdir()), "Created extraction output for a conflicting archive")
    for first, second in (("same.txt", "same.txt"), ("Readme.txt", "readme.txt")):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with zipfile.ZipFile(invalid, "w") as archive:
                archive.writestr(first, "one")
                archive.writestr(second, "two")
        invoke(exe, "--test-extract", invalid, empty, reject=True, env=env)
        require(not list(empty.iterdir()), f"Created extraction output for {first} and {second}")
    with zipfile.ZipFile(invalid, "w") as archive:
        link = zipfile.ZipInfo("link.txt")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "ordinary.txt")
    invoke(exe, "--test-extract", invalid, empty, reject=True, env=env)
    require(not list(empty.iterdir()), "Created extraction output for a ZIP symbolic link")
    for names in (("café/a", "cafe\u0301/b"), ("Straße/a", "STRASSE/b"),
                  ("가/a", "\u1100\u1161/b"), ("src/CON.txt",), ("NUL",),
                  ("dir/trailing.",), ("dir/stream:alternate",)):
        with zipfile.ZipFile(invalid, "w") as archive:
            for name in names:
                archive.writestr(name, "test fixture")
        invoke(exe, "--test-extract", invalid, empty, reject=True, env=env)
        require(not list(empty.iterdir()), f"Created output for nonportable paths {names!r}")
    invalid.write_bytes(b"PK\0\0")
    invoke(exe, "--test-extract", invalid, empty, reject=True, env=env)
    require(not list(empty.iterdir()), "Created extraction output for a truncated archive")
    print("Conflicting and truncated archives rejected before extraction PASS")
    check_streaming(exe, work, output, extracted)


def check_streaming(exe, work, output, extracted):
    sparse = output / "offsets.zip"
    sample = work / "sample.txt"
    sample.write_bytes(b"ZIP64 data at an offset above 4 GiB\n")
    invoke(exe, "--test-zip64", sparse, sample)
    require(sparse.stat().st_size > 4294967296, "ZIP64 file did not cross its 32-bit boundary")
    with zipfile.ZipFile(sparse) as archive:
        member = archive.getinfo("after-4gib.txt")
        require(member.header_offset >= 4294967296, "Missing 64-bit local-header offset")
        require(archive.read(member) == sample.read_bytes(), "Python could not read ZIP64 output")
    destination = Path(invoke(exe, "--test-extract", sparse, extracted))
    require((destination / "after-4gib.txt").read_bytes() == sample.read_bytes(),
            "TJ could not extract data from a ZIP64 offset past 4 GiB")
    sparse.unlink()

    large = work / "large.dat"
    with large.open("wb") as out:
        out.truncate(17 * 1024 * 1024 + 13)
        out.seek(-13, os.SEEK_END)
        out.write(b"streamed-data")
    expected = hashlib.sha256(large.read_bytes()).digest()
    require(invoke(exe, "--test-cancel", output, large) == "cancelled",
            "Cancellation did not interrupt an active write")
    require(not (output / "cancelled.zip").exists() and not list(output.glob(".tj-archive-*")),
            "Cancellation left incomplete output")
    for format in (".tar", ".zip", ".tar.gz", ".tar.xz"):
        packed = Path(invoke(exe, "--test-create-options", output, "large", format,
                             "1", "1", "1", "0", "1", large))
        if format == ".tar.gz":
            require(invoke(exe, "--test-cancel-browse", extracted, packed) == "cancelled",
                    "Cancellation did not interrupt compressed TAR browsing")
            require(not list(extracted.glob(".tj-unpack-*")),
                    "Cancelled compressed TAR browsing left a spool file")
            print("Compressed TAR browse cancellation and spool cleanup PASS")
        destination = Path(invoke(exe, "--test-extract", packed, extracted))
        require(hashlib.sha256((destination / "large.dat").read_bytes()).digest() == expected,
                f"{format} file over 16 MiB did not round trip")

    source = work / "deterministic"
    source.mkdir()
    for name in ("z", ".git", "b", ".DS_Store", "a", "Thumbs.db"):
        (source / name).write_bytes(b"archive member")
    opts = ("0", "0", "0", "0", "1", source)
    one = Path(invoke(exe, "--test-create-options", output, "one", ".zip", *opts))
    os.utime(source / "a", (1234567, 1234567))
    two = Path(invoke(exe, "--test-create-options", output, "two", ".zip", *opts))
    require(one.read_bytes() == two.read_bytes(), "Archive output changed with source timestamps")
    with zipfile.ZipFile(one) as archive:
        require(archive.namelist() == ["deterministic/", "deterministic/a", "deterministic/b",
                                       "deterministic/z"], "File filters or byte ordering failed")

    sample.chmod(0o640)
    os.utime(sample, (1700000000, 1700000000))
    for suffix in (".zip", ".tar"):
        packed = Path(invoke(exe, "--test-create-options", output, "preserved", suffix,
                             "1", "1", "1", "0", "0", sample))
        if suffix == ".zip":
            with zipfile.ZipFile(packed) as archive:
                info = archive.getinfo(sample.name)
                require(info.date_time == (2023, 11, 14, 22, 13, 20), "ZIP timestamp was not preserved")
                require(stat.S_IMODE(info.external_attr >> 16) == 0o640, "ZIP mode was not preserved")
        else:
            with tarfile.open(packed) as archive:
                info = archive.getmember(sample.name)
                st = sample.stat()
                require((info.mtime, info.mode, info.uid, info.gid) == (1700000000, 0o640, st.st_uid, st.st_gid),
                        "TAR source metadata was not preserved")

    ready, proceed, target = [work / name for name in ("ready", "proceed", "replacement.zip")]
    before, after = work / "before.txt", work / "after.txt"
    before.write_bytes(b"before")
    after.write_bytes(b"after!")
    args = [exe, "--test-replace", before, ready, proceed, target]
    with subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            deadline = time.monotonic() + 10
            while not ready.exists() and child.poll() is None and time.monotonic() < deadline:
                time.sleep(0.01)
            require(ready.exists(), "Replacement fixture did not inspect its input")
            os.replace(after, before)
            proceed.touch()
            stdout, stderr = child.communicate(timeout=10)
            require(child.returncode != 0 and b"Archive input size changed" in stdout + stderr,
                    f"Replacement was accepted: {stdout!r} {stderr!r}")
            require(not target.exists(), "Replacement left a partial output")
        finally:
            if child.poll() is None:
                child.kill()

    many = output / "many.zip"
    with zipfile.ZipFile(many, "w") as archive:
        for i in range(4100):
            archive.writestr(f"item-{i}", b"")
    require(len(invoke(exe, "--test-browse", many, extracted).splitlines()) == 4100,
            "Archive listing retained the 4096 member cap")
    print("ZIP64 offsets above 4 GiB, files over 16 MiB, entry counts, filters and reproducibility PASS")

    page = invoke(exe, "--test-browser-page", many, extracted, "1").splitlines()
    require(page == [f"item-{i}" for i in range(40, 80)], "Browser page omitted visible rows")
    matches = invoke(exe, "--test-browser-page", many, extracted, "0", "  ITEM-399  ").splitlines()
    require(matches == ["item-399", *[f"item-{i}" for i in range(3990, 4000)]],
            "Browser filter did not match the full archive")
    require(invoke(exe, "--test-browser-page", many, extracted, "0", "no-such-item") == "",
            "Browser displayed an entry for an empty filter result")
    last = invoke(exe, "--test-browser-page", many, extracted, "102").splitlines()
    require(last == [f"item-{i}" for i in range(4080, 4100)], "Browser lost the last partial page")
    print("Archive browser page boundaries and case-insensitive filter PASS")


def check_multigib(exe, work):
    source = work / "multigib.bin"
    size = 2 * 1024 ** 3 + 31
    with source.open("wb") as out:
        out.write(b"start")
        out.seek(size - 3)
        out.write(b"end")
    expected = file_digest(source)
    packed = Path(invoke(exe, "--test-create-options", work, "multigib", ".zip",
                         "1", "1", "1", "0", "1", source, timeout=300))
    with zipfile.ZipFile(packed) as archive:
        require(archive.getinfo(source.name).file_size == size, "Incorrect multi-GiB ZIP size")
        require(archive.testzip() is None, "Python failed to verify the multi-GiB ZIP")
    extracted = Path(invoke(exe, "--test-extract", packed, work, timeout=300)) / source.name
    require(extracted.stat().st_size == size and file_digest(extracted) == expected,
            "Multi-GiB archive did not round trip")
    print(f"Multi-GiB streamed ZIP and Python CRC verification ({size} bytes) PASS")


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for data in iter(lambda: source.read(1024 ** 2), b""):
            digest.update(data)
    return digest.digest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="+")
    parser.add_argument("--large", action="store_true", help="also test a multi-GiB ZIP (5 GiB free space required)")
    options = parser.parse_args()
    for compiler in options.compilers:
        with tempfile.TemporaryDirectory(prefix="tj-archive-gui-") as scratch:
            work = Path(scratch)
            exe = work / "tj-archive-gui"
            invoke(Path(compiler).resolve(strict=True), "build", "examples/tj-archive-gui.tj",
                   "-O3", "-o", exe, env=dict(os.environ, TJ_COMPILER_BACKEND="strict"))
            check_actions(exe, work)
            if options.large:
                check_multigib(exe, work)
            print(f"{compiler}: TJ Archive Manager file actions PASS", flush=True)


if __name__ == "__main__":
    main()
