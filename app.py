import json
import os
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any, Dict, List, Optional
import webbrowser
import subprocess
import sys

import customtkinter as ctk
import requests
from requests import HTTPError
import tkinter as tk
from tkinter import messagebox
from tkinter import ttk

from theme_palette import PALETTE_DARK, PALETTE_LIGHT

CONFIG_FILE = "app_config.json"
DEFAULT_URL = "http://localhost:9999/graphql"
BACKUP_BAT_CONTENT = r"""@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

rem Timestamp without nested quotes (avoids cmd / for /f parse errors)
for /f "delims=" %%I in ('powershell -NoProfile -ExecutionPolicy Bypass -Command "(Get-Date).ToString('yyyy-MM-dd_HH-mm-ss')"') do set "TS=%%I"
if not defined TS (
  echo ERROR: Could not build timestamp. Is PowerShell available?
  pause
  exit /b 1
)

set "BACKUP_ROOT=%~dp0backups"
set "WORK_DIR=%BACKUP_ROOT%\stash_backup_%TS%"
set "ZIP_FILE=%BACKUP_ROOT%\stash_backup_%TS%.zip"
set "LAST_PATH_FILE=%~dp0backup_stash_last_path.txt"

if not exist "%BACKUP_ROOT%" mkdir "%BACKUP_ROOT%"

echo.
echo ==== Stash Backup Tool ====
echo This script creates a timestamped ZIP in:
echo %BACKUP_ROOT%
echo.

set "DEFAULT_STASH_DIR="
if exist "%LAST_PATH_FILE%" (
  for /f "usebackq delims=" %%A in ("%LAST_PATH_FILE%") do set "DEFAULT_STASH_DIR=%%A"
)

if defined DEFAULT_STASH_DIR (
  echo Last used path: !DEFAULT_STASH_DIR!
  set /p "STASH_DIR_INPUT=Stash data directory - press Enter to reuse last path, or type a new one: "
  if "!STASH_DIR_INPUT!"=="" (
    set "STASH_DIR=!DEFAULT_STASH_DIR!"
  ) else (
    set "STASH_DIR=!STASH_DIR_INPUT!"
  )
) else (
  set /p "STASH_DIR=Enter Stash data directory e.g. C:\Users\YOU\.stash: "
)

if "!STASH_DIR!"=="" (
  echo No path entered. Aborting.
  pause
  exit /b 1
)

if not exist "!STASH_DIR!" (
  echo Directory not found:
  echo !STASH_DIR!
  pause
  exit /b 1
)

>"%LAST_PATH_FILE%" echo !STASH_DIR!

set "DB_FILE="
if exist "!STASH_DIR!\stash-go.sqlite" set "DB_FILE=!STASH_DIR!\stash-go.sqlite"
if not defined DB_FILE (
  for %%F in ("!STASH_DIR!\*.sqlite") do (
    if not defined DB_FILE set "DB_FILE=%%~fF"
  )
)

if not defined DB_FILE (
  echo No SQLite file found. Please verify the path.
  pause
  exit /b 1
)

echo.
echo Found DB:
echo !DB_FILE!
echo.
rem Do not use double quotes inside set /p prompt text (breaks cmd parsing)
set /p "INCLUDE_GENERATED=Include generated folder in backup? [Y/N]: "
if /I "!INCLUDE_GENERATED!"=="Y" goto include_ok
if /I "!INCLUDE_GENERATED!"=="N" goto include_ok
echo Invalid input. Please rerun and enter Y or N.
pause
exit /b 1

:include_ok
echo.
echo Important: stop Stash first for a consistent backup.
set /p "CONTINUE=Continue with backup? [Y/N]: "
if /I "!CONTINUE!"=="Y" goto start_backup
echo Cancelled.
pause
exit /b 0

:start_backup
if exist "%WORK_DIR%" rmdir /s /q "%WORK_DIR%"
mkdir "%WORK_DIR%" 2>nul
if not exist "%WORK_DIR%" (
  echo ERROR: Could not create work folder:
  echo %WORK_DIR%
  pause
  exit /b 1
)

echo [1/4] Copying database...
copy /y "!DB_FILE!" "%WORK_DIR%\" >nul
if errorlevel 1 (
  echo ERROR: Failed to copy database.
  pause
  exit /b 1
)

if exist "!STASH_DIR!\blobs" (
  echo [2/4] Copying blobs...
  robocopy "!STASH_DIR!\blobs" "%WORK_DIR%\blobs" /E /NFL /NDL /NJH /NJS /NC /NS >nul
)

if exist "!STASH_DIR!\metadata" (
  echo [3/4] Copying metadata...
  robocopy "!STASH_DIR!\metadata" "%WORK_DIR%\metadata" /E /NFL /NDL /NJH /NJS /NC /NS >nul
) else (
  echo [3/4] metadata not found - skipped.
)

if /I "!INCLUDE_GENERATED!"=="Y" (
  if exist "!STASH_DIR!\generated" (
    echo [4/4] Copying generated...
    robocopy "!STASH_DIR!\generated" "%WORK_DIR%\generated" /E /NFL /NDL /NJH /NJS /NC /NS >nul
  ) else (
    echo [4/4] generated not found - skipped.
  )
) else (
  echo [4/4] generated skipped.
)

echo.
echo Creating ZIP...
set "PS_WORK=%WORK_DIR%"
set "PS_ZIP=%ZIP_FILE%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Compress-Archive -Path ($env:PS_WORK+'\*') -DestinationPath $env:PS_ZIP -CompressionLevel Optimal -Force"
if errorlevel 1 (
  echo Failed to create ZIP file.
  pause
  exit /b 1
)

echo Cleaning temporary files...
rmdir /s /q "%WORK_DIR%" 2>nul

echo.
echo Backup created successfully:
echo %ZIP_FILE%
echo.
pause
exit /b 0
"""

I18N = {
    "de": {
        "connect": "Verbinden",
        "save_settings": "Einstellungen speichern",
        "not_connected": "Nicht verbunden",
        "write_guard": "Ich habe ein aktuelles Backup erstellt (Pflicht vor Speichern)",
        "start_backup": "Backup starten",
        "tab_scenes": "Szenen",
        "tab_tags": "Tags",
        "tab_markers": "Marker",
        "tab_batch": "Batch",
        "search_scene_ph": "Szene suchen (Titel oder Dateipfad)",
        "search": "Suchen",
        "reload": "Neu laden",
        "scene_count": "Szenen",
        "scene_id_ph": "Szene ID",
        "load": "Laden",
        "open_in_stash": "In Stash öffnen",
        "context_open_stash": "In Stash öffnen",
        "context_open_explorer": "Ordner im Explorer öffnen",
        "ctx_no_path_title": "Kein Dateipfad",
        "ctx_no_path_body": "Für diese Szene ist kein Dateipfad hinterlegt.",
        "ctx_open_folder_failed": "Ordner konnte nicht geöffnet werden",
        "no_scene_loaded": "Keine Szene geladen",
        "tags_loaded_scene": "Tags der geladenen Szene (eine pro Zeile)",
        "load_from_scene": "Aus Szene laden",
        "tag_add_to_scene": "Tag zur Szene hinzufügen",
        "add_to_scene": "Zur Szene hinzufügen",
        "tag_remove_from_scene": "Tag aus Szene entfernen",
        "remove_from_scene": "Aus Szene entfernen",
        "remove_save": "Entfernen + speichern",
        "save_all_scene_tags": "Alle aktuellen Szene-Tags speichern (komplett übernehmen)",
        "new_global_tag_ph": "Neuen globalen Tag eingeben",
        "add_tag": "Tag hinzufügen",
        "select_global_tag_delete": "Globalen Tag zum Löschen auswählen",
        "delete_tag": "Tag löschen",
        "note_tag_marker": "Hinweis: Tags und Marker sind getrennt. Marker können ohne passenden Tag weiter existieren.",
        "load_markers_scene": "Marker aus Szene laden",
        "select_marker": "Marker auswählen",
        "title_ph": "Titel",
        "start_ph": "Start (HH:MM:SS)",
        "end_ph": "Ende (HH:MM:SS)",
        "primary_tag_opt": "Primary Tag (optional)",
        "marker_tag_missing_title": "Tag existiert nicht",
        "marker_tag_missing_body": "Der Primary-Tag „{name}“ ist in Stash noch nicht vorhanden.\nSoll er jetzt automatisch angelegt werden?",
        "new": "Neu",
        "save": "Speichern",
        "delete": "Löschen",
        "batch_ready": "Batch bereit",
        "remove_tag_all_scenes": "Tag global aus allen Szenen entfernen",
        "tag_name_freetext": "Tagname (frei eingeben oder Dropdown)",
        "select_tag_remove": "Tag zum Entfernen wählen",
        "remove_tag_all_btn": "Tag aus allen Szenen entfernen",
        "add_tag_filename": "Tag per Dateiname vergeben",
        "search_terms_ph": "Suchwörter im Dateinamen/Pfad (z.B. katze, hund)",
        "search_matches": "Treffer suchen",
        "select_tag_add": "Tag zum Hinzufügen wählen",
        "scope_all": "Alle Treffer",
        "scope_selected": "Nur ausgewählte",
        "apply_tag_btn": "Tag auf passende Szenen anwenden",
        "matches": "Treffer",
        "select_all": "Alle auswählen",
        "clear_selection": "Keine auswählen",
        "settings_saved": "Einstellungen gespeichert",
        "settings_title": "Einstellungen",
        "settings_close": "Schließen",
        "settings_appearance": "Erscheinungsbild",
        "settings_language": "Sprache",
        "settings_stash_url": "Stash GraphQL-URL",
        "settings_api_key": "API-Schlüssel",
        "graphql_ph": "z. B. http://localhost:9999/graphql",
        "api_key_ph": "optional",
        "stash_url_missing": "Bitte die GraphQL-URL in den Einstellungen (Zahnrad) eintragen.",
        "top_err_url": "GraphQL-URL fehlt — bitte unter Einstellungen (Zahnrad) eintragen.",
        "top_err_api": "API-Zugriff fehlgeschlagen — prüfen Sie den API-Key unter Einstellungen (Zahnrad).",
    },
    "en": {
        "connect": "Connect",
        "save_settings": "Save settings",
        "not_connected": "Not connected",
        "write_guard": "I created a recent backup (required before write actions)",
        "start_backup": "Start backup",
        "tab_scenes": "Scenes",
        "tab_tags": "Tags",
        "tab_markers": "Markers",
        "tab_batch": "Batch",
        "search_scene_ph": "Search scene (title or filepath)",
        "search": "Search",
        "reload": "Reload",
        "scene_count": "scenes",
        "scene_id_ph": "Scene ID",
        "load": "Load",
        "open_in_stash": "Open in Stash",
        "context_open_stash": "Open in Stash",
        "context_open_explorer": "Open folder in File Explorer",
        "ctx_no_path_title": "No file path",
        "ctx_no_path_body": "This scene has no file path in Stash.",
        "ctx_open_folder_failed": "Could not open folder",
        "no_scene_loaded": "No scene loaded",
        "tags_loaded_scene": "Loaded scene tags (one per line)",
        "load_from_scene": "Load from scene",
        "tag_add_to_scene": "Tag to add to scene",
        "add_to_scene": "Add to scene",
        "tag_remove_from_scene": "Tag to remove from scene",
        "remove_from_scene": "Remove from scene",
        "remove_save": "Remove + save",
        "save_all_scene_tags": "Save all current scene tags (overwrite scene tags)",
        "new_global_tag_ph": "Enter new global tag",
        "add_tag": "Add tag",
        "select_global_tag_delete": "Select global tag to delete",
        "delete_tag": "Delete tag",
        "note_tag_marker": "Note: tags and markers are separate. Markers can still exist without a matching tag.",
        "load_markers_scene": "Load markers from scene",
        "select_marker": "Select marker",
        "title_ph": "Title",
        "start_ph": "Start (HH:MM:SS)",
        "end_ph": "End (HH:MM:SS)",
        "primary_tag_opt": "Primary Tag (optional)",
        "marker_tag_missing_title": "Tag does not exist",
        "marker_tag_missing_body": "The primary tag '{name}' does not exist in Stash yet.\nCreate it automatically now?",
        "new": "New",
        "save": "Save",
        "delete": "Delete",
        "batch_ready": "Batch ready",
        "remove_tag_all_scenes": "Remove tag from all scenes",
        "tag_name_freetext": "Tag name (free text or dropdown)",
        "select_tag_remove": "Select tag to remove",
        "remove_tag_all_btn": "Remove tag from all scenes",
        "add_tag_filename": "Add tag by filename search",
        "search_terms_ph": "Search terms in filename/path (e.g. cat, dog)",
        "search_matches": "Search matches",
        "select_tag_add": "Select tag to add",
        "scope_all": "All matches",
        "scope_selected": "Only selected",
        "apply_tag_btn": "Apply tag to matching scenes",
        "matches": "Matches",
        "select_all": "Select all",
        "clear_selection": "Clear selection",
        "settings_saved": "Settings saved",
        "settings_title": "Settings",
        "settings_close": "Close",
        "settings_appearance": "Appearance",
        "settings_language": "Language",
        "settings_stash_url": "Stash GraphQL URL",
        "settings_api_key": "API key",
        "graphql_ph": "e.g. http://localhost:9999/graphql",
        "api_key_ph": "optional",
        "stash_url_missing": "Enter the GraphQL URL in Settings (gear icon).",
        "top_err_url": "GraphQL URL missing — add it in Settings (gear).",
        "top_err_api": "API access failed — check your API key in Settings (gear).",
    },
}

BTN_RADIUS = 10
BTN_HEIGHT_COMPACT = 36
BATCH_MATCH_BTN_W = 220
BATCH_TAG_COMBO_W = 260
TOP_BAR_H = 56
FONT_APP_TITLE = ("Segoe UI Black", 18)
FONT_UI = ("Segoe UI", 14)
FONT_UI_SM = ("Segoe UI", 12)
FONT_SECTION = ("Segoe UI Semibold", 15)
FONT_HINT = ("Segoe UI", 11)
FONT_BTN = ("Segoe UI Black", 10)
FONT_NAV = ("Segoe UI Semibold", 10)
FONT_NAV_ACTIVE = ("Segoe UI Black", 10)
CONN_LED_ON = "#2ecc71"


@dataclass
class SceneItem:
    scene_id: str
    title: str
    date: str
    path: str


class StashClient:
    def __init__(self, endpoint: str, api_key: str = "") -> None:
        self.endpoint = endpoint.strip()
        self.api_key = api_key.strip()

    def configure(self, endpoint: str, api_key: str = "") -> None:
        ep = endpoint.strip().rstrip("/")
        if ep and not ep.lower().endswith("/graphql"):
            ep = ep + "/graphql"
        self.endpoint = ep
        self.api_key = api_key.strip()

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["ApiKey"] = self.api_key
        return headers

    def graphql(self, query: str, variables: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.endpoint:
            raise RuntimeError("GraphQL endpoint is empty.")
        payload = {"query": query, "variables": variables or {}}
        response = requests.post(
            self.endpoint,
            json=payload,
            headers=self._headers(),
            timeout=25,
        )
        try:
            response.raise_for_status()
        except HTTPError as exc:
            snippet = response.text[:600]
            raise RuntimeError(f"HTTP {response.status_code}: {snippet}") from exc
        body = response.json()
        if "errors" in body and body["errors"]:
            first = body["errors"][0]
            msg = first.get("message", "Unknown GraphQL error")
            raise RuntimeError(msg)
        return body.get("data", {})

    def ping(self) -> str:
        query = """
        query Version {
          version {
            version
          }
        }
        """
        data = self.graphql(query)
        version = data.get("version", {}).get("version", "unknown")
        return str(version)

    def find_scenes(self, text: str, page: int = 1, per_page: int = 200) -> List[SceneItem]:
        query = """
        query FindScenes($filter: FindFilterType) {
          findScenes(filter: $filter) {
            scenes {
              id
              title
              date
              files {
                path
              }
            }
          }
        }
        """
        scenes: List[SceneItem] = []
        text_l = text.strip().lower()
        seen_ids = set()
        max_pages = 200
        current_page = max(1, page)

        for _ in range(max_pages):
            variables = {"filter": {"page": current_page, "per_page": per_page}}
            data = self.graphql(query, variables)
            raw = data.get("findScenes", {}).get("scenes", [])
            if not raw:
                break
            for scene in raw:
                scene_id = str(scene.get("id", ""))
                if not scene_id or scene_id in seen_ids:
                    continue
                seen_ids.add(scene_id)
                files = scene.get("files") or []
                path = files[0].get("path", "") if files else ""
                title = str(scene.get("title") or "")
                if text_l and text_l not in title.lower() and text_l not in str(path).lower():
                    continue
                scenes.append(
                    SceneItem(
                        scene_id=scene_id,
                        title=title,
                        date=str(scene.get("date") or ""),
                        path=str(path),
                    )
                )
            if len(raw) < per_page:
                break
            current_page += 1
        return scenes

    def get_all_tags(self) -> List[str]:
        query = """
        query FindTags($filter: FindFilterType) {
          findTags(filter: $filter) {
            tags {
              name
            }
          }
        }
        """
        variables = {"filter": {"per_page": 5000, "sort": "name", "direction": "ASC"}}
        data = self.graphql(query, variables)
        tags = data.get("findTags", {}).get("tags", [])
        out: List[str] = []
        for tag in tags:
            name = str(tag.get("name", "")).strip()
            if name:
                out.append(name)
        return out

    def get_scene_details(self, scene_id: str) -> Dict[str, Any]:
        query = """
        query FindScene($id: ID!) {
          findScene(id: $id) {
            id
            title
            date
            files {
              path
            }
            tags {
              id
              name
            }
            scene_markers {
              id
              title
              seconds
              end_seconds
              primary_tag {
                id
                name
              }
            }
          }
        }
        """
        data = self.graphql(query, {"id": scene_id})
        scene = data.get("findScene")
        if not scene:
            raise RuntimeError("Scene not found.")
        return scene

    def scene_update(self, scene_id: str, tag_ids: Optional[List[str]]) -> None:
        query = """
        mutation SceneUpdate($input: SceneUpdateInput!) {
          sceneUpdate(input: $input) {
            id
          }
        }
        """
        payload: Dict[str, Any] = {"id": scene_id}
        if tag_ids is not None:
            payload["tag_ids"] = tag_ids
        self.graphql(query, {"input": payload})

    def create_marker(
        self,
        scene_id: str,
        title: str,
        seconds: float,
        end_seconds: Optional[float],
        primary_tag_id: Optional[str],
    ) -> None:
        query = """
        mutation SceneMarkerCreate($input: SceneMarkerCreateInput!) {
          sceneMarkerCreate(input: $input) {
            id
          }
        }
        """
        payload: Dict[str, Any] = {
            "scene_id": scene_id,
            "title": title,
            "seconds": seconds,
        }
        if end_seconds is not None:
            payload["end_seconds"] = end_seconds
        if primary_tag_id:
            payload["primary_tag_id"] = primary_tag_id
        self.graphql(query, {"input": payload})

    def update_marker(
        self,
        marker_id: str,
        title: str,
        seconds: float,
        end_seconds: Optional[float],
        primary_tag_id: Optional[str],
    ) -> None:
        query = """
        mutation SceneMarkerUpdate($input: SceneMarkerUpdateInput!) {
          sceneMarkerUpdate(input: $input) {
            id
          }
        }
        """
        payload: Dict[str, Any] = {
            "id": marker_id,
            "title": title,
            "seconds": seconds,
        }
        if end_seconds is not None:
            payload["end_seconds"] = end_seconds
        if primary_tag_id:
            payload["primary_tag_id"] = primary_tag_id
        self.graphql(query, {"input": payload})

    def delete_marker(self, marker_id: str) -> None:
        query = """
        mutation SceneMarkerDestroy($id: ID!) {
          sceneMarkerDestroy(id: $id)
        }
        """
        self.graphql(query, {"id": marker_id})

    def list_tags_with_ids(self) -> Dict[str, str]:
        query = """
        query FindTags($filter: FindFilterType) {
          findTags(filter: $filter) {
            tags {
              id
              name
            }
          }
        }
        """
        data = self.graphql(query, {"filter": {"per_page": 5000}})
        out: Dict[str, str] = {}
        for row in data.get("findTags", {}).get("tags", []):
            name = str(row.get("name", "")).strip()
            tag_id = str(row.get("id", "")).strip()
            if name and tag_id:
                out[name] = tag_id
        return out

    def create_tag(self, name: str) -> str:
        query = """
        mutation TagCreate($input: TagCreateInput!) {
          tagCreate(input: $input) {
            id
            name
          }
        }
        """
        data = self.graphql(query, {"input": {"name": name}})
        created = data.get("tagCreate") or {}
        return str(created.get("id", ""))

    def delete_tag(self, tag_id: str) -> None:
        query = """
        mutation TagDestroy($input: TagDestroyInput!) {
          tagDestroy(input: $input)
        }
        """
        self.graphql(query, {"input": {"id": tag_id}})

    def list_scenes_with_tags(self, per_page: int = 200) -> List[Dict[str, Any]]:
        query = """
        query FindScenes($filter: FindFilterType) {
          findScenes(filter: $filter) {
            scenes {
              id
              title
              files {
                path
              }
              tags {
                name
              }
            }
          }
        }
        """
        out: List[Dict[str, Any]] = []
        seen_ids = set()
        page = 1
        max_pages = 200
        for _ in range(max_pages):
            variables = {"filter": {"page": page, "per_page": per_page}}
            data = self.graphql(query, variables)
            rows = data.get("findScenes", {}).get("scenes", [])
            if not rows:
                break
            for row in rows:
                sid = str(row.get("id", ""))
                if not sid or sid in seen_ids:
                    continue
                seen_ids.add(sid)
                out.append(row)
            if len(rows) < per_page:
                break
            page += 1
        return out


def seconds_to_mmss(value: Any) -> str:
    try:
        total = int(float(value))
    except Exception:
        total = 0
    if total < 0:
        total = 0
    hh = total // 3600
    mm = (total % 3600) // 60
    ss = total % 60
    return f"{hh:02d}:{mm:02d}:{ss:02d}"


def mmss_to_seconds(text: str) -> float:
    raw = text.strip()
    if not raw:
        return 0.0
    if ":" in raw:
        parts = [p.strip() for p in raw.split(":")]
        if len(parts) == 2:
            hh = 0
            mm = int(parts[0] or "0")
            ss = int(parts[1] or "0")
            if mm > 59 or ss > 59:
                raise ValueError("For MM:SS both values must be between 00 and 59")
        elif len(parts) == 3:
            hh = int(parts[0] or "0")
            mm = int(parts[1] or "0")
            ss = int(parts[2] or "0")
            if mm > 59 or ss > 59:
                raise ValueError("For HH:MM:SS, MM and SS must be between 00 and 59")
        else:
            raise ValueError("Time format must be MM:SS or HH:MM:SS")
        if hh < 0 or mm < 0 or ss < 0:
            raise ValueError("Time cannot be negative")
        return float(hh * 3600 + mm * 60 + ss)
    return float(raw)


class App(ctk.CTk):
    def __init__(self) -> None:
        self._themed_buttons: List[tuple[Any, str, int, Optional[int], Optional[tuple]]] = []
        self._load_config()
        self._settings_dialog = None
        self._settings_appearance_seg = None
        self._settings_inner = None
        self._settings_endpoint_entry = None
        self._settings_api_key_entry = None
        self._settings_dialog_labels: list[tuple[ctk.CTkLabel, str]] = []
        self.lang_en_btn: Any = None
        self.lang_de_btn: Any = None
        self._pal: dict[str, str] = dict(PALETTE_LIGHT if self.config_appearance == "light" else PALETTE_DARK)
        if self.config_appearance == "light":
            ctk.set_appearance_mode("light")
        elif self.config_appearance == "system":
            ctk.set_appearance_mode("system")
            self._pal = dict(PALETTE_DARK)
        else:
            ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=self._pal["bg"])
        self._endpoint_var = tk.StringVar(value=self.config_endpoint)
        self._api_key_var = tk.StringVar(value=self.config_api_key)
        self.title("Stash Scene Marker Editor")
        self.geometry("1260x860")

        self.client = StashClient(DEFAULT_URL, "")
        self.scene_rows: List[SceneItem] = []
        self.current_scene: Optional[Dict[str, Any]] = None
        self.tag_name_to_id: Dict[str, str] = {}
        self.marker_option_to_id: Dict[str, str] = {}
        self.scene_line_to_id: Dict[int, str] = {}
        self.marker_line_to_option: Dict[int, str] = {}
        self.batch_scene_matches: List[Dict[str, Any]] = []
        self.batch_index_to_scene_id: Dict[int, str] = {}
        self.batch_scope_all_var = tk.BooleanVar(value=True)
        self.batch_scope_selected_var = tk.BooleanVar(value=False)
        self.lang_code = "en"
        self._scene_list_selected_line: Optional[int] = None
        self._connection_ok = False

        self._appearance = ctk.StringVar(value=self.config_appearance)
        self.status_var = tk.StringVar(value=self.tr("not_connected"))
        self._active_nav = "scenes"
        self._build_ui()
        self._apply_config_to_widgets()
        self._sync_palette()

    def tr(self, key: str) -> str:
        lang_map = I18N.get(self.lang_code, I18N["en"])
        return lang_map.get(key, key)

    def _clear_top_banner(self) -> None:
        if not hasattr(self, "top_alert_label"):
            return
        self.top_alert_label.configure(text="")
        self.top_alert_label.grid_remove()

    def _set_top_banner(self, text: str) -> None:
        if not hasattr(self, "top_alert_label"):
            return
        t = (text or "").strip()
        if not t:
            self._clear_top_banner()
            return
        self.top_alert_label.configure(text=t)
        self.top_alert_label.grid(row=1, column=0, sticky="ew", pady=(4, 0))

    def _format_connect_error(self, exc: BaseException, api_key_used: bool) -> str:
        raw = str(exc).lower()
        if api_key_used and any(
            x in raw for x in ("401", "403", "unauthorized", "forbidden", "apikey", "api key", "invalid api")
        ):
            return self.tr("top_err_api")
        return str(exc)[:280]

    def _apply_connection_led_colors(self) -> None:
        if not hasattr(self, "conn_led"):
            return
        p = self._pal
        col = CONN_LED_ON if self._connection_ok else p["stop"]
        try:
            self.conn_led.configure(fg_color=col, border_color=p["btn_rim"])
        except tk.TclError:
            pass

    def _set_connection_led(self, ok: bool) -> None:
        self._connection_ok = bool(ok)
        self._apply_connection_led_colors()

    def _build_ui(self) -> None:
        self._themed_buttons.clear()
        self._settings_dialog = None
        self._settings_appearance_seg = None
        self._settings_inner = None
        self._settings_endpoint_entry = None
        self._settings_api_key_entry = None
        self._settings_dialog_labels.clear()
        self.lang_en_btn = None
        self.lang_de_btn = None
        p = self._pal
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._frame_top = ctk.CTkFrame(self, fg_color=p["panel"], corner_radius=0, height=TOP_BAR_H)
        self._frame_top.grid(row=0, column=0, sticky="ew")
        self._frame_top.grid_columnconfigure(1, weight=1)

        self._title_label = ctk.CTkLabel(
            self._frame_top,
            text="Stash Scene Marker Editor",
            font=FONT_APP_TITLE,
            text_color=p["text"],
            fg_color="transparent",
        )
        self._title_label.grid(row=0, column=0, padx=(16, 12), pady=10, sticky="w")

        self._top_mid = ctk.CTkFrame(self._frame_top, fg_color="transparent")
        self._top_mid.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        self._top_mid.grid_columnconfigure(0, weight=1)

        self.status_label = ctk.CTkLabel(
            self._top_mid,
            textvariable=self.status_var,
            font=FONT_UI,
            text_color=p["muted"],
            fg_color="transparent",
        )
        self.status_label.grid(row=0, column=0, sticky="ew")

        self.top_alert_label = ctk.CTkLabel(
            self._top_mid,
            text="",
            font=FONT_HINT,
            text_color=p["stop"],
            fg_color="transparent",
            wraplength=520,
            justify="center",
        )
        self.top_alert_label.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        self.top_alert_label.grid_remove()

        actions = ctk.CTkFrame(self._frame_top, fg_color="transparent")
        actions.grid(row=0, column=2, sticky="e", padx=(4, 12), pady=6)

        self.conn_led = ctk.CTkFrame(
            actions,
            width=14,
            height=14,
            corner_radius=7,
            fg_color=p["stop"],
            border_width=1,
            border_color=p["btn_rim"],
        )
        self.conn_led.pack(side="left", padx=(0, 8))
        self.conn_led.pack_propagate(False)

        self._mk_btn(actions, "primary_emphasis", text=self.tr("connect"), command=self.connect, width=120).pack(
            side="left", padx=(0, 6)
        )
        self._mk_btn(actions, "primary", text=self.tr("save_settings"), command=lambda: self._save_config(notify=True), width=120).pack(
            side="left", padx=(0, 6)
        )

        gear_kw = dict(self._button_kw("ghost", height=BTN_HEIGHT_COMPACT, width=40))
        self.gear_btn = ctk.CTkButton(
            actions,
            text="\u2699",
            command=self._open_settings_dialog,
            **gear_kw,
        )
        self.gear_btn.pack(side="left", padx=(8, 0))
        self._themed_buttons.append((self.gear_btn, "ghost", BTN_HEIGHT_COMPACT, 40, None))

        self._frame_body = ctk.CTkFrame(self, fg_color=p["bg"])
        self._frame_body.grid(row=1, column=0, sticky="nsew", padx=12, pady=(8, 10))
        self._frame_body.grid_columnconfigure(1, weight=1)
        self._frame_body.grid_rowconfigure(0, weight=1)

        self._sidebar = ctk.CTkFrame(
            self._frame_body,
            width=200,
            fg_color=p["panel"],
            corner_radius=14,
            border_width=1,
            border_color=p["border"],
        )
        self._sidebar.grid(row=0, column=0, sticky="ns", padx=(0, 10), pady=0)
        self._sidebar.grid_propagate(False)

        self._nav_btns: dict[str, ctk.CTkButton] = {}
        nav_items = [
            ("scenes", self.tr("tab_scenes")),
            ("tags", self.tr("tab_tags")),
            ("markers", self.tr("tab_markers")),
            ("batch", self.tr("tab_batch")),
        ]
        first_nav = True
        for key, lbl in nav_items:
            variant = "nav_active" if key == self._active_nav else "nav_idle"
            btn = ctk.CTkButton(
                self._sidebar,
                text=lbl,
                command=lambda k=key: self._set_nav(k),
                **self._button_kw(variant, height=44),
            )
            py = (14, 6) if first_nav else (4, 6)
            first_nav = False
            btn.pack(fill="x", padx=10, pady=py)
            self._nav_btns[key] = btn

        self._content = ctk.CTkFrame(
            self._frame_body,
            fg_color=p["panel"],
            corner_radius=10,
            border_width=1,
            border_color=p["border"],
        )
        self._content.grid(row=0, column=1, sticky="nsew")
        self._content.grid_columnconfigure(0, weight=1)
        self._content.grid_rowconfigure(1, weight=1)

        self._conn_panel = ctk.CTkFrame(
            self._content,
            fg_color=p["panel_elev"],
            corner_radius=8,
            border_width=1,
            border_color=p["border"],
        )
        self._conn_panel.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 8))
        self._conn_panel.grid_columnconfigure(0, weight=1)

        guard_row = ctk.CTkFrame(self._conn_panel, fg_color="transparent")
        guard_row.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 10))
        guard_row.grid_columnconfigure(0, weight=1)

        self.write_guard_checkbox = ctk.CTkCheckBox(
            guard_row,
            text=self.tr("write_guard"),
            font=FONT_UI_SM,
        )
        self.write_guard_checkbox.grid(row=0, column=0, sticky="w", padx=4, pady=4)
        self.write_guard_checkbox.deselect()
        self._style_checkbox(self.write_guard_checkbox)

        self._mk_btn(
            guard_row,
            "gold",
            text=self.tr("start_backup"),
            command=self.start_backup_script,
            width=160,
        ).grid(row=0, column=1, sticky="e", padx=4, pady=4)

        self._view_area = ctk.CTkFrame(self._content, fg_color="transparent")
        self._view_area.grid(row=1, column=0, sticky="nsew", padx=0, pady=(0, 8))
        self._view_area.grid_columnconfigure(0, weight=1)
        self._view_area.grid_rowconfigure(0, weight=1)

        self.page_scenes = ctk.CTkFrame(self._view_area, fg_color="transparent")
        self.page_tags = ctk.CTkFrame(self._view_area, fg_color="transparent")
        self.page_markers = ctk.CTkFrame(self._view_area, fg_color="transparent")
        self.page_batch = ctk.CTkFrame(self._view_area, fg_color="transparent")
        self._pages = {
            "scenes": self.page_scenes,
            "tags": self.page_tags,
            "markers": self.page_markers,
            "batch": self.page_batch,
        }
        for fr in self._pages.values():
            fr.grid_columnconfigure(0, weight=1)

        self._build_page_scenes(self.page_scenes)
        self._build_page_tags(self.page_tags)
        self._build_page_markers(self.page_markers)
        self._build_page_batch(self.page_batch)
        self._set_nav(self._active_nav)

    def _button_kw(
        self,
        variant: str = "ghost",
        *,
        height: int = 40,
        font: Optional[tuple] = None,
        width: Optional[int] = None,
    ) -> dict[str, Any]:
        p = self._pal
        base_font = font or FONT_BTN
        kw: dict[str, Any] = dict(
            corner_radius=BTN_RADIUS,
            font=base_font,
            height=height,
            border_width=2,
            border_color=p["btn_rim"],
        )
        if width is not None:
            kw["width"] = width
        if variant == "ghost":
            kw.update(fg_color=p["panel_elev"], hover_color=p["border"], text_color=p["text"])
        elif variant == "primary":
            kw.update(
                fg_color=p["cyan_dim"],
                hover_color=p["cyan"],
                text_color=p["text"],
                border_color=p["primary_border"],
            )
        elif variant == "primary_emphasis":
            kw.update(
                fg_color=p["cyan_dim"],
                hover_color=p["cyan"],
                text_color=p["text"],
                border_color=p["primary_border"],
                font=("Segoe UI Black", 11),
            )
        elif variant == "gold":
            kw.update(fg_color=p["gold_dim"], hover_color=p["gold"], text_color=p["text"], border_color=p["btn_rim"])
        elif variant == "success":
            kw.update(
                fg_color=p["gold_dim"],
                hover_color=p["gold"],
                text_color=p["text"],
                border_color=p["primary_border"],
            )
        elif variant == "danger_soft":
            kw.update(
                fg_color=p["panel_elev"],
                hover_color=p["border"],
                text_color=p["stop"],
                border_color=p["btn_rim"],
            )
        elif variant == "nav_idle":
            kw.update(
                fg_color=p["panel_elev"],
                hover_color=p["border"],
                text_color=p["muted"],
                font=FONT_NAV,
            )
        elif variant == "nav_active":
            kw.update(
                fg_color=p["cyan_dim"],
                hover_color=p["cyan"],
                text_color=p["text"],
                border_color=p["cyan"],
                font=FONT_NAV_ACTIVE,
            )
        return kw

    def _mk_btn(
        self,
        parent: Any,
        variant: str,
        *,
        text: str = "",
        command: Any = None,
        height: Optional[int] = None,
        width: Optional[int] = None,
        font: Optional[tuple] = None,
    ) -> ctk.CTkButton:
        h = BTN_HEIGHT_COMPACT if height is None else height
        btn = ctk.CTkButton(parent, text=text, command=command, **self._button_kw(variant, height=h, font=font, width=width))
        self._themed_buttons.append((btn, variant, h, width, font))
        return btn

    def _schedule_entry_placeholder_refresh(self, w: ctk.CTkEntry) -> None:
        self.after(50, lambda wi=w: self._refresh_ctk_entry_draw(wi))

    def _refresh_ctk_entry_draw(self, w: ctk.CTkEntry) -> None:
        try:
            if not w.winfo_exists():
                return
        except tk.TclError:
            return
        draw = getattr(w, "_draw", None)
        if callable(draw):
            try:
                draw(False)
            except TypeError:
                draw()

    def _style_entry(self, w: ctk.CTkEntry) -> None:
        p = self._pal
        try:
            w.configure(placeholder_text_color=p["muted"])
        except tk.TclError:
            pass
        w.configure(fg_color=p["panel_elev"], border_color=p["border"], text_color=p["text"])
        self._schedule_entry_placeholder_refresh(w)

    def _style_combo(self, w: ctk.CTkComboBox) -> None:
        p = self._pal
        w.configure(
            fg_color=p["panel_elev"],
            border_color=p["border"],
            button_color=p["cyan_dim"],
            button_hover_color=p["cyan"],
            text_color=p["text"],
            dropdown_fg_color=p["panel"],
            dropdown_text_color=p["text"],
            dropdown_hover_color=p["border"],
        )

    def _style_textbox(self, w: ctk.CTkTextbox) -> None:
        p = self._pal
        w.configure(
            fg_color=p["panel_elev"],
            border_color=p["border"],
            text_color=p["text"],
        )

    def _configure_scene_list_pointer_cursor(self) -> None:
        inner = self._scene_list_inner()
        if inner is not None:
            try:
                inner.configure(cursor="arrow")
            except tk.TclError:
                pass
        if hasattr(self, "scene_list_text"):
            try:
                self.scene_list_text.configure(cursor="arrow")
            except tk.TclError:
                pass

    def _style_checkbox(self, w: ctk.CTkCheckBox) -> None:
        p = self._pal
        w.configure(
            fg_color=p["panel_elev"],
            text_color=p["stop"],
            border_color=p["border"],
            hover_color=p["border"],
        )

    def _style_scope_checkbox(self, w: ctk.CTkCheckBox) -> None:
        p = self._pal
        w.configure(
            fg_color=p["panel_elev"],
            text_color=p["text"],
            border_color=p["border"],
            hover_color=p["border"],
        )

    def _clear_settings_dialog_refs(self) -> None:
        self._settings_dialog = None
        self._settings_appearance_seg = None
        self._settings_inner = None
        self._settings_endpoint_entry = None
        self._settings_api_key_entry = None
        self._settings_dialog_labels.clear()
        self.lang_en_btn = None
        self.lang_de_btn = None

    def _sync_vars_from_settings_entries_if_alive(self) -> None:
        """Dialog entries must not use textvariable: destroyed CTkEntry traces would still fire on .set()."""
        w_ep = getattr(self, "_settings_endpoint_entry", None)
        w_ak = getattr(self, "_settings_api_key_entry", None)
        if w_ep is not None:
            try:
                if w_ep.winfo_exists():
                    self._endpoint_var.set(w_ep.get())
            except tk.TclError:
                pass
        if w_ak is not None:
            try:
                if w_ak.winfo_exists():
                    self._api_key_var.set(w_ak.get())
            except tk.TclError:
                pass

    def _populate_settings_entries_from_vars(self) -> None:
        w_ep = getattr(self, "_settings_endpoint_entry", None)
        w_ak = getattr(self, "_settings_api_key_entry", None)
        if w_ep is not None:
            try:
                if w_ep.winfo_exists():
                    w_ep.delete(0, "end")
                    w_ep.insert(0, self._endpoint_var.get())
            except tk.TclError:
                pass
        if w_ak is not None:
            try:
                if w_ak.winfo_exists():
                    w_ak.delete(0, "end")
                    w_ak.insert(0, self._api_key_var.get())
            except tk.TclError:
                pass

    def _on_settings_dialog_destroy(self, event: tk.Event) -> None:
        dlg = getattr(self, "_settings_dialog", None)
        if dlg is None or event.widget is not dlg:
            return
        self._clear_settings_dialog_refs()

    def _close_settings_dialog(self) -> None:
        self._sync_vars_from_settings_entries_if_alive()
        dlg = getattr(self, "_settings_dialog", None)
        if dlg is not None:
            try:
                dlg.destroy()
            except tk.TclError:
                pass
        self._clear_settings_dialog_refs()

    def _restyle_settings_dialog(self) -> None:
        dlg = getattr(self, "_settings_dialog", None)
        if dlg is None:
            return
        try:
            if not dlg.winfo_exists():
                return
        except tk.TclError:
            return
        p = self._pal
        dlg.configure(fg_color=p["bg"])
        inner = getattr(self, "_settings_inner", None)
        if inner is not None:
            try:
                inner.configure(fg_color=p["bg"])
            except tk.TclError:
                pass
        for lbl, key in list(self._settings_dialog_labels):
            try:
                if lbl.winfo_exists():
                    lbl.configure(text_color=p[key])
            except tk.TclError:
                pass
        for name in ("_settings_endpoint_entry", "_settings_api_key_entry"):
            w = getattr(self, name, None)
            if w is not None:
                try:
                    if w.winfo_exists():
                        self._style_entry(w)
                except tk.TclError:
                    pass

    def _open_settings_dialog(self) -> None:
        dlg = getattr(self, "_settings_dialog", None)
        if dlg is not None:
            try:
                alive = bool(dlg.winfo_exists())
            except tk.TclError:
                alive = False
            if alive:
                try:
                    dlg.wm_deiconify()
                    dlg.lift()
                    dlg.focus_force()
                    return
                except tk.TclError:
                    pass
            self._close_settings_dialog()

        p = self._pal
        self._settings_dialog = ctk.CTkToplevel(self)
        self._settings_dialog.title(self.tr("settings_title"))
        self._settings_dialog.geometry("520x420")
        self._settings_dialog.minsize(460, 380)
        self._settings_dialog.transient(self)
        self._settings_dialog.configure(fg_color=p["bg"])
        self._settings_dialog.protocol("WM_DELETE_WINDOW", self._close_settings_dialog)
        self._settings_dialog.bind("<Destroy>", self._on_settings_dialog_destroy, add="+")

        self._settings_inner = ctk.CTkFrame(self._settings_dialog, fg_color=p["bg"])
        self._settings_inner.pack(fill="both", expand=True, padx=18, pady=18)
        self._settings_inner.grid_columnconfigure(0, weight=1)

        def _lbl(text: str, key: str = "text") -> ctk.CTkLabel:
            lab = ctk.CTkLabel(
                self._settings_inner,
                text=text,
                font=FONT_SECTION,
                text_color=p[key],
                fg_color="transparent",
            )
            self._settings_dialog_labels.append((lab, key))
            return lab

        r = 0
        _lbl(self.tr("settings_appearance")).grid(row=r, column=0, sticky="w", pady=(0, 4))
        r += 1
        self._settings_appearance_seg = ctk.CTkSegmentedButton(
            self._settings_inner,
            values=["dark", "light", "system"],
            variable=self._appearance,
            command=self._on_appearance_change,
            font=FONT_UI_SM,
            fg_color=p["panel"],
            selected_color=p["cyan_dim"],
            selected_hover_color=p["cyan"],
            unselected_color=p["panel"],
            unselected_hover_color=p["border"],
            text_color=p["text"],
        )
        self._settings_appearance_seg.grid(row=r, column=0, sticky="ew", pady=(0, 10))
        r += 1

        _lbl(self.tr("settings_language")).grid(row=r, column=0, sticky="w", pady=(8, 4))
        r += 1
        lang_row = ctk.CTkFrame(self._settings_inner, fg_color="transparent")
        lang_row.grid(row=r, column=0, sticky="w", pady=(0, 10))
        self.lang_en_btn = ctk.CTkButton(
            lang_row,
            text="EN",
            command=lambda: self.on_language_change("en"),
            **self._button_kw("nav_idle", height=BTN_HEIGHT_COMPACT, width=48),
        )
        self.lang_en_btn.grid(row=0, column=0, padx=(0, 6))
        self.lang_de_btn = ctk.CTkButton(
            lang_row,
            text="DE",
            command=lambda: self.on_language_change("de"),
            **self._button_kw("nav_idle", height=BTN_HEIGHT_COMPACT, width=48),
        )
        self.lang_de_btn.grid(row=0, column=1)
        self._update_language_buttons()
        r += 1

        _lbl(self.tr("settings_stash_url")).grid(row=r, column=0, sticky="w", pady=(8, 4))
        r += 1
        self._settings_endpoint_entry = ctk.CTkEntry(
            self._settings_inner,
            placeholder_text=self.tr("graphql_ph"),
            height=36,
        )
        self._settings_endpoint_entry.grid(row=r, column=0, sticky="ew", pady=(0, 8))
        self._style_entry(self._settings_endpoint_entry)
        r += 1

        _lbl(self.tr("settings_api_key")).grid(row=r, column=0, sticky="w", pady=(8, 4))
        r += 1
        self._settings_api_key_entry = ctk.CTkEntry(
            self._settings_inner,
            placeholder_text=self.tr("api_key_ph"),
            show="*",
            height=36,
        )
        self._settings_api_key_entry.grid(row=r, column=0, sticky="ew", pady=(0, 16))
        self._style_entry(self._settings_api_key_entry)
        r += 1
        self._populate_settings_entries_from_vars()

        btn_row = ctk.CTkFrame(self._settings_inner, fg_color="transparent")
        btn_row.grid(row=r, column=0, sticky="ew")
        btn_row.grid_columnconfigure(0, weight=1)
        ctk.CTkButton(
            btn_row,
            text=self.tr("save_settings"),
            command=self._settings_save_and_notify,
            **self._button_kw("primary", width=160),
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))
        ctk.CTkButton(
            btn_row,
            text=self.tr("settings_close"),
            command=self._close_settings_dialog,
            **self._button_kw("ghost", width=120),
        ).grid(row=0, column=1, sticky="e")

        self._settings_dialog.after(80, self._settings_dialog_focus_first)
        self._settings_dialog.after(120, self._settings_dialog_redraw_placeholders)

    def _settings_dialog_redraw_placeholders(self) -> None:
        for w in (getattr(self, "_settings_endpoint_entry", None), getattr(self, "_settings_api_key_entry", None)):
            if w is None:
                continue
            try:
                if w.winfo_exists():
                    self._refresh_ctk_entry_draw(w)
            except tk.TclError:
                pass

    def _settings_dialog_focus_first(self) -> None:
        w = getattr(self, "_settings_endpoint_entry", None)
        if w is not None:
            try:
                if w.winfo_exists():
                    w.focus_set()
            except tk.TclError:
                pass

    def _settings_save_and_notify(self) -> None:
        self._save_config(notify=True)

    def _apply_ttk_treeview_style(self) -> None:
        p = self._pal
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Treeview",
            background=p["panel_elev"],
            fieldbackground=p["panel_elev"],
            foreground=p["text"],
            bordercolor=p["border"],
            borderwidth=1,
            rowheight=24,
        )
        style.configure("Treeview.Heading", background=p["panel"], foreground=p["text"], bordercolor=p["border"])
        style.map("Treeview", background=[("selected", p["cyan_dim"])], foreground=[("selected", p["text"])])

    def _style_batch_listbox(self) -> None:
        if not hasattr(self, "batch_results_listbox"):
            return
        p = self._pal
        self.batch_results_listbox.configure(
            bg=p["panel_elev"],
            fg=p["text"],
            selectbackground=p["cyan_dim"],
            selectforeground=p["text"],
            highlightthickness=0,
        )
        if hasattr(self, "batch_results_scrollbar"):
            self.batch_results_scrollbar.configure(
                bg=p["panel"],
                troughcolor=p["panel_elev"],
                activebackground=p["border"],
            )

    def _restyle_form_widgets(self) -> None:
        pairs: list[tuple[str, str]] = [
            ("scene_search_entry", "entry"),
            ("scene_id_entry", "entry"),
            ("new_global_tag_entry", "entry"),
            ("batch_remove_tag_entry", "entry"),
            ("batch_filename_keyword_entry", "entry"),
            ("batch_add_tag_entry", "entry"),
            ("marker_title_entry", "entry"),
            ("marker_start_entry", "entry"),
            ("marker_end_entry", "entry"),
        ]
        for name, kind in pairs:
            w = getattr(self, name, None)
            if w is None:
                continue
            if kind == "entry":
                self._style_entry(w)
        combos = [
            "scene_tag_add_combo",
            "scene_tag_remove_combo",
            "delete_global_tag_combo",
            "marker_selector",
            "marker_tag_combo",
            "batch_remove_tag_combo",
            "batch_add_tag_combo",
        ]
        for name in combos:
            w = getattr(self, name, None)
            if w is not None:
                self._style_combo(w)
        for name in ("scene_list_text", "tags_text", "marker_list_text"):
            w = getattr(self, name, None)
            if w is not None:
                self._style_textbox(w)
        for name in ("batch_scope_all_checkbox", "batch_scope_selected_checkbox"):
            w = getattr(self, name, None)
            if w is not None:
                self._style_scope_checkbox(w)
        self._configure_scene_list_pointer_cursor()
        if hasattr(self, "write_guard_checkbox"):
            self._style_checkbox(self.write_guard_checkbox)

    def _refresh_nav_buttons_palette(self) -> None:
        if not hasattr(self, "_nav_btns"):
            return
        for key, btn in self._nav_btns.items():
            variant = "nav_active" if key == self._active_nav else "nav_idle"
            btn.configure(**self._button_kw(variant, height=44))

    def _on_appearance_change(self, _value: str) -> None:
        self._sync_palette()
        self._save_config(notify=False)

    def _sync_palette(self) -> None:
        choice = (self._appearance.get() or "dark").strip().lower() if hasattr(self, "_appearance") else "dark"
        if choice == "light":
            self._pal = dict(PALETTE_LIGHT)
            ctk.set_appearance_mode("light")
        elif choice == "system":
            ctk.set_appearance_mode("system")
            self._pal = dict(PALETTE_DARK)
        else:
            self._pal = dict(PALETTE_DARK)
            ctk.set_appearance_mode("dark")
        p = self._pal
        if not hasattr(self, "_frame_top"):
            return
        self.configure(fg_color=p["bg"])
        self._frame_top.configure(fg_color=p["panel"])
        self._frame_body.configure(fg_color=p["bg"])
        self._sidebar.configure(fg_color=p["panel"], border_color=p["border"])
        self._content.configure(fg_color=p["panel"], border_color=p["border"])
        self._conn_panel.configure(fg_color=p["panel_elev"], border_color=p["border"])
        self._title_label.configure(text_color=p["text"])
        self.status_label.configure(text_color=p["muted"])
        if hasattr(self, "top_alert_label"):
            self.top_alert_label.configure(text_color=p["stop"])
        self._apply_connection_led_colors()
        alive_tb: List[tuple[Any, str, int, Optional[int], Optional[tuple]]] = []
        for tup in self._themed_buttons:
            try:
                if tup[0].winfo_exists():
                    alive_tb.append(tup)
            except Exception:
                continue
        self._themed_buttons = alive_tb
        for btn, variant, h, w, font in self._themed_buttons:
            btn.configure(**self._button_kw(variant, height=h, font=font, width=w))
        self._refresh_nav_buttons_palette()
        self._update_language_buttons()
        seg = getattr(self, "_settings_appearance_seg", None)
        if seg is not None:
            try:
                if seg.winfo_exists():
                    seg.configure(
                        fg_color=p["panel"],
                        selected_color=p["cyan_dim"],
                        selected_hover_color=p["cyan"],
                        unselected_color=p["panel"],
                        unselected_hover_color=p["border"],
                        text_color=p["text"],
                    )
            except tk.TclError:
                pass
        self._restyle_form_widgets()
        self._style_batch_listbox()
        self._apply_ttk_treeview_style()
        self._restyle_status_labels()
        if hasattr(self, "batch_results_frame"):
            self.batch_results_frame.configure(fg_color=p["panel_elev"], border_color=p["border"])
        self._apply_scene_list_selection_style()
        self._restyle_settings_dialog()

    def _scene_list_inner(self) -> Optional[tk.Text]:
        if not hasattr(self, "scene_list_text"):
            return None
        inner = getattr(self.scene_list_text, "_textbox", None)
        return inner if isinstance(inner, tk.Text) else None

    def _apply_scene_list_selection_style(self) -> None:
        inner = self._scene_list_inner()
        if inner is None:
            return
        pal = self._pal
        inner.tag_configure("scene_sel", background=pal["cyan_dim"], foreground=pal["text"])

    def _clear_scene_list_selection(self) -> None:
        self._scene_list_selected_line = None
        inner = self._scene_list_inner()
        if inner is None:
            return
        self.scene_list_text.configure(state="normal")
        inner.tag_remove("scene_sel", "1.0", "end")
        self.scene_list_text.configure(state="disabled")

    def _set_scene_list_selection_line(self, line: int) -> None:
        inner = self._scene_list_inner()
        if inner is None:
            return
        self.scene_list_text.configure(state="normal")
        inner.tag_remove("scene_sel", "1.0", "end")
        inner.tag_add("scene_sel", f"{line}.0", f"{line}.end")
        self.scene_list_text.configure(state="disabled")

    def _restyle_status_labels(self) -> None:
        p = self._pal
        mapping = (
            ("scene_count_label", "text"),
            ("scene_meta_label", "muted"),
            ("tags_status", "muted"),
            ("marker_status", "muted"),
            ("batch_status", "muted"),
            ("batch_results_label", "text"),
        )
        for name, key in mapping:
            w = getattr(self, name, None)
            if w is not None:
                w.configure(text_color=p[key])
        if hasattr(self, "top_alert_label"):
            self.top_alert_label.configure(text_color=p["stop"])

    def _set_nav(self, key: str) -> None:
        self._active_nav = key
        for k, fr in self._pages.items():
            if k == key:
                fr.grid(row=0, column=0, sticky="nsew")
            else:
                fr.grid_remove()
        self._refresh_nav_buttons_palette()

    def _build_page_scenes(self, tab: ctk.CTkFrame) -> None:
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        search_bar = ctk.CTkFrame(tab, fg_color="transparent")
        search_bar.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        search_bar.grid_columnconfigure(1, weight=1)

        self.scene_search_entry = ctk.CTkEntry(search_bar, placeholder_text=self.tr("search_scene_ph"))
        self.scene_search_entry.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        self._style_entry(self.scene_search_entry)
        self._mk_btn(search_bar, "primary", text=self.tr("search"), command=self.search_scenes).grid(row=0, column=2, padx=8, pady=6)
        self._mk_btn(search_bar, "ghost", text=self.tr("reload"), command=self.reload_current_scene).grid(
            row=0, column=3, padx=8, pady=6
        )
        self.scene_id_entry = ctk.CTkEntry(search_bar, placeholder_text=self.tr("scene_id_ph"))
        self.scene_id_entry.grid(row=1, column=1, sticky="ew", padx=8, pady=(0, 6))
        self._style_entry(self.scene_id_entry)
        self._mk_btn(search_bar, "primary_emphasis", text=self.tr("load"), command=self.load_scene_by_id).grid(
            row=1, column=2, padx=8, pady=(0, 6)
        )
        self._mk_btn(search_bar, "ghost", text=self.tr("open_in_stash"), command=self.open_scene_in_stash).grid(
            row=1, column=3, padx=8, pady=(0, 6)
        )

        p = self._pal
        self.scene_count_label = ctk.CTkLabel(
            tab, text=f"0 {self.tr('scene_count')}", font=FONT_UI, text_color=p["text"], fg_color="transparent"
        )
        self.scene_count_label.grid(row=1, column=0, sticky="w", padx=10)

        self.scene_list_text = ctk.CTkTextbox(tab)
        self.scene_list_text.grid(row=2, column=0, sticky="nsew", padx=8, pady=8)
        self.scene_list_text.configure(state="disabled")
        self._style_textbox(self.scene_list_text)
        self.scene_list_text.bind("<ButtonRelease-1>", self.on_scene_list_click)
        self.after(0, self._wire_scene_match_list)

        self.scene_meta_label = ctk.CTkLabel(
            tab, text=self.tr("no_scene_loaded"), font=FONT_UI, text_color=p["muted"], fg_color="transparent"
        )
        self.scene_meta_label.grid(row=3, column=0, sticky="w", padx=10, pady=(0, 8))

    def _build_page_tags(self, tab: ctk.CTkFrame) -> None:
        p = self._pal
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        top.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            top,
            text=self.tr("tags_loaded_scene"),
            font=FONT_SECTION,
            text_color=p["text"],
            fg_color="transparent",
        ).grid(row=0, column=0, sticky="w", padx=8, pady=6)
        self._mk_btn(top, "primary", text=self.tr("load_from_scene"), command=self.load_tags_from_scene).grid(
            row=0, column=1, sticky="e", padx=8, pady=6
        )

        self.tags_text = ctk.CTkTextbox(tab)
        self.tags_text.grid(row=2, column=0, sticky="nsew", padx=8, pady=8)
        self._style_textbox(self.tags_text)
        self.tags_text.bind("<ButtonRelease-1>", self.on_tags_text_click)

        scene_tag_tools = ctk.CTkFrame(tab, fg_color="transparent")
        scene_tag_tools.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        scene_tag_tools.grid_columnconfigure(1, weight=1)
        self.scene_tag_add_combo = ctk.CTkComboBox(scene_tag_tools, values=[""])
        self.scene_tag_add_combo.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        self.scene_tag_add_combo.set(self.tr("tag_add_to_scene"))
        self._style_combo(self.scene_tag_add_combo)
        self._mk_btn(scene_tag_tools, "primary_emphasis", text=self.tr("add_to_scene"), command=self.add_scene_tag_to_editor).grid(
            row=0, column=2, padx=8, pady=6
        )

        self.scene_tag_remove_combo = ctk.CTkComboBox(scene_tag_tools, values=[""])
        self.scene_tag_remove_combo.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        self.scene_tag_remove_combo.set(self.tr("tag_remove_from_scene"))
        self._style_combo(self.scene_tag_remove_combo)
        self._mk_btn(
            scene_tag_tools, "ghost", text=self.tr("remove_from_scene"), command=self.remove_scene_tag_from_editor
        ).grid(row=1, column=2, padx=8, pady=6)
        self._mk_btn(
            scene_tag_tools,
            "danger_soft",
            text=self.tr("remove_save"),
            command=self.remove_scene_tag_and_save,
        ).grid(row=1, column=3, padx=8, pady=6)
        self._mk_btn(
            scene_tag_tools,
            "primary_emphasis",
            text=self.tr("save_all_scene_tags"),
            command=self.save_scene_tags,
        ).grid(row=2, column=0, columnspan=4, sticky="ew", padx=8, pady=(4, 6))

        manage = ctk.CTkFrame(tab, fg_color="transparent")
        manage.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 8))
        manage.grid_columnconfigure(1, weight=1)
        manage.grid_columnconfigure(3, weight=1)

        self.new_global_tag_entry = ctk.CTkEntry(manage, placeholder_text=self.tr("new_global_tag_ph"))
        self.new_global_tag_entry.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        self._style_entry(self.new_global_tag_entry)
        self._mk_btn(manage, "success", text=self.tr("add_tag"), command=self.create_global_tag).grid(row=0, column=2, padx=8, pady=6)

        self.delete_global_tag_combo = ctk.CTkComboBox(manage, values=[""])
        self.delete_global_tag_combo.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        self.delete_global_tag_combo.set(self.tr("select_global_tag_delete"))
        self._style_combo(self.delete_global_tag_combo)
        self._mk_btn(manage, "danger_soft", text=self.tr("delete_tag"), command=self.delete_global_tag).grid(
            row=1, column=2, padx=8, pady=6
        )
        ctk.CTkLabel(
            manage,
            text=self.tr("note_tag_marker"),
            font=FONT_HINT,
            text_color=p["muted"],
            fg_color="transparent",
        ).grid(row=2, column=0, columnspan=4, sticky="w", padx=8, pady=(0, 6))

        self.tags_status = ctk.CTkLabel(
            tab, text=self.tr("no_scene_loaded"), font=FONT_UI, text_color=p["muted"], fg_color="transparent"
        )
        self.tags_status.grid(row=4, column=0, sticky="w", padx=10, pady=(0, 8))

    def _build_page_markers(self, tab: ctk.CTkFrame) -> None:
        p = self._pal
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_columnconfigure(1, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(tab, fg_color="transparent")
        left.grid(row=0, column=0, rowspan=1, sticky="nsew", padx=8, pady=8)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)

        self._mk_btn(left, "primary", text=self.tr("load_markers_scene"), command=self.load_markers_from_scene).grid(
            row=0, column=0, sticky="ew", padx=8, pady=8
        )
        self.marker_list_text = ctk.CTkTextbox(left)
        self.marker_list_text.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))
        self.marker_list_text.configure(state="disabled")
        self._style_textbox(self.marker_list_text)
        self.marker_list_text.bind("<ButtonRelease-1>", self.on_marker_list_click)

        right = ctk.CTkFrame(tab, fg_color="transparent")
        right.grid(row=0, column=1, rowspan=1, sticky="nsew", padx=8, pady=8)
        right.grid_columnconfigure(1, weight=1)

        self.marker_selector = ctk.CTkComboBox(right, values=[], command=self.on_select_marker)
        self.marker_selector.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        self.marker_selector.set(self.tr("select_marker"))
        self._style_combo(self.marker_selector)

        self.marker_title_entry = ctk.CTkEntry(right, placeholder_text=self.tr("title_ph"))
        self.marker_title_entry.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        self._style_entry(self.marker_title_entry)

        self.marker_start_entry = ctk.CTkEntry(right, placeholder_text=self.tr("start_ph"))
        self.marker_start_entry.grid(row=2, column=1, sticky="ew", padx=8, pady=6)
        self._style_entry(self.marker_start_entry)

        self.marker_end_entry = ctk.CTkEntry(right, placeholder_text=self.tr("end_ph"))
        self.marker_end_entry.grid(row=3, column=1, sticky="ew", padx=8, pady=6)
        self._style_entry(self.marker_end_entry)

        self.marker_tag_combo = ctk.CTkComboBox(right, values=[])
        self.marker_tag_combo.grid(row=4, column=1, sticky="ew", padx=8, pady=6)
        self.marker_tag_combo.set(self.tr("primary_tag_opt"))
        self._style_combo(self.marker_tag_combo)

        btns = ctk.CTkFrame(right, fg_color="transparent")
        btns.grid(row=5, column=0, columnspan=2, sticky="ew", padx=8, pady=8)
        btns.grid_columnconfigure((0, 1, 2), weight=1)

        self._mk_btn(btns, "ghost", text=self.tr("new"), command=self.new_marker_form).grid(row=0, column=0, sticky="ew", padx=4, pady=4)
        self._mk_btn(btns, "primary_emphasis", text=self.tr("save"), command=self.save_marker).grid(
            row=0, column=1, sticky="ew", padx=4, pady=4
        )
        self._mk_btn(btns, "danger_soft", text=self.tr("delete"), command=self.delete_selected_marker).grid(
            row=0, column=2, sticky="ew", padx=4, pady=4
        )

        self.marker_status = ctk.CTkLabel(
            right, text=self.tr("no_scene_loaded"), font=FONT_UI, text_color=p["muted"], fg_color="transparent"
        )
        self.marker_status.grid(row=6, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))

    def _build_page_batch(self, tab: ctk.CTkFrame) -> None:
        p = self._pal
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        remove_frame = ctk.CTkFrame(tab, fg_color="transparent")
        remove_frame.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        remove_frame.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            remove_frame,
            text=self.tr("remove_tag_all_scenes"),
            font=FONT_SECTION,
            text_color=p["text"],
            fg_color="transparent",
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(6, 2))
        self.batch_remove_tag_entry = ctk.CTkEntry(remove_frame, placeholder_text=self.tr("tag_name_freetext"))
        self.batch_remove_tag_entry.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 6))
        self._style_entry(self.batch_remove_tag_entry)
        remove_select_row = ctk.CTkFrame(remove_frame, fg_color="transparent")
        remove_select_row.grid(row=2, column=1, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        self.batch_remove_tag_combo = ctk.CTkComboBox(remove_select_row, values=[""], width=BATCH_TAG_COMBO_W)
        self.batch_remove_tag_combo.grid(row=0, column=0, sticky="w")
        self.batch_remove_tag_combo.set(self.tr("select_tag_remove"))
        self._style_combo(self.batch_remove_tag_combo)
        self._mk_btn(
            remove_select_row,
            "danger_soft",
            text=self.tr("remove_tag_all_btn"),
            command=self.batch_remove_tag_all_scenes,
            width=BATCH_MATCH_BTN_W,
        ).grid(row=0, column=1, padx=(4, 0), sticky="w")

        add_frame = ctk.CTkFrame(tab, fg_color="transparent")
        add_frame.grid(row=1, column=0, sticky="ew", padx=8, pady=8)
        add_frame.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            add_frame,
            text=self.tr("add_tag_filename"),
            font=FONT_SECTION,
            text_color=p["text"],
            fg_color="transparent",
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(6, 2))
        self.batch_filename_keyword_entry = ctk.CTkEntry(
            add_frame, placeholder_text=self.tr("search_terms_ph"), height=BTN_HEIGHT_COMPACT
        )
        self.batch_filename_keyword_entry.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        self._style_entry(self.batch_filename_keyword_entry)
        self._mk_btn(
            add_frame,
            "ghost",
            text=self.tr("search_matches"),
            command=self.batch_search_scenes_by_keyword,
            width=BATCH_MATCH_BTN_W,
        ).grid(row=1, column=2, padx=8, pady=6, sticky="ew")
        self.batch_add_tag_entry = ctk.CTkEntry(add_frame, placeholder_text=self.tr("tag_name_freetext"))
        self.batch_add_tag_entry.grid(row=2, column=0, sticky="ew", padx=8, pady=6)
        self._style_entry(self.batch_add_tag_entry)
        self.batch_add_tag_combo = ctk.CTkComboBox(add_frame, values=[""], width=BATCH_TAG_COMBO_W)
        self.batch_add_tag_combo.grid(row=2, column=1, sticky="w", padx=8, pady=6)
        self.batch_add_tag_combo.set(self.tr("select_tag_add"))
        self._style_combo(self.batch_add_tag_combo)
        scope_row = ctk.CTkFrame(add_frame, fg_color="transparent")
        scope_row.grid(row=2, column=2, sticky="w", padx=8, pady=6)
        self.batch_scope_all_checkbox = ctk.CTkCheckBox(
            scope_row,
            text=self.tr("scope_all"),
            variable=self.batch_scope_all_var,
            command=self._on_batch_scope_all_toggle,
            font=FONT_UI_SM,
        )
        self.batch_scope_all_checkbox.grid(row=0, column=0, sticky="w", padx=(0, 10))
        self._style_scope_checkbox(self.batch_scope_all_checkbox)
        self.batch_scope_selected_checkbox = ctk.CTkCheckBox(
            scope_row,
            text=self.tr("scope_selected"),
            variable=self.batch_scope_selected_var,
            command=self._on_batch_scope_selected_toggle,
            font=FONT_UI_SM,
        )
        self.batch_scope_selected_checkbox.grid(row=0, column=1, sticky="w")
        self._style_scope_checkbox(self.batch_scope_selected_checkbox)
        self._mk_btn(
            add_frame,
            "primary_emphasis",
            text=self.tr("apply_tag_btn"),
            command=self.batch_add_tag_by_filename,
        ).grid(row=2, column=3, padx=8, pady=6, sticky="ew")

        results = ctk.CTkFrame(tab, fg_color="transparent")
        results.grid(row=2, column=0, sticky="nsew", padx=8, pady=8)
        results.grid_columnconfigure(0, weight=1)
        results.grid_rowconfigure(1, weight=1)
        top_row = ctk.CTkFrame(results, fg_color="transparent")
        top_row.grid(row=0, column=0, sticky="ew", padx=6, pady=6)
        top_row.grid_columnconfigure(0, weight=1)
        self.batch_results_label = ctk.CTkLabel(
            top_row, text=f"{self.tr('matches')}: 0", font=FONT_UI, text_color=p["text"], fg_color="transparent"
        )
        self.batch_results_label.grid(row=0, column=0, sticky="w", padx=4)
        self._mk_btn(top_row, "ghost", text=self.tr("select_all"), command=self.batch_select_all_matches, width=120).grid(
            row=0, column=1, padx=4
        )
        self._mk_btn(top_row, "ghost", text=self.tr("clear_selection"), command=self.batch_clear_all_matches, width=120).grid(
            row=0, column=2, padx=4
        )

        # Plain CTkFrame (not CTkScrollableFrame): ScrollableFrame sizes from content and
        # would not fill extra vertical space; the Listbox has its own scrollbar.
        self.batch_results_frame = ctk.CTkFrame(
            results,
            fg_color=p["panel_elev"],
            corner_radius=8,
            border_width=1,
            border_color=p["border"],
        )
        self.batch_results_frame.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 6))
        self.batch_results_frame.grid_columnconfigure(0, weight=1)
        self.batch_results_frame.grid_rowconfigure(0, weight=1)
        self.batch_results_listbox = tk.Listbox(
            self.batch_results_frame,
            selectmode=tk.EXTENDED,
            exportselection=False,
            activestyle="none",
        )
        self.batch_results_listbox.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
        self.batch_results_scrollbar = tk.Scrollbar(
            self.batch_results_frame, orient="vertical", command=self.batch_results_listbox.yview
        )
        self.batch_results_scrollbar.grid(row=0, column=1, sticky="ns")
        self.batch_results_listbox.configure(yscrollcommand=self.batch_results_scrollbar.set)
        self.batch_results_listbox.bind("<Button-3>", self.on_batch_list_context_menu)

        self.batch_status = ctk.CTkLabel(
            tab, text=self.tr("batch_ready"), font=FONT_UI, text_color=p["muted"], fg_color="transparent"
        )
        self.batch_status.grid(row=3, column=0, sticky="w", padx=10, pady=(0, 8))

    def _load_config(self) -> None:
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
        self.config_endpoint = str(cfg.get("endpoint", DEFAULT_URL))
        self.config_api_key = str(cfg.get("api_key", ""))
        self.lang_code = str(cfg.get("language", "en")).lower()
        if self.lang_code not in I18N:
            self.lang_code = "en"
        self.config_appearance = str(cfg.get("appearance", "dark")).lower()
        if self.config_appearance not in ("dark", "light", "system"):
            self.config_appearance = "dark"

    def _apply_config_to_widgets(self) -> None:
        self._endpoint_var.set(self.config_endpoint)
        self._api_key_var.set(self.config_api_key)
        self._update_language_buttons()

    def _update_language_buttons(self) -> None:
        en = getattr(self, "lang_en_btn", None)
        de = getattr(self, "lang_de_btn", None)
        if en is None or de is None:
            return
        try:
            if not en.winfo_exists() or not de.winfo_exists():
                return
        except tk.TclError:
            return
        en.configure(
            **self._button_kw(
                "nav_active" if self.lang_code == "en" else "nav_idle",
                height=BTN_HEIGHT_COMPACT,
                width=48,
            )
        )
        de.configure(
            **self._button_kw(
                "nav_active" if self.lang_code == "de" else "nav_idle",
                height=BTN_HEIGHT_COMPACT,
                width=48,
            )
        )

    def _save_config(self, notify: bool = True) -> None:
        self._sync_vars_from_settings_entries_if_alive()
        appearance = self.config_appearance
        if hasattr(self, "_appearance"):
            appearance = (self._appearance.get() or "dark").strip().lower()
            self.config_appearance = appearance
        cfg = {
            "endpoint": self._endpoint_var.get().strip(),
            "api_key": self._api_key_var.get().strip(),
            "language": self.lang_code,
            "appearance": appearance,
        }
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        if notify:
            self.status_var.set(self.tr("settings_saved"))

    def on_language_change(self, new_code: str) -> None:
        if new_code == self.lang_code:
            return
        self._sync_vars_from_settings_entries_if_alive()
        endpoint_val = self._endpoint_var.get().strip()
        api_key_val = self._api_key_var.get().strip()
        search_val = self.scene_search_entry.get().strip() if hasattr(self, "scene_search_entry") else ""
        scene_id_val = self.scene_id_entry.get().strip() if hasattr(self, "scene_id_entry") else ""
        write_guard_val = self.write_guard_checkbox.get() if hasattr(self, "write_guard_checkbox") else 0
        self.lang_code = new_code
        self._save_config()
        for child in self.winfo_children():
            child.destroy()
        self._build_ui()
        self._endpoint_var.set(endpoint_val)
        self._api_key_var.set(api_key_val)
        self.scene_search_entry.delete(0, "end")
        self.scene_search_entry.insert(0, search_val)
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, scene_id_val)
        if write_guard_val:
            self.write_guard_checkbox.select()
        else:
            self.write_guard_checkbox.deselect()
        self._update_language_buttons()
        self.status_var.set("Language switched live" if self.lang_code == "en" else "Sprache live umgestellt")
        self._sync_palette()

    def _is_write_enabled(self) -> bool:
        if self.write_guard_checkbox.get() != 1:
            messagebox.showwarning(
                "Write lock active",
                "Enable the red checkbox first.\n"
                "This confirms that you created a backup.",
            )
            return False
        return True

    def start_backup_script(self) -> None:
        script = self._resolve_backup_script_path()
        if not script.exists():
            try:
                script.write_text(BACKUP_BAT_CONTENT, encoding="utf-8", newline="\r\n")
            except Exception as exc:
                messagebox.showerror("Failed to create backup script", str(exc))
                return
        try:
            subprocess.Popen(["cmd", "/c", "start", "", str(script)])
        except Exception as exc:
            messagebox.showerror("Failed to start backup", str(exc))

    def _resolve_backup_script_path(self) -> Path:
        if getattr(sys, "frozen", False):
            # Running as bundled executable: keep helper next to the EXE.
            return Path(sys.executable).resolve().with_name("backup_stash.bat")
        return Path(__file__).with_name("backup_stash.bat")

    def connect(self) -> None:
        self._sync_vars_from_settings_entries_if_alive()
        endpoint = self._endpoint_var.get().strip()
        api_key = self._api_key_var.get().strip()
        self._clear_top_banner()
        if not endpoint:
            self.status_var.set(self.tr("not_connected"))
            self._set_top_banner(self.tr("top_err_url"))
            self._set_connection_led(False)
            return
        self.client.configure(endpoint, api_key)
        self._endpoint_var.set(self.client.endpoint)
        try:
            version = self.client.ping()
            self.status_var.set(f"Connected: Stash {version}")
            self._clear_top_banner()
            self._set_connection_led(True)
            self._save_config()
            self._refresh_tags_master_list()
            self.scene_search_entry.delete(0, "end")
            self.search_scenes()
        except Exception as exc:
            self.status_var.set(f"Error: {exc}")
            self._set_connection_led(False)
            self._set_top_banner(self._format_connect_error(exc, bool(api_key)))
            messagebox.showerror("Connection failed", str(exc))

    def _require_scene(self) -> Optional[str]:
        if not self.current_scene:
            messagebox.showwarning("No scene", "Please load a scene first.")
            return None
        return str(self.current_scene.get("id", ""))

    def _refresh_tags_master_list(self) -> None:
        try:
            self.tag_name_to_id = self.client.list_tags_with_ids()
        except Exception as exc:
            self.marker_status.configure(text=f"Tag list error: {exc}")
            return
        values = [""] + sorted(self.tag_name_to_id.keys(), key=str.lower)
        self.marker_tag_combo.configure(values=values)
        self.delete_global_tag_combo.configure(values=values)
        self.scene_tag_add_combo.configure(values=values)
        self.batch_remove_tag_combo.configure(values=values)
        self.batch_add_tag_combo.configure(values=values)

    def search_scenes(self) -> None:
        try:
            text = self.scene_search_entry.get().strip()
            scenes = self.client.find_scenes(text)
        except Exception as exc:
            messagebox.showerror("Search failed", str(exc))
            return

        self.scene_rows = scenes
        self.scene_line_to_id = {}
        self._scene_list_selected_line = None
        self.scene_count_label.configure(text=f"{len(scenes)} {self.tr('scene_count')}")
        self.scene_list_text.configure(state="normal")
        self.scene_list_text.delete("1.0", "end")
        for idx, scene in enumerate(scenes, start=1):
            display_title = self._scene_display_title(scene)
            line = f"{idx:03d} | id={scene.scene_id} | {display_title}\n"
            self.scene_list_text.insert("end", line)
            self.scene_line_to_id[idx] = scene.scene_id
        self.scene_list_text.configure(state="disabled")
        self._apply_scene_list_selection_style()

    def on_scene_list_click(self, event: Any) -> None:
        try:
            index = self.scene_list_text.index(f"@{event.x},{event.y}")
            line = int(str(index).split(".", 1)[0])
        except Exception:
            return
        scene_id = self.scene_line_to_id.get(line, "")
        if not scene_id:
            self._clear_scene_list_selection()
            return
        self._scene_list_selected_line = line
        self._set_scene_list_selection_line(line)
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, scene_id)
        self.load_scene_by_id()

    def load_scene_by_id(self) -> None:
        scene_id = self.scene_id_entry.get().strip()
        if not scene_id:
            messagebox.showwarning("Scene ID missing", "Please enter a scene ID.")
            return
        ln = self._scene_list_selected_line
        if ln is not None and self.scene_line_to_id.get(ln) != scene_id:
            self._clear_scene_list_selection()
        try:
            scene = self.client.get_scene_details(scene_id)
            self.current_scene = scene
            files = scene.get("files") or []
            path = files[0].get("path", "") if files else ""
            title = str(scene.get("title") or "(untitled)")
            self.scene_meta_label.configure(text=f"Loaded: {scene_id} | {title} | {path}")
            self.tags_status.configure(text="Scene loaded. Tags can be edited.")
            self.marker_status.configure(text="Scene loaded. Markers can be edited.")
            self.load_tags_from_scene()
            self.load_markers_from_scene()
        except Exception as exc:
            messagebox.showerror("Load failed", str(exc))

    def _wire_scene_match_list(self) -> None:
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        self._configure_scene_list_pointer_cursor()
        inner = self._scene_list_inner()
        if inner is not None:
            inner.bind("<Button-3>", self.on_scene_list_context_menu)

    def on_scene_list_context_menu(self, event: tk.Event) -> Optional[str]:
        inner = self._scene_list_inner()
        if inner is None:
            return "break"
        try:
            index = inner.index(f"@{event.x},{event.y}")
            line = int(str(index).split(".", 1)[0])
        except Exception:
            return "break"
        scene_id = self.scene_line_to_id.get(line, "")
        if not scene_id:
            return "break"
        path = ""
        if 1 <= line <= len(self.scene_rows):
            path = (self.scene_rows[line - 1].path or "").strip()
        self._post_match_context_menu(event, scene_id, path)
        return "break"

    def on_batch_list_context_menu(self, event: tk.Event) -> Optional[str]:
        idx = self.batch_results_listbox.nearest(event.y)
        if idx < 0 or idx >= self.batch_results_listbox.size():
            return "break"
        scene_id = self.batch_index_to_scene_id.get(idx, "")
        if not scene_id:
            return "break"
        path = ""
        if 0 <= idx < len(self.batch_scene_matches):
            scene = self.batch_scene_matches[idx]
            files = scene.get("files") or []
            if files and isinstance(files[0], dict):
                path = str(files[0].get("path", "")).strip()
        self._post_match_context_menu(event, scene_id, path)
        return "break"

    def _post_match_context_menu(self, event: tk.Event, scene_id: str, path: str) -> None:
        menu = tk.Menu(self, tearoff=0)
        sid = scene_id
        pth = path
        menu.add_command(label=self.tr("context_open_stash"), command=lambda s=sid: self.open_scene_in_stash(s))
        menu.add_command(
            label=self.tr("context_open_explorer"),
            command=lambda pt=pth: self._open_folder_in_explorer(pt),
        )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass

    def _open_folder_in_explorer(self, path: str) -> None:
        raw = (path or "").strip()
        if not raw:
            messagebox.showwarning(self.tr("ctx_no_path_title"), self.tr("ctx_no_path_body"))
            return
        try:
            p = Path(raw)
            folder = str(p) if p.is_dir() else str(p.parent)
        except Exception:
            folder = str(PurePath(raw).parent)
        if not folder or folder in (".", ""):
            messagebox.showwarning(self.tr("ctx_no_path_title"), self.tr("ctx_no_path_body"))
            return
        try:
            if sys.platform == "win32":
                os.startfile(folder)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as exc:
            messagebox.showerror(self.tr("ctx_open_folder_failed"), str(exc))

    def open_scene_in_stash(self, scene_id: Optional[str] = None) -> None:
        sid = self.scene_id_entry.get().strip() if scene_id is None else str(scene_id).strip()
        if not sid:
            messagebox.showwarning("Scene ID missing", "Please enter or select a scene ID first.")
            return
        endpoint = self._endpoint_var.get().strip().rstrip("/")
        if not endpoint:
            self._set_top_banner(self.tr("top_err_url"))
            messagebox.showwarning("URL missing", self.tr("stash_url_missing"))
            return
        if endpoint.lower().endswith("/graphql"):
            base = endpoint[: -len("/graphql")]
        else:
            base = endpoint
        url = f"{base}/scenes/{sid}"
        try:
            webbrowser.open(url)
        except Exception as exc:
            messagebox.showerror("Open failed", str(exc))

    def _scene_display_title(self, scene: SceneItem) -> str:
        title = (scene.title or "").strip()
        if title:
            return title
        raw_path = (scene.path or "").strip()
        if raw_path:
            try:
                return PurePath(raw_path).name
            except Exception:
                pass
        return "<no title>"

    def reload_current_scene(self) -> None:
        if not self.current_scene:
            return
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, str(self.current_scene.get("id", "")))
        self.load_scene_by_id()

    def load_tags_from_scene(self) -> None:
        scene_id = self._require_scene()
        if not scene_id:
            return
        tags = self.current_scene.get("tags") or []
        names = [str(t.get("name", "")).strip() for t in tags if isinstance(t, dict)]
        names = sorted([n for n in names if n], key=str.lower)
        self.tags_text.delete("1.0", "end")
        if names:
            self.tags_text.insert("1.0", "\n".join(names))
        self.tags_status.configure(text=f"{len(names)} tags loaded")
        self._refresh_scene_tag_remove_combo(names)

    def save_scene_tags(self) -> None:
        if not self._is_write_enabled():
            return
        scene_id = self._require_scene()
        if not scene_id:
            return
        raw = self.tags_text.get("1.0", "end").splitlines()
        names: List[str] = []
        for line in raw:
            name = line.strip()
            if name and name not in names:
                names.append(name)
        missing = [n for n in names if n not in self.tag_name_to_id]
        if missing:
            messagebox.showerror(
                "Unknown tags",
                "These tags do not exist in Stash yet:\n- " + "\n- ".join(missing),
            )
            return
        try:
            tag_ids = [self.tag_name_to_id[n] for n in names]
            self.client.scene_update(scene_id, tag_ids)
            self.tags_status.configure(text=f"Tags saved ({len(tag_ids)})")
            self.reload_current_scene()
        except Exception as exc:
            messagebox.showerror("Failed to save tags", str(exc))

    def _refresh_scene_tag_remove_combo(self, names: Optional[List[str]] = None) -> None:
        tag_names = names
        if tag_names is None:
            raw = self.tags_text.get("1.0", "end").splitlines()
            tag_names = sorted({line.strip() for line in raw if line.strip()}, key=str.lower)
        values = tag_names or [""]
        self.scene_tag_remove_combo.configure(values=values)
        self.scene_tag_remove_combo.set(values[0] if values else "")

    def on_tags_text_click(self, event: Any) -> None:
        try:
            index = self.tags_text.index(f"@{event.x},{event.y}")
            line_no = int(str(index).split(".", 1)[0])
            line_text = self.tags_text.get(f"{line_no}.0", f"{line_no}.end").strip()
        except Exception:
            return
        if not line_text:
            return
        self.scene_tag_remove_combo.set(line_text)

    def remove_scene_tag_from_editor(self) -> None:
        tag_name = self.scene_tag_remove_combo.get().strip()
        if not tag_name:
            messagebox.showwarning("No selection", "Please select a scene tag.")
            return
        raw = self.tags_text.get("1.0", "end").splitlines()
        remaining = [line.strip() for line in raw if line.strip() and line.strip() != tag_name]
        self.tags_text.delete("1.0", "end")
        if remaining:
            self.tags_text.insert("1.0", "\n".join(remaining))
        self._refresh_scene_tag_remove_combo(sorted(remaining, key=str.lower))
        self.tags_status.configure(text=f"Tag removed from editor: {tag_name} (then save tags)")

    def remove_scene_tag_and_save(self) -> None:
        tag_name = self.scene_tag_remove_combo.get().strip()
        if not tag_name:
            messagebox.showwarning("No selection", "Please select a scene tag.")
            return
        self.remove_scene_tag_from_editor()
        self.save_scene_tags()

    def add_scene_tag_to_editor(self) -> None:
        tag_name = self.scene_tag_add_combo.get().strip()
        if not tag_name:
            messagebox.showwarning("No selection", "Please select or type a tag.")
            return
        raw = self.tags_text.get("1.0", "end").splitlines()
        names = [line.strip() for line in raw if line.strip()]
        if tag_name in names:
            self.tags_status.configure(text=f"Tag already in scene: {tag_name}")
            self._refresh_scene_tag_remove_combo(sorted(names, key=str.lower))
            return
        names.append(tag_name)
        names = sorted(set(names), key=str.lower)
        self.tags_text.delete("1.0", "end")
        self.tags_text.insert("1.0", "\n".join(names))
        self._refresh_scene_tag_remove_combo(names)
        self.tags_status.configure(text=f"Tag added to scene: {tag_name} (then save tags)")

    def create_global_tag(self) -> None:
        if not self._is_write_enabled():
            return
        name = self.new_global_tag_entry.get().strip()
        if not name:
            messagebox.showwarning("Name missing", "Please enter a tag name.")
            return
        if name in self.tag_name_to_id:
            messagebox.showinfo("Already exists", "Tag already exists.")
            return
        try:
            self.client.create_tag(name)
            self.new_global_tag_entry.delete(0, "end")
            self._refresh_tags_master_list()
            self.tags_status.configure(text=f"Global tag created: {name}")
        except Exception as exc:
            messagebox.showerror("Failed to create tag", str(exc))

    def delete_global_tag(self) -> None:
        if not self._is_write_enabled():
            return
        name = self.delete_global_tag_combo.get().strip()
        if not name:
            messagebox.showwarning("No selection", "Please select a global tag.")
            return
        tag_id = self.tag_name_to_id.get(name)
        if not tag_id:
            messagebox.showerror("Error", "Tag ID could not be resolved.")
            return
        if not messagebox.askyesno("Delete tag", f"Delete global tag '{name}'?"):
            return
        try:
            self.client.delete_tag(tag_id)
            self._refresh_tags_master_list()
            self.tags_status.configure(text=f"Global tag deleted: {name}")
            if self.current_scene:
                self.reload_current_scene()
        except Exception as exc:
            messagebox.showerror("Failed to delete tag", str(exc))

    def _marker_lines(self, markers: List[Dict[str, Any]]) -> List[str]:
        lines: List[str] = []
        for idx, marker in enumerate(markers, start=1):
            title = str(marker.get("title") or "")
            sec = seconds_to_mmss(marker.get("seconds", 0))
            end_sec = seconds_to_mmss(marker.get("end_seconds", marker.get("seconds", 0)))
            primary = marker.get("primary_tag") or {}
            ptag = str(primary.get("name") or "")
            lines.append(f"{idx:03d} | {sec}->{end_sec} | {title} | {ptag}")
        return lines

    def load_markers_from_scene(self) -> None:
        scene_id = self._require_scene()
        if not scene_id:
            return
        markers = self.current_scene.get("scene_markers") or []

        options: List[str] = []
        self.marker_option_to_id = {}
        for idx, marker in enumerate(markers, start=1):
            marker_id = str(marker.get("id", ""))
            title = str(marker.get("title") or "")
            sec = seconds_to_mmss(marker.get("seconds", 0))
            end_sec = seconds_to_mmss(marker.get("end_seconds", marker.get("seconds", 0)))
            option = f"{idx:03d} | {title} | {sec}->{end_sec} | id={marker_id}"
            options.append(option)
            self.marker_option_to_id[option] = marker_id

        self.marker_selector.configure(values=options or [""])
        if options:
            self.marker_selector.set(options[0])
            self.on_select_marker(options[0])
        else:
            self.marker_selector.set("")
            self.new_marker_form()

        self.marker_list_text.configure(state="normal")
        self.marker_list_text.delete("1.0", "end")
        self.marker_line_to_option = {}
        markers_count = len(markers)
        for idx in range(markers_count):
            if idx < len(options):
                self.marker_line_to_option[idx + 1] = options[idx]
        for line in self._marker_lines(markers):
            self.marker_list_text.insert("end", line + "\n")
        self.marker_list_text.configure(state="disabled")
        self.marker_status.configure(text=f"{len(markers)} markers loaded")

    def on_marker_list_click(self, event: Any) -> None:
        try:
            index = self.marker_list_text.index(f"@{event.x},{event.y}")
            line = int(str(index).split(".", 1)[0])
        except Exception:
            return
        option = self.marker_line_to_option.get(line, "")
        if not option:
            return
        self.marker_selector.set(option)
        self.on_select_marker(option)

    def _find_marker_by_id(self, marker_id: str) -> Optional[Dict[str, Any]]:
        if not self.current_scene:
            return None
        markers = self.current_scene.get("scene_markers") or []
        for marker in markers:
            if str(marker.get("id", "")) == marker_id:
                return marker
        return None

    def on_select_marker(self, option: str) -> None:
        marker_id = self.marker_option_to_id.get(option)
        if not marker_id:
            return
        marker = self._find_marker_by_id(marker_id)
        if not marker:
            return
        self.marker_title_entry.delete(0, "end")
        self.marker_title_entry.insert(0, str(marker.get("title") or ""))
        self.marker_start_entry.delete(0, "end")
        self.marker_start_entry.insert(0, seconds_to_mmss(marker.get("seconds", 0)))
        self.marker_end_entry.delete(0, "end")
        self.marker_end_entry.insert(0, seconds_to_mmss(marker.get("end_seconds", marker.get("seconds", 0))))
        primary = marker.get("primary_tag") or {}
        self.marker_tag_combo.set(str(primary.get("name") or ""))

    def new_marker_form(self) -> None:
        self.marker_selector.set("")
        self.marker_title_entry.delete(0, "end")
        self.marker_start_entry.delete(0, "end")
        self.marker_start_entry.insert(0, "00:00")
        self.marker_end_entry.delete(0, "end")
        self.marker_end_entry.insert(0, "00:00")
        self.marker_tag_combo.set("")

    def _resolve_tag_id_by_name(self, tag_name: str) -> Optional[str]:
        name = tag_name.strip()
        if not name:
            return None
        return self.tag_name_to_id.get(name)

    def save_marker(self) -> None:
        if not self._is_write_enabled():
            return
        scene_id = self._require_scene()
        if not scene_id:
            return
        title = self.marker_title_entry.get().strip()
        if not title:
            messagebox.showwarning("Title missing", "Please enter a title.")
            return
        try:
            start_seconds = mmss_to_seconds(self.marker_start_entry.get().strip())
            end_text = self.marker_end_entry.get().strip()
            end_seconds = mmss_to_seconds(end_text) if end_text else None
        except Exception as exc:
            messagebox.showerror("Invalid time", str(exc))
            return

        tag_name = self.marker_tag_combo.get().strip()
        if tag_name == self.tr("primary_tag_opt"):
            tag_name = ""
        if tag_name and tag_name not in self.tag_name_to_id:
            if not messagebox.askyesno(
                self.tr("marker_tag_missing_title"),
                self.tr("marker_tag_missing_body").format(name=tag_name),
            ):
                return
            try:
                self.client.create_tag(tag_name)
                self._refresh_tags_master_list()
            except Exception as exc:
                messagebox.showerror("Failed to create tag", str(exc))
                return
        tag_id = self._resolve_tag_id_by_name(tag_name) if tag_name else None
        selected = self.marker_selector.get().strip()
        marker_id = self.marker_option_to_id.get(selected)

        try:
            if marker_id:
                self.client.update_marker(marker_id, title, start_seconds, end_seconds, tag_id)
                self.marker_status.configure(text="Marker updated")
            else:
                self.client.create_marker(scene_id, title, start_seconds, end_seconds, tag_id)
                self.marker_status.configure(text="Marker created")
            self.reload_current_scene()
        except Exception as exc:
            messagebox.showerror("Failed to save marker", str(exc))

    def delete_selected_marker(self) -> None:
        if not self._is_write_enabled():
            return
        selected = self.marker_selector.get().strip()
        marker_id = self.marker_option_to_id.get(selected)
        if not marker_id:
            messagebox.showwarning("No selection", "Please select a marker first.")
            return
        if not messagebox.askyesno("Delete marker", "Delete selected marker?"):
            return
        try:
            self.client.delete_marker(marker_id)
            self.marker_status.configure(text="Marker deleted")
            self.reload_current_scene()
        except Exception as exc:
            messagebox.showerror("Failed to delete marker", str(exc))

    def _normalize_scene_tag_names(self, tags: Any) -> List[str]:
        names: List[str] = []
        if not isinstance(tags, list):
            return names
        for item in tags:
            if isinstance(item, dict):
                name = str(item.get("name", "")).strip()
                if name:
                    names.append(name)
            elif isinstance(item, str):
                name = item.strip()
                if name:
                    names.append(name)
        return sorted(set(names), key=str.lower)

    def _get_batch_remove_tag_name(self) -> str:
        typed = self.batch_remove_tag_entry.get().strip()
        if typed:
            return typed
        val = self.batch_remove_tag_combo.get().strip()
        if val and val != self.tr("select_tag_remove"):
            return val
        return ""

    def _get_batch_add_tag_name(self) -> str:
        typed = self.batch_add_tag_entry.get().strip()
        if typed:
            return typed
        val = self.batch_add_tag_combo.get().strip()
        if val and val != self.tr("select_tag_add"):
            return val
        return ""

    def _on_batch_scope_all_toggle(self) -> None:
        if self.batch_scope_all_var.get():
            self.batch_scope_selected_var.set(False)
        elif not self.batch_scope_selected_var.get():
            self.batch_scope_all_var.set(True)

    def _on_batch_scope_selected_toggle(self) -> None:
        if self.batch_scope_selected_var.get():
            self.batch_scope_all_var.set(False)
        elif not self.batch_scope_all_var.get():
            self.batch_scope_selected_var.set(True)

    def _batch_scene_display_title(self, scene: Dict[str, Any]) -> str:
        title = str(scene.get("title") or "").strip()
        if title:
            return title
        files = scene.get("files") or []
        if files and isinstance(files[0], dict):
            path = str(files[0].get("path") or "").strip()
            if path:
                try:
                    return PurePath(path).name
                except Exception:
                    return path
        return "<no title>"

    def _parse_keyword_terms(self, raw_text: str) -> List[str]:
        raw = raw_text.strip().lower()
        if not raw:
            return []
        if "," in raw:
            return [part.strip() for part in raw.split(",") if part.strip()]
        return [raw]

    def _path_matches_all_terms(self, path: str, terms: List[str]) -> bool:
        p = (path or "").lower()
        if not terms:
            return True
        return all(term in p for term in terms)

    def batch_search_scenes_by_keyword(self) -> None:
        keyword_raw = self.batch_filename_keyword_entry.get().strip()
        terms = self._parse_keyword_terms(keyword_raw)
        try:
            scenes = self.client.list_scenes_with_tags()
            matches: List[Dict[str, Any]] = []
            for scene in scenes:
                files = scene.get("files") or []
                path = ""
                if files and isinstance(files[0], dict):
                    path = str(files[0].get("path", ""))
                if self._path_matches_all_terms(path, terms):
                    matches.append(scene)
            self.batch_scene_matches = matches
            self._render_batch_matches_listbox()
            self.batch_results_label.configure(text=f"{self.tr('matches')}: {len(matches)}")
            if terms:
                self.batch_status.configure(text=f"Search complete: {len(matches)} matches for '{', '.join(terms)}'")
            else:
                self.batch_status.configure(text=f"Search complete: {len(matches)} matches (all scenes)")
        except Exception as exc:
            messagebox.showerror("Batch search failed", str(exc))

    def _render_batch_matches_listbox(self) -> None:
        self.batch_results_listbox.delete(0, tk.END)
        self.batch_index_to_scene_id = {}
        for idx, scene in enumerate(self.batch_scene_matches, start=1):
            sid = str(scene.get("id", ""))
            files = scene.get("files") or []
            path = ""
            if files and isinstance(files[0], dict):
                path = str(files[0].get("path", ""))
            label = f"{idx:03d} | id={sid} | {self._batch_scene_display_title(scene)} | {path}"
            self.batch_results_listbox.insert(tk.END, label)
            self.batch_index_to_scene_id[idx - 1] = sid

    def batch_select_all_matches(self) -> None:
        if self.batch_results_listbox.size() > 0:
            self.batch_results_listbox.selection_set(0, tk.END)

    def batch_clear_all_matches(self) -> None:
        self.batch_results_listbox.selection_clear(0, tk.END)

    def batch_remove_tag_all_scenes(self) -> None:
        if not self._is_write_enabled():
            return
        tag_name = self._get_batch_remove_tag_name()
        if not tag_name:
            messagebox.showwarning("Tag missing", "Please select a tag to remove.")
            return
        try:
            scenes = self.client.list_scenes_with_tags()
            updates = 0
            for scene in scenes:
                scene_id = str(scene.get("id", ""))
                if not scene_id:
                    continue
                names = self._normalize_scene_tag_names(scene.get("tags"))
                if tag_name not in names:
                    continue
                new_names = [n for n in names if n != tag_name]
                missing = [n for n in new_names if n not in self.tag_name_to_id]
                if missing:
                    continue
                tag_ids = [self.tag_name_to_id[n] for n in new_names]
                self.client.scene_update(scene_id, tag_ids)
                updates += 1
            self.batch_status.configure(text=f"Batch complete: removed tag '{tag_name}' from {updates} scenes")
            if self.current_scene:
                self.reload_current_scene()
        except Exception as exc:
            messagebox.showerror("Batch failed", str(exc))

    def batch_add_tag_by_filename(self) -> None:
        if not self._is_write_enabled():
            return
        keyword_raw = self.batch_filename_keyword_entry.get().strip()
        terms = self._parse_keyword_terms(keyword_raw)
        tag_name = self._get_batch_add_tag_name()
        if not tag_name:
            messagebox.showwarning("Tag missing", "Please select a tag to add.")
            return
        if tag_name not in self.tag_name_to_id:
            if not messagebox.askyesno(
                "Tag does not exist",
                f"The tag '{tag_name}' does not exist in Stash yet.\nCreate it automatically now?",
            ):
                return
            try:
                self.client.create_tag(tag_name)
                self._refresh_tags_master_list()
            except Exception as exc:
                messagebox.showerror("Failed to create tag", str(exc))
                return
        selected_only = self.batch_scope_selected_var.get()
        try:
            scenes = self.batch_scene_matches
            if not scenes:
                scenes = self.client.list_scenes_with_tags()
            selected_ids = set()
            if selected_only:
                selected_indices = set(self.batch_results_listbox.curselection())
                selected_ids = {
                    self.batch_index_to_scene_id[i]
                    for i in selected_indices
                    if i in self.batch_index_to_scene_id
                }
            updates = 0
            matches = 0
            for scene in scenes:
                scene_id = str(scene.get("id", ""))
                if not scene_id:
                    continue
                files = scene.get("files") or []
                path = ""
                if files and isinstance(files[0], dict):
                    path = str(files[0].get("path", ""))
                if not self._path_matches_all_terms(path, terms):
                    continue
                if selected_only:
                    if scene_id not in selected_ids:
                        continue
                matches += 1
                names = self._normalize_scene_tag_names(scene.get("tags"))
                if tag_name in names:
                    continue
                new_names = sorted(set(names + [tag_name]), key=str.lower)
                missing = [n for n in new_names if n not in self.tag_name_to_id]
                if missing:
                    continue
                tag_ids = [self.tag_name_to_id[n] for n in new_names]
                self.client.scene_update(scene_id, tag_ids)
                updates += 1
            self.batch_status.configure(
                text=f"Batch complete: updated {updates} of {matches} matching scenes with tag '{tag_name}'"
            )
            if self.current_scene:
                self.reload_current_scene()
        except Exception as exc:
            messagebox.showerror("Batch failed", str(exc))


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    app = App()
    app.mainloop()
