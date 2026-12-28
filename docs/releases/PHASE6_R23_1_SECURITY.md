# Phase 6 R23.1 — compiler installation and memory-safety hardening

This is a security-focused development preview based on R23. No language or optimization policy changes are intended. Retain Go Stage 0, the VM, the TJ self-hosted compiler, the native C runtime and the independent GC.

## Trust boundary

The source project and current working directory are not authority for compiler installation assets. For GUI/LTO builds, Stage 0 selects the link helper from an absolute `TJ_BUILD_SCRIPTS_ROOT`, the actual compiler executable's directory, or its sibling `../lib/tj` installation. Stage 2 uses the same search order for its linker helper and runtime C source. It requires a trusted helper for native builds; it no longer falls back to a working-directory helper, runtime source, or bare clang invocation. `TJ_RUNTIME`, if set, is an explicit absolute trusted file override for Stage 2, not permission to search that file's ancestors for scripts. An invalid override fails closed. Stage 0 continues embedding the runtime.

Installation assets must be regular files at their expected canonical paths. Nested symbolic-link redirection is rejected. A canonical installation root may itself be a symlink; explicitly selected runtime files may also be symlinks because their target is caller-trusted. On Linux the runtime uses `/proc/self/exe`; on Darwin it uses `_NSGetExecutablePath`, not argv[0] or project-local executable search. If the OS path cannot be resolved, no executable-relative installation fallback is attempted. Unsupported platforms fail closed for that lookup.

The installation, all its ancestor directories, the caller-selected absolute PATH entries, SDK, runtime and cache must be trusted. Do not place them in an untrusted checkout or make them writable by untrusted users. The canonical-path check is not an atomic open-and-execute protocol, does not authenticate assets, and does not enforce ownership/permissions of all ancestors. Cache keys are not signatures: a writable object cache remains a trust risk. Symlink checks do not sandbox arbitrary compiler inputs or concurrent filesystem modifications. A malicious party with permission to modify the compiler installation or its toolchain remains out of scope.

## Subprocesses and temporary files

Both compilers restrict the build subprocess environment to the explicit toolchain settings listed in source. This excludes ambient loader injection variables and arbitrary compiler flag variables from the child environment. PATH must consist of nonempty absolute entries; explicit cache and temporary directory overrides must be absolute. The shared script applies the same path validation. The compiler uses `/bin/sh` for the installation helper and argument vectors instead of shell interpolation. The caller must trust the selected toolchain. Running a compiled application is intentional program execution, not a sandbox, and retains the existing application environment behavior.

Stage 2 uses compiler-internal `compilerBuildTempDir()` to obtain a process-private `mkdtemp` workspace (0700) for `program.ll` and the temporary executable used by `run`. Normal exit and compiler error paths remove only those known files and the directory. SIGKILL or a crash can leave a private orphan directory. Stage 0's existing `run` workspace is now explicitly removed before fatal exit as well. Explicit `build -o` and `emit-ir -o` destinations remain caller-controlled. Protect their parent directories when building untrusted source; this revision does not implement atomic no-follow output publication or a filesystem sandbox.

Source imports deliberately retain relative module and TJ_PATH semantics. Source imports are compiler input, not executable build-script authority. This revision is not a complete module sandbox, compiler exploit audit, or proof that arbitrary malicious source cannot trigger another compiler bug.

## Memory-safety and qualification

The user-supplied parallel-GC test patch copies the admitted worker count into a scalar before collection can reclaim the unrooted boxed value. The GC's behavior is unchanged. All subsequent checks use that scalar. The supplied Go linker patch is extended with canonical resolution, Stage 2 parity and integration tests.

The consolidated nightly requires the six parallel runtime white-box fixtures under ASan/UBSan (16 cases), the parallel GC unit under TSan (4 cases in nightly mode), and cross-compiler installation-security tests covering planted linker/runtime files, spoofed argv[0], relative configuration, symlink redirection, ordinary and GUI builds, and temporary-workspace cleanup. Automated X11 interactions run when the virtual display tooling is available. Qualification stages receive trusted assets alongside their temporary compiler binaries; test environment filters preserve the explicit installation root. No previous gate is removed or weakened. The strict corpus stays at 279 entries per compiler.

## Remaining audit work

A complete compiler and all native fixture memory-safety audit, ownership and permissions enforcement for trusted installations/caches, adversarial output-directory races, cache poisoning and dependency integrity under compromised configuration, a complete optimized Linux nightly, and human-operated AppKit qualification remain distinct work items. Performance targets remain unchanged; no speed improvement is asserted for this security revision.
