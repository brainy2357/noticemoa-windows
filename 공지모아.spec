# -*- mode: python ; coding: utf-8 -*-
import importlib.util
import re
import ssl
from pathlib import Path

VERSION = re.search(r'^APP_VERSION = "(\d+\.\d+\.\d+)"', Path(SPECPATH, 'src/app.py').read_text(encoding='utf-8'), re.M).group(1)
version_file = Path(workpath, 'version_info.txt')
version_file.write_text(
    Path(SPECPATH, 'src/version_info.txt').read_text(encoding='utf-8')
    .replace('@TUPLE@', str(tuple(map(int, VERSION.split('.'))) + (0,))).replace('@VERSION@', VERSION),
    encoding='utf-8')

if Path(ssl.__file__).with_name('codex-rejected-cas.pem').exists():
    raise SystemExit('Codex에 포함된 수정된 Python입니다. python.org의 Python으로 빌드해 주세요.')
webview_loader = Path(importlib.util.find_spec('wx').origin).with_name('WebView2Loader.dll')

a = Analysis(
    ['src/app.py'],
    pathex=[],
    binaries=[(str(webview_loader), '.')],  # wx가 이름으로 직접 불러와 자동으로 찾지 못한다
    datas=[('src/windows_privacy.txt', '.'), ('src/notice-moa.ico', '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['typing_extensions'],  # PC에 설치되어 있으면 딸려 들어가지만 쓰지 않는다
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=f'공지모아-Windows-{VERSION}',
    icon='src/notice-moa.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=str(version_file),
)
