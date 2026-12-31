#!/usr/bin/env python3
"""Native crypto word lowering vs hashlib and Go's AES/GCM implementation."""
import argparse
import hashlib
import re
import subprocess
import tempfile
from pathlib import Path
from native_elif_only import BASE, MODES, ROOT, direct, require, run

# Go's standard library supplies independently generated AES block and GCM
# answers for all key sizes and diverse public message/AAD lengths.
REFERENCE='''package main
import("crypto/aes";"crypto/cipher";"crypto/sha256";"fmt")
func bytesFor(label string,n int) []byte {
    b:=make([]byte,n)
    for i:=0;i<n;i+=32 {
        h:=sha256.Sum256([]byte(fmt.Sprintf("%s:%d",label,i)))
        copy(b[i:],h[:])
    }
    return b
}
func main(){
    for _,k:=range []int{16,24,32}{
        key:=bytesFor(fmt.Sprint("key",k),k)
        block,_:=aes.NewCipher(key)
        gcm,_:=cipher.NewGCM(block)
        for i,n:=range []int{0,1,15,16,17,31,32,33,127,257}{
            nonce:=bytesFor(fmt.Sprintf("nonce:%d:%d",k,i),12)
            plain:=bytesFor(fmt.Sprint("plain",i),n)
            aad:=bytesFor(fmt.Sprint("aad",i),(i*7)%39)
            p:=bytesFor(fmt.Sprint("block",i),16)
            c:=make([]byte,16);block.Encrypt(c,p)
            fmt.Printf("    aesCase(\\\"%x\\\",\\\"%x\\\",\\\"%x\\\",\\\"%x\\\",\\\"%x\\\",\\\"%x\\\",\\\"%x\\\")\\n",key,nonce,plain,aad,gcm.Seal(nil,nonce,plain,aad),p,c)
        }
    }
}
'''
FIXTURE='''import "lib/crypto"
fn expect(ok:bool, reason:string):
    if !ok:
        throw reason
fn digestCase(data:bytes, md5:string, sha:string):
    expect(crypto::md5(data).hex()==md5,"MD5 mismatch")
    expect(crypto::sha256(data).hex()==sha,"SHA256 mismatch")
    for chunk in []int{1,7,63,64,65,127}:
        let state=crypto::startSHA256()
        var offset=0
        while offset<len(data):
            var n=chunk
            if n>len(data)-offset:
                n=len(data)-offset
            crypto::updateSHA256(state,data.slice(offset,n))
            offset+=n
        crypto::updateSHA256(state,bytes.fromhex(""))
        expect(crypto::finishSHA256(state).hex()==sha,"SHA256 stream mismatch")
fn aesCase(k:string,n:string,p:string,a:string,g:string,b:string,c:string):
    let key=bytes.fromhex(k)
    let nonce=bytes.fromhex(n)
    let plain=bytes.fromhex(p)
    let aad=bytes.fromhex(a)
    let sealed=crypto::aesGcmSeal(key,nonce,plain,aad)
    expect(sealed.hex()==g,"GCM reference mismatch")
    expect(crypto::aesGcmOpen(key,nonce,sealed,aad)==plain,"GCM open mismatch")
    expect(crypto::aesEncryptBlock(key,bytes.fromhex(b)).hex()==c,"AES block mismatch")
    expect(crypto::aesDecryptBlock(key,bytes.fromhex(c)).hex()==b,"AES inverse mismatch")
    let bad=bytearray()
    bad.extend(sealed.slice(0,len(sealed)-1))
    bad.append(sealed[len(sealed)-1]^1)
    var rejected=false
    try:
        crypto::aesGcmOpen(key,nonce,bad.freeze(),aad)
    catch e:string:
        rejected=e=="AES-GCM authentication failed"
    expect(rejected,"GCM tampered tag accepted")
fn main():
'''
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+',type=Path);a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='tj-crypto-words-') as tmp:
        d=Path(tmp);ref=d/'ref.go';ref.write_text(REFERENCE)
        vectors=subprocess.run(['go','run',str(ref)],capture_output=True,text=True,check=True,timeout=120).stdout
        assert vectors.count('aesCase(')==30
        lines=FIXTURE
        sizes=(0,1,2,55,56,57,63,64,65,119,120,127,128,129,257,1024)
        for n in sizes:
            data=hashlib.shake_256(b'TJ crypto words vectors').digest(n)
            lines+=f'    digestCase(bytes.fromhex("{data.hex()}"),"{hashlib.md5(data).hexdigest()}","{hashlib.sha256(data).hexdigest()}")\n'
        src=d/'crypto.tj';src.write_text(lines+vectors+'    println("crypto word vectors PASS")\n')
        # The direct packed parser accepts only plain, import-free modules.
        # Exercise the actual library's private word readers and rotations in
        # that path, separately from the namespaced library import.
        library=(ROOT/'lib/crypto.tj').read_text()
        helpers=[]
        for name in ('wordBE','wordLE','rotateRight','rotateLeft'):
            match=re.search(r'^private fn '+name+r'\(.*?(?=^\S|\Z)',library,re.M|re.S)
            assert match,name
            helpers.append(match.group().removeprefix('private '))
        probe=d/'plain_words.tj'
        probe.write_text('\n'.join(helpers)+'''fn main():
    let data=bytes.fromhex("12345678")
    println(wordBE(data,0), wordLE(data,0), rotateRight(wordBE(data,0),8), rotateLeft(wordBE(data,0),8))
''')
        value=0x12345678
        probe_expected=f'{value} {int.from_bytes(bytes.fromhex("12345678"),"little")} {(value>>8)|((value&255)<<24)} {((value<<8)&0xffffffff)|(value>>24)}\n'
        for idx,compiler in enumerate(a.compilers):
            compiler=compiler.resolve(strict=True);stage='Stage 0' if idx==0 else 'Stage 2'
            previous=None
            for mode,flags in ({'Go':{}} if idx==0 else MODES).items():
                env=dict(BASE,**flags);ll=d/'crypto.ll';exe=d/'program'
                r=require(run([compiler,'emit-ir',probe,'-O3','-o',ll],env));direct(r,probe,mode)
                require(run([compiler,'build',probe,'-O3','-o',exe],env))
                assert require(run([exe],env)).stdout==probe_expected
                r=require(run([compiler,'emit-ir',src,'-O3','-o',ll],env))
                if mode=='packed':
                    assert f'module={src}' in r.stderr,r.stderr
                    assert f'direct packed lexer module={src}' not in r.stderr,r.stderr
                code=ll.read_text()
                if previous is not None:
                    assert previous==code,f'{stage} {mode}: different imported module IR'
                previous=code
                assert 'text_imports=0 legacy_escape=0' in r.stderr,r.stderr
                for op in ('xor i32','lshr i32','shl i32','xor i8','xor i64','lshr i64'):
                    assert op in code,op
                # The imported binary module can retain its own legacy
                # helpers. Check calls inside the optimized crypto bodies.
                for name in ('md5','startSHA256','sha256Block','ghashBlock'):
                    body=re.search(r'^define [^\n]*@[^\s(]+_crypto_'+name+r'\([^\n]*\n.*?^}',code,re.M|re.S)
                    assert body,name
                    assert not re.search(r'call [^\n]*@[^\s(]*_binary_(xorWord|xorTable|andWord|powers)\(',body.group()),name
                    if name=='ghashBlock':
                        assert not re.search(r'call [^\n]*@tj_(array_int_fixed|array_fixed|array_new|array|struct_fixed|bytearray)\(',body.group()),name
                require(run([compiler,'build',src,'-O3','-o',exe],env))
                for gc in ('full','generational'):
                    r=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='512')))
                    assert r.stdout=='crypto word vectors PASS\n',r.stdout
                print(f'{stage} {mode}: {len(sizes)} MD5/SHA256 vectors, 96 streamed SHA256 split vectors, 30 AES/GCM references + tamper rejection, both GC modes PASS (plain word probe uses direct path in packed mode)',flush=True)
if __name__=='__main__':
    main()
