#!/usr/bin/env python3
"""Compile the Windows wxMSW and Linux wxGTK native GUI backends."""
import os, pathlib, shutil, subprocess, tempfile
root=pathlib.Path(__file__).resolve().parents[1]
source=root/'runtime/gui/desktop.cpp'
compiler=os.environ.get('CXX','c++')
wx=shutil.which('wx-config')
if wx:
    flags=subprocess.check_output([wx,'--toolkit=gtk3','--cxxflags'],text=True).split()
    with tempfile.TemporaryDirectory(prefix='tj-gui-wayland-') as d:
        subprocess.run([compiler,'-std=c++17',*flags,'-c',str(source),'-o',d+'/wayland.o'],check=True)
    print('Linux wxGTK/Wayland backend compilation PASS')
else:
    print('Linux wxGTK/Wayland backend compilation SKIP, wx-config unavailable')
cross=shutil.which('x86_64-w64-mingw32-g++-posix') or shutil.which('x86_64-w64-mingw32-g++')
mingw=os.environ.get('TJ_MINGW_WX_ROOT')
if cross and mingw:
    include=pathlib.Path(mingw)/'include/wx-3.0'
    setup=pathlib.Path(mingw)/'lib/wx/include/x86_64-w64-mingw32-msw-unicode-3.0'
    if not include.is_dir() or not setup.is_dir():
        raise SystemExit('incomplete MinGW wxWidgets installation')
    with tempfile.TemporaryDirectory(prefix='tj-gui-win32-') as d:
        subprocess.run([cross,'-std=c++17','-D__WXMSW__','-DWXUSINGDLL','-D_UNICODE','-DUNICODE',
            '-I'+str(include),'-I'+str(setup),'-c',str(source),'-o',d+'/desktop.o'],check=True)
    print('Windows wxMSW backend compilation PASS')
elif cross:
    with tempfile.TemporaryDirectory(prefix='tj-gui-win32-') as d:
        subprocess.run([cross,'-std=c++17','-D__WXMSW__','-DWXUSINGDLL','-D_UNICODE','-DUNICODE',
            '-c',str(source),'-o',d+'/desktop.o'],check=True)
        if not (root/'runtime/gui/desktop.cpp').is_file(): raise SystemExit('missing shared GUI source')
    print('Windows wxMSW backend compilation PASS')
else:
    print('Windows wxMSW backend compilation SKIP, MinGW wxWidgets unavailable')
