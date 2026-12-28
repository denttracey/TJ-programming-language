# Phase K — independent native GUI: macOS/X11/Wayland/Windows preview

The public API is written in TJ (`lib/gui.tj`), with a small main-task-owned
AppKit, X11 or wxWidgets bridge. The optional X11
file-dialog provider dynamically loads GTK3 only on request. No application
requires the Go or Python runtime. Non-GUI applications link no desktop
frameworks.

## Current implementation

- 16 concurrent windows, 128 controls process-wide, monotonic non-reused
  handles, explicit window/widget removal, ordered bounded event delivery.
- Column, grid-cell and row composition, explicit positioning, horizontal
  resize anchoring, visibility, enabled state, keyboard focus and callbacks.
- Retained canvas: 512 commands across canvases, filled rectangles, lines,
  text, clipped raw RGB tiles (up to 682 pixels per tile); bounded static PNG/JPEG decoding via the platform provider.
- Font measurement, AppKit font selection / X11 font-set selection, clipboard,
  file/directory/save dialogs (AppKit / optional GTK3), keyboard shortcuts.
- Scrollable read-only multiline logs, single-selection lists and multi-column read-only tables, typed tab
  composition with page visibility. AppKit Actions menu; X11 toolbar buttons/shortcuts.
- Main-task UI affinity; bounded worker-to-main mailbox backed by TJ's mutex
  and GC; no managed objects retained by platform callbacks.
- Shared wxWidgets desktop bridge for GTK3/Wayland on Linux and wxMSW on
  Windows. The bridge uses the existing C ABI and covers the common controls,
  retained canvas, lists/tables, clipboard, file dialogs, and event queue.
- Linux native linking can select `TJ_GUI_BACKEND=wayland`; `auto` selects
  Wayland when `WAYLAND_DISPLAY` is present and otherwise keeps the X11 path.
- AppKit native accessibility and backing scale; X11 keyboard navigation and
  XIM UTF-8 committed text when provided by host. X11 remains pixel-based.
- Independent Torrent GUI uses the existing native sibling downloader and
  bounded child process API, with output, progress, file selection, stop and
  cancellation.
- GUI API workload benchmark (verified label/progress mutations and event
  pumps, sampled process RSS, executable sizes). Not GPU/frame-rate testing.

## Remaining scope

- Full Windows compiler/runtime port, production Windows packaging, and
  end-to-end Windows GUI execution. The wxMSW backend source is compile-checked
  when a MinGW wxWidgets toolchain is supplied; this does not qualify the TJ
  runtime or compiler for Windows.
- Advanced responsive layout constraints, general widget trees and docking;
  rich text, complex IME composition on X11, editable and sortable tables,
  native tab widgets and tree views.
- General filled/vector path rasterization, broader image formats, font shaping APIs,
  advanced HiDPI on X11 and full AT-SPI accessibility.
- TJ geometry includes affine transforms, clipped stroked paths, cubic tessellation and explicit weighted row refresh.
- Multi-monitor, input-method and accessibility testing on physical desktops.
- Interactive Wayland and Windows desktop qualification on physical sessions;
  this build environment cannot create compositor sockets for GUI interaction.
- Mac target build/runtime/packaging qualification of this exact revision;
  optional Developer ID / notarization requires the user's own credentials.

The phase is **not declared complete** until those remaining target and
feature gates are met. See `docs/guides/NATIVE_GUI_TJ.md` for APIs and tests.
