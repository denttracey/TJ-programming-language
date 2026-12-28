#!/usr/bin/env python3
"""Compare two native compiler revisions on the identical source tree (IR only)."""
import argparse,json,statistics,tempfile
from pathlib import Path
from native_packed_representation_bench import trial

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2,help='frozen baseline and candidate, in that order');p.add_argument('--trials',type=int,default=3);p.add_argument('--report-json',type=Path,required=True);p.add_argument('--sources',nargs='+',default=['examples/phase_i_http_test.tj','examples/tj-torrent.tj','selfhost/compiler_driver.tj']);a=p.parse_args()
    if a.trials<1:p.error('positive trial count required')
    compilers=[str(Path(c).resolve(strict=True)) for c in a.compilers];rows=[]
    with tempfile.TemporaryDirectory(prefix='tj-same-input-') as td:
        for source in a.sources:
            runs=[];row={'source':source,'runs':runs};rows.append(row)
            for i in range(a.trials):
                for rev in ((0,1) if i%2==0 else (1,0)):
                    r=trial(compilers[rev],source,'TJ_COMPILER_NATIVE_COMPACT_TARGET','0',Path(td),300);r['revision']=rev;runs.append(r)
                    a.report_json.write_text(json.dumps({'compilers':compilers,'rows':rows},indent=2)+'\n')
            row['pass']=all(r['pass'] for r in runs)
            row['identical_ir']=row['pass'] and len({r['sha256'] for r in runs})==1
            if row['pass']:row['median']={str(rev):{key:statistics.median(r[key] for r in runs if r['revision']==rev) for key in ('wall_seconds','peak_rss_bytes')} for rev in (0,1)}
            print(source,row.get('median'), 'identical IR',row['identical_ir'],flush=True)
    ok=all(r['pass'] and r['identical_ir'] for r in rows);a.report_json.write_text(json.dumps({'compilers':compilers,'rows':rows,'pass':ok},indent=2)+'\n');return 0 if ok else 1
if __name__=='__main__':raise SystemExit(main())
