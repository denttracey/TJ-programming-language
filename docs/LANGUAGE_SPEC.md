# TJ language specification — R56.1 development preview

This is a deliberately short normative description of the supported subset, not a promise of unimplemented features. Phase 6 remains open. Native standalone applications link the C runtime; Stage 0's VM is a differential oracle, not a native runtime dependency.

## Source and lexical structure

Source is UTF-8 text, with indentation increasing by four columns (tabs advance to the next four-column stop). Ordinary statements and imports end at a newline; C-style `for` headers separate the initializer, condition, and step with semicolons. `#` introduces a comment. Double-quoted and raw backtick strings are supported; the portable escaped characters are newline, carriage return, tab, backslash and the matching quote. `f"...{expression}..."` interpolates an expression once; doubled braces are literal. Raw NUL in source is rejected. The `\0` escape represents U+0000 in a string value; decoded text may also contain it. Text operations use explicit lengths. OS and external C-string arguments reject embedded NUL rather than truncating it; use `bytes` for arbitrary binary data. Identifiers use ASCII letters, digits and underscore (not a digit initially). Unicode 15.1.0 supplies decimal digits, letters, White_Space, and locale-independent per-code-point lower/upper/title/casefold mappings (including expansions). `capitalize` titlecases the first code point and lowercases the remainder. Context-dependent casing (e.g. Greek final sigma), normalization, grapheme segmentation and unrestricted Unicode escapes are not provided. Text decode currently preserves arbitrary byte sequences; invalid UTF-8 is counted one byte at a time and indexing yields U+FFFD. Use bytes for binary data.

## Types and values

`int` and `int64` denote the same signed 64-bit integer type. `float64` and `float` denote the same binary64 floating point type. `bool`, `string`, `bytes`, `bytearray`, `Task`, `Error`, `any`, and `void` are distinct. Arrays `[]T` and maps `map[K]V` are mutable reference aggregates. Named structs, classes, interfaces, traits and payload-bearing enums are supported. Mutable array references are invariant: neither `[]string` to `[]any` nor `[]any` to `[]int` is implicit. Fresh untyped array literals can be checked contextually against their destination element type; explicitly typed literals check each element. Numeric operators accept canonical numeric aliases; implicit integer-to-float scalar compatibility remains. Ordinary native signed 64-bit addition, subtraction, multiplication and unary negation wrap modulo 2^64, interpreted as signed two's complement. Integer comparisons are exact. Native division truncates toward zero; INT64_MIN / -1 wraps to INT64_MIN and the remainder is zero. Native integer division or remainder by zero throws an `Error` with code `DivisionByZero` and message `division by zero`. Floating-point division follows IEEE-754 in native execution. `parseInt(string)` accepts an optional ASCII sign and one or more ASCII decimal digits, consumes the complete string, and throws for invalid syntax, embedded NUL, whitespace or values outside the signed 64-bit range. `toInt(string)` is a deprecated alias for `parseInt`. `mapInt(map,key)` accepts an existing integer or valid decimal string and throws on absent keys, malformed values, other runtime types or range errors. Use `mapGet` with an explicit default when absence is valid. Validate bounds before performing arithmetic on sizes, offsets and counts. `any` is dynamically typed. `isInt`, `isFloat`, `isBool`, `isString`, `isBytes`, `isBytearray` check the exact runtime tag; corresponding `asInt`, `asFloat`, `asBool`, `asString`, `asBytes`, `asBytearray` return the checked value or throw. `isType(value, "Name")` and `asType(value, "Name")` require a literal concrete primitive, `Task`, `Error`, or a declared struct/class name. Nominal matches are exact, not subtype tests. Erased array/map element types and interfaces/traits cannot be checked by these operations. No automatic flow narrowing is implied.

### Bitwise operators

TJ supports `&`, `|`, `^`, `~`, `<<` and
`>>`, and the compound assignments `&=`, `|=`, `^=`, `<<=` and `>>=`.
For ordinary 64-bit signed operations, operands must be `int` or its alias
`int64`; results have type `int`. Other fixed-width operations follow the rules below. No implicit
conversion from float, bool, `any`, strings or aggregates is allowed.
Binary operators associate left-to-right.
From tightest to loosest, precedence is postfix calls/index/member access,
unary `-`/`!`/`~`, `*`/`/`/`%`, `+`/`-`, `<<`/`>>`, relational
comparisons, equality, `&`, `^`, `|`, `&&`, `||`. Use parentheses
for tests such as `(flags & mask) != 0`. Compound assignments retain
ordinary assignment target and mutability rules. The `&` separator in
generic interface constraints is unchanged.

Ordinary signed 64-bit bitwise operations work on the two's-complement representation.
`~` complements all 64 bits; left shift discards bits beyond bit 63, and
right shift is arithmetic (sign-extending). The left operand is evaluated
once before the right operand, including for invalid counts. A count below
0 or above 63 throws an `Error` with code `ShiftOutOfRange` and message
`shift count must be between 0 and 63`. Invalid compound shifts do not
store a result. Aggregate receiver and index expressions are evaluated
once according to ordinary compound-assignment rules.

Both native compilers lower ordinary signed 64-bit bitwise operations to unboxed LLVM
`i64` instructions. Dynamic shift counts are guarded before use;
the exceptional edge alone constructs the error. No heap allocation is
required by scalar bitwise operations on valid inputs. Standard boxing or
aggregate storage may still be needed at value boundaries.

### Fixed-width integer scalars

The unsigned types are `uint8`, `uint16`, `uint32`, and `uint64`. The signed
types are `int8`, `int16`, `int32`, and the existing `int` / `int64` alias.
Locals, including zero-initialized mutable locals, and direct function
parameters and returns use native LLVM `i8`, `i16`, `i32`, or `i64` at
the declared width, without scalar boxes.

Construct a value explicitly, for example `uint8(255)` or `int16(-12)`.
Narrowing retains the low bits modulo 2^width, interpreted at the target
signedness. Widening zero-extends an unsigned source and sign-extends a signed
source, including when converting to a wider type of the other signedness.
Same-width conversions reinterpret the bit pattern. `int(u)` zero-extends
narrow unsigned values and interprets a `uint64` bit pattern as signed two's
complement; `int(s)` sign-extends narrow signed values. Decimal literals
remain signed; use `uint64(-1)` to construct the maximum unsigned 64-bit
value. No implicit conversions between widths or signedness are provided.

Addition, subtraction, multiplication, negation and left shift wrap modulo
2^width. Comparisons, division and remainder follow the declared signedness.
Signed division truncates toward zero; MIN / -1 wraps to MIN with remainder
zero. Division or remainder by zero throws `DivisionByZero`. Complement and
binary bitwise operations work at the declared width. Right shift zero-fills
unsigned values and sign-extends signed values. Binary operands must have the
same fixed-width type, except shift counts, which must be signed `int` (or
`int64`) in the range 0 through width−1. Invalid shifts throw
`ShiftOutOfRange` with the width-specific limit and do not update a compound
assignment target. Operands evaluate once in left-to-right order. Native
operations on valid scalar inputs require no heap allocation. `print`,
`println`, `printError` and `toString` format the full signed or unsigned
decimal value.

This scalar-only preview does not provide fixed-width managed aggregate fields,
array/map elements, module globals, dynamic `any` boxing/casts, task
arguments or thrown values. Generic instantiations that require managed
fixed-width storage are therefore unsupported as well. Existing signed range
bounds and signed-only library APIs are unchanged. Use an explicit conversion
where signed storage or a signed API is intended.

```tj
fn main():
    let mask = uint32(-1)
    let low = uint8(255) + uint8(1)
    println(mask >> 1, low, uint64(-1))
    println(int8(127) + int8(1), int32(int8(-12)))
```


### Brace literals

Struct literals such as `Point{x: 1, y: 2}`, typed slice literals such as
`[]int{1, 2}`, and map literals such as `{"name": "TJ"}` may span multiple
lines inside their braces. Entries can use any indentation, with blank lines
and `#` comments allowed between entries or after the closing brace.

Commas separate entries. A single trailing comma is optional in both
single-line and multiline literals. Leading commas, doubled commas, and
missing separator commas are syntax errors.

A brace literal can appear in a block header. When `}:` ends the header,
indent the suite one level beyond the header's opening line. The position
of the closing brace has no effect on the suite's indentation.

```tj
for count in []int{
    1,
    2, # last entry
}:
    println(count)
```

An unclosed `{` is diagnosed at its opening brace. A stray `}` is diagnosed
at the closing brace itself. Newline and indentation suppression applies
only inside `{...}`. Parentheses and square brackets follow the ordinary
line rules. Brace literals inside `f"..."` interpolation expressions are
unsupported.

## Mutable module globals

A mutable `var` at module scope is a persistent global, not a local variable in the entry function. Globals initialize in dependency order and then declaration order before the entry function. A read or write before initialization is an error. A private or unqualified global may infer its type from an initializer. Exported namespace globals require an explicit type; their initializer may refer to private declarations within the same namespace without exposing the private types in the public signature. An explicit type without an initializer defaults to zero for numeric types, false for bool, the empty string, empty bytes/bytearray, and an empty typed array or map. Other types require an initializer. These rules do not introduce immutable module-global `let` bindings. Locals may shadow a global; access through an imported public namespace is checked. Global storage is rooted for the process lifetime. Individual slot operations are synchronized; read-modify-write sequences and conflicting aggregate accesses require user synchronization.

## Closed sum types and results

Declare `enum E:` at module scope, followed by one or more distinct variant names, optionally followed by a parenthesized list of named typed payload fields. Construct payload values with `E.Variant(args)` and empty variants with `E.Variant` or `E.Variant()`. The compiler checks constructor arity and field types. Each enum is nominally distinct and uses managed object storage with compiler-reserved tag/payload fields. This is not an integer enum or a raw ABI union. Direct access to the reserved fields is forbidden. Enums can be returned, stored in typed aggregates, thrown and caught as exact nominal types.

`match expression:` evaluates its subject once. When the expression has an enum type, every unqualified arm is resolved against that enum, including the first arm. Use `Variant:` for a variant with no payload and `Variant(binding, ...):` for a variant with a payload. A bare name denotes a variant regardless of local names in scope. Payload bindings are immutable, may shadow outer locals, and are scoped to their own arm. Each variant must appear exactly once, and each arm must bind the expected number of payload fields. Exhaustive arms that all return or throw satisfy definite-return analysis.

A qualified arm such as `Result[int,string].Ok(value):` or `gui::EventKind.Idle:` is also valid. Its qualifier must agree with the scrutinee's complete nominal enum type, including its canonical generic arguments. Unknown variants, conflicting qualifiers, duplicate arms, and statically non-enum subjects are compile-time errors.

For a subject of type `any`, a qualified arm can name the enum explicitly. Without a qualifier, exactly one enum must declare every named variant. Matching zero enums is an error, and matching multiple enums requires a qualifier. The subject's runtime type is checked against the selected enum before accessing its tag or payload. Wildcard `_` and default `else` arms, guards, and recursive patterns such as `Some(Ok(value))` are unsupported. Use a nested `match` to inspect an enum stored in a payload.

The built-in closed generic families `Result[T,E]` and `Option[T]` instantiate nominal enum types for explicit concrete type arguments. `Result[T,E]` has `Ok(value: T)` and `Err(error: E)` variants; `Option[T]` has `Some(value: T)` and `None`. The constructors are qualified (e.g. `Result[int,string].Ok(42)`). Identical canonical instantiations are shared across modules; aliases `int64`/`int` and `float`/`float64` are canonicalized. Nested instances are supported. A postfix type suffix `T?` denotes `Option[T]`, not a raw null pointer or an implicitly convertible value: construct `Some` or `None` explicitly and exhaustively match. `[]T?` is an array of optional elements; write `Option[[]T]` for an optional array. `void` is not a type argument. User-defined explicit generic declarations are described below. Restricted postfix propagation is available as `let value = expression?` or `var value = expression?` in a function with an explicit `Result[T,E]` or `Option[T]` return type. The operand normally has the same complete nominal result type as the enclosing function. For direct calls to a non-generic free function declared in the same source module, the operand may have a different success type if its explicit result family and error-type spelling match (Option has no error payload). The returned failure is reconstructed in the enclosing result type; no implicit error conversion is performed. The expression is evaluated once. `Ok`/`Some` binds the payload and continues; `Err`/`None` returns immediately through ordinary cleanup. It is not an exception or a conversion between result types. Lowering nests the rest of the current lexical block in the success arm while preserving same-scope declaration checks. Up to 64 propagation statements per source file are supported. Other expression positions, nullable-suffix return signatures for propagation, mixed success types outside the direct-call subset and arbitrary result conversion remain unsupported. Aggregate type validation retains some dynamic-type limitations.

## Generic templates, multiple returns and callable objects

Top-level `struct Box[T]:`, `enum Choice[T,E]:` and `fn identity[T](value: T) -> T:` declare templates. Instantiate explicitly, e.g. `Box[int]{value: 42}`, `Choice[int,string].Good(42)` or `identity[int](42)`. Type parameters are substituted in the token stream and concrete instances are checked and emitted normally. A module graph shares canonical instances; scalar aliases normalize to the same type argument. Uninstantiated bodies are not fully type-checked. Obvious type-parameter collisions with value bindings and declared field names are rejected even in unused declarations. Member identifiers after a dot and record-literal field labels are preserved during specialization. The template binds substitution slots once per declaration, and inference unifies parsed structural type patterns. Complete generic declaration bodies still use token specialization; this is not unrestricted hygienic AST specialization. Specialization is bounded to 256 instances. Restricted call-site inference for generic free functions accepts scalar literals (including signed numeric literals and flat literal arithmetic using +, -, *, / or %), simple identifiers from typed parameters/annotated locals or scalar-literal locals in lexical blocks of a non-generic free-function body, parenthesized expressions, explicit typed constructors and chained index expressions on typed collections, and structural matching of explicitly typed array, map and nominal generic argument patterns in formal types. Each type parameter must have consistent evidence; return context is not used. A parameter may have one or more nominal interface constraints separated by `&`, e.g. `fn describe[T: Named](value: T) -> string:` or `struct Box[T: Named]:`. Constraints must name a declared interface, even in unused declarations; a concrete specialization must be assignable to every specified interface. Traits can supply an interface implementation through a class, but are not themselves constraint types. Ordinary method bodies, including specialized generic-class methods, can infer generic free-function calls from typed parameters. Nullable `T?` and `Option[T]` patterns are structurally equivalent for inference. Independently generic methods, general expression inference and aliases require explicit arguments or remain unsupported. Generic class/interface templates are experimental and not broadly qualified.

`fn pair() -> (int,string):` declares two results; `return 42, "ok"` constructs the managed pair. Tuple return signatures accept 2 through 16 component types, including heterogeneous and generic types. `let number,status = pair()` evaluates the expression once and binds each component; `var` is also supported. Assignment destructuring updates existing mutable identifier bindings, evaluates the right-hand side once, and requires the exact arity and compatible types. Duplicate target names are rejected. Return expressions evaluate left-to-right and are evaluated before cleanup in a `finally` block. Tuples use managed storage, not a distinct multiple-register ABI. The two-component `Tuple[A,B]` spelling remains supported; higher arities use return-signature syntax only in this preview. Field/index targets and general tuple literals are not implemented.

`Callable[A1,...,An,R]` is a typed managed interface with `call(a1: A1,...,an: An) -> R`. Zero through eight arguments are supported; `Callable[R]` is a zero-argument callable. Only the final result slot can be `void`. `fnref[A1,...,An,R](namedFunction)` creates a named-function adapter. `bind[C,A1,...,An,R](namedFunction,capture)` binds the leading argument with type C. Void adapters evaluate their target for side effects and discard any returned value. Use `.call(...)` to invoke callable objects in all supported contexts. Direct calls on statically resolved Callable values use the ordinary type checker, including inferred locals, array elements, fields, returned callables, generic specializations and lambda bodies. Real class methods retain priority over equally named fields. The VM is not qualified for managed callable objects. The native compiler and GC use ordinary checked interface dispatch and traced capture environments; no raw function pointer or foreign runtime is introduced.

An expression-bodied anonymous function is `lambda[A1,...,An,R](a1,...,an: expression)`, with explicit argument and result types and up to eight argument names. For example, `lambda[int,int](x: x+offset)` automatically captures a visible typed parameter or local. `lambda[int](: 42)` has no arguments. A `void` lambda evaluates its expression for side effects. Captures are shallow snapshots at construction; scalar reassignment after construction does not change the captured value. Managed references remain shared and traced after the creating function returns. In this preview, lambdas are restricted to lexical statement blocks of non-generic free functions, and captures require declared types or scalar-literal initializers. Nested expression and statement lambdas are supported up to 16 levels. Statement-bodied lambdas use `lambda[A1,...,An,R](a1,...,an):` followed by an indented body, as the entire initializer or return expression. They support ordinary statements and nested lambdas but not local named functions, match, propagation or interpolation. Both `.call()` and direct typed invocation are supported within their bodies. Rebinding a captured scalar or shadowing a captured outer binding with a local is rejected. Explicit `CaptureCell[T]` from `lib/functional` allows multiple closures to share mutable state through its `value` field; synchronize concurrent accesses. Automatic boxing of mutable variables, lambdas in methods or generic functions, and unrestricted capture inference remain unsupported. The usual concurrency rules apply to shared objects. The VM remains frozen; qualify these features with the native compilers. Unlike languages that capture the variable binding itself, TJ captures its current value. For example, `var n = 1`, followed by `let f = lambda[int](: n)` and `n = 2`, leaves `f()` equal to 1. This is a shallow snapshot: a captured object reference still refers to the same object. For shared mutable scalar state use an explicit `CaptureCell[int]` and access its `value` field; synchronize cross-task mutation.

Both checkers recursively validate declared aggregate types, including nested element types. Mutable map references are invariant, and fresh map literals may be checked contextually. Native typed integer and boolean field reads require the correct runtime tag; float reads accept integer or float. Missing fields and invalid field assignments raise exceptions. Duplicate fields in struct literals are compile-time errors. Erasure through `any` and full aggregate consistency still require further qualification.

## Classes, interfaces and traits

Named structs declare typed fields. Classes add single inheritance (`class Child extends Parent:`), construction through `ClassName(...)` and an `init(self, ...)` method, instance methods with `self` as the first parameter, and `static fn` methods. Inherited fields and methods are available on child instances; overrides and `super.method()` / `super().method()` are supported. Public members are the default; private members are accessible within the declaring class and protected members also within subclasses. Methods may be called on constructor results and chained expressions. An interface declares method signatures; classes implement interfaces, and traits supply method implementations through a class. Public-to-public and protected-to-protected instance overrides require identical parameter and return types (excluding the receiver). Static methods and constructors are not virtual. A call through a class-typed or interface-typed reference selects the most-derived implementation on the actual object; this applies also to calls on `self` in inherited methods. Explicit `super.method()` or `super().method()` selects the parent implementation directly. Overriding private methods, changing visibility, or changing static/instance kind is rejected, rather than silently using static dispatch. Methods without an overriding descendant retain their direct-call path. Generic class/interface templates remain subject to the restrictions above.

Interfaces and traits cannot declare fields or constructors and are not concrete instance types. Classes can implement multiple interfaces and compose stateless traits with comma-separated names. Inherited methods satisfy contracts; conflicting trait methods require an explicit override.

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

## Opt-in module namespaces

An imported module can begin with `namespace Name` before its declarations. Top-level named functions, structs, classes, enums, interfaces, traits and generic templates are qualified under that name; the file must not define `main`. Mutable module globals are permitted under the initialization and visibility rules above; immutable module globals are not supported. Ordinary quoted imports resolve relative to the importing file or through additional `TJ_PATH` roots. The `.tj` suffix may be omitted; directory modules use `mod.tj` or `index.tj`. Active import cycles are diagnosed; shared dependencies load once. Use `Name::symbol` both from the importing file and inside the namespaced module, including in type annotations, constructors and generic arguments. Two modules can therefore define the same unqualified names under different namespaces. Qualified references require a direct import (or the current module namespace). Namespaces must be unique in a loaded graph. Top-level declarations in a namespace may use `private` or `public`; default visibility is public for compatibility. Private named symbols cannot be accessed through a foreign namespace or alias. Explicit exported declaration signatures cannot expose qualified private type names. Source casts cannot spell compiler-reserved type names. This does not enforce opaque types or prevent all inferred or erased private types from escaping public APIs. Automatic internal qualification and nested namespaces are not implemented. `import "path" as alias` creates a file-local qualification alias for an explicitly namespaced module; write `alias::symbol`. Duplicate aliases and aliases targeting flat modules are rejected. Flat legacy imports remain unchanged.

All public native service names (archive, BitTorrent, compression, concurrency, crypto, filesystem, FFI, GUI, math, network, process, SQLite and TLS)
require a source-local `import "native/<module>"` (no alias); one source
file cannot grant another file native access transitively. Core primitives remain implicit; compiler internals have a separate access gate. See
[libraries](LIBRARIES.md#native-imports-and-ffi).

## Bindings and control flow

`let name = expression` creates an immutable binding; `var` creates a mutable binding. Parameters and catch bindings are immutable. Immutability prohibits rebinding (including compound assignment/increment), not mutation of a referenced object. `name := expression` declares a mutable binding in the current lexical scope, rejects a duplicate in that scope and may shadow an outer binding. `=` updates the nearest existing mutable binding. Branch and loop locals are scoped. Non-void functions and methods must return or throw on all normal exit paths; the current conservative analysis does not infer termination/nontermination of loops. `if`, `elif`, `else`, `while`, C-style `for`, `break`, `continue`, and `return` are supported. Use `elif condition:` for every chained conditional after an `if`. The duplicate spelling `else if` is a syntax error in both compilers. Conditions are evaluated in order until one is true; later conditions are not evaluated. An optional final `else:` has no condition. Ordinary nesting (an indented `if` inside an `else:` block) remains valid. `for item in sequence:` evaluates the sequence once and binds an immutable item in each loop body. Arrays, strings, bytes and bytearrays are supported; strings iterate code points, binary sequences iterate integer bytes. Length is checked at each iteration; mutation of the same aggregate is visible (no snapshot or atomic iteration). Direct iteration over a typed map takes a shallow insertion-order snapshot of its keys once, with the same semantics as iterating `mapKeys(m)`. New keys inserted during iteration are not visited. `mapKeys(m)` returns a new typed `[]K` containing the keys of a `map[K]V` in insertion order at the time of the snapshot. `for key in mapKeys(m):` iterates this snapshot. Replacing an existing value does not change insertion order. Deleting a key removes it from the order; reinserting it appends a new entry. An existing snapshot retains deleted keys. Keys are copied as values/references, not deep-cloned; the snapshot does not preserve map values and subsequent map changes do not update the returned array. Use synchronization for compound operations and any conflicting accesses. Free functions may have trailing scalar literal defaults. Local named noncapturing helpers are supported; explicitly bound callable objects are described below.

### Conditional branches

```tj
fn describe(n: int) -> string:
    if n < 0:
        return "negative"
    elif n == 0:
        return "zero"
    else:
        return "positive"

fn main():
    println(describe(0))
```

### Half-open integer ranges

`for i in start..end:` iterates integer values satisfying `start <= i < end`,
in increasing order by one. Both bounds must have type `int` (including its
alias `int64`); floats, strings, bools, `any`, and aggregates are not accepted.
Evaluate `start` then `end` exactly once, before the first iteration and before
binding `i`, even for empty or inverted ranges (`start >= end`). The saved end
does not change when its source variables are modified in the loop body.

Like sequence iteration, the index is an immutable, body-local binding that
may shadow an outer binding, which is unchanged and remains visible after the
loop. Each iteration increments an unboxed integer counter on normal
completion or `continue`; `break` and `return` exit normally, observing
ordinary exception and cleanup semantics. The counter increments only while
strictly below the saved end, so it cannot wrap at INT64_MIN or INT64_MAX.
Bounds themselves follow ordinary integer expression semantics. Range
iteration requires zero heap allocation for its counter and saved bounds;
no sequence is materialized. Bound expressions and the body may themselves
allocate.

For example:

```tj
let i = 5
for i in 0..i:
    println(i) # 0 through 4
println(i)     # 5
```

Spaces around `..` are optional, and each bound is an ordinary expression
(e.g. `a + 1..b * 2` or `0..len(items)`). Inclusive `..=`, explicit step
syntax, multiple loop bindings, and `..` outside a `for item in start..end`
header are unsupported.

## Indexing and errors

Arrays, strings, bytes and bytearrays use zero-based integer indexing. Negative and out-of-range direct reads and writes are runtime errors, including optimized private arrays. String indexing, length, substring positions and find offsets count UTF-8 code points, not bytes or grapheme clusters. Binary bytes retain byte indexing. Maps require their declared key type. Integer expressions at a statically typed `map[float64]V` key boundary are widened before lowering and evaluated once; dynamic `map[any]V` retains distinct integer and float tags. A missing direct map key is an error, not a null/zero value. `mapHas(m,k)` returns a boolean; `mapGet(m,k,default)` returns the value or the explicitly supplied default (checked against the declared value type). `mapInt` is a checked dynamic integer conversion and throws for a missing or nonconvertible value. `mapDelete(m,k)` removes a matching typed key and returns true, or returns false when it is absent. Deletion preserves the order of surviving entries. It clears removed references immediately, compacts insertion storage amortized, and shrinks sparse backing storage (including releasing all backing storage when empty). Expected amortized deletion cost is constant under ordinary hash distribution; adversarial collisions still have a linear worst case. Text and byte keys use process-keyed SipHash-2-4; scalar keys use a seeded mix. Hash seeding does not change equality or insertion order. User functions named `pop`, `removeAt` or `mapDelete` take precedence over those free-function builtins. Use `items.pop()` or `items.removeAt(index)` to explicitly select the array operation. `pop(a)` removes and returns the final array element, and `removeAt(a,i)` removes and returns the indexed element, shifting later elements left. Empty pop or invalid index throws. Both preserve reference identity and native scalar storage and clear discarded backing slots. These rules do not imply deep object immutability or atomic compound map operations.

Native `try`/`catch` handles checked runtime errors; `toString(err)` renders the caught value. Uncaught pending errors cause nonzero process exit. Both native emitters insert pending-error control-flow edges after potentially throwing calls, routing to a handler or unwinding the current root frame and returning to the caller. The new nested-call and worker regressions enforce suppression of later side effects; exhaustive qualification remains necessary. `throw` preserves the original value (including concrete structs and classes); checked integer operations and binary writes raise `Error` values. Other existing operations may still raise strings or named domain values. `catch err: Type:` filters by the same concrete-type test and binds a checked immutable value. A mismatching catch rethrows the original payload. One catch clause per try is supported; untyped catch handles all values. `finally` can follow try or try/catch; runs on normal completion, return, break, continue and throw, after evaluating any return value. An exit from cleanup replaces a pending exit. Process termination (`exit`) is not unwinding. The VM implements corresponding catch/throw instructions and is exercised as a differential oracle; not all native services or class features exist in it.

### Scoped cleanup

Use `with cleanupCall():` followed by an indented suite. A header can list
multiple comma-separated calls in acquisition order. TJ evaluates them on
leaving the suite, in reverse order, including on return, break, continue,
or throw. A throwing cleanup replaces the pending exit under the same
rules as `finally`. Earlier registered cleanups still run. Arguments are
evaluated at cleanup time, so bind handles with `let` to keep the recorded
resource stable. Process exit bypasses cleanup.

```tj
import "native/sqlite"
# In a source file with import "native/sqlite":
let input = dbFileOpenRead(path)
with dbFileClose(input):
    println(dbFileSize(input))
```

`Error` is an opaque caught value from checked core APIs or
`raiseError(code, message)`. `errorCode` returns its machine-readable code,
and `errorMessage` and `toString` return its display text.

## Builtins and breaking changes

The free-function and receiver-method signature/declaration registry is `runtime/builtins.json`; generated Go and TJ consumers must match `scripts/bootstrap/generate-builtins.py --check`. Every registry entry declares a `throws` attribute; generated native call classification honors the registered fallibility, computes a conservative direct-call fixed point for defined native functions and defaults unknown external and indirect calls to fallible, and obtains explicit internal ABI effects from `runtime/native_abi_effects.json`. Unlisted symbols are fallible. This is conservative rather than a formal effect proof. Fixed receiver methods now use the same generated tables in both checkers and native emitters. Polymorphic, variadic, static `bytes.fromhex` syntax and special ABI operations still need handwritten checking/lowering; runtime and VM implementation bodies remain separate. Native implementations remain in `runtime/tj_runtime.c` and VM implementations in Go. The runtime is canonical; regenerate its Go embedded copy via `sh scripts/bootstrap/sync-runtime.sh`. Go tests, bootstrap and source packaging detect drift.

Removed the pseudo-module `strings` / `strings.ToUpper` alias (use `toUpper` or a string method), the unused `btClientDownload` / `btClientDownloadWithOptions` wrappers, the hexadecimal block-acceptance wrappers (use `btDownloadAcceptBlockBytes`), the example-local BitTorrent re-export, and the original TJBTRESUME1 reader. Only the current alternating checksum/generation resume format is supported. The interpreter command `vm-run` is retained as a frozen test tool, not a new language-feature delivery target. New native features may work through existing lowering; VM parity is not promised for new features. Legacy torrent metadata-map and hex-upload wrappers have been removed in favor of typed results and bytes.

## Native concurrency and memory model

`spawn` yields an opaque `Task` which `join` and `taskCancel` require. Join returns the worker's integer result and consumes the join right. Tasks receive references, not deep copies. Immutable scalars, strings and immutable bytes may be shared for reading. Mutable arrays, maps, bytearrays and objects can be referenced by multiple tasks; their fields and contents remain mutable even through a `let` binding. Programs must synchronize conflicting accesses, including reads racing with writes and any compound read-modify-write or check-then-act operation. Runtime-managed object guards protect supported individual managed operations in parallel mode, but do not make a sequence of operations transactional. Never infer atomicity of `x += 1`, aggregate assignments or multi-field invariants from the presence of a runtime lock. Use the native mutex/channel/synchronization APIs, or assign exclusive ownership and transfer it through a synchronized handoff. A task join provides completion before the caller uses the completed task's result; task errors propagate through join. Unsynchronized conflicting accesses have no specified deterministic result; no stronger formal memory-order guarantee is asserted by this preview. GC rooting, publication and write barriers protect the collector's reachability invariant, not user-level data-race freedom. Cancellation and external process exit are not specified to execute arbitrary cleanup blocks. External I/O APIs have separate ownership and lifetime rules. These rules apply regardless of scheduler backend and whether TLABs or generational collection are enabled. See [runtime synchronization and GC contracts](RUNTIME.md).

## Complexity of text and binary data

Native string length is cached after a UTF-8 scan; ASCII indexing uses direct byte offsets once the cached length is known. Direct string iteration builds a linear-time snapshot of Unicode scalars, using O(n) additional storage. Invalid bytes yield U+FFFD and embedded NUL remains a scalar. General Unicode code-point indexing may scan a prefix; repeatedly indexing every character can therefore be quadratic. Building text by repeated concatenation also copies prefixes. Prefer `split`/`joinStrings` or a `bytearray` builder for byte-oriented work. Binary buffers use byte indexing; the torrent parser and engine retain raw piece hashes, verified data and active buffers as bytes/bytearray. Hexadecimal conversions remain at existing wire/HTTP ABI and resume serialization boundaries.

## Not yet specified or implemented

Unrestricted expression/type inference, generic methods and unused-template validation, general mixed-result-type and nested-expression propagation, unrestricted statement-bodied and nested closures and implicit mutable capture cells, unrestricted callable arity, complete module visibility and opaque type rules, general tuple literals/types beyond 16-return signatures, implicit nullable conversions, general named arguments/expression defaults, and exhaustive length-aware OS/FFI audit. Complete aggregate type validation, precise exception effect inference, contextual Unicode casing, remaining special builtin lowering, and full source-tree runtime qualification are still required. Phase 6 optimization may proceed on the supported subset; these open correctness items must not be treated as complete.

## Native mathematics (Phase G)

`lib/math.tj` provides namespaced binary64 mathematics and checked signed 64-bit integer operations with typed `MathError`. These native services are not implemented in the frozen VM. See the [library reference](LIBRARIES.md#core-math-and-randomness) for contracts and limitations.
