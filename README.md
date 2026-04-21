# Stash Metadaten Editor

Desktop GUI (CustomTkinter) for editing Stash **scene tags** and **scene markers** via the GraphQL API.

**Repository:** [https://github.com/PepegaSan/Stash_Metadaten_Editor](https://github.com/PepegaSan/Stash_Metadaten_Editor)

## Screenshot

![UI](UI.png)

## Tested Version

- Stash version: `v0.31.1`

## Features

- Connect to Stash via GraphQL URL + optional API key
- Browse scenes and load scene details quickly
- Edit scene tags (add/remove/overwrite)
- Edit scene markers (create/update/delete)
- **Copy markers** between two scenes (Markers tab): enter source + target Stash URLs or numeric scene ids, or use **quick fill** — **loaded scene → source/target**, **clipboard → source/target** — then **Transfer**. **Swap** exchanges the two fields. A **duration hint** appears when both ids are valid (rough length check before copying times). All writes require the backup checkbox like the rest of the app.
- Optional **Player** window (Markers tab): paste a Stash scene URL, preview the local file with OpenCV, press **I** / **O** for start/end + title, then **searchable primary-tag list** (prefix filter); **clicking a tag saves** the marker immediately when the backup checkbox is enabled (requires `opencv-python-headless`; see `requirements.txt`)
- Marker time input supports `HH:MM:SS`, `MM:SS`, and raw seconds
- Batch tools:
  - Remove a tag from all scenes
  - Search by filename/path terms and apply a tag to all matches or only selected matches
- Open current scene directly in Stash browser view
- Built-in backup safety gate for write actions

## Backup Safety (Important)

Before running write actions (tag/marker changes, batch updates), create a backup first.

Use:

- `backup_stash.bat` directly, or
- `Start backup` button in the app header

The app enforces a write lock checkbox that must be enabled each app start before saving.

## Setup

Requirements:

- **Windows** (the included `.bat` helpers are for Windows).
- **Python 3.10+** with the `python` command on `PATH`, or the **`py`** launcher (`py -3`).

Steps:

1. Run **`install.bat`** in the project folder.
   - Choose **Y** for a virtual environment (recommended): creates or reuses **`.venv`** and installs dependencies with **`.venv\Scripts\python.exe -m pip`**.
   - Choose **N** to install into your global Python (uses `python` or `py -3` as detected).
   - You can optionally upgrade **pip** before installing from **`requirements.txt`**.
2. Run **`start.bat`** to launch the app. It prefers **`.venv\Scripts\python.exe`** when present.

Manual setup (optional):

```bat
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -U pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

## Build Onefile EXE (Windows)

Run:

- `build_onefile.bat`

It prefers **`.venv\Scripts\python.exe`**, otherwise **`python`**, otherwise **`py -3`** (same idea as `start.bat` / `install.bat`). It runs **`pip install -r requirements.txt`** so OpenCV/Pillow are present, then upgrades **PyInstaller** and builds.

The build uses the PyInstaller spec `packages/stash_scene_marker_editor_onefile.spec` (windowed one-file EXE, no console). The bundle includes **CustomTkinter**, **`marker_preview_player`** (lazy import), **OpenCV** and **Pillow** data/binaries via `collect_all`, plus `UI.png` for the README screenshot asset.

Output:

- `dist/stash_scene_marker_editor.exe`
- `dist/backup_stash.bat`

Keep `backup_stash.bat` next to the EXE, because the in-app `Start backup` button launches that file.

Note: If `backup_stash.bat` is missing next to the EXE, the app now auto-creates it when you click `Start backup`.

## Usage

1. Enter your Stash URL (for example `http://localhost:9999` or `http://localhost:9999/graphql`)
2. Click `Connect`
3. Work in tabs:
   - `Scenes`: search/load scenes
   - `Tags`: manage scene tags and global tags
   - `Markers`: edit scene markers
   - `Batch`: apply bulk tag operations

## Batch Search Terms

- Single term: `dog`
- Multiple required terms (AND): `cat, dog`
- Empty search field + search button: loads all scenes

## Files

- `app.py` - main GUI app
- `marker_preview_player.py` - optional OpenCV preview window (Markers tab → Player)
- `UI.png` - UI screenshot (README) / bundled with the one-file EXE
- `packages/stash_scene_marker_editor_onefile.spec` - PyInstaller one-file build spec
- `install.bat` - dependency setup
- `start.bat` - app launcher
- `backup_stash.bat` - timestamped zip backup helper

## License

This project is licensed under the GNU General Public License v3.0.  
See `LICENSE` for details.
