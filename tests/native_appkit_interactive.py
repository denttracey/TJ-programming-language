#!/usr/bin/env python3
"""Exercise real AppKit event delivery in compiled TJ apps. Requires a logged-in Mac desktop and human input."""
import argparse, json, platform, subprocess, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, run, detail

CASES = [
 ('native_gui_events', 'Click the Click button exactly twice, then close the window.', ['Native GUI events: PASS']),
 ('native_gui_multi_events', 'Select the third row in window B, activate window A and press Cmd+K; close B, then close A.', ['SHORTCUT','SELECTED','SECOND CLOSED','Native GUI multi events: PASS']),
]
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=Path,required=True);a=p.parse_args()
 report={'schema':1,'platform':platform.system(),'manual_hid':True,'reports':[],'pass':False}
 def save(): a.report_json.write_text(json.dumps(report,indent=2)+'\n')
 if platform.system()!='Darwin':
  report['diagnostic']='A logged-in macOS graphical session is required';save();print(report['diagnostic']);return 2
 with tempfile.TemporaryDirectory(prefix='tj-appkit-interactive-') as td:
  d=Path(td)
  for c in a.compilers:
   c=str(Path(c).resolve(strict=True)); row={'compiler':c,'cases':[]};report['reports'].append(row)
   for fixture,instructions,markers in CASES:
    for fibers in ('0','1'):
     case={'case':fixture,'fibers':fibers,'emission':False,'link':False,'pass':False};row['cases'].append(case)
     ll=d/'source.ll';exe=d/'program';ll.unlink(missing_ok=True);exe.unlink(missing_ok=True)
     try:
      r=run([c,'emit-ir',f'examples/{fixture}.tj','-O3','-o',ll],STRICT)
      case['emission']=r.returncode==0 and ll.is_file() and 'text_imports=0 legacy_escape=0' in detail(r)
      if not case['emission']:case['diagnostic']=detail(r);continue
      r=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],BASE)
      case['link']=r.returncode==0 and exe.is_file()
      if not case['link']:case['diagnostic']=detail(r);continue
      print(f'\n{Path(c).name} {fixture} fibers={fibers}: {instructions}',flush=True)
      input('Press Return when ready to open the fixture: ')
      r=run([exe],dict(BASE,TJ_GC_MODE='generational',TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1',TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS='4'),timeout=70)
      text=r.stdout.decode(errors='replace'); case['stdout']=text;case['stderr']=r.stderr.decode(errors='replace');case['returncode']=r.returncode
      case['pass']=r.returncode==0 and text.startswith('READY ') and all(m in text for m in markers) and (fixture!='native_gui_events' or text.count('CLICK ')==2)
      print(text,flush=True)
     except (OSError,EOFError,subprocess.TimeoutExpired) as e:case['diagnostic']=repr(e)
     finally:save()
 report['pass']=bool(report['reports']) and all(len(r['cases'])==4 and all(c['pass'] for c in r['cases']) for r in report['reports']);save()
 return 0 if report['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
