# Postfix propagation edge tests

The contributed `tests/native_propagation_edges.py` is an optional regression/probe suite complementing the existing C–E and A–F tests. It covers 34 cases (11 executable cases, 1 check-only positive, 11 required rejections, 11 probes). Each executable fixture is built with -O0/-O3/-Os and executed under full and generational GC stress. All supplied compilers must agree on each verdict. The checked-in diagnostic baseline is from the current Stage 0 and rebuilt Stage 1 frontend sources; the self-hosted label is shared with Stage 2, not proof of Stage 2 bootstrap.

```sh
python3 tests/native_propagation_edges.py ./tjc ./tjc-stage2-rebuilt
```

The harness now uses automatic compiler workers and generational GC for builds, normalizes temporary paths and generated numeric identifier suffixes, and does not overwrite golden entries on a failing run. Compiler paths are resolved before execution. One self-hosted generation can be supplied per run. `--only` selects by regex. Use `--record` only after reviewing intentional behavior changes; missing golden entries are reported. Do not blindly refresh diagnostics to hide regressions.

Known limits retained: a 64-statement per-module limit; only supported postfix binding syntax; same-module direct free-call mixed success type resolution; no general mixed-type method, callable, generic-parameter, imported or namespaced operand resolution; no propagation in statement lambdas. Accepted check-only probes (including propagation inside finally) do not establish execution correctness. No propagation implementation changes were made during this library revision. Future compiler work should use typed operand analysis and preserve lexical/cleanup behavior.
