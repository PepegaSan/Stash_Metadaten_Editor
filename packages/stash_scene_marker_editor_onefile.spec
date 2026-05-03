# -*- mode: python ; coding: utf-8 -*-
"""One-file windowed build for app.py (Scenes, Tags, Markers, Batch + optional marker player).

Run: pyinstaller packages/stash_scene_marker_editor_onefile.spec
Or: build_onefile.bat (from repo root).
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

_spec_file = Path(SPEC).resolve()
ROOT = _spec_file.parent.parent

datas_ctk, binaries_ctk, hiddenimports_ctk = collect_all("customtkinter")
# Player tab: lazy-imported `marker_preview_player` + opencv / Pillow (try/import in module).
datas_cv, binaries_cv, hiddenimports_cv = collect_all("cv2")
datas_pil, binaries_pil, hiddenimports_pil = collect_all("PIL")

extra_datas = [
    (str(ROOT / "UI.png"), "."),
]

_hidden = list(hiddenimports_ctk) + list(hiddenimports_cv) + list(hiddenimports_pil)
_hidden.extend(
    [
        "marker_preview_player",
        "theme_palette",
    ]
)

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=binaries_ctk + binaries_cv + binaries_pil,
    datas=datas_ctk + datas_cv + datas_pil + extra_datas,
    hiddenimports=_hidden,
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
    # UPX triggers aggressive AV scanning during the build; that can lock the exe and make
    # set_exe_build_timestamp / PE checksum updates fail on Windows (RuntimeError, no attempts left).
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
