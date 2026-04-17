# -*- mode: python ; coding: utf-8 -*-
"""One-file windowed build. Run via: pyinstaller packages/stash_scene_marker_editor_onefile.spec"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

_spec_file = Path(SPEC).resolve()
ROOT = _spec_file.parent.parent

datas_c, binaries_c, hiddenimports_c = collect_all("customtkinter")

extra_datas = [
    (str(ROOT / "UI.png"), "."),
]

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=binaries_c,
    datas=datas_c + extra_datas,
    hiddenimports=hiddenimports_c,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="stash_scene_marker_editor",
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
)
