#!/usr/bin/env python3
"""Compare two nightly-qualified revisions on the same host and source snapshot."""
import argparse
import hashlib
import json
import os
import runpy
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def extract_evidence(archive, source, destination):
    names = {'rebuilt.ll', 'tjc-stage2-rebuilt', 'status.tsv', 'source-manifest.sha256'}
    found = set()
    destination.mkdir(parents=True)
    with tarfile.open(archive, 'r:*') as bundle:
        for member in bundle:
            name = Path(member.name).name
            if name not in names or not member.isfile():
                continue
            if name in found or member.size > 256 * 1024 * 1024:
                raise ValueError(f'ambiguous or oversized evidence member {name}')
            found.add(name)
            with bundle.extractfile(member) as incoming, (destination / name).open('wb') as out:
                shutil.copyfileobj(incoming, out)
    if found != names:
        raise ValueError(f'missing evidence members {names-found}')
    rows = [line.split('\t', 1) for line in (destination/'status.tsv').read_text().splitlines()]
    status = dict(rows)
    required = runpy.run_path(str(source/'scripts/release/verify-release-evidence.py'))['REQUIRED']
    passed = all(status.get(name)=='PASS' for name in required)
    passed = passed and all(value=='PASS' for key,value in status.items() if key not in ('scope','overall'))
    if len(status) != len(rows) or not passed or not status.get('scope','').startswith('nightly automated') or status.get('overall') != '0':
        raise ValueError(f'incomplete nightly archive {archive}')
    manifest = source/'docs/releases/CONSOLIDATED_MANIFEST.json'
    if (destination/'source-manifest.sha256').read_text().strip() != sha(manifest):
        raise ValueError(f'{archive} does not match {source}')
    subprocess.run([sys.executable, str(source/'scripts/test/check-consolidated-manifest.py')], check=True)
    (destination/'tjc-stage2-rebuilt').chmod(0o755)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for side in ('baseline', 'candidate'):
        parser.add_argument('--'+side+'-source', type=Path, required=True)
        parser.add_argument('--'+side+'-evidence', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    env = {key:value for key,value in os.environ.items() if not key.startswith('TJ_')}
    sources = [args.baseline_source.resolve(), args.candidate_source.resolve()]
    archives = [args.baseline_evidence.resolve(), args.candidate_evidence.resolve()]
    performance = output/'performance'
    performance.mkdir()
    for side, source, archive in zip(('baseline','candidate'), sources, archives):
        qualification = output/('qualification' if side=='candidate' else 'baseline-qualification')
        extract_evidence(archive, source, qualification)
        profile = qualification/'tjc-stage2-rebuilt'
        shutil.copy2(profile, performance/(side+'-profile'))
        command = [sys.executable, str(source/'scripts/release/build-timed-compiler.py'),
                   str(qualification), str(performance/(side+'-timed')),
                   str(performance/(side+'-build.json'))]
        subprocess.run(command, env=env, cwd=source, check=True)
    subprocess.run(['sh','selfhost/build.sh'], cwd=sources[0], env=env, check=True)
    common = performance/'common-source'
    common.mkdir()
    for directory in ('lib','selfhost'):
        shutil.copytree(sources[0]/directory, common/directory,
                        ignore=shutil.ignore_patterns('__pycache__','*.ll','*.o'))
    benchmark = ROOT/'tests/native_compilation_profile.py'
    for workers in ('1','auto'):
        command = [sys.executable, str(benchmark),
                   str(performance/'baseline-timed'), str(performance/'candidate-timed'),
                   '--profile-compilers',str(performance/'baseline-profile'),str(performance/'candidate-profile'),
                   '--source-tree',str(common),'--sources','selfhost/compiler_driver.tj',
                   '--workers',workers,'--gc','full','generational',
                   '--trials','7','--require-profile','--require-identical-ir',
                   '--report-json',str(performance/('revision-'+workers+'.json'))]
        subprocess.run(command, env=env, check=True)
    archive = Path(str(output)+'.tar.gz')
    with tarfile.open(archive,'w:gz') as bundle:
        bundle.add(output,arcname=output.name)
    print(f'Comparison saved in {output}')
    print(f'Upload {archive}')

if __name__ == '__main__':
    main()
