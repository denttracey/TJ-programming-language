#!/usr/bin/env python3
"""Run desktop checks and inject click, resize, and close events under Xvfb."""

import os
from pathlib import Path
import platform
import select
import shutil
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, TJ_PATH=str(ROOT), TJ_GC_MODE="generational", TJ_GC_STRESS_EVERY="1")
BUILD = dict(ENV, TJ_COMPILER_WORKERS="auto", TJ_GC_STRESS_EVERY="0")
SYSTEM = platform.system()
FIXTURES = (
    ("native_gui_smoke", "Native GUI smoke: PASS"),
    ("native_gui_extended_test", "Native GUI extended: PASS"),
    ("native_gui_image_test", "Native GUI images: PASS"),
    ("native_gui_geometry_test", "Native GUI geometry: PASS"),
)


def run(cmd, env=ENV, timeout=180):
    # Give the driver a process group so a timeout can reap helpers as well.
    with subprocess.Popen(
        cmd, env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, start_new_session=True,
    ) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            print(f"GUI timeout pid={proc.pid} cmd={cmd} "
                  f"fibers={env.get('TJ_ENABLE_FIBERS')} gc={env.get('TJ_GC_MODE')} "
                  f"stress={env.get('TJ_GC_STRESS_EVERY')}", file=sys.stderr, flush=True)
            if SYSTEM == "Darwin" and shutil.which("sample"):
                try:
                    sample = subprocess.run(
                        ["sample", str(proc.pid), "2", "1"], capture_output=True,
                        text=True, timeout=10,
                    )
                    print(sample.stdout[-24000:] + sample.stderr[-2000:],
                          file=sys.stderr, flush=True)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    print(f"GUI sample unavailable: {exc}", file=sys.stderr, flush=True)
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            out, err = proc.communicate()
            raise AssertionError(("GUI timeout", cmd, timeout, out, err)) from None
    assert proc.returncode == 0, (cmd, proc.returncode, out, err)
    return out


def with_display(cmd, size="640x480x24"):
    if SYSTEM == "Linux":
        return ["xvfb-run", "-a", "-s", f"-screen 0 {size} -noreset", *cmd]
    return cmd


def verify_x11_events(mode, executable, driver):
    # Run both clients on the same isolated X server and wait for the target
    # window to be ready before the driver sends input.
    with subprocess.Popen(
        [executable], cwd=ROOT, env=ENV, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True,
    ) as proc:
        try:
            assert select.select([proc.stdout], [], [], 10)[0], "GUI readiness timed out"
            ready = proc.stdout.readline()
            assert ready.startswith("READY "), ready
            print(run([driver], timeout=8), end="")
            out, err = proc.communicate(timeout=15)
            if mode == "--x11-multi":
                for marker in ("SHORTCUT", "SELECTED", "SECOND CLOSED", "Native GUI multi events: PASS"):
                    assert marker in out, (marker, out, err)
            else:
                assert out.count("CLICK ") == 2 and "Native GUI events: PASS" in out, (out, err)
            assert proc.returncode == 0, (out, err, proc.returncode)
            print(ready + out, end="")
        finally:
            if proc.poll() is None:
                proc.kill()


def verify_compiler(compiler, work, drivers):
    for fixture, marker in FIXTURES:
        if fixture == "native_gui_image_test" and os.getenv("TJ_GUI_SKIP_IMAGES") == "1":
            print("SKIP optional GUI image provider", flush=True)
            continue

        exe = work / fixture
        run([compiler, "build", f"examples/{fixture}.tj", "-O3", "-o", exe], BUILD, 300)
        for fibers in ("0", "1"):
            print(f"{compiler}: {fixture} fibers={fibers} GC stress=1 starting", flush=True)
            env = dict(ENV, TJ_ENABLE_FIBERS=fibers, TJ_POOL_INITIAL_WORKERS="4")
            out = run(with_display([exe]), env, 60)
            assert marker in out, (compiler, fixture, out)
        print(f"{compiler}: {fixture} GC stress, pthread/fiber PASS", flush=True)

    for fixture, mode, size in (
        ("native_gui_events", "--x11-events", "640x480x24"),
        ("native_gui_multi_events", "--x11-multi", "800x600x24"),
    ):
        exe = work / fixture
        run([compiler, "build", f"examples/{fixture}.tj", "-O3", "-o", exe], BUILD, 300)
        if SYSTEM == "Linux":
            command = [sys.executable, __file__, mode, exe, drivers[mode]]
            print(run(with_display(command, size), timeout=40), end="", flush=True)
        else:
            print(f"{compiler}: {fixture} built for manual desktop input", flush=True)

    # Plain programs should have no desktop dependencies. The event fixture
    # proves that GUI detection links the chosen platform library.
    plain = work / "plain"
    run([compiler, "build", "examples/hello.tj", "-O3", "-o", plain], BUILD, 300)
    dependencies = ["otool", "-L"] if SYSTEM == "Darwin" else ["ldd"]
    plain_links = run([*dependencies, plain]).lower()
    gui_links = run([*dependencies, exe]).lower()
    assert not any(lib in plain_links for lib in ("appkit", "libx11", "libwx")), plain_links
    assert ("appkit" if SYSTEM == "Darwin" else "libx11") in gui_links, gui_links
    print(f"{compiler}: optional GUI link isolation PASS", flush=True)


def main(args):
    if args and args[0] in ("--x11-events", "--x11-multi"):
        verify_x11_events(*args)
        return

    with tempfile.TemporaryDirectory(prefix="tj-gui-test-") as tmp:
        work = Path(tmp)
        drivers = {}
        if SYSTEM == "Linux":
            for mode, name in (
                ("--x11-events", "events"),
                ("--x11-multi", "multi"),
                ("editor", "editor"),
            ):
                driver = work / name
                run(["clang", f"tests/native_gui_x11_{name}.c", "-lX11", "-ldl", "-o", driver])
                drivers[mode] = driver
            print(run(with_display([drivers["editor"]]), timeout=20), end="", flush=True)
        elif SYSTEM == "Darwin":
            driver = work / "appkit-events"
            run(["clang", "-fobjc-arc", "tests/native_gui_appkit_events.m",
                 "-framework", "AppKit", "-o", driver])
            print(run([driver], timeout=60), end="", flush=True)

        for compiler in args or ["./tjc", "./tjc-stage2-rebuilt"]:
            verify_compiler(compiler, work, drivers)

    print("TJ GUI qualification: PASS")


if __name__ == "__main__":
    main(sys.argv[1:])
