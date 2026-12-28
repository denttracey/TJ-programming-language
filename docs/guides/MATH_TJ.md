# Phase G: native math library

`import "lib/math"` (or `import "math"` with `lib` on `TJ_PATH`) exposes the `math` namespace. This is a native library for both compiler generations, not a Python wrapper. The C bridge uses the platform binary64 math library, and integer operations use checked signed 64-bit results. The native compiler links `libm` on Linux; Darwin provides math through libSystem. Python is only a test oracle. The frozen Stage 0 VM does not implement these native builtins.

```tj
import "lib/math"
fn main():
    println(math::sqrt(144.0))
    println(math::comb(10,3))
    println(math::sin(math::pi()/2.0))
    let fraction,whole = math::modf(-3.5)
    let mantissa,exponent = math::frexp(12.0)
    println(fraction,whole,mantissa,exponent)
```

TJ does not have module-level immutable value declarations, so constants are zero-argument functions: `pi()`, `e()`, `tau()`, `inf()`, `nan()`. No global mutable state is required.

## API

All floating scalar arguments/returns are `float64` unless noted. `abs` takes an `int`; use `fabs` for floating values. `ceil`, `floor`, `trunc`, `round` return `int`, with nearest/ties-to-even for `round`. `frexp` returns `(float64,int)` and `modf` returns `(float64,float64)` in fraction/integer order. `ldexp(x,n)` takes an `int` exponent. `isclose(x,y,relative,absolute)` requires both tolerances explicitly.

| Group | Functions |
| --- | --- |
| Constants | pi, e, tau, inf, nan |
| Absolute, bounds, rounding | abs, fabs, min, max, clamp, ceil, floor, trunc, round, fmod, remainder, fma, modf |
| Roots, powers, logarithms | sqrt, cbrt, isqrt, pow, exp, exp2, expm1, log, log2, log10, log1p |
| Trigonometry and angles | sin, cos, tan, asin, acos, atan, atan2, sinh, cosh, tanh, asinh, acosh, atanh, hypot, degrees, radians, dist |
| Integers | factorial, gcd, lcm, comb, perm, isqrt, abs |
| Floating-point properties | isfinite, isnan, isinf, signbit, isclose, copysign, frexp, ldexp, nextafter, ulp |
| Arrays | fsum, prod, mean, dot, sumprod, dist (typed `[]float64`) |
| Special functions | gamma, lgamma, erf, erfc |

`math::MathError` is a payload enum with `Domain(message:string)` and `Overflow(message:string)`. Catch it with `catch err: math::MathError:`. Domain errors include negative square roots and nonpositive logarithm inputs. Integer overflow (including `abs(INT64_MIN)`, `factorial(21)`, out-of-range `ceil` and `lcm`) raises a typed error instead of wrapping; Python's arbitrary-precision integers are not replicated. `comb`/`perm` return zero for k>n and reject negative arguments. Float libm overflow from finite arguments is checked; underflow is permitted, NaNs and infinities follow the documented libm operation with explicitly checked domains. `min`/`max` use `fmin`/`fmax` semantics, not Python's order-sensitive NaN handling. `nextafter` advances one representable step. `fsum` uses bounded non-overlapping binary64 partials. `prod` uses ordinary binary64 multiplication; `dot` sums rounded binary64 products. `sumprod` and `mean` accumulate finite operands/products exactly using bounded integer limbs in TJ and round once to binary64 (ties to even). This preserves cancellation, subnormal contributions, and finite results after otherwise overflowing intermediate products. Nonfinite values follow the existing fsum/dot policy; final overflow raises MathError. `dist` uses iterative hypot. Checked `factorial`, `isqrt` and `abs` now run directly in TJ; the other integer primitives still use the C bridge. No fast-math flags are introduced. Array inputs must not be concurrently mutated without application synchronization.

## Qualification

`python3 tests/native_math_edges.py ./tjc ./tjc-stage2-rebuilt` uses exact rational reference values and signed-zero comparisons across three profiles, including seeded extreme-range finite cases.

`python3 tests/native_math.py ./tjc ./tjc-stage2-rebuilt` exercises all three optimization profiles, full/generational GC stress, a generated Python math oracle (8 ULP tolerance for tested float values; exact integer comparisons), the new precision fixture (overflowing intermediate mean and product residual cancellation), and the parallel math fixture. Python's available math functions determine the oracle count. Host libm implementation differences can be legitimate and must be investigated rather than silently widening tolerances.

Remaining: exhaustive special-value/ULP and portability qualification, optional exact bigint arithmetic, variadic math APIs, and direct scalar lowering/constant folding in future Phase 6 optimization. The native bridge is boxed today; it is not yet an LLVM intrinsic optimization pass.

## Random numbers (Phase 6 CFG / allocation preview)

```tj
import "lib/math"
fn main():
    println(math::random())
    println(math::randint(1,6))
    let rng = math::seededRandom(42)
    while true:
        println(math::nextRandomBelow(rng,100))
        break
```

`random()` returns a floating-point value in [0,1). `randomBelow(upper)`
returns an integer in [0,upper), with `1 <= upper <= 2^53`. `randint(low,high)`
uses an inclusive interval with at most 2^53 outcomes. Invalid bounds throw
`math::MathError.Domain`; rejection sampling avoids modulo bias. These three
functions obtain entropy from the operating system.

`seededRandom(seed)` creates an independent mutable generator using Park-Miller
48271; `nextRandomInt(rng)` returns its next state (1..2147483646),
`nextRandom(rng)` returns a float in [0,1), and `nextRandomBelow(rng,upper)`
returns an integer in [0,upper), with `1 <= upper <= 2147483646`. The same seed
and call sequence reproduce the same results in Stage 0 and native TJ.
Do not share a mutable generator between concurrent tasks without synchronization.
Seeded generators are not cryptographically secure; use `secureRandom` for
security-sensitive random bytes. See `examples/math_random_test.tj`.
