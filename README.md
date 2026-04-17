# Stash Scene Marker Editor

Desktop GUI tool (CustomTkinter) for editing Stash scene tags and scene markers through the Stash GraphQL API.

## Screenshot

![UI](UI.png)

## Tested Version

- Stash version: `v0.31.1`

## Features

- Connect to Stash via GraphQL URL + optional API key
- Browse scenes and load scene details quickly
- Edit scene tags (add/remove/overwrite)
- Edit scene markers (create/update/delete)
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

1. Run `install.bat`
2. Run `start.bat`

## Build Onefile EXE (Windows)

Run:

- `build_onefile.bat`

The build uses the PyInstaller spec `packages/stash_scene_marker_editor_onefile.spec` (windowed one-file EXE, no console). The bundle includes `UI.png` next to the app for theme / documentation assets.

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
- `UI.png` - UI screenshot (README) / bundled with the one-file EXE
- `packages/stash_scene_marker_editor_onefile.spec` - PyInstaller one-file build spec
- `install.bat` - dependency setup
- `start.bat` - app launcher
- `backup_stash.bat` - timestamped zip backup helper

## License

This project is licensed under the GNU General Public License v3.0.  
See `LICENSE` for details.
