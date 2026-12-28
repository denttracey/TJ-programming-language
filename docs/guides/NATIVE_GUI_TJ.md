# Native TJ desktop GUI

## Native GUI (Phase K)

```sh
./tjc-stage2-rebuilt build examples/tj-native-gui.tj -O3 -o tj-native-gui
./tj-native-gui
```

This uses AppKit on macOS, X11 on Linux by default, and an optional wxWidgets
GTK3 bridge on Linux for Wayland. The shared wxWidgets desktop bridge also has
a wxMSW implementation for Windows, but this revision does not qualify the
TJ compiler, runtime or packaging for Windows. On macOS, use Xcode Command
Line Tools and a graphical login.
On Linux, the X11 path needs X11 development headers/libraries and a working X
server; the Wayland path needs wxWidgets built for GTK3, GTK3 development files,
and a Wayland desktop session. No GUI provider is required by ordinary TJ
programs.

Select the Wayland bridge explicitly or let `auto` detect a Wayland session:

```sh
TJ_GUI_BACKEND=wayland ./tjc-stage2-rebuilt build examples/tj-native-gui.tj -O3 -o tj-native-gui
# or, when WAYLAND_DISPLAY is set:
TJ_GUI_BACKEND=auto ./tjc-stage2-rebuilt build examples/tj-native-gui.tj -O3 -o tj-native-gui
```

The Windows wxMSW translation unit can be compile-checked on a development
host with MinGW-w64 and a wxWidgets build for `x86_64-w64-mingw32-msw`:

```sh
TJ_MINGW_WX_ROOT=/path/to/mingw-wx \
  python3 tests/native_gui_backends.py
```

This check validates C++ source compatibility only. It does not produce a
Windows TJ executable or certify Windows runtime behavior.

```tj
import "lib/gui"
fn main():
    if !gui::open("Hello",320,180):
        throw "GUI unavailable"
    try:
        let layout=gui::column(12,12,280,8)
        let button=gui::button(layout,"Close")
        var running=true
        while running:
            let event=gui::poll()
            match event.kind:
                gui::EventKind.Idle:
                    taskYield()
                Click:
                    if event.widget==button.id:
                        running=false
                Closed:
                    running=false
                Failed:
                    throw "GUI event failure"
    finally:
        gui::close()
```

`gui::dispatcher()`, `gui::onClick` and `gui::dispatch` retain and call typed
TJ callbacks. Only call GUI APIs from the main task. Polling processes up to
64 OS events per call and pauses briefly when idle. Use `gui::checkbox`,
`gui::checked`, `gui::setChecked`, `gui::progress`, `gui::getProgress`, and
`gui::setProgress` for stateful controls. `gui::Widget` is a handle wrapper,
not a capability; don't manufacture IDs or share mutable GUI state across tasks.
The original API uses a fixed column layout; the expanded API below adds explicit positioning and resize anchors.

## Relocatable packaging

Build the native demo, then create a macOS app bundle.

```sh
./tjc-stage2-rebuilt build examples/tj-native-gui.tj -O3 -o tj-native-gui
sh dist/scripts/package-gui-app.sh ./tj-native-gui TJNative.app
open TJNative.app
```

The packager creates the app bundle and signs it locally. Use `--companion`
to include a sibling executable. On Linux, pass an ordinary directory as
the destination. The executable in the bundle is named `app` and uses
the host's desktop libraries.

## Qualification

```sh
sh scripts/test/test-native-gui.sh ./tjc ./tjc-stage2-rebuilt
```

Linux tests require `xvfb-run`. macOS tests run with a desktop session, build
AppKit event fixture but require manual interaction. For `examples/native_gui_events.tj`, click the button twice, then close the window within ten
seconds; two click lines and a PASS are expected. Test native demo text entry,
checkbox, progress, button callbacks and window-close handling manually.

## Expanded Phase K APIs

The newer multi-window API supersedes the earlier single-window limitation.
`openWindow` returns a `Window`; `useWindow` sets the widget creation target,
`activeWindow` returns that target, `windowSize` reports logical size,
`closeWindow` removes that window and all its controls. `poll` reports
`Closed` with the closed window ID in `event.widget` (zero when no windows
remain); `close()` closes every window. Existing one-window programs work
unchanged. At most 16 windows and 128 controls process-wide. Callbacks may be
removed via `offClick`; queued events hold IDs, not managed pointers.

`gridCell` constructs a column layout within a fixed grid cell. `place`
changes widget geometry, `anchorWidth` preserves a right margin on resize,
`anchorHeight` preserves a bottom margin, and `enable`, `show`, `focus` and
`remove` control widget lifetime and state. Calling `place` clears resize anchors.
`shortcut` binds Ctrl+letter on X11 and Command+letter on AppKit; AppKit
`menuItem` also installs an Actions menu item. AppKit `accessibilityLabel`
sets native accessibility metadata. X11 returns false for these two
AppKit-specific operations. `scale` returns thousandths of the backing scale
on AppKit and 1000 (pixel coordinates) on X11. `pollNow` processes events
without the idle sleep and is intended for application-paced rendering.

`canvas`, `rectangle`, `line`, `drawText`, `imageRGB`, `clear` retain drawing
commands until cleared or destroyed. Coordinates are canvas-local; color is
0xRRGGBB represented as an integer. `drawText` takes a baseline. `imageRGB`
accepts exactly 3 bytes per pixel, no compressed image data; tiles are limited
to 682 pixels each (4096-byte hex boundary). The process-wide drawing limit is
512 commands. `fontSize` and `measureTextSize` use logical platform font size
(8–72); X11 returns failure if the requested font set is unavailable.
`logView` provides read-only multiline scrollable text (4096 UTF-8 bytes).
`textArea(layout, text, height)` creates an editable multiline control with the
same byte limit. Read and write its content with `get` and `set`.
`list` takes up to 64 newline-free values, `selection` / `select` use zero-based
indices, and a user selection emits Click for the list ID. `replaceItems`
repopulates an existing list and selects the first row. `table` supports up to eight columns and 64 data rows, with `selectedRow`
and `selectRow` for zero-based selection. `tabs`, `selectTab`, and `tabEvent`
compose native buttons with page visibility; `showPage` is the underlying
helper. Tables are read-only and tabs use existing widget controls. X11
multiline editing supports committed UTF-8 through XIM when available, newline
insertion, backspace and delete, arrow navigation, Home and End, and vertical
scrolling. The X11 editor has no selection or rich text.

`setClipboard` and `clipboard` use the OS clipboard. X11 supports bounded
UTF8_STRING selection transfers while the owner pumps events; INCR and
clipboard persistence after process exit are not implemented. `openFile`,
`chooseDirectory`, `saveFile` return a chosen path or empty on cancel.
`openFiles` returns up to 64 selected paths or an empty list on cancel. AppKit
uses native panels; Linux optionally loads GTK3 (`libgtk-3.so.0`) only for
these functions. Failure to load a provider is an exception, not a fabricated
selection. Modal queries park the main mutator while background tasks run;
other GUI calls remain main-task-only. Initialize the UI before starting
workers (X11 locale and input-method initialization are process-global).

`mailbox`, `tryPost`, `tryReceive`, `closeMailbox`, `destroyMailbox` provide a
bounded mutex-protected string ring (1–256 elements, 4096 bytes per string).
A full/closed queue returns false; the application handles backpressure.
`tryReceive` returns `Option[string]`. Destroy only after joining all users.
Never call GUI operations directly from a worker.

### Archive manager

```sh
./tjc-stage2-rebuilt build examples/tj-archive-gui.tj -O3 -o tj-archive-gui
./tj-archive-gui
```

Use **Add files**, **Add folder**, or drop files and folders onto the
window. Folder selection includes nested and empty directories. Pick a format
and compression level, enter a name, and choose **Create archive**. The
destination dialog selects a directory. The app adds the format extension and
refuses to overwrite an existing archive.

**Create reproducible archive** is enabled by default. It normalizes archive
timestamps and permissions and sets TAR owner and group IDs to zero. Clearing
it stores source timestamps and permission bits, plus owner and group IDs in
TAR. Entry order is stable in both modes. Clear the separate checkboxes to
exclude hidden entries, system metadata such as `.DS_Store`, or version
control directories such as `.git`.

Use **Extract archive** to extract everything, or **Browse archive** to inspect
members first. Enter part of a filename or path and click **Filter** to search
the entire archive, or scroll within a page. Select a row and choose **Toggle
selection** to mark it. Marks carry across pages and filters. Choose **Extract
selection** to extract all marked entries. A marked folder includes its descendants. Extraction creates a fresh private folder within the destination
you picked. **Cancel** interrupts an active operation and cleans up its
incomplete output.

ZIP supports stored and DEFLATE members and switches to ZIP64 when needed.
TAR can be plain or wrapped with gzip, bzip2, or XZ. Payloads are streamed.
Compressed TAR browsing and extraction use a temporary TAR file, so allow
disk space for the uncompressed archive. The GUI holds 64 selected roots and
can expand each into a larger tree. See the [R55 format and platform notes](../releases/R55.md).

On macOS, hold Command to select multiple files. On GTK, use Ctrl or Shift.

### Independent Torrent GUI

```sh
./tjc-stage2-rebuilt build examples/tj-torrent.tj -O3 -o tj-torrent
./tjc-stage2-rebuilt build examples/tj-torrent-native-gui.tj -O3 -o tj-torrent-native-gui
./tj-torrent-native-gui
sh dist/scripts/package-gui-app.sh ./tj-torrent-native-gui TJTorrentNative.app --companion ./tj-torrent
open TJTorrentNative.app
```

The GUI launches the sibling executable using `lib/child.tj`, an absolute-path
main-task-owned child API with bounded 8192-byte nonblocking combined stdout/
stderr reads, status, SIGTERM/SIGKILL, stale-handle rejection and explicit
reaping. It does not invoke a shell, search PATH, or inherit unrelated fds
(macOS CLOEXEC-default or glibc 2.34+ closefrom). Unsupported providers fail
closed. Only direct child processes are managed; do not use arbitrary
programs that spawn descendants. Program paths and arguments must be trusted.
The UI validates parameters, parses advisory progress, and determines success
from the native downloader's exit status and completion line. Stop uses TERM
then KILL after three seconds; previously verified resume data remains usable.
### Developer ID signing (optional, macOS only)

The existing package script still performs local ad-hoc signing. For
Developer ID distribution, use your own signing identity and optionally a
preconfigured `notarytool` keychain profile:

```sh
sh dist/scripts/sign-macos-app.sh TJTorrentNative.app 'Developer ID Application: YOUR IDENTITY'
# Explicit notarization submission; requires credentials and network access:
sh dist/scripts/sign-macos-app.sh TJTorrentNative.app 'Developer ID Application: YOUR IDENTITY' --notary-profile YOUR_PROFILE
```

The helper signs nested dylibs/executables before the application, with
hardened runtime enabled; external unsigned libraries may be rejected by
library validation. No entitlements disabling validation are silently added.
This signing/notarization path requires real Mac credentials and has not been
executed in the Linux qualification environment.

### Extended qualification

```sh
sh scripts/test/test-native-gui.sh ./tjc ./tjc-stage2-rebuilt
python3 tests/native_gui_sanitizers.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-native-torrent-gui.sh ./tjc ./tjc-stage2-rebuilt
python3 bench/native_gui_bench.py --updates 1000 --repetitions 3 ./tjc ./tjc-stage2-rebuilt
```

Linux uses isolated Xvfb by default. The multi-window event fixture verifies
actual pixels, resize anchoring, clipboard transfer to a separate X client,
keyboard shortcuts, list selection and independent window closure. On Mac,
run `examples/native_gui_multi_events.tj` manually: select the third row in
window B, press Command+K in A, close B then A within 60 seconds. The fixture
must print `Native GUI multi events: PASS`. Exercise native file panels and
clipboard manually. The benchmark verifies identical text and progress state
updates, with one event pump per update; reports elapsed API time, total
wall time, sampled RSS and executable size. It does not compare GPU rendering
or physical frame rate and is not a statistical production workload.

### Bounded image and geometry APIs

`gui::imageFile(canvas,x,y,width,height,path)` retains a static PNG or JPEG
from a trusted local file. Input <=8 MiB, source and destination <=1024 pixels
per axis, <=16 file images across active canvases. Truncated framing, APNG,
non-regular files and oversized images are rejected. Linux uses optional
GdkPixbuf, compositing alpha on white and nearest-neighbor scaling; macOS
uses NSBitmapImageRep. These are not sandboxed untrusted-image decoders.
Set `TJ_GUI_SKIP_IMAGES=1` only when the optional Linux decoder is unavailable;
that explicitly skips image qualification.

`lib/gui_geometry.tj` provides affine transforms, segment clipping, bounded
cubic tessellation, stroked paths and weighted row layouts. Call `geometry::refresh`
from the main GUI event loop for responsive rows. There is no general filled
path rasterizer, arbitrary text shaping engine or automatic nested layout yet.
The Darwin qualification also builds a programmatic AppKit target/action,
selection, shortcut and window-close test. It is not hardware event injection;
manual native dialogs and physical input still need confirmation.
