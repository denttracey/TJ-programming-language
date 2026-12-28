#!/usr/bin/env python3
"""Compile both native applications and verify the independent GUI against
local tracker/peer, invalid-file and cancellation fixtures. No public swarm."""
import os, platform, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; os.chdir(ROOT)
from bittorrent_gui_integration import run as qualify
env=dict(os.environ,TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='auto',TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432',TJ_GC_STRESS_EVERY='0')
if platform.system()=='Linux' and os.environ.get('TJ_GUI_TEST_DISPLAY')!='1':
    os.environ['TJ_GUI_TEST_DISPLAY']='1'
    os.execvp('xvfb-run',['xvfb-run','-a','-s','-screen 0 1024x768x24 -noreset',sys.executable,__file__,*sys.argv[1:]])
with tempfile.TemporaryDirectory(prefix='tj-native-torrent-gui-') as tmp:
    root=Path(tmp)
    for i,cc in enumerate(sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']):
        work=root/str(i);work.mkdir()
        for source,output in [('tj-torrent','tj-torrent'),('tj-torrent-native-gui','tj-torrent-native-gui')]:
            subprocess.run([cc,'build',f'examples/{source}.tj','-O3','-o',str(work/output)],env=env,check=True,timeout=300)
        print(f'{cc}: native Torrent GUI',flush=True);qualify(work/'tj-torrent-native-gui')
        if platform.system()=='Darwin':
            dest=work/'TJTorrentNative.app';binary=dest/'Contents/MacOS/TJTorrentNative'
        else:
            dest=work/'bundle';binary=dest/'app'
        subprocess.run(['sh','dist/scripts/package-gui-app.sh',str(work/'tj-torrent-native-gui'),str(dest),'--companion',str(work/'tj-torrent')],env=env,check=True,timeout=180)
        moved=root/(f'relocated-{i}'+('.app' if platform.system()=='Darwin' else ''));relative=binary.relative_to(dest);dest.rename(moved)
        print(f'{cc}: relocated application',flush=True);qualify(moved/relative)
print('Independent Torrent GUI qualification: PASS')
