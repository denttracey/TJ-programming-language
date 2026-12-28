#!/usr/bin/env python3
"""Content-addressed native object cache regression across both drivers."""
import concurrent.futures, hashlib, os, pathlib, subprocess, sys, tempfile
root=pathlib.Path(__file__).resolve().parents[1]
base={k:v for k,v in os.environ.items() if not k.startswith('TJ_')}
base.update(TJ_BUILD_SCRIPTS_ROOT=str(root),TJ_PATH=str(root))
with tempfile.TemporaryDirectory(prefix='tj-cache-r24-') as td:
    d=pathlib.Path(td).resolve();src=d/'hello.tj';src.write_text('fn main():\n    println("cache integrity PASS")\n')
    for role,c in enumerate(sys.argv[1:]):
        cache=d/f'cache space-{role}';cache.mkdir(mode=0o700);c=str(pathlib.Path(c).resolve());out=d/'result'; env=dict(base,TJ_CACHE_DIR=str(cache))
        def run(output,good=True):
            p=subprocess.run([c,'build',str(src),'-O0','-o',str(output)],cwd=d,env=env,capture_output=True,text=True,timeout=180)
            assert (p.returncode==0)==good,(role,p.stdout,p.stderr)
            if good: assert subprocess.check_output([str(output)],text=True).strip()=='cache integrity PASS'
            return p
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(run,[out,d/'concurrent']))
        ns=cache/('v5' if role==0 else 'selfhost-v2');indices=list(ns.glob('*.index'));assert indices
        for i in indices:
            digest=i.read_text().strip();obj=ns/f'blob-{digest}.o';assert hashlib.sha256(obj.read_bytes()).hexdigest()==digest
        run(out);previous=out.read_bytes();index=indices[0];original=index.read_bytes();digest=original.decode().strip();obj=ns/f'blob-{digest}.o';data=obj.read_bytes()
        obj.write_bytes(data+b'corruption');run(out);assert obj.read_bytes()==data
        obj.unlink();run(out);assert obj.read_bytes()==data
        index.write_bytes(b'bad');run(out);assert index.read_bytes()==original
        previous=out.read_bytes()
        obj.write_bytes(data);index.unlink(); index.symlink_to(obj);run(out,False);assert out.read_bytes()==previous;index.unlink();index.write_bytes(original)
        obj.unlink();outside=d/'outside.o';outside.write_bytes(data);obj.symlink_to(outside);run(out,False);obj.unlink();obj.write_bytes(data)
        cache.chmod(0o777);run(out,False);assert out.read_bytes()==previous;cache.chmod(0o700)
        # Force a miss so both drivers exercise eviction under a path with spaces.
        old=ns/('blob-'+'a'*64+'.o')
        fresh=ns/('blob-'+'b'*64+'.o')
        for sample in (old,fresh):
            with sample.open('wb') as f: f.truncate(2*1024*1024)
        os.utime(old,(1,1))
        env['TJ_CACHE_MAX_MB']='1'
        index.unlink()
        run(out)
        assert not old.exists() and fresh.exists(),(role,old,fresh)
        run(out);print(f'Stage {role*2}: concurrent cache publication, hit, corrupt object, symlinked index/blob, unsafe cache root, eviction, recovery PASS',flush=True)
print('R24 object cache integrity: PASS')
