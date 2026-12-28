#!/usr/bin/env python3
"""Compiler installation trust boundary: never execute project-local build assets."""
import os, pathlib, shutil, subprocess, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[1]
if len(sys.argv) != 3:
    raise SystemExit('usage: native_r231_install_security.py stage0 stage2')
compilers = [pathlib.Path(x).resolve(strict=True) for x in sys.argv[1:]]
base = {k:v for k,v in os.environ.items() if not k.startswith('TJ_')}
base.update(TJ_CACHE_DIR=os.environ.get('TJ_CACHE_DIR',str(ROOT/'verification/r231-test-cache')))
with tempfile.TemporaryDirectory(prefix='tj-install-security-') as td:
    work = pathlib.Path(td).resolve()
    project = work/'project'; project.mkdir()
    bare = work/'bare'; bare.mkdir()
    install = work/'install'; install.mkdir()
    temp_root=work/"private-tmp"; temp_root.mkdir(mode=0o700)
    base["TMPDIR"]=str(temp_root)
    src = project/'hello.tj'; src.write_text('fn main():\n    println("installation security PASS")\n')
    marker = project/'untrusted-marker'
    trusted_marker = project/'trusted-marker'
    trap_script = project/'dist/scripts/link-native.sh'; trap_script.parent.mkdir(parents=True)
    trap_script.write_text('#!/bin/sh\nprintf untrusted > untrusted-marker\nexit 77\n')
    trap_runtime = project/'runtime/tj_runtime.c'; trap_runtime.parent.mkdir()
    trap_runtime.write_text('#error project runtime must never be compiled\n')
    # Trusted stand-in only observes invocation; it deliberately never builds.
    good = install/'dist/scripts/link-native.sh'; good.parent.mkdir(parents=True)
    good.write_text('#!/bin/sh\nprintf trusted > trusted-marker\nexit 73\n')
    (install/'runtime').mkdir()
    shutil.copyfile(ROOT/'runtime/tj_runtime.c',install/'runtime/tj_runtime.c')
    def invoke(binary, overrides, *, alias=None, success=False, trusted=False, label=''):
        marker.unlink(missing_ok=True); trusted_marker.unlink(missing_ok=True)
        output=project/'result'; output.unlink(missing_ok=True)
        intermediate=project/'result.ll'; intermediate.write_text('keep existing IR file')
        env=dict(base, **overrides)
        result=subprocess.run([alias or str(binary),'build',str(src),'-O0','-o',str(output)],executable=str(binary),cwd=project,env=env,capture_output=True,text=True,timeout=180)
        assert not marker.exists(), (label,'untrusted script executed',result.stdout,result.stderr)
        assert trusted_marker.exists()==trusted, (label,'unexpected trusted sentinel',result.stdout,result.stderr)
        assert (result.returncode==0)==success,(label,result.returncode,result.stdout,result.stderr)
        if success:
            assert subprocess.check_output([str(output)],text=True,timeout=30).strip()=='installation security PASS'
        else:
            assert not output.exists(), (label,'failed build produced output')
        assert intermediate.read_text()=='keep existing IR file',(label,'clobbered existing intermediate')
        assert not list(temp_root.glob('tj-build.*')) and not list(temp_root.glob('tj-run-*')),(label,'private workspace leaked')
        print(f'{binary.name}: {label}: PASS',flush=True)
        return result
    for stage,original in enumerate(compilers):
        binary=bare/f'tjc-stage{stage*2}'; shutil.copy2(original,binary)
        # A same-named cwd file must not be mistaken for the running executable.
        (project/binary.name).write_text('not the running executable')
        missing=dict(TJ_NATIVE_LTO='1')
        if stage==1: missing['TJ_RUNTIME']=str(ROOT/'runtime/tj_runtime.c')
        invoke(binary,missing,label='no cwd script fallback')
        invoke(binary,dict(missing,TJ_BUILD_SCRIPTS_ROOT='.'),label='relative installation root rejected')
        invoke(binary,dict(missing,TJ_PATH=str(project)),label='source search path is not installation authority')
        invoke(binary,missing,alias=binary.name,label='spoofed argv0 cannot select cwd')
        invoke(binary,dict(missing,TJ_BUILD_SCRIPTS_ROOT=str(install)),trusted=True,label='explicit absolute root selected')
        adjacent=install/binary.name
        shutil.copy2(original,adjacent)
        invoke(adjacent,dict(missing,TJ_BUILD_SCRIPTS_ROOT=str(project)),trusted=True,label='installed script precedes explicit fallback')
        # A symlink under an otherwise valid root must not redirect a linker asset.
        good.unlink(); good.symlink_to(trap_script)
        invoke(binary,dict(missing,TJ_BUILD_SCRIPTS_ROOT=str(install)),label='redirected script rejected')
        good.unlink(); good.write_text('#!/bin/sh\nprintf trusted > trusted-marker\nexit 73\n')
        good.chmod(0o666)
        invoke(binary,dict(missing,TJ_BUILD_SCRIPTS_ROOT=str(install)),label='writable installation asset rejected')
        good.chmod(0o644)
        good.parent.chmod(0o777)
        invoke(binary,dict(missing,TJ_BUILD_SCRIPTS_ROOT=str(install)),label='writable installation directory rejected')
        good.parent.chmod(0o755)
        install.chmod(0o777)
        invoke(binary,dict(missing,TJ_BUILD_SCRIPTS_ROOT=str(install)),label='writable installation root rejected')
        install.chmod(0o755)
        invoke(binary,dict(missing,TJ_BUILD_SCRIPTS_ROOT=str(install),PATH='.:'+base['PATH']),label='relative PATH rejected')
        invoke(binary,dict(missing,TJ_BUILD_SCRIPTS_ROOT=str(install),PATH=base['PATH']+':'),label='empty PATH entry rejected')
        invoke(binary,dict(missing,TJ_BUILD_SCRIPTS_ROOT=str(install),TJ_CACHE_DIR='project-cache'),label='relative cache rejected')
        if stage==1:
            invoke(binary,{},label='no cwd runtime fallback')
            invoke(binary,dict(TJ_RUNTIME='runtime/tj_runtime.c',TJ_BUILD_SCRIPTS_ROOT=str(install)),label='relative runtime override rejected')
            rt=install/'runtime/tj_runtime.c'; rt.unlink(); rt.symlink_to(trap_runtime)
            invoke(binary,dict(TJ_BUILD_SCRIPTS_ROOT=str(install)),label='redirected runtime rejected')
            rt.unlink(); shutil.copyfile(ROOT/'runtime/tj_runtime.c',rt)
        invoke(binary,dict(TJ_BUILD_SCRIPTS_ROOT=str(ROOT)),success=True,label='real installation builds from untrusted cwd')
        invoke(original,{},alias=binary.name,success=True,label='adjacent installation resolved despite spoofed argv0')
        # Run must neither replace nor unlink files with the old predictable names.
        run_file=pathlib.Path(str(src)+'.tj-run'); run_file.write_text('keep existing executable')
        run_ir=pathlib.Path(str(run_file)+'.ll'); run_ir.symlink_to(project/'result.ll')
        result=subprocess.run([str(binary),'run',str(src)],cwd=project,env=dict(base,TJ_BUILD_SCRIPTS_ROOT=str(ROOT)),capture_output=True,text=True,timeout=180)
        assert result.returncode==0 and 'installation security PASS' in result.stdout,(result.returncode,result.stderr)
        assert run_file.read_text()=='keep existing executable' and run_ir.is_symlink() and run_ir.read_text()=='keep existing IR file'
        assert not list(temp_root.glob('tj-build.*')) and not list(temp_root.glob('tj-run-*'))
        run_file.unlink();run_ir.unlink()
        print(f'{binary.name}: private run workspace preserves project files: PASS',flush=True)
        # No compiler-internal filesystem primitive may be used by application code.
        internal=project/'internal.tj';internal.write_text('fn main():\n    println(compilerBuildTempDir())\n')
        r=subprocess.run([str(binary),'check',str(internal)],cwd=project,env=base,capture_output=True,text=True,timeout=30)
        assert r.returncode!=0 and 'compiler-internal' in r.stdout+r.stderr,(r.returncode,r.stdout,r.stderr)
        print(f'{binary.name}: private workspace builtin restricted: PASS',flush=True)
        # Exercise the real GUI link path, not only the forced LTO branch.
        gui_src=ROOT/'examples/native_gui_events.tj'; gui_out=project/'gui'
        for trusted in (False,True):
            marker.unlink(missing_ok=True); gui_out.unlink(missing_ok=True)
            env=dict(base,TJ_PATH=str(ROOT))
            if trusted: env['TJ_BUILD_SCRIPTS_ROOT']=str(ROOT)
            r=subprocess.run([str(binary),'build',str(gui_src),'-O0','-o',str(gui_out)],cwd=project,env=env,capture_output=True,text=True,timeout=180)
            assert not marker.exists() and (r.returncode==0)==trusted,(trusted,r.returncode,r.stdout,r.stderr)
            assert gui_out.exists()==trusted
            print(f'{binary.name}: GUI linker {"trusted installation" if trusted else "missing installation rejected"}: PASS',flush=True)
            if trusted and sys.platform.startswith('linux') and shutil.which('xvfb-run'):
                driver=work/'events-driver'
                if not driver.exists():
                    subprocess.run(['clang',str(ROOT/'tests/native_gui_x11_events.c'),'-lX11','-o',str(driver)],check=True,timeout=60)
                r=subprocess.run(['xvfb-run','-a','-s','-screen 0 640x480x24 -noreset',sys.executable,str(ROOT/'tests/native_gui.py'),'--x11-events',str(gui_out),str(driver)],env=env,capture_output=True,text=True,timeout=60)
                assert r.returncode==0 and 'Native GUI events: PASS' in r.stdout,(r.stdout,r.stderr)
                print(r.stdout,end='',flush=True)
                print(f'{binary.name}: automated GUI interaction from untrusted cwd: PASS',flush=True)
        gui_out.unlink(missing_ok=True)

print('R23.1 compiler installation security: PASS')
