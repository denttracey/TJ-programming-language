#!/usr/bin/env python3
"""Both compiler drivers must publish complete artifacts or preserve prior data."""
import os, pathlib, subprocess, sys, tempfile
root=pathlib.Path(__file__).resolve().parents[1]
base={k:v for k,v in os.environ.items() if not k.startswith('TJ_')}
base.update(TJ_BUILD_SCRIPTS_ROOT=str(root),TJ_PATH=str(root),TJ_CACHE_DIR=os.environ.get('TJ_CACHE_DIR',str(root/'verification/r24-cache')))
with tempfile.TemporaryDirectory() as t:
    d=pathlib.Path(t).resolve();src=d/'hello.tj';src.write_text('fn main():\n    println("artifact PASS")\n')
    bad=d/'bad.tj';bad.write_text('fn main():\n    nonsenseUndefined()\n')
    for role,c in enumerate(sys.argv[1:]):
        c=str(pathlib.Path(c).resolve()); env=dict(base)
        def run(command,s,o,success,**extra):
            p=subprocess.run([c,command,str(s),'-O0','-o',str(o)],cwd=d,env=dict(env,**extra),capture_output=True,text=True,timeout=180)
            assert (p.returncode==0)==success,(role,command,success,p.stdout,p.stderr)
        for command in ['emit-ir','build']:
            for stream in (['0','1'] if role and command=='emit-ir' else ['1']):
                cfg=dict(TJ_COMPILER_STREAM_IR=stream)
                victim=d/'victim'; victim.write_bytes(b'untouched')
                out=d/'out';out.symlink_to(victim)
                run(command,src,out,False,**cfg);assert out.is_symlink() and victim.read_bytes()==b'untouched'
                out.unlink();os.link(victim,out)
                run(command,src,out,True,**cfg);assert victim.read_bytes()==b'untouched' and not os.path.samefile(victim,out)
                if command=='build': assert subprocess.check_output([str(out)],text=True).strip()=='artifact PASS'
                else: assert b'define ' in out.read_bytes()
                previous=out.read_bytes();run(command,bad,out,False,**cfg);assert out.read_bytes()==previous
                out.unlink();out.mkdir();run(command,src,out,False,**cfg);assert out.is_dir();out.rmdir()
                fifo=d/'fifo';os.mkfifo(fifo);run(command,src,fifo,False,**cfg);assert fifo.exists();fifo.unlink()
                assert not list(d.glob('.tj-artifact-*')) and not list(d.glob('*.tmp.*'))
                print(f'Stage {role*2}: {command} stream={stream} symlink/hardlink/rollback/directory/FIFO PASS',flush=True)
        internal=d/'internal.tj';internal.write_text('fn main():\n    println(compilerPublishArtifact("a","b",false))\n')
        p=subprocess.run([c,'check',str(internal)],env=env,capture_output=True,text=True,timeout=30);assert p.returncode!=0 and 'compiler-internal' in p.stdout+p.stderr
print('R24 artifact transactions: PASS')
