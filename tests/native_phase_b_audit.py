#!/usr/bin/env python3
"""Run final native signature, managed publication and loop-root proof checks."""
import argparse,json,tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, run, detail, ROOT
SOURCE=r'''import "MODEL"
fn signatureCheck()->bool:
    let registry=sirEmptyRegistry()
    let params=["array.string","i64"]
    let sig=sirMakeSignature(registry,"original",params,"string")
    params[0]="i1"
    var i=0
    while i<128:
        let added=sirMakeSignature(registry,"later",["map.string.i64","i1"],"void")
        i+=1
    let method=sirMakeMethod(registry,"read","Object_read",["array.string"],"i64")
    if sirSignatureParam(sig,0)!="array.string" || sirSignatureParam(sig,1)!="i64" || sirSignatureResult(sig)!="string" || sirSignatureParam(sig,-1)!="" || sirSignatureParam(sig,2)!="" || sirSignatureParam(method.signature,0)!="array.string" || sirSignatureResult(method.signature)!="i64":
        return false
    let f=sirNew("signature",["i64"],"i64",registry)
    let v=sirEmit(f,0,"i64","add","",[0,0])
    f.blocks[0].end=SIRTerminator{kind:"ret",value:v,targets:[]int{}}
    if !sirVerify(f).ok || sirSignatureParam(f.signature,0)!="i64":
        return false
    sig.paramIDs.start=999999
    return sirSignatureParam(sig,0)==""

fn childCheck(kind:string,sink:string)->bool:
    let registry=sirEmptyRegistry()
    push(registry.objects,SIRObjectSchema{typ:"object.AuditObject",fields:[SIRField{name:"child",type:"string"}],constructible:true,classConstructible:false,initializer:sirEmptyMethod(),methods:[]SIRMethodSignature{},upcasts:[]string{},parent:"",staticMethods:[]SIRMethodSignature{}})
    registry.objectByType["object.AuditObject"]=1
    push(registry.entries,sirMakeSignature(registry,"worker",["string"],"i64"))
    registry.byName["worker"]=1
    push(registry.entries,sirMakeSignature(registry,"missing",["string"],"i64"))
    registry.byName["missing"]=2
    var typ="map.string.string"
    if kind=="field":
        typ="object.AuditObject"
    var result="i64"
    if sink=="return":
        result="string"
    let f=sirNew("audit",[typ,"string"],result,registry)
    sirEmit(f,0,"void","root","",[0])
    sirEmit(f,0,"void","root","",[1])
    var child=0
    if kind=="field":
        child=sirEmit(f,0,"string","field.read","child",[0])
    else:
        child=sirEmit(f,0,"string","map.read","",[0,1])
    sirEmit(f,0,"void","root","",[child])
    var ret=child
    if sink=="read":
        let v=sirEmit(f,0,"box.i64","runtime.call","len",[child])
        sirEmit(f,0,"void","root","",[v])
        ret=sirEmit(f,0,"i64","unbox","",[v])
    elif sink=="task":
        let v=sirEmit(f,0,"box.i64","task.spawn","worker",[child])
        sirEmit(f,0,"void","root","",[v])
        ret=sirEmit(f,0,"i64","const","1",[]int{})
    elif sink=="heap":
        let v=sirEmit(f,0,"array.string","array.new","",[child])
        sirEmit(f,0,"void","root","",[v])
        ret=sirEmit(f,0,"i64","const","1",[]int{})
    elif sink=="unknown":
        ret=sirEmit(f,0,"i64","call","missing",[child])
    f.blocks[0].end=SIRTerminator{kind:"ret",value:ret,targets:[]int{}}
    if !sirVerify(f).ok:
        return false
    let fact=sirBorrowFacts(f)[0]
    if sink=="unknown":
        return fact.safe && len(fact.dependencies)==1 && fact.dependencies[0].target=="tj_fn_missing"
    return fact.safe==(sink=="read")

fn loopCheck(clear:bool)->bool:
    let f=sirNew("loop",["i1"],"i64",sirEmptyRegistry())
    let a=sirEmit(f,0,"string","string.new","first",[]int{})
    sirEmit(f,0,"void","root","",[a])
    let head=sirAddBlock(f)
    let body=sirAddBlock(f)
    let tail=sirAddBlock(f)
    if clear:
        sirEmit(f,0,"void","root.clear","",[a])
    f.blocks[0].end=SIRTerminator{kind:"br",value:-1,targets:[head]}
    f.blocks[head].end=SIRTerminator{kind:"cond",value:0,targets:[body,tail]}
    sirEmit(f,body,"void","poll","loop",[]int{})
    let b=sirEmit(f,body,"string","string.new","second",[]int{})
    sirEmit(f,body,"void","root","",[b])
    f.blocks[body].end=SIRTerminator{kind:"br",value:-1,targets:[head]}
    let r=sirEmit(f,tail,"i64","const","1",[]int{})
    f.blocks[tail].end=SIRTerminator{kind:"ret",value:r,targets:[]int{}}
    return sirVerify(f).ok && sirVerifyPhysicalRootLayout(f,SIRRootLayout{slots:[0,0],count:1})==clear

fn main():
    if !signatureCheck():
        throw Error("Failure", "numeric signature audit")
    for kind in ["map","field"]:
        for sink in ["read","return","task","heap","unknown"]:
            if !childCheck(kind,sink):
                throw Error("Failure", "managed borrow audit: "+kind+"/"+sink)
    if !loopCheck(true) || !loopCheck(false):
        throw Error("Failure", "loop root audit")
    println("Final Phase B audit: PASS")
'''
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2);p.add_argument('--report-json',type=Path,required=True);a=p.parse_args();rows=[]
    # Use a temporary fixture beside the tests, with an absolute module path.
    with tempfile.TemporaryDirectory(prefix='tj-b-audit-') as td:
        d=Path(td);src=d/'audit.tj';ll=d/'audit.ll';exe=d/'audit'
        src.write_text(SOURCE.replace('MODEL',str(ROOT/'selfhost/ir/model')))
        for c in a.compilers:
            c=str(Path(c).resolve(strict=True))
            for profile in ('O0','O3'):
                row={'compiler':c,'profile':profile,'runs':[],'pass':False};rows.append(row);ll.unlink(missing_ok=True);exe.unlink(missing_ok=True)
                r=run([c,'emit-ir',src,'-'+profile,'-o',ll],STRICT)
                if r.returncode or not ll.is_file() or 'text_imports=0 legacy_escape=0' not in detail(r):row['diagnostic']=detail(r);continue
                r=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-'+profile],BASE)
                if r.returncode:row['diagnostic']=detail(r);continue
                for gc in ('full','generational'):
                    for fiber in ('0','1'):
                        r=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fiber,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='10'))
                        row['runs'].append({'gc':gc,'fiber':fiber,'pass':r.returncode==0 and r.stdout==b'Final Phase B audit: PASS\n','diagnostic':detail(r)})
                row['pass']=len(row['runs'])==4 and all(x['pass'] for x in row['runs']);print(c,profile,'PASS' if row['pass'] else 'FAIL',flush=True)
                a.report_json.write_text(json.dumps({'rows':rows},indent=2)+'\n')
    ok=len(rows)==4 and all(r['pass'] for r in rows);a.report_json.write_text(json.dumps({'schema':1,'rows':rows,'pass':ok},indent=2)+'\n');return 0 if ok else 1
if __name__=='__main__':raise SystemExit(main())
