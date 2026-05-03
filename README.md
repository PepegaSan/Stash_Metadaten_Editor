# Stash Metadaten Editor

Desktop GUI (CustomTkinter) for editing Stash **scene tags** and **scene markers** via the GraphQL API.

**Clone:** `git clone <your-repo-url>` (replace with your fork or mirror; no personal paths required).

## Screenshot

![UI](UI.png)

## Tested Version

- Stash version: `v0.31.1`

## Features

- Connect to Stash via GraphQL URL + optional API key
- **Scenes** tab: search, load scenes, open in browser, clipboard id/URL, **Marker preview player** button next to the scene id row
- Edit scene tags (add/remove/overwrite) on the **Tags** tab
- **Markers** tab: create/update/delete markers; **Player** opens the OpenCV preview (same as Scenes/Batch); loading a scene on **Scenes** keeps the player URL/video in sync when the player window is open
- **Copy markers** between two scenes: source + target Stash URLs or numeric ids, **quick fill** from loaded scene or clipboard, **Swap**, **Transfer**, optional duration hint. Writes require the backup checkbox like the rest of the app
- **Marker preview player** (optional, `opencv-python-headless`): paste Stash scene URL or id, load local file, **I** / **O** for start/end + title, searchable primary-tag list; **right-click video** → open scene in Stash browser; settings (window geometry, scrub steps, fps, speed) persisted in `app_config.json` under `marker_player`
- Marker times: `HH:MM:SS`, `MM:SS`, or raw seconds
- **Batch** tab:
  - Search by filename/path (AND with comma-separated terms); apply a tag to all matches or **only selected rows**
  - **Detach tag from matches** with the same scope; if **only selected** is on and rows are checked, the tag dropdown lists **only tags that appear on at least one selected scene** (not the full global tag list); free-text tag entry still accepts any name
  - **Player** button in the detach row
- Open current scene in the Stash web UI
- Backup safety gate for writes

## Backup Safety (Important)

Before write actions (tags, markers, batch), create a Stash data backup.

- Run `backup_stash.bat`, or use **Start backup** in the app header  
- The app requires the write-guard checkbox each session before saving

## Setup

Requirements:

- **Windows** (included `.bat` helpers target Windows)
- **Python 3.10+** on `PATH` as `python`, or the **`py`** launcher (`py -3`)

Steps:

1. Run **`install.bat`** in the project folder  
   - **Y**: virtualenv **`.venv`** + `pip install -r requirements.txt`  
   - **N**: install into the active Python  
2. Run **`start.bat`** (prefers **`.venv\Scripts\python.exe`**)

Manual venv example:

```bat
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -U pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

## One-file EXE (PyInstaller, Windows)

Run **`build_onefile.bat`**. It installs `requirements.txt`, upgrades PyInstaller, cleans `build/` and **`dist/`**, then runs PyInstaller with **`build/`** as workdir. The **finished EXE is written under `%TEMP%` first** (`pyi_stash_marker_dist_*`), then **`robocopy`** copies it into **`dist/`** (retries). That reduces `PermissionError` when PyInstaller writes the bootloader directly into the project folder while antivirus is scanning.

If the **copy to `dist/`** fails or the **`.exe` disappears**, check your antivirus: **PyInstaller/fresh EXEs are often flagged**. You may need to **restore files from quarantine** or add **exclusions** for the repo folder, `%TEMP%\pyi_*`, and/or `dist\`. **Windows Defender** may still scan even if only **Avira** is configured — add exclusions in both if needed.

- **Spec:** `packages/stash_scene_marker_editor_onefile.spec` (windowed one-file, no console)
- **Launcher:** `packages/pyinstaller_launch.py` — on Windows, by default **skips** PyInstaller’s PE timestamp/checksum step so **Windows Defender** is less likely to lock the fresh `.exe` during the build (the program still runs normally). Set `PYINSTALLER_SKIP_WIN_PE_FIX=0` before the build to use stock PyInstaller (then use a Defender exclusion if needed).

- **Spec:** `packages/stash_scene_marker_editor_onefile.spec` (windowed one-file, no console)
- **Launcher:** `packages/pyinstaller_launch.py` — on Windows, by default **skips** PyInstaller’s PE timestamp/checksum step so **Windows Defender** is less likely to lock the fresh `.exe` during the build (the program still runs normally). Set `PYINSTALLER_SKIP_WIN_PE_FIX=0` before the build to use stock PyInstaller (then use a Defender exclusion if needed).

The spec bundles **CustomTkinter**, **`marker_preview_player`**, **`theme_palette`**, **OpenCV** and **Pillow** via `collect_all`, plus **`UI.png`**. The main script entry is **`app.py`**.

Outputs:

- `dist/stash_scene_marker_editor.exe`
- `dist/backup_stash.bat` (copy from repo root; the in-app backup button runs this next to the EXE)

If `backup_stash.bat` is missing beside the EXE, the app can recreate it when you use **Start backup**.

**Build fails on Windows** with `copyfile` / “no more attempts left” during the EXE step: another process is locking the output (often **Defender**/**Avira** while scanning the new file, Explorer preview, or the app still running). Close any running exe, close Explorer on `dist\`, use **AV exclusions** or **quarantine restore** as above. Temp-build + copy to `dist` avoids some project-folder locks; the launcher skips PE checksum/timestamp by default; the spec disables UPX to reduce aggressive AV scanning during the build.

## Usage

1. Set the GraphQL URL (e.g. `http://127.0.0.1:9999/graphql`) and optional API key → **Connect**
2. Tabs: **Scenes**, **Tags**, **Markers**, **Batch**

## Batch search syntax

- One term: substring in path/filename  
- Several terms (AND): `cat, dog`  
- Empty field + search: load all scenes (large result — use carefully)

## Files (overview)

| Path | Role |
|------|------|
| `app.py` | Main application |
| `marker_preview_player.py` | Optional OpenCV player window |
| `theme_palette.py` | Dark/light color tokens |
| `packages/stash_scene_marker_editor_onefile.spec` | PyInstaller one-file spec |
| `packages/pyinstaller_launch.py` | Windows-friendly PyInstaller entry (optional PE skip for AV) |
| `build_onefile.bat` | Build script for the EXE |
| `install.bat` / `start.bat` | Setup and launch |
| `backup_stash.bat` | Optional DB/files ZIP helper |
| `requirements.txt` | Python dependencies |
| `UI.png` | README screenshot (also bundled in EXE) |

Local settings are stored in **`app_config.json`** (ignored by git via `.gitignore`); do not commit real endpoints or API keys.

## License

Licensed under the GNU General Public License v3.0 — see **`LICENSE`**.
