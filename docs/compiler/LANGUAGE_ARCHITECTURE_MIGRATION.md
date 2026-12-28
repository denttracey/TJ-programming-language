# Language architecture migration — foundation revision

The Go Stage 0 compiler and VM remain actively maintained in-tree. The TJ compiler is the primary self-hosted implementation. Both compile standalone native applications against the same independent C runtime. Phase 6 development resumed in R2–R10; correctness gates remain mandatory.

## Implemented in this revision

1. Go checking uses a compilation-local canonical structural type pool for locals and function signatures. Collection types have child IDs; nominal types use already namespace-resolved declaration names. Declaration validation and contextual aggregate checks traverse the structural pool. The TJ compiler's existing packed type table now constructs array/map nodes from child IDs directly, validates declarations structurally, and retains numeric IDs through local declaration checking. Scalar alias handling, collection invariance, allowed map keys and numeric-key widening are unchanged. Both retain source spellings for legacy expression and backend consumers. Generic instances are still nominal, and full structural function/tuple/sum nodes and type-variable identities are not yet implemented.
2. Tuple unpack syntax is parsed as a dedicated parser-owned statement node, then lowered into a single RHS temporary and ordered field reads in the same lexical block. It is no longer rewritten into synthetic declaration tokens. Existing 2–16 tuple arity and generated record representation remain. The preprocessor still handles multiple-return type declarations. The existing generic binding collision rejection applies to all tuple declaration targets; full AST-based hygienic substitution remains outstanding.
3. Before structured LLVM emission, each proposed shared physical GC root layout is independently checked. For each shared root, follow reachable CFG paths from its store until its clear; reject competing stores/clears of another root assigned the same slot and all sharing of addressable traced slots. Proof is bounded to 96 roots, 768 values, 64 blocks; beyond the bound or on proof failure, allocate dedicated roots. This is a conservative safety gate, not a new optimization pass. The existing SSA, root, dominance and safepoint verifier runs first. Text-based fallback passes are still present for unsupported structured lowering.
4. Add differential architecture qualification (`tests/native_language_architecture.py`) covering nested structural collections, generic specialization, tuple unpack, nested snapshot closures, numeric map keys, Result/Option and match composition, invalid types and scope/arity errors. Retain existing regression coverage. Extend root-layout model and Go tests with unsafe proposals. Include the portable context assembly test extraction fix from the qualified Mac retest.

## Remaining requested milestones

| Priority | Status / remaining work |
|---|---|
| 1 Structural types | Partial: migrate all checker/backend uses; explicit tuple, sum, callable, generic parameter and constraint type nodes; scoped nominal declaration identities. |
| 2 Parser-native AST | Partial: tuple destructuring moved; remove remaining token passes only after AST replacements are verified. Ordinary enum/match syntax already had AST nodes. |
| 3 Hygienic generics | Existing monomorphization and constraints retained; scoped symbol-based substitution and inference still required. |
| 4 Closures | Existing typed callable wrappers and snapshot semantics retained; general closure AST and capture environment lowering still required. |
| 5 Multiple returns | Parser-owned unpack implemented, native tuple ABI/representation outstanding. |
| 6 Sum types | Existing exhaustive match and generated tagged records retained; dedicated sum type and representation outstanding. |
| 7 Error propagation | Existing restricted declaration form retained; general expression-level propagation and mixed operand type resolution outstanding. |
| 8 Structured IR | Independent physical root layout safety verification implemented; full coverage and removal of text-based GC/optimization passes outstanding. |

The new composition fixture exercises features together under forced GC, but does not establish support for previously rejected language forms. No deferred semantics changes. Full deterministic bootstrap, nightly regressions, sanitizers and scoreboard comparisons must pass before marking this revision qualified. Keep the previous native compiler binaries for comparison. The Mac may use a different formatter version; run the existing formatting write/check gate before bootstrap.

### Tuple diagnostic follow-up

The first macOS nightly found that an invalid repeated tuple assignment target
was rejected with a secondary delimiter diagnostic instead of the primary
`duplicate tuple assignment target` diagnostic. The self-host parser now stops
at invalid tuple targets, does not lower failed statements, and preserves the
terminal tuple-target diagnostic when enclosing parsing frames unwind. The
architecture regression checks the exact duplicate and arity diagnostics,
including an undefined RHS and a nested block. The Go implementation is
unchanged. Unrelated propagation diagnostic baselines remain unchanged.

## Architecture II — scoped generic type patterns (preview)

Both compiler implementations now parse generic inference patterns into a structural type AST (nominal/applications, arrays, maps and nullable Option patterns), and unify their child edges with concrete type patterns. Parameter references resolve to their declaration-local ordinal, rather than a map of inferred arguments keyed by arbitrary text. Concrete arguments are still rendered through the legacy deterministic specialization registry and ordinary checker. Repeated evidence must agree after canonical argument parsing. The previous 256-instance resource guard and recursion/constraint validation remain. Nested indexing of typed collections supplies inference evidence; ordinary method bodies, including those of specialized generic classes, can infer free-function generic calls from typed method parameters. No general expression inference or independently generic method declarations are introduced.

Template bodies bind a declaration-local substitution plan once: each candidate occurrence holds a slot in its owning template, with dot member names and literal field labels excluded. This fixes cases like `Record{T: 42}` inside `fn make[T](...)` when `Record` has a field named `T`, including a label after a comma. Conservative rejection of local/field declaration collisions remains. Both checkers assign monotonically increasing compilation-local IDs to lexical value bindings (not reused on scope exit); lookup still resolves via lexical names, and backend symbol resolution has not migrated to these IDs.

The canonical checker type pools expose distinct structural nodes for existing lowered generic instances, callable contracts, tuple contracts and built-in Option/Result sums. Each node retains its resolved declaration owner and ordered child IDs. Void-callable dummy ABI arguments are represented as `void` in the structural view. The structural nodes are reconstructed at the existing mangled-name ABI boundary; nominal declaration lookups and legacy emission retain the original spelling. This is a migration bridge, not yet a complete structural type language: nested raw sum argument spellings can still be nominal within the ABI metadata, generic function/constraint signatures and all backend consumers are not yet fully converted. Callable and tuple runtime layouts are unchanged.

**Still outstanding:** clone and specialize complete declaration/expression ASTs (rather than the remaining token-template body rendering); bind all type-use positions with lexical resolution and permit currently rejected shadowing safely; independent method type parameters and receiver-directed method specialization/inference; full structural generic parameter/constraint nodes across checker and backend. This revision does not remove the token preprocessor, lift the specialization bound, change closure capture semantics, or add a new experimental compiler switch. Go Stage 0, the Go VM, and TJ Stage 2 remain in-tree. Phase 6 optimization has resumed in subsequent revisions; these architectural tasks remain open.

`tests/native_architecture_generic_scopes.py` checks scoped inference, field labels, nested indexing, nullable spelling, method body inference, same-named templates from separate namespaces, recursion, conflicting evidence, wrong argument/index/field types, nonterminating specialization, and direct structural type-pool invariants. It runs under both native compilers in full/nightly tiers, at -O0/-O3/-Os and full/generational forced GC for the application fixtures. The Go type-node tests additionally verify shadowed binding identities and declaration-local inference slots.

## Architecture III preview

See [Architecture III generic AST preview](../../CHANGELOG.md#compiler-history-architecture-iii-generic-ast-preview) for the implemented AST subset, receiver-directed methods, inference and structural registration, and remaining migration gates.
