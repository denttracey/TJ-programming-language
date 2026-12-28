# TJ Language v2.9.5-dev — LLVM Native Compiler and TJ-written Frontend/Backend

[R56 compiler and native aggregate ABI preview](docs/releases/R56.md) removes the token rewrite for generic sums and reduces compiler allocation and metadata reads.

[R55.2 archive performance preview](docs/releases/R55.2.md) reduces TAR browsing and creation overhead and speeds up compression and decompression.

[R51 source cleanup preview](docs/releases/R51.md) organizes tests and benchmarks and documents the native desktop path.

[R50 web, native GUI and runtime preview](docs/releases/R50.md) adds compiled templates, editable native multiline controls and lower-allocation scalar operations.

[R49.1 SQLite maintenance preview](docs/releases/R49.md#r491-maintenance-update) adds runtime portability and qualification fixes to R49. The [R49 release notes](docs/releases/R49.md) describe the SQLite features.

[R43 SQLite guide](docs/guides/SQLITE_R43_TJ.md) and [YAML guide](docs/guides/YAML_TJ.md).

[SQLite pager and WAL guide](docs/guides/SQLITE_PAGER_TJ.md).

[SQLite and Redis guide](docs/guides/DATABASES_TJ.md) documents the current compatibility limits.

[Documentation index](docs/README.md) — compiler, runtime, guides, networking and historical releases.

Latest development revision [Phase 6 R56 compiler and native aggregate ABI preview](docs/releases/R56.md). Earlier revisions are listed in [CHANGELOG.md](CHANGELOG.md).

TJ is an indentation-sensitive, statically checked language. The normal command-line path lowers checked TJ source through the verified strict retained backend at every optimization profile and uses **clang/LLVM** to produce native executables. Compatibility fallback is prohibited on this path. Both production native compilers require the strict retained backend. Historical text finalizers are retained only as differential test oracles. The normal native path does not emit or execute TJ bytecode on the normal `run` or `build` paths.

## Requirements

- Go 1.22+ to build the stage-0 TJ compiler executable.
- LLVM `clang` on `PATH` to compile LLVM IR and link the small native runtime.

```sh
go build -o tjc ./cmd/tjc
./tjc check examples/hello.tj
./tjc emit-ir examples/hello.tj -o hello.ll
./tjc build examples/hello.tj -O2 -o hello
./hello
./tjc run examples/factorial.tj
```

`emit-ir` writes human-readable LLVM IR. `build` creates a native executable. `run` compiles to a temporary native executable and runs it. Native programs do not need Go or TJ's compiler at runtime; they are linked with the bundled C runtime. Explicit `-O0`, `-O1`, `-O2`, `-O3`, and `-Os` select compiler profiles; omitting the level preserves the legacy diagnostic configuration. See the architecture preview for details and `sh selfhost/bootstrap.sh -O3` for a fresh native bootstrap.

## Language

TJ keeps its existing syntax and front end: indentation-based blocks, typed functions, local variables, conditionals, `while`/`for`, break/continue, arrays, maps, structs, classes, indexing, field access, module imports, and the built-ins `print` (no trailing newline), `println` (trailing newline), `len`, `toUpper`, and `exit` for explicit process status.

`print("Hello")` leaves the cursor on the same line; `println("Hello")` writes the text and then starts a new line.

```tj
fn factorial(n: int) -> int:
    if n <= 1:
        return 1
    else:
        return n * factorial(n - 1)

fn main():
    print("6! =", factorial(6))
```

### Classes and objects

Classes use the same dynamic object storage as structs, while adding constructors,
instance methods, visibility, and single inheritance. Declare fields and methods in
an indented class body. `init(self, ...)` is called by `ClassName(...)`; methods
receive the instance as their first `self` parameter. Public is the default.

```tj
class Animal:
    name: string
    protected age: int
    fn init(self, name: string):
        self.name = name
        self.age = 0
    fn speak(self) -> string:
        return self.name

class Dog extends Animal:
    fn speak(self) -> string:
        return self.name + " says woof"

fn main():
    let dog = Dog("Rex")
    print(dog.speak())
```

`private` members are accessible only within their declaring class. `protected`
members are accessible within the declaring class and its subclasses. Inheritance
is single-parent; inherited fields and methods are available on child instances,
and child methods override parent methods. Existing `struct` declarations and
literals retain their original behavior. Native compilers support `super.method()`
and `super().method()`, `static fn` methods, and calls on constructor results and
chained expressions. Interface-typed references support dynamic dispatch; do not
assume general virtual dispatch through ordinary base-class references.

### Interfaces and traits

```tj
interface Speaker:
    fn speak(self) -> string

trait Greeting:
    fn greet(self) -> string:
        return "Hello"

class Dog implements Speaker with Greeting:
    fn speak(self) -> string:
        return "Woof"

fn main():
    let dog = Dog()
    let speaker: Speaker = dog
    println(speaker.speak(), dog.greet())
```

Interfaces are nominal contracts for public instance methods. Classes can declare
multiple interfaces and stateless method traits, with comma-separated names.
Inherited methods satisfy contracts. A class must explicitly override conflicting
trait methods. Interfaces and traits cannot declare fields or constructors and
are not concrete instance types. See `examples/interfaces_traits_test.tj` and
`tests/interfaces_traits_integration.py` for tested behavior.

### Binary data and garbage collection

`bytes.fromhex("00ff")`, `data.hex()`, `text.encode()`, `data.decode()`,
`data.find(other)`, `data.count(other)`, `data.startswith(other)`,
`data.endswith(other)`, `data.slice(start, count)`, and `data.concat(other)`
provide binary-safe operations. `readBytes(path)` and `writeBytes(path, data)`
read and write binary files. `bytes` supports length and integer indexing.
TJ text cannot contain NUL bytes; use bytes for arbitrary binary payloads.
Some legacy BitTorrent helpers still use hex strings.

Native executables use TJ's nonmoving mark/sweep GC with compiler-generated
roots and safepoints. It requires no external garbage collector. Registered native
mutators (pthread tasks and lightweight fibers) coordinate stop-the-world collection;
serial and legacy cooperative-token execution remain supported. Both full and
generational modes use typed tracing where available and conservative fallback for
unknown layouts. There is no native stack scanning. The frozen Go interpreter uses
Go's GC. See [the native memory model](docs/runtime/CONCURRENCY_MEMORY_MODEL.md)
for the supported guarantees and limitations.

## Compiler architecture

- `internal/tj/frontend.go`: stage-0 lexer, tokens, source positions, and recursive-descent AST parser. It supports nested slice/map types, map literals, structs, and loop control.
- `internal/tj/check.go`: stage-0 static type checker, including map key/value checks, struct field validation, lexical scopes, assignments, and loop-flow validation.
- `internal/tj/llvm.go`: stage-0 direct AST-to-LLVM-IR lowering, native build driver, and clang invocation.
- `selfhost/lexer.tj`, `parser.tj`, `checker.tj`: TJ-written lexer, AST parser, and static checker.
- `selfhost/llvmgen.tj`: TJ-written LLVM IR generator. `emitLLVM(program)` returns textual LLVM IR and lowers every expression/statement node currently represented by the stage-0 AST, including functions, control flow, aggregates, assignments, and runtime calls.
- `selfhost/build.sh`: regenerates combined TJ smoke programs from the canonical self-hosted component files.
- `internal/tj/tj_runtime.c.txt`: embedded C runtime linked into generated executables. It supplies boxed TJ values and operations for strings, collections, structs, built-ins, and dynamic operations.
- `cmd/tjc`: command-line compiler driver.

Expressions and function calls are represented in LLVM IR; conditionals and loops become LLVM basic blocks and branches; local variables use stack slots; TJ functions become native LLVM functions. Primitive `int`/`int64`, `float`/`float64`, and `bool` values use native LLVM `i64`, `double`, and `i1` representations where supported. Stage 0 specializes typed parameters and eligible explicitly typed locals. Stage 2 extends this to typed function returns and inferred primitive locals. Values are boxed at dynamic runtime boundaries. Aggregates, class methods, and dynamic values still use the opaque-pointer runtime ABI.

## Bootstrap and self-hosting status

The Go compiler is stage 0. The TJ-written compiler driver connects the TJ lexer, parser, checker, and LLVM generator, then invokes Clang. The repository completes a reproducible stage-0 → stage-1 → stage-2 bootstrap on Linux x86-64. Stage 2 rebuilds itself, and the stage-2 and rebuilt executables compare byte-for-byte in the verified run.

Stage 2 now exposes the Stage 0 command set: `run`, `check`, `tokens`, `emit-ir`, and `build`, including `-o` output paths. It also preserves the original `input.tj [output]` invocation used during bootstrap. `exit(status)` is supported by both compiler backends, so Stage 2 propagates non-zero program and compiler-failure statuses.

Run `sh selfhost/bootstrap.sh` to reproduce the bootstrap and run the Stage 2 CLI compatibility tests. The driver resolves imports beside the importing file and through `TJ_PATH`, including directory `mod.tj`/`index.tj` entry points, and reports complete canonical import-cycle chains. The Go compiler embeds `internal/tj/tj_runtime.c.txt` into generated native executables. Keep it synchronized with `runtime/tj_runtime.c`, which is used by the self-hosted build and native runtime tests. Token formatting, common type-mismatch diagnostics, and diagnostic output streams are covered by Stage 0/Stage 2 differential tests. See `SELF_HOSTING_STATUS.md` for verified scope and remaining limitations. The former bytecode/VM implementation remains in the source tree temporarily for compatibility with its existing tests and benchmark history; `.tjb` bytecode bundles are no longer produced or run by the CLI.

## Tests

```sh
go test ./...
sh test.sh
```

The test suite includes front-end/runtime compatibility tests and native LLVM compilation tests. Native compilation tests are skipped when clang is unavailable.

## TJ-written compiler components

The `selfhost/` directory now contains TJ implementations of the lexer, AST parser, static checker, and LLVM IR generator. The parser/checker cover functions, structs, classes, methods, typed variables, arrays, maps, literals, calls, unary/binary expressions, indexing, field access, assignment, conditionals, loops, exceptions, return, break, and continue. The checker validates aggregate types, function signatures, class constructors/method calls, lexical scopes, assignments, and loop-control placement.

The TJ LLVM generator exposes `emitLLVM(program: Node) -> string`. It emits textual LLVM IR with typed primitive signatures and stack slots, while retaining the opaque-pointer runtime ABI for dynamic values and aggregates. It handles functions and calls, scalar expressions, short-circuit logic, arrays, maps, structs, indexing, fields, assignments, conditionals, loops, returns, and break/continue. The generated IR is assembled and executed in the test suite.

Regenerate the combined smoke sources and run the full suite:

```sh
sh selfhost/build.sh
sh test.sh
```

The TJ-written driver now performs source I/O and Clang invocation through native runtime primitives. Stage 0 builds stage 1, stage 1 builds stage 2, and stage 2 rebuilds itself. See `SELF_HOSTING_STATUS.md` for exact coverage and remaining compatibility limitations.

## Example output and troubleshooting

The examples are verified by `sh test.sh`, which checks their exact output (not just
whether compilation succeeds). Arrays, maps, and structs print recursively; for
example, arrays render as `[10, 20]`, maps as `{"name": "Ada"}`, and structs as
`Person{age: 36, name: "Ada"}` rather than the old placeholder `<object>`.

Build the compiler for your own operating system before running it:

```sh
go build -o tjc ./cmd/tjc
./tjc run examples/hello.tj
```

The bundled `tjc-linux-amd64` executable is specifically for Linux x86-64. On macOS
or Windows, use the source build above with Go installed and `clang` available on PATH.


## Native runtime ABI portability

The stage-0 LLVM backend uses fixed-argument runtime entry points for printing and aggregate construction. It deliberately avoids C varargs across the LLVM/C boundary, which can be sensitive to target calling conventions (including Apple Silicon). Rebuild the compiler from source on macOS with `go build -o tjc ./cmd/tjc`; do not use the bundled Linux x86-64 executable there.


## Modules and error handling (v2.8.0-dev)

Imports are resolved relative to the importing `.tj` file. A module path may omit
its `.tj` suffix; directory modules may use `mod.tj` or `index.tj`. Additional
search roots can be provided with the `TJ_PATH` environment variable. Imported
modules are loaded once, in dependency order, and import cycles are diagnosed.

```tj
import "lib/math"

fn main():
    print(double(21))
```

Language errors can be thrown as values and caught by a lexical handler. The
catch variable has type `any`; an uncaught throw is printed to stderr and causes
a non-zero process exit.

```tj
fn fail():
    throw "something went wrong"

fn main():
    try:
        fail()
    catch err: string:
        print("caught:", err)
    finally:
        println("cleanup")
```

The Go stage-0 compiler and TJ-written compiler support class declarations,
constructors (`init`), instance methods with `self`, single inheritance, inherited
constructors/fields/methods, and method overriding. The TJ LLVM generator lowers
class instances through the runtime's struct-compatible object representation.

### Native file, argument, and process APIs

The native runtime provides these compiler-driver primitives:

- `readFile(path: string) -> string` reads a UTF-8/text file. I/O failures throw a TJ error and can be handled with `try`/`catch`.
- `writeFile(path: string, contents: string) -> bool` writes/truncates a text file and returns `true` on success. I/O failures throw a TJ error.
- `args() -> []string` returns the executable's command-line arguments, excluding `argv[0]`.
- `arg(index: int) -> string` returns one argument (zero-based); an out-of-range index returns an empty string.
- `runProcess(program: string, arguments: []string) -> int` executes a program and returns its exit status (or `128 + signal` when terminated by a signal).

`runProcess` uses the platform's `fork`/`execvp`/`waitpid` interface and passes an explicit argument vector. It **does not invoke a shell** and does not interpret shell metacharacters, redirections, pipes, or command substitutions. Use an explicit executable path when deterministic executable selection is required. Child processes inherit the parent process's standard streams and environment. An executable-not-found result is reported as exit status 127; other exec failures return 126.

```tj
fn main():
    let source = readFile("input.tj")
    writeFile("copy.tj", source)
    print("first argument:", arg(0))
    print("argument count:", len(args()))
    let status = runProcess("/usr/bin/printf", ["%s\\n", "hello from child"])
    print("child exit:", status)
```

These APIs are part of the native LLVM runtime. `joinStrings([]string, string)` is also available for efficient linear-time concatenation of string chunks; the self-hosted LLVM generator uses it to assemble large IR outputs without quadratic memory growth.


### TJ-written compiler driver and two-stage bootstrap (v2.9.4-dev)

The self-hosted compiler now has a TJ-written driver. Regenerate the combined
compiler source and build the driver with the stage-0 compiler:

```sh
sh selfhost/build.sh
go build -o tjc ./cmd/tjc
./tjc build selfhost/compiler_driver.tj -o tjc-selfhost
./tjc-selfhost examples/hello.tj hello-native
./hello-native
```

The driver itself performs the lexer → parser → checker → LLVM generator
pipeline in TJ. Native builds use a private temporary workspace and an installed
link helper rather than predictable intermediate filenames in the project.

**Compiler installation trust (R23.1):** the runtime and `dist/scripts/link-native.sh`
are resolved from an absolute `TJ_BUILD_SCRIPTS_ROOT`, beside the actual compiler
executable, or the installed `../lib/tj` directory. The current directory and
`TJ_PATH` are never implicit sources of native build assets. For an out-of-tree
bootstrap executable, configure the trusted checkout explicitly:

```sh
export TJ_BUILD_SCRIPTS_ROOT="/absolute/path/to/trusted/tj-src"
export TJ_PATH="$TJ_BUILD_SCRIPTS_ROOT"
```

Stage 2 requires the trusted runtime source and linker helper. An explicit
`TJ_RUNTIME` must be an absolute trusted regular file. Toolchain PATH entries
must be absolute and nonempty; cache and temporary locations
must be absolute when set. Installations and caches must not be writable by
untrusted users. Stage 0 still embeds its runtime. See
[the R23.1 security notes](docs/releases/PHASE6_R23_1_SECURITY.md) for the trust
boundary and remaining limitations.

The TJ driver also loads quoted relative modules dependency-first and the TJ LLVM
backend lowers class constructors, inherited fields/methods, and overrides. To
reproduce the bootstrap, run `sh selfhost/bootstrap.sh`. This builds stage 1 with
the Go compiler, builds stage 2 with stage 1, then asks stage 2 to rebuild itself.
The two stage-2 executables are compared byte-for-byte. The bootstrap script also
checks class, module, and hello programs. Stage-1 self-compilation uses roughly
321 MB peak RSS in the tested Linux environment, down from about 3.71 GB before
the linear-time IR join change. TJ module loading supports `TJ_PATH` and directory entry points; full import-cycle
diagnostics remain future work.


### Interactive input and string casing

`input(prompt: string) -> string` writes a prompt without a newline, reads one line
from standard input, and removes the line ending. `toLower(value: string) -> string`
performs ASCII-compatible lowercase conversion. Both are supported by Stage 0 and
Stage 2 and are used by `examples/signup_validator.tj`.

## BitTorrent networking and peer selection

TJ includes binary-safe file and network helpers, Bencode parsing, v1 torrent
metadata and info-hash calculation, HTTP/UDP tracker announces, magnet v1 hash
parsing, single-node DHT queries, compact IPv4 peer discovery, peer bitfield
parsing, rarest-first piece selection, a v1 peer-wire codec, a TCP peer
connection manager, multi-peer block scheduling, SHA-1 piece verification,
multi-file output, verified-piece resume files, and a cooperative non-blocking
peer event-loop API. The implementation is in `lib/bittorrent.tj`,
`lib/torrent.tj`, `lib/bt_download.tj`, and `lib/bt_async.tj`.

Both the stage-0 compiler and self-hosted stage-2 compiler can build the
BitTorrent protocol tests. Run `sh scripts/test/test-bittorrent-network.sh` to exercise both
compiler generations (including rebuilt stage 2) against local mock trackers, DHT nodes,
and mock TCP peers. Coverage includes fragmented handshakes, multi-peer block
requests, SHA-1 verification, multi-file output, resume restoration, and
non-blocking peer event processing. Scope and
remaining limitations are documented in [`BITTORRENT_TJ.md`](docs/networking/BITTORRENT_TJ.md).


## Stage 2 imported-module regression coverage

The self-hosting bootstrap now tests nested imports, calls to imported functions
(including a no-argument function called from another imported module), and
methods on classes declared in imported modules. The BitTorrent peer client is
compiled directly from `examples/btclient.tj` in both compiler generations.
The duplicate standalone Stage 2 example has been removed.

## Native desktop GUI

`lib/gui.tj` provides TJ's desktop controls and event loop. The compiler
selects AppKit on macOS and either X11 or Wayland on Linux. The shared
desktop bridge can also be compile-checked for Windows.
See the [native GUI guide](docs/guides/NATIVE_GUI_TJ.md) for the examples,
packaging commands and platform qualification.

### Native BitTorrent downloader (experimental v1)

Build the TJ command-line downloader with `TJ_PATH=. ./tjc build examples/tj-torrent.tj -o dist/bin/tj-torrent` (or use `tjc-stage2-rebuilt` after bootstrapping). Run `dist/bin/tj-torrent download FILE.torrent DESTINATION [CONNECT_TIMEOUT_MS] [MAX_PEERS] [SEED_SECONDS]`. It supports HTTP/UDP tracker announces, compact IPv4/IPv6 tracker peers, DHT discovery, multi-peer downloads, rarest-first selection, endgame duplicate requests, adaptive per-peer request windows, SHA-1 piece verification, multi-file output, checksummed alternating resume snapshots, random-access writes for single-file torrents, upload responses on established peer sessions, and an optional bounded post-completion seeding window. See `BITTORRENT_TJ.md` and `BITTORRENT_IMPLEMENTATION_STATUS.md` for limitations and details.

## Native bytearray preview

See [NATIVE_BYTEARRAY_PREVIEW.md](docs/runtime/NATIVE_BYTEARRAY_PREVIEW.md) for the mutable binary API, checked casts, native torrent pipeline and verification status.

## Asynchronous TCP and HTTP hybrid scheduler

See [ASYNC_HYBRID_RELEASE.md](docs/networking/ASYNC_HYBRID_RELEASE.md) for the initial peer connection race, asynchronous HTTP batch API, shared piece ownership, verified Linux results and remaining protocol limits. Run `sh selfhost/bootstrap.sh` followed by `sh scripts/test/test-hybrid-network.sh` to build and test both native clients. The latter keeps `tj-torrent` and `tj-torrent-stage2` in the source root for real torrent tests.

## Managed parallel runtime preview

The latest [native runtime optimization preview](docs/runtime/NATIVE_RUNTIME_OPTIMIZATION_PREVIEW.md) adds sharded allocation, thread-local allocation buffers, exact object locks, ordered buffer copies and a reusable native worker pool. Its verification status supersedes historical managed-parallel results below.

See [NATIVE_MANAGED_PARALLEL_PREVIEW.md](docs/runtime/NATIVE_MANAGED_PARALLEL_PREVIEW.md) for the new native synchronization APIs and verification instructions.

### Native lightweight task revision

See [NATIVE_LIGHTWEIGHT_RUNTIME.md](docs/runtime/NATIVE_LIGHTWEIGHT_RUNTIME.md) for the
opt-in stackful task scheduler, task cancellation, parallel heap/GC changes,
fixed-work benchmark, blocking-I/O audit and reproducible validation commands.

Parallel GC development preview: see [PARALLEL_GC_PREVIEW.md](docs/runtime/PARALLEL_GC_PREVIEW.md).

### GC marking and native event backend preview

See [GC_MARKING_REACTOR_PREVIEW.md](docs/runtime/GC_MARKING_REACTOR_PREVIEW.md) for per-worker GC marking queues, batched discovery, boxed pointer bitmaps, adaptive transient indexing, timing-guided GC worker selection, opt-in epoll/kqueue, and the new correctness and benchmark commands.

### Runtime coordination preview

See [RUNTIME_COORDINATION_PREVIEW.md](docs/runtime/RUNTIME_COORDINATION_PREVIEW.md) for persistent native event registration, dynamically allocated synchronization handles, experimental explicit-yield fiber migration, blocking I/O offload, benchmarks and validation limits.

For the experimental allocation escape / stack box / aggregate replacement passes, see [ALLOCATION_ESCAPE_PREVIEW.md](CHANGELOG.md#compiler-history-allocation-escape-preview).

For indexed compiler analysis, Linux bootstrap profiling, and the documentation layout, see [INDEXED_COMPILER_PREVIEW.md](CHANGELOG.md#compiler-history-indexed-compiler-preview). The bytecode VM remains a development reference implementation.

### Language correctness preview

See [TJ language specification](docs/LANGUAGE_SPEC.md) for current breaking semantics, supported language features, and remaining gaps. Phase 6 is still open.

The [generic sessions preview](CHANGELOG.md#compiler-history-phase6-generic-sessions-preview)
adds typed network sessions and closed generic result/option families with
checked numeric conversions. Phase 6 optimization has resumed on the qualified desktop baseline; open language and platform work is tracked separately. See [A–K closeout and Phase 6 restart](CHANGELOG.md#compiler-history-ak-phase6-restart).

### Native TJ Torrent GUI

A separate GUI example reuses the unchanged native CLI downloader, with file
selection, progress, peer counts, activity logs and start/stop controls. See
[the GUI guide](docs/guides/TORRENT_GUI.md) for build and integration tests.

### A–F closeout candidate

See [implementation and acceptance ledger](CHANGELOG.md#compiler-history-phase-af-closeout). Run `sh scripts/test/test-af-closeout.sh ./tjc ./tjc-stage2-rebuilt` after deterministic bootstrap.

## Native mathematics (Phase G preview)

`import "lib/math"` provides native binary64 math and checked integer functions without a Go or Python application runtime. See the [math guide](docs/guides/MATH_TJ.md). Run `sh scripts/test/test-math-library.sh ./tjc ./tjc-stage2-rebuilt` after bootstrap for local qualification.

## Native YAML configuration (preview)

`import "lib/yaml"` provides bounded YAML `safe_load`, `safe_load_all`, `safe_dump`, `safe_dump_all` and configurable block/flow emission using the existing `json::Document` value model. It implements a YAML 1.2 configuration subset, not full YAML 1.2 compliance. It is ordinary TJ source, with no extra compiler builtins or native dependencies. See the [YAML guide](docs/guides/YAML_TJ.md) for supported syntax, resource limits and known gaps. Run `python3 tests/native_yaml.py ./tjc ./tjc-stage2-rebuilt` after bootstrap.

## Phase I: native TCP/TLS, JSON, HTTP and concurrent local web

Import `lib/tcp`, `lib/tls`, `lib/json`, `lib/http`, `lib/web`, `lib/web_features`, `lib/ws`, `lib/sse`, or `lib/webtest`. Public protocol and routing code is TJ; optional native OpenSSL 3 streams, secure randomness and POSIX sockets use the C runtime. The demo is persistent by default, with bounded connection tasks, keep-alive, chunked framing and typed deadlines. See [the web guide](docs/guides/WEB_TJ.md) for APIs, test commands and limitations. Run `sh scripts/test/test-web-library.sh ./tjc ./tjc-stage2-rebuilt`. The development server binds IPv4 loopback only and is not a production HTTP server.

The optional `tests/native_propagation_edges.py` regression/probe suite records current postfix propagation behavior; see [the propagation notes](docs/compiler/PROPAGATION_EDGES.md).

### Expanded native desktop toolkit

`lib/gui.tj` supports multiple windows, retained canvas rendering, list/log controls, resize anchors, clipboard, file dialogs, keyboard shortcuts and worker mailboxes. `examples/tj-torrent-native-gui.tj` runs the sibling native downloader. See [Native GUI guide](docs/guides/NATIVE_GUI_TJ.md) and [remaining Phase K gates](docs/gui/PHASE_K_NATIVE_GUI_ROADMAP.md). Live Windows and Wayland testing remain open, along with advanced accessibility and layout work.

### Maintenance and qualification

`sh test.sh fast`, `sh test.sh full`, and `sh test.sh nightly` are the supported
qualification entry points after bootstrap. See the [testing guide](docs/guides/TESTING.md),
[maintainability gate](docs/compiler/MAINTAINABILITY_GATE.md), and
[Clang comparison scoreboard](docs/benchmarks/SCOREBOARD.md). Editable runtime
sources live in `runtime/source/`; the amalgamated `runtime/tj_runtime.c` is generated.

## Compiler tuning preview

The [compiler tuning notes](CHANGELOG.md#compiler-history-compiler-tuning-preview) describe the parser and escape-summary overhead changes, trace controls, qualification and remaining performance work. The YAML configuration example is `examples/yaml_config_demo.tj` with `examples/yaml_config.yaml`.

### Module-global concurrency

Read/write access to a global slot is synchronized, but compound assignments are not atomic. See the [safe counter and synchronization guide](docs/guides/MODULE_GLOBALS.md).

### DRY web applications

The native web framework supports model-view-template pages via `lib/web_mvt.tj`, shared layouts and trusted file partials. See the [web guide](docs/guides/WEB_TJ.md#reusable-model-view-template-pages).
