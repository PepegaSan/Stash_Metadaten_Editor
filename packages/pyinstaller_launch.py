"""
Launch PyInstaller on Windows while optionally skipping PE header tweaks that antivirus
often races with (set_exe_build_timestamp / update_exe_pe_checksum).

Set PYINSTALLER_SKIP_WIN_PE_FIX=0 to force normal PyInstaller behavior (needs AV exclusion).
Default on Windows: skip those steps so one-file builds succeed under Defender.
"""

from __future__ import annotations

import os
import sys


def _patch_exe_retry_attempts_win() -> None:
    """PyInstaller's EXE.assemble uses shutil.copyfile to dist\\*.exe first; AV often causes PermissionError.

    Default retries are 20 with very short sleeps between attempts. Bump on Windows unless
    PYINSTALLER_WIN_RETRY_ATTEMPTS is set (integer).
    """
    import PyInstaller.building.api as api

    orig_fn = api.EXE.__dict__["_retry_operation"].__func__

    def wrapped(func, *args, max_attempts: int = 20):
        env = os.environ.get("PYINSTALLER_WIN_RETRY_ATTEMPTS", "").strip()
        if env.isdigit():
            ma = int(env)
        else:
            ma = max(max_attempts, 40)
        return orig_fn(func, *args, max_attempts=ma)

    api.EXE._retry_operation = staticmethod(wrapped)
    print(
        "pyinstaller_launch: Windows EXE build retries increased "
        f"(default min 40; set PYINSTALLER_WIN_RETRY_ATTEMPTS for explicit count).\n",
        file=sys.stderr,
    )


def _patch_winutils_no_pe_touch() -> None:
    import PyInstaller.utils.win32.winutils as winutils

    def _noop_timestamp(_exe_path: str, _timestamp: int) -> None:
        return

    def _noop_checksum(_exe_path: str) -> None:
        return

    winutils.set_exe_build_timestamp = _noop_timestamp  # type: ignore[method-assign]
    winutils.update_exe_pe_checksum = _noop_checksum  # type: ignore[method-assign]


def main() -> None:
    win = sys.platform == "win32"
    skip = os.environ.get("PYINSTALLER_SKIP_WIN_PE_FIX", "1").strip().lower() not in ("0", "false", "no")
    if win and skip:
        _patch_winutils_no_pe_touch()
        print(
            "pyinstaller_launch: skipping Windows PE timestamp/checksum "
            "(PYINSTALLER_SKIP_WIN_PE_FIX=0 restores PyInstaller defaults).\n",
            file=sys.stderr,
        )

    if win:
        _patch_exe_retry_attempts_win()

    from PyInstaller.__main__ import run

    sys.argv = ["pyinstaller"] + sys.argv[1:]
    run()


if __name__ == "__main__":
    main()
