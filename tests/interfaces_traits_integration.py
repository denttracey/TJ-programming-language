"""Native compiler contract/trait regression tests, including GC stress."""
import os, pathlib, subprocess, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[1]
CASES = {
    'missing': '''interface I:\n    fn f(self) -> int\nclass C implements I:\n    fn g(self) -> int:\n        return 1\nfn main():\n    println(1)\n''',
    'signature': '''interface I:\n    fn f(self, x: int) -> int\nclass C implements I:\n    fn f(self, x: string) -> int:\n        return 1\nfn main():\n    println(1)\n''',
    'conflict': '''trait A:\n    fn f(self) -> int:\n        return 1\ntrait B:\n    fn f(self) -> int:\n        return 2\nclass C with A, B:\n    fn g(self) -> int:\n        return 1\nfn main():\n    println(1)\n''',
    'unknown': '''class C implements Missing:\n    fn f(self) -> int:\n        return 1\nfn main():\n    println(1)\n''',
    'instantiate': '''interface I:\n    fn f(self) -> int\nfn main():\n    let x = I()\n    println(x)\n''',
}
for arg in sys.argv[1:]:
    compiler = str(pathlib.Path(arg).resolve())
    env = dict(os.environ, TJ_PATH=str(ROOT), TJ_RUNTIME=str(ROOT/'runtime/tj_runtime.c'))
    with tempfile.TemporaryDirectory(prefix='tj-contract-') as tmp:
        target = pathlib.Path(tmp)/'program'
        subprocess.run([compiler,'build',str(ROOT/'examples/interfaces_traits_test.tj'),'-o',str(target)], cwd=ROOT, env=env, check=True, timeout=120)
        result = subprocess.run([str(target)], env=dict(env, TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='1'), capture_output=True,text=True,check=True, timeout=30)
        assert result.stdout.strip()=='hi REX! hi cat NAME 3 5 12',result
        for name, src in CASES.items():
            path = pathlib.Path(tmp)/(name+'.tj'); path.write_text(src)
            result = subprocess.run([compiler,'build',str(path),'-o',str(target)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=120)
            assert result.returncode != 0, (name, result)
            acceptable = any(s in (result.stderr+result.stdout).lower() for s in ('does not satisfy','trait conflict','unknown interface','cannot instantiate','cannot construct','interface is not','not a concrete'))
            if name == 'instantiate':
                acceptable = acceptable or 'type error: cannot call non-class type I' in result.stderr.splitlines()
            assert acceptable, (name,result)
        print(f'{compiler}: interface dispatch, trait composition, forced GC and {len(CASES)} negative cases: PASS',flush=True)
