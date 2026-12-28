#!/usr/bin/env python3
"""Edge cases for postfix `?` propagation (complements native_cde_language.py).

The parser now lowers a propagation AST statement in its enclosing lexical block.
Check single evaluation, cleanup, typed bindings, and large statement counts.
Direct free-function return signatures are resolved within a module; other
operand forms still have documented limitations (recorded as probes).

Case kinds
  run     build at -O0/-O3/-Os, run under full and generational GC stress, exact stdout
  ok      `check` must accept
  reject  `check` must cleanly reject (exit 1, diagnostic, no panic/signal/hang);
          optional `expect` substring (case-insensitive)
  probe   either outcome is fine but must not crash; outcome + first diagnostic line are
          recorded in a golden file so behaviour changes are visible
All kinds must get the same verdict from every compiler passed on the command line.

Expected stdout and the `expect` strings are predictions from reading the sources; a
failure may be a real bug or a wrong prediction. Review before trusting either way.

  python3 tests/native_propagation_edges.py --record ./tjc ./tjc-stage2-rebuilt
  python3 tests/native_propagation_edges.py ./tjc ./tjc-stage2-rebuilt
"""
import argparse, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from compiler_test_role import is_selfhost

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / 'tests' / 'golden' / 'propagation_edges.json'
ENV = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV['TJ_PATH'] = str(ROOT)
ENV.update(TJ_COMPILER_WORKERS='auto', TJ_GC_MODE='generational', TJ_GC_NURSERY_BYTES='33554432')
CRASH = re.compile(r'panic:|goroutine \d|runtime error|segmentation|sigsegv|traceback|stack overflow|fatal error|assertion', re.I)

PARSE = '''fn parse(s: string) -> Result[int,string]:
    if s == "bad":
        return Result[int,string].Err("bad value")
    return Result[int,string].Ok(toInt(s))
'''
SHOW = '''fn show(r: Result[int,string]):
    match r:
        Result[int,string].Ok(v):
            println("ok", v)
        Err(e):
            println("err", e)
fn showS(r: Result[string,string]):
    match r:
        Result[string,string].Ok(v):
            println("ok", v)
        Err(e):
            println("err", e)
fn showB(r: Result[bool,string]):
    match r:
        Result[bool,string].Ok(v):
            println("ok", v)
        Err(e):
            println("err", e)
'''
BASE = PARSE + SHOW
ONE = 'fn one() -> Result[int,string]:\n    return Result[int,string].Ok(1)\n'

def case(name, kind, files, expect=None, out=None):
    if isinstance(files, str):
        files = {'main.tj': files}
    return dict(name=name, kind=kind, files=files, expect=expect, out=out)

def many(n):
    body = ''.join('    let v%d = one()?\n' % i for i in range(n))
    return ONE + 'fn many() -> Result[int,string]:\n' + body + '    return Result[int,string].Ok(v%d)\nfn main():\n    println(1)\n' % (n - 1)

def spread(functions):
    text = ONE
    for i in range(functions):
        text += 'fn f%d() -> Result[int,string]:\n    let a = one()?\n    let b = one()?\n    return Result[int,string].Ok(a+b)\n' % i
    return text + 'fn main():\n    println(1)\n'

CASES = [
 # ---------------- run: differing success types, same module (the code comment says supported) -------------
 case('mixed_success_same_module', 'run', BASE + '''fn describe(s: string) -> Result[string,string]:
    let n = parse(s)?
    return Result[string,string].Ok("n=" + toString(n + 1))
fn main():
    showS(describe("4"))
    showS(describe("bad"))
''', out='ok n=5\nerr bad value\n'),
 case('mixed_success_chain_of_three', 'run', BASE + '''fn label(n: int) -> Result[string,string]:
    if n > 100:
        return Result[string,string].Err("too big")
    return Result[string,string].Ok("n" + toString(n))
fn isLong(s: string) -> Result[bool,string]:
    let n = parse(s)?
    let text = label(n)?
    return Result[bool,string].Ok(len(text) > 2)
fn main():
    showB(isLong("50"))
    showB(isLong("5"))
    showB(isLong("500"))
    showB(isLong("bad"))
''', out='ok true\nok false\nerr too big\nerr bad value\n'),
 case('option_mixed_success', 'run', '''fn find(flag: bool) -> Option[int]:
    if flag:
        return Option[int].Some(5)
    return Option[int].None
fn name(flag: bool) -> Option[string]:
    let n = find(flag)?
    return Option[string].Some("v" + toString(n))
fn main():
    match name(true):
        Option[string].Some(v):
            println(v)
        None:
            println("none")
    match name(false):
        Option[string].Some(v):
            println(v)
        None:
            println("none")
''', out='v5\nnone\n'),
 # ---------------- run: control-flow placement ---------------------------------------------------------------
 case('question_in_while_with_break_continue', 'run', BASE + '''fn sum(items: []string) -> Result[int,string]:
    var total = 0
    var i = 0
    while i < len(items):
        let n = parse(items[i])?
        i += 1
        if n == 0:
            continue
        if n > 100:
            break
        total += n
    return Result[int,string].Ok(total)
fn main():
    show(sum([]string{"1","0","5"}))
    show(sum([]string{"1","bad","5"}))
    show(sum([]string{"1","200","5"}))
''', out='ok 6\nerr bad value\nok 1\n'),
 case('question_in_for_each', 'run', BASE + '''fn sumEach(items: []string) -> Result[int,string]:
    var total = 0
    for item in items:
        let n = parse(item)?
        total += n
    return Result[int,string].Ok(total)
fn main():
    show(sumEach([]string{"2","3"}))
    show(sumEach([]string{"2","bad"}))
''', out='ok 5\nerr bad value\n'),
 case('sibling_scopes_reuse_name', 'run', BASE + '''fn pick(flag: bool) -> Result[int,string]:
    if flag:
        let v = parse("1")?
        println("then", v)
    else:
        let v = parse("2")?
        println("else", v)
    return Result[int,string].Ok(0)
fn main():
    show(pick(true))
    show(pick(false))
''', out='then 1\nok 0\nelse 2\nok 0\n'),
 case('question_inside_match_arm', 'run', BASE + '''fn viaMatch(o: Option[int]) -> Result[int,string]:
    match o:
        Option[int].Some(v):
            let n = parse(toString(v))?
            return Result[int,string].Ok(n * 2)
        None:
            return Result[int,string].Err("none")
fn main():
    show(viaMatch(Option[int].Some(21)))
    show(viaMatch(Option[int].None))
''', out='ok 42\nerr none\n'),
 case('finally_runs_once_on_each_path', 'run', BASE + '''fn guarded(s: string) -> Result[string,string]:
    try:
        let n = parse(s)?
        println("parsed", n)
        return Result[string,string].Ok(toString(n))
    finally:
        println("cleanup")
fn main():
    showS(guarded("3"))
    showS(guarded("bad"))
''', out='parsed 3\ncleanup\nok 3\ncleanup\nerr bad value\n'),
 case('struct_error_payload_survives_gc', 'run', '''struct Fail:
    message: string
    trail: []string
fn risky(n: int) -> Result[int,Fail]:
    if n < 0:
        return Result[int,Fail].Err(Fail{message:"negative",trail:[]string{"risky","caller"}})
    return Result[int,Fail].Ok(n)
fn relay(n: int) -> Result[string,Fail]:
    let v = risky(n)?
    return Result[string,Fail].Ok("v" + toString(v))
fn main():
    match relay(-1):
        Result[string,Fail].Ok(v):
            println(v)
        Err(f):
            println(f.message, len(f.trail), f.trail[1])
    match relay(7):
        Result[string,Fail].Ok(v):
            println(v)
        Err(f):
            println(f.message)
''', out='negative 2 caller\nv7\n'),
 # ---------------- run: operands the callee map cannot resolve but whose type equals the return type --------
 case('namespaced_callee_same_type', 'run',
      {'util.tj': 'namespace util\n' + PARSE,
       'main.tj': 'import "util"\n' + SHOW + '''fn viaNs(s: string) -> Result[int,string]:
    let n = util::parse(s)?
    return Result[int,string].Ok(n + 1)
fn main():
    show(viaNs("7"))
    show(viaNs("bad"))
'''}, out='ok 8\nerr bad value\n'),
 case('method_callee_same_type', 'run', SHOW + '''class Source:
    base: int
    fn init(self, base: int):
        self.base = base
    fn read(self, s: string) -> Result[int,string]:
        if s == "bad":
            return Result[int,string].Err("bad value")
        return Result[int,string].Ok(toInt(s) + self.base)
fn viaMethod(src: Source, s: string) -> Result[int,string]:
    let n = src.read(s)?
    return Result[int,string].Ok(n * 2)
fn main():
    let src = Source(10)
    show(viaMethod(src, "1"))
    show(viaMethod(src, "bad"))
''', out='ok 22\nerr bad value\n'),
 # ---------------- ok: boundary of the 64-statement limit ---------------------------------------------------
 case('limit_64_in_one_function', 'ok', many(64)),
 # ---------------- reject: documented diagnostics -------------------------------------------------------------
 case('limit_65_in_one_function', 'ok', many(65)),
 case('limit_256_in_one_function', 'ok', many(256)),
 case('option_operand_in_result_function', 'reject',
      'fn o() -> Option[int]:\n    return Option[int].Some(1)\nfn f() -> Result[int,string]:\n    let x = o()?\n    return Result[int,string].Ok(x)\nfn main():\n    println(1)\n',
      expect='matching Result or Option kinds'),
 case('result_operand_in_option_function', 'reject',
      PARSE + 'fn f() -> Option[int]:\n    let x = parse("1")?\n    return Option[int].Some(x)\nfn main():\n    println(1)\n',
      expect='matching Result or Option kinds'),
 case('error_type_mismatch', 'reject',
      'fn g() -> Result[int,int]:\n    return Result[int,int].Ok(1)\nfn f() -> Result[int,string]:\n    let x = g()?\n    return Result[int,string].Ok(x)\nfn main():\n    println(1)\n',
      expect='matching error types'),
 case('bare_statement_form', 'reject',
      PARSE + 'fn f() -> Result[int,string]:\n    parse("1")?\n    return Result[int,string].Ok(0)\nfn main():\n    println(1)\n',
      expect='postfix ? requires'),
 case('typed_binding_form', 'reject',   # ergonomic gap: `let x: int = e?` is not accepted
      PARSE + 'fn f() -> Result[int,string]:\n    let x: int = parse("1")?\n    return Result[int,string].Ok(x)\nfn main():\n    println(1)\n',
      expect='postfix ? requires'),
 case('tuple_destructuring_form', 'reject',
      'fn pair() -> Result[int,string]:\n    return Result[int,string].Ok(1)\nfn f() -> Result[int,string]:\n    let a, b = pair()?\n    return Result[int,string].Ok(a)\nfn main():\n    println(1)\n',
      expect='postfix ? requires'),
 case('non_result_operand', 'reject',
      'fn plain() -> int:\n    return 1\nfn f() -> Result[int,string]:\n    let x = plain()?\n    return Result[int,string].Ok(x)\nfn main():\n    println(1)\n'),
 case('question_inside_call_arguments', 'reject',
      BASE + 'fn f() -> Result[int,string]:\n    println(parse("1")?)\n    return Result[int,string].Ok(0)\nfn main():\n    println(1)\n'),
 case('question_then_operator', 'reject',
      BASE + 'fn f() -> Result[int,string]:\n    let x = parse("1")? + 1\n    return Result[int,string].Ok(x)\nfn main():\n    println(1)\n'),
 case('double_question', 'reject',
      BASE + 'fn f() -> Result[int,string]:\n    let x = parse("1")??\n    return Result[int,string].Ok(x)\nfn main():\n    println(1)\n'),
 # ---------------- probes: operand types the per-module callee map cannot resolve ------------------------------
 # Desired behaviour: accept when the operand type is determinable. Today the pass assumes
 # operand type == enclosing return type, so a differing success type should be rejected with a
 # diagnostic that mentions generated names. These record what actually happens.
 case('cross_module_callee_mixed_success', 'probe',
      {'helper.tj': PARSE,
       'main.tj': 'import "helper"\n' + SHOW + '''fn describe(s: string) -> Result[string,string]:
    let n = parse(s)?
    return Result[string,string].Ok(toString(n))
fn main():
    showS(describe("4"))
'''}),
 case('namespaced_callee_mixed_success', 'probe',
      {'util.tj': 'namespace util\n' + PARSE,
       'main.tj': 'import "util"\n' + SHOW + '''fn describe(s: string) -> Result[string,string]:
    let n = util::parse(s)?
    return Result[string,string].Ok(toString(n))
fn main():
    showS(describe("4"))
'''}),
 case('method_callee_mixed_success', 'probe', SHOW + '''class Source:
    base: int
    fn init(self, base: int):
        self.base = base
    fn read(self, s: string) -> Result[int,string]:
        return Result[int,string].Ok(toInt(s) + self.base)
fn describe(src: Source, s: string) -> Result[string,string]:
    let n = src.read(s)?
    return Result[string,string].Ok(toString(n))
fn main():
    showS(describe(Source(1), "4"))
'''),
 case('callable_operand_mixed_success', 'probe', BASE + '''fn describe(reader: Callable[string,Result[int,string]], s: string) -> Result[string,string]:
    let n = reader.call(s)?
    return Result[string,string].Ok(toString(n))
fn main():
    showS(describe(fnref[string,Result[int,string]](parse), "4"))
'''),
 case('generic_parameter_operand_mixed', 'probe', BASE + '''fn convert[T](value: Result[T,string]) -> Result[string,string]:
    let item = value?
    return Result[string,string].Ok("converted")
fn main():
    showS(convert[int](Result[int,string].Ok(1)))
'''),
 case('parenthesised_operand', 'probe', BASE + '''fn f(s: string) -> Result[int,string]:
    let x = (parse(s))?
    return Result[int,string].Ok(x)
fn main():
    show(f("4"))
'''),
 case('question_inside_finally', 'probe', BASE + '''fn f(s: string) -> Result[int,string]:
    try:
        println("body")
    finally:
        let x = parse(s)?
        println(x)
    return Result[int,string].Ok(0)
fn main():
    show(f("4"))
'''),
 case('question_inside_statement_lambda', 'probe', BASE + '''fn main():
    let f = lambda[Result[int,string]]():
        let n = parse("1")?
        return Result[int,string].Ok(n)
    show(f.call())
'''),
 case('user_name_collides_with_generated', 'probe', BASE + '''fn f(s: string) -> Result[int,string]:
    let __tj_local_prop_error_1 = 5
    let x = parse(s)?
    return Result[int,string].Ok(x + __tj_local_prop_error_1)
fn main():
    show(f("4"))
'''),
 # ---------------- probe: the limit is per module file, not per function -------------------------------------
 case('limit_spread_across_functions', 'probe', spread(35)),
 case('limit_per_file_is_not_per_program', 'probe',
      {'a.tj': spread(20).replace('fn main():\n    println(1)\n', ''),
       'main.tj': 'import "a"\n' + spread(20).replace('fn one()', 'fn oneB()').replace('one()?', 'oneB()?').replace('fn f', 'fn g')}),
]
assert len({c['name'] for c in CASES}) == len(CASES), 'duplicate case names'

def clean_text(r, tmp):
    text = (r.stderr + r.stdout).decode('utf-8', 'replace')
    return text.replace(str(tmp.resolve()), '<tmp>').replace(str(tmp), '<tmp>')

def normalize_diagnostic(line):
    # Stage 0 may attach the source filename to a lexer diagnostic. The
    # temporary source prefix is incidental; retain location and error text.
    return re.sub(r'^<tmp>/[^\n]+?\.tj: (?=TJ:\d+:\d+: )', '', line)

def write_files(tmp, files):
    for name, text in files.items():
        (tmp / name).write_text(text)
    return tmp / ('main.tj' if 'main.tj' in files else next(iter(files)))

def check_case(compiler, c):
    with tempfile.TemporaryDirectory(prefix='tj-prop-') as t:
        tmp = Path(t)
        entry = write_files(tmp, c['files'])
        try:
            r = subprocess.run([compiler, 'check', str(entry)], env=ENV, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        except subprocess.TimeoutExpired:
            return 'crash', 'timeout after 60s'
        text = clean_text(r, tmp)
        lines = [l for l in text.splitlines() if l.strip()]
        first = normalize_diagnostic(lines[0]) if lines else ''
        first = re.sub(r'(__tj_local_[A-Za-z_]+_)\d+\b', r'\1<N>', first)
        if r.returncode == 0:
            return 'accept', first
        if r.returncode < 0 or CRASH.search(text):
            return 'crash', 'rc=%s: %s' % (r.returncode, first)
        if r.returncode != 1:
            return 'crash', 'unexpected exit status %s: %s' % (r.returncode, first)
        if not first:
            return 'crash', 'rejected with no diagnostic'
        return 'reject', first

def run_case(compiler, c):
    """Return (verdict, message): build+run matrix; verdict 'accept' only if every run matches."""
    with tempfile.TemporaryDirectory(prefix='tj-prop-run-') as t:
        tmp = Path(t)
        entry = write_files(tmp, c['files'])
        exe = tmp / 'program'
        for profile in ('-O0', '-O3', '-Os'):
            try:
                b = subprocess.run([compiler, 'build', str(entry), profile, '-o', str(exe)], env=ENV, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
            except subprocess.TimeoutExpired:
                return 'crash', '%s build timeout' % profile
            if b.returncode != 0:
                text = clean_text(b, tmp)
                if b.returncode < 0 or CRASH.search(text):
                    return 'crash', '%s build crashed: %s' % (profile, text.strip()[:200])
                return 'reject', '%s build rejected: %s' % (profile, (text.strip().splitlines() or [''])[0])
            for gc in ('full', 'generational'):
                try:
                    r = subprocess.run([str(exe)], env=dict(ENV, TJ_GC_MODE=gc, TJ_GC_STRESS_EVERY='1'), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
                except subprocess.TimeoutExpired:
                    return 'crash', '%s/%s run timeout' % (profile, gc)
                if r.returncode != 0 or r.stdout != c['out'].encode():
                    return 'crash', '%s/%s rc=%s stdout=%r stderr=%r' % (profile, gc, r.returncode, r.stdout[:120], r.stderr[:120])
        return 'accept', ''

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('compilers', nargs='*', default=['./tjc', './tjc-stage2-rebuilt'])
    ap.add_argument('--record', action='store_true', help='write the golden file instead of comparing')
    ap.add_argument('--only', help='regex selecting case names')
    args = ap.parse_args()
    golden = json.loads(GOLDEN.read_text()) if GOLDEN.exists() and not args.record else {}
    cases = [c for c in CASES if not args.only or re.search(args.only, c['name'])]
    failures, verdicts, recorded, unrecorded = [], {}, {}, 0
    keys = set()
    compilers = []
    for comp in args.compilers:
        comp = str(Path(comp).resolve(strict=True))
        name = Path(comp).name
        # Keep canonical golden-file keys regardless of executable name.
        key = "selfhost" if is_selfhost(comp, ENV) else "tjc"
        if key in keys:
            ap.error("compiler roles must be distinct (use one Stage 0 and one self-hosted compiler per invocation)")
        keys.add(key)
        compilers.append((comp, name, key))
    for comp, name, key in compilers:
        for c in cases:
            verdict, msg = run_case(comp, c) if c['kind'] == 'run' else check_case(comp, c)
            verdicts.setdefault(c['name'], {})[key] = verdict
            recorded.setdefault(c['name'], {})[key] = {'verdict': verdict, 'message': msg}
            print(f'{name}: {c["name"]}: {verdict} {msg}', flush=True)
            tag = '%s:%s' % (key, c['name'])
            kind = c['kind']
            if verdict == 'crash':
                failures.append('%s: crash or wrong output: %s' % (tag, msg))
            elif kind in ('run', 'ok') and verdict != 'accept':
                failures.append('%s: expected accept, got %s: %s' % (tag, verdict, msg))
            elif kind == 'reject' and verdict != 'reject':
                failures.append('%s: expected clean rejection, got %s' % (tag, verdict))
            elif kind == 'reject' and c['expect'] and c['expect'].lower() not in msg.lower():
                failures.append('%s: diagnostic %r lacks %r' % (tag, msg, c['expect']))
            if not args.record and kind in ('reject', 'probe'):
                old = golden.get(c['name'], {}).get(key)
                if old is not None:
                    old = dict(old, message=normalize_diagnostic(old['message']))
                if old is None:
                    unrecorded += 1
                elif old != recorded[c['name']][key]:
                    failures.append('%s: outcome changed from %s to %s (rerun with --record if intentional)' % (tag, old, recorded[c['name']][key]))
        print('%s: %d cases run' % (key, len(cases)), flush=True)
    for name, per in verdicts.items():
        if len(set(per.values())) > 1:
            failures.append('parity: %s: compilers disagree %s' % (name, per))
    if args.record and not failures:
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        merged = json.loads(GOLDEN.read_text()) if GOLDEN.exists() else {}
        for name, entries in recorded.items():
            merged.setdefault(name, {}).update(entries)
        GOLDEN.write_text(json.dumps(merged, indent=1, sort_keys=True) + '\n')
        print('recorded %s; review it before committing' % GOLDEN)
    if unrecorded:
        failures.append('%d outcomes have no golden entry (review before recording)' % unrecorded)
    probes = [(n, per) for n, per in recorded.items() if any(c['name'] == n and c['kind'] == 'probe' for c in cases)]
    for n, per in probes:
        print('probe %-40s %s' % (n, ', '.join('%s=%s' % (k, v['verdict']) for k, v in per.items())))
    if failures:
        print('\n'.join(failures), file=sys.stderr)
        sys.exit(1)
    print('propagation edges: %d cases x %d compilers PASS' % (len(cases), len(args.compilers)))

if __name__ == '__main__':
    main()
