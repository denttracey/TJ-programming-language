#!/usr/bin/env python3
"""Link and record the qualified candidate used for uninstrumented timing.
This local evidence records inputs and outputs; it is not signed attestation.
"""
import hashlib,json,os,pathlib,subprocess,sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()
q,output,record=map(lambda x:pathlib.Path(x).resolve(),sys.argv[1:])
ir=q/'rebuilt.ll';profile=q/'tjc-stage2-rebuilt';runtime=ROOT/'runtime/tj_runtime.c';linker=ROOT/'dist/scripts/link-native.sh'
inputs=dict(rebuilt_ir_sha256=sha(ir),profile_sha256=sha(profile),runtime_sha256=sha(runtime),linker_sha256=sha(linker))
env=dict(os.environ,TJ_NATIVE_PACKED_PROFILE='0',TJ_NATIVE_LTO='0')
subprocess.run(['/bin/sh',str(linker),str(runtime),str(ir),str(output),'-O3'],env=env,cwd=ROOT,check=True)
assert inputs==dict(rebuilt_ir_sha256=sha(ir),profile_sha256=sha(profile),runtime_sha256=sha(runtime),linker_sha256=sha(linker)),'build inputs changed while linking'
record.write_text(json.dumps(dict(schema=1,optimization='-O3',packed_profile=0,lto=0,timed_sha256=sha(output),**inputs),indent=2)+'\n')
