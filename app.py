import json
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

CONFIG_FILE = "app_config.json"
DEFAULT_URL = "http://localhost:9999/graphql"
BACKUP_BAT_CONTENT = r"""@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

for /f %%I in ('powershell -NoProfile -Command "Get-Date -Format \"yyyy-MM-dd_HH-mm-ss\""') do set "TS=%%I"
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
  for /f "usebackq delims=" %%A in ("%LAST_PATH_FILE%") do (
    set "DEFAULT_STASH_DIR=%%A"
    goto path_default_loaded
  )
)

:path_default_loaded
if defined DEFAULT_STASH_DIR (
  echo Last used path: %DEFAULT_STASH_DIR%
  set /p "STASH_DIR_INPUT=Stash data directory - press Enter to reuse last path, or type a new one: "
  if "%STASH_DIR_INPUT%"=="" (
    set "STASH_DIR=%DEFAULT_STASH_DIR%"
  ) else (
    set "STASH_DIR=%STASH_DIR_INPUT%"
  )
) else (
  set /p "STASH_DIR=Enter Stash data directory e.g. C:\Users\YOU\.stash: "
)

if "%STASH_DIR%"=="" (
  echo No path entered. Aborting.
  pause
  exit /b 1
)

if not exist "%STASH_DIR%" (
  echo Directory not found:
  echo %STASH_DIR%
  pause
  exit /b 1
)

>"%LAST_PATH_FILE%" echo %STASH_DIR%

set "DB_FILE="
if exist "%STASH_DIR%\stash-go.sqlite" set "DB_FILE=%STASH_DIR%\stash-go.sqlite"
if not defined DB_FILE (
  for %%F in ("%STASH_DIR%\*.sqlite") do (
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
echo %DB_FILE%
echo.
set /p INCLUDE_GENERATED=Include "generated" folder in backup? [Y/N]:
if /I "%INCLUDE_GENERATED%"=="Y" goto include_ok
if /I "%INCLUDE_GENERATED%"=="N" goto include_ok
echo Invalid input. Please rerun and enter Y or N.
pause
exit /b 1

:include_ok
echo.
echo Important: stop Stash first for a consistent backup.
set /p CONTINUE=Continue with backup? [Y/N]:
if /I "%CONTINUE%"=="Y" goto start_backup
echo Cancelled.
pause
exit /b 0

:start_backup
if exist "%WORK_DIR%" rmdir /s /q "%WORK_DIR%"
mkdir "%WORK_DIR%"

echo [1/4] Copying database...
copy /y "%DB_FILE%" "%WORK_DIR%\" >nul

if exist "%STASH_DIR%\blobs" (
  echo [2/4] Copying blobs...
  robocopy "%STASH_DIR%\blobs" "%WORK_DIR%\blobs" /E /NFL /NDL /NJH /NJS /NC /NS >nul
)

if exist "%STASH_DIR%\metadata" (
  echo [3/4] Copying metadata...
  robocopy "%STASH_DIR%\metadata" "%WORK_DIR%\metadata" /E /NFL /NDL /NJH /NJS /NC /NS >nul
) else (
  echo [3/4] metadata not found - skipped.
)

if /I "%INCLUDE_GENERATED%"=="Y" (
  if exist "%STASH_DIR%\generated" (
    echo [4/4] Copying generated...
    robocopy "%STASH_DIR%\generated" "%WORK_DIR%\generated" /E /NFL /NDL /NJH /NJS /NC /NS >nul
  ) else (
    echo [4/4] generated not found - skipped.
  )
) else (
  echo [4/4] generated skipped.
)

echo.
echo Creating ZIP...
powershell -NoProfile -Command "Compress-Archive -Path '%WORK_DIR%\*' -DestinationPath '%ZIP_FILE%' -CompressionLevel Optimal -Force"
if errorlevel 1 (
  echo Failed to create ZIP file.
  pause
  exit /b 1
)

echo Cleaning temporary files...
rmdir /s /q "%WORK_DIR%"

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
        "quick_select": "Schnellauswahl aus Suchergebnissen",
        "load_selected": "Auswahl laden",
        "scene_count": "Szenen",
        "scene_id_ph": "Szene ID",
        "load": "Laden",
        "open_in_stash": "In Stash öffnen",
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
        "quick_select": "Quick select from results",
        "load_selected": "Load selected",
        "scene_count": "scenes",
        "scene_id_ph": "Scene ID",
        "load": "Load",
        "open_in_stash": "Open in Stash",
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
    },
}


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
            "end_seconds": end_seconds,
            "primary_tag_id": primary_tag_id if primary_tag_id else None,
        }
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
        super().__init__()
        self.title("Stash Scene Marker Editor")
        self.geometry("1260x860")

        self.client = StashClient(DEFAULT_URL, "")
        self.scene_rows: List[SceneItem] = []
        self.current_scene: Optional[Dict[str, Any]] = None
        self.tag_name_to_id: Dict[str, str] = {}
        self.marker_option_to_id: Dict[str, str] = {}
        self.scene_option_to_id: Dict[str, str] = {}
        self.scene_line_to_id: Dict[int, str] = {}
        self.marker_line_to_option: Dict[int, str] = {}
        self.batch_scene_matches: List[Dict[str, Any]] = []
        self.batch_index_to_scene_id: Dict[int, str] = {}
        self.lang_code = "en"

        self._load_config()
        self._build_ui()
        self._apply_config_to_widgets()

    def tr(self, key: str) -> str:
        lang_map = I18N.get(self.lang_code, I18N["en"])
        return lang_map.get(key, key)

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(self)
        top.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        top.grid_columnconfigure(1, weight=1)

        self.endpoint_entry = ctk.CTkEntry(top, placeholder_text="GraphQL URL (e.g. http://localhost:9999/graphql)")
        self.endpoint_entry.grid(row=0, column=1, sticky="ew", padx=8, pady=6)

        self.api_key_entry = ctk.CTkEntry(top, show="*", placeholder_text="API Key (optional)")
        self.api_key_entry.grid(row=1, column=1, sticky="ew", padx=8, pady=6)

        self.connect_btn = ctk.CTkButton(top, text=self.tr("connect"), command=self.connect)
        self.connect_btn.grid(row=0, column=2, padx=8, pady=6)

        self.save_cfg_btn = ctk.CTkButton(top, text=self.tr("save_settings"), command=self._save_config)
        self.save_cfg_btn.grid(row=1, column=2, padx=8, pady=6)

        self.status_label = ctk.CTkLabel(top, text=self.tr("not_connected"))
        self.status_label.grid(row=0, column=3, rowspan=2, sticky="w", padx=8, pady=6)

        lang_switch = ctk.CTkFrame(top, fg_color="transparent")
        lang_switch.grid(row=1, column=3, sticky="e", padx=8, pady=6)
        self.lang_en_btn = ctk.CTkButton(lang_switch, text="EN", width=42, command=lambda: self.on_language_change("en"))
        self.lang_en_btn.grid(row=0, column=0, padx=(0, 4))
        self.lang_de_btn = ctk.CTkButton(lang_switch, text="DE", width=42, command=lambda: self.on_language_change("de"))
        self.lang_de_btn.grid(row=0, column=1)
        self._update_language_buttons()

        self.write_guard_checkbox = ctk.CTkCheckBox(
            top,
            text=self.tr("write_guard"),
            text_color="#ff4d4f",
        )
        self.write_guard_checkbox.grid(row=2, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))
        self.write_guard_checkbox.deselect()
        ctk.CTkButton(top, text=self.tr("start_backup"), command=self.start_backup_script).grid(
            row=2, column=2, padx=8, pady=(0, 8), sticky="ew"
        )

        tabs = ctk.CTkTabview(self)
        tabs.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))

        self.tab_scenes = tabs.add(self.tr("tab_scenes"))
        self.tab_tags = tabs.add(self.tr("tab_tags"))
        self.tab_markers = tabs.add(self.tr("tab_markers"))
        self.tab_batch = tabs.add(self.tr("tab_batch"))

        self._build_tab_scenes()
        self._build_tab_tags()
        self._build_tab_markers()
        self._build_tab_batch()

    def _build_tab_scenes(self) -> None:
        tab = self.tab_scenes
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(3, weight=1)

        search_bar = ctk.CTkFrame(tab)
        search_bar.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        search_bar.grid_columnconfigure(1, weight=1)

        self.scene_search_entry = ctk.CTkEntry(search_bar, placeholder_text=self.tr("search_scene_ph"))
        self.scene_search_entry.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        ctk.CTkButton(search_bar, text=self.tr("search"), command=self.search_scenes).grid(row=0, column=2, padx=8, pady=6)
        ctk.CTkButton(search_bar, text=self.tr("reload"), command=self.reload_current_scene).grid(row=0, column=3, padx=8, pady=6)
        self.scene_quick_combo = ctk.CTkComboBox(search_bar, values=[""], command=self.on_scene_quick_select)
        self.scene_quick_combo.grid(row=1, column=1, sticky="ew", padx=8, pady=(0, 6))
        self.scene_quick_combo.set(self.tr("quick_select"))
        ctk.CTkButton(search_bar, text=self.tr("load_selected"), command=self.load_selected_scene_option).grid(
            row=1, column=2, columnspan=2, padx=8, pady=(0, 6), sticky="ew"
        )

        self.scene_count_label = ctk.CTkLabel(tab, text=f"0 {self.tr('scene_count')}")
        self.scene_count_label.grid(row=1, column=0, sticky="w", padx=10)

        self.scene_list_text = ctk.CTkTextbox(tab)
        self.scene_list_text.grid(row=3, column=0, sticky="nsew", padx=8, pady=8)
        self.scene_list_text.configure(state="disabled")
        self.scene_list_text.bind("<ButtonRelease-1>", self.on_scene_list_click)

        select_bar = ctk.CTkFrame(tab)
        select_bar.grid(row=4, column=0, sticky="ew", padx=8, pady=(0, 8))
        select_bar.grid_columnconfigure(1, weight=1)
        self.scene_id_entry = ctk.CTkEntry(select_bar, placeholder_text=self.tr("scene_id_ph"))
        self.scene_id_entry.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        ctk.CTkButton(select_bar, text=self.tr("load"), command=self.load_scene_by_id).grid(row=0, column=2, padx=8, pady=6)
        ctk.CTkButton(select_bar, text=self.tr("open_in_stash"), command=self.open_scene_in_stash).grid(
            row=0, column=3, padx=8, pady=6
        )

        self.scene_meta_label = ctk.CTkLabel(tab, text=self.tr("no_scene_loaded"))
        self.scene_meta_label.grid(row=5, column=0, sticky="w", padx=10, pady=(0, 8))

    def _build_tab_tags(self) -> None:
        tab = self.tab_tags
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(tab)
        top.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        top.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(top, text=self.tr("tags_loaded_scene")).grid(row=0, column=0, sticky="w", padx=8, pady=6)
        ctk.CTkButton(top, text=self.tr("load_from_scene"), command=self.load_tags_from_scene).grid(
            row=0, column=1, sticky="e", padx=8, pady=6
        )

        self.tags_text = ctk.CTkTextbox(tab)
        self.tags_text.grid(row=2, column=0, sticky="nsew", padx=8, pady=8)
        self.tags_text.bind("<ButtonRelease-1>", self.on_tags_text_click)

        scene_tag_tools = ctk.CTkFrame(tab)
        scene_tag_tools.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        scene_tag_tools.grid_columnconfigure(1, weight=1)
        self.scene_tag_add_combo = ctk.CTkComboBox(scene_tag_tools, values=[""])
        self.scene_tag_add_combo.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        self.scene_tag_add_combo.set(self.tr("tag_add_to_scene"))
        ctk.CTkButton(scene_tag_tools, text=self.tr("add_to_scene"), command=self.add_scene_tag_to_editor).grid(
            row=0, column=2, padx=8, pady=6
        )

        self.scene_tag_remove_combo = ctk.CTkComboBox(scene_tag_tools, values=[""])
        self.scene_tag_remove_combo.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        self.scene_tag_remove_combo.set(self.tr("tag_remove_from_scene"))
        ctk.CTkButton(scene_tag_tools, text=self.tr("remove_from_scene"), command=self.remove_scene_tag_from_editor).grid(
            row=1, column=2, padx=8, pady=6
        )
        ctk.CTkButton(
            scene_tag_tools,
            text=self.tr("remove_save"),
            command=self.remove_scene_tag_and_save,
        ).grid(row=1, column=3, padx=8, pady=6)
        ctk.CTkButton(
            scene_tag_tools,
            text=self.tr("save_all_scene_tags"),
            command=self.save_scene_tags,
        ).grid(row=2, column=0, columnspan=4, sticky="ew", padx=8, pady=(4, 6))

        manage = ctk.CTkFrame(tab)
        manage.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 8))
        manage.grid_columnconfigure(1, weight=1)
        manage.grid_columnconfigure(3, weight=1)

        self.new_global_tag_entry = ctk.CTkEntry(manage, placeholder_text=self.tr("new_global_tag_ph"))
        self.new_global_tag_entry.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        ctk.CTkButton(manage, text=self.tr("add_tag"), command=self.create_global_tag).grid(row=0, column=2, padx=8, pady=6)

        self.delete_global_tag_combo = ctk.CTkComboBox(manage, values=[""])
        self.delete_global_tag_combo.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        self.delete_global_tag_combo.set(self.tr("select_global_tag_delete"))
        ctk.CTkButton(manage, text=self.tr("delete_tag"), command=self.delete_global_tag).grid(row=1, column=2, padx=8, pady=6)
        ctk.CTkLabel(
            manage,
            text=self.tr("note_tag_marker"),
        ).grid(row=2, column=0, columnspan=4, sticky="w", padx=8, pady=(0, 6))

        self.tags_status = ctk.CTkLabel(tab, text=self.tr("no_scene_loaded"))
        self.tags_status.grid(row=4, column=0, sticky="w", padx=10, pady=(0, 8))

    def _build_tab_markers(self) -> None:
        tab = self.tab_markers
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_columnconfigure(1, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        left = ctk.CTkFrame(tab)
        left.grid(row=0, column=0, rowspan=3, sticky="nsew", padx=8, pady=8)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)

        ctk.CTkButton(left, text=self.tr("load_markers_scene"), command=self.load_markers_from_scene).grid(
            row=0, column=0, sticky="ew", padx=8, pady=8
        )
        self.marker_list_text = ctk.CTkTextbox(left)
        self.marker_list_text.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))
        self.marker_list_text.configure(state="disabled")
        self.marker_list_text.bind("<ButtonRelease-1>", self.on_marker_list_click)

        right = ctk.CTkFrame(tab)
        right.grid(row=0, column=1, rowspan=3, sticky="nsew", padx=8, pady=8)
        right.grid_columnconfigure(1, weight=1)

        self.marker_selector = ctk.CTkComboBox(right, values=[], command=self.on_select_marker)
        self.marker_selector.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        self.marker_selector.set(self.tr("select_marker"))

        self.marker_title_entry = ctk.CTkEntry(right, placeholder_text=self.tr("title_ph"))
        self.marker_title_entry.grid(row=1, column=1, sticky="ew", padx=8, pady=6)

        self.marker_start_entry = ctk.CTkEntry(right, placeholder_text=self.tr("start_ph"))
        self.marker_start_entry.grid(row=2, column=1, sticky="ew", padx=8, pady=6)

        self.marker_end_entry = ctk.CTkEntry(right, placeholder_text=self.tr("end_ph"))
        self.marker_end_entry.grid(row=3, column=1, sticky="ew", padx=8, pady=6)

        self.marker_tag_combo = ctk.CTkComboBox(right, values=[])
        self.marker_tag_combo.grid(row=4, column=1, sticky="ew", padx=8, pady=6)
        self.marker_tag_combo.set(self.tr("primary_tag_opt"))

        btns = ctk.CTkFrame(right)
        btns.grid(row=5, column=0, columnspan=2, sticky="ew", padx=8, pady=8)
        btns.grid_columnconfigure((0, 1, 2), weight=1)

        ctk.CTkButton(btns, text=self.tr("new"), command=self.new_marker_form).grid(row=0, column=0, sticky="ew", padx=4, pady=4)
        ctk.CTkButton(btns, text=self.tr("save"), command=self.save_marker).grid(row=0, column=1, sticky="ew", padx=4, pady=4)
        ctk.CTkButton(btns, text=self.tr("delete"), command=self.delete_selected_marker).grid(
            row=0, column=2, sticky="ew", padx=4, pady=4
        )

        self.marker_status = ctk.CTkLabel(right, text=self.tr("no_scene_loaded"))
        self.marker_status.grid(row=6, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))

    def _build_tab_batch(self) -> None:
        tab = self.tab_batch
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        remove_frame = ctk.CTkFrame(tab)
        remove_frame.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        remove_frame.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(remove_frame, text=self.tr("remove_tag_all_scenes")).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(6, 2)
        )
        self.batch_remove_tag_entry = ctk.CTkEntry(remove_frame, placeholder_text=self.tr("tag_name_freetext"))
        self.batch_remove_tag_entry.grid(row=1, column=0, sticky="ew", padx=8, pady=6)
        self.batch_remove_tag_combo = ctk.CTkComboBox(remove_frame, values=[""])
        self.batch_remove_tag_combo.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        self.batch_remove_tag_combo.set(self.tr("select_tag_remove"))
        ctk.CTkButton(
            remove_frame,
            text=self.tr("remove_tag_all_btn"),
            command=self.batch_remove_tag_all_scenes,
        ).grid(row=1, column=2, padx=8, pady=6, sticky="ew")

        add_frame = ctk.CTkFrame(tab)
        add_frame.grid(row=1, column=0, sticky="ew", padx=8, pady=8)
        add_frame.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(add_frame, text=self.tr("add_tag_filename")).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(6, 2)
        )
        self.batch_filename_keyword_entry = ctk.CTkEntry(
            add_frame, placeholder_text=self.tr("search_terms_ph")
        )
        self.batch_filename_keyword_entry.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        ctk.CTkButton(add_frame, text=self.tr("search_matches"), command=self.batch_search_scenes_by_keyword).grid(
            row=1, column=2, padx=8, pady=6, sticky="ew"
        )
        self.batch_add_tag_entry = ctk.CTkEntry(add_frame, placeholder_text=self.tr("tag_name_freetext"))
        self.batch_add_tag_entry.grid(row=2, column=0, sticky="ew", padx=8, pady=6)
        self.batch_add_tag_combo = ctk.CTkComboBox(add_frame, values=[""])
        self.batch_add_tag_combo.grid(row=2, column=1, sticky="ew", padx=8, pady=6)
        self.batch_add_tag_combo.set(self.tr("select_tag_add"))
        self.batch_apply_scope = ctk.CTkComboBox(add_frame, values=[self.tr("scope_all"), self.tr("scope_selected")])
        self.batch_apply_scope.grid(row=2, column=2, sticky="ew", padx=8, pady=6)
        self.batch_apply_scope.set(self.tr("scope_all"))
        ctk.CTkButton(
            add_frame,
            text=self.tr("apply_tag_btn"),
            command=self.batch_add_tag_by_filename,
        ).grid(row=2, column=3, padx=8, pady=6, sticky="ew")

        results = ctk.CTkFrame(tab)
        results.grid(row=2, column=0, sticky="nsew", padx=8, pady=8)
        results.grid_columnconfigure(0, weight=1)
        results.grid_rowconfigure(1, weight=1)
        top_row = ctk.CTkFrame(results)
        top_row.grid(row=0, column=0, sticky="ew", padx=6, pady=6)
        top_row.grid_columnconfigure(0, weight=1)
        self.batch_results_label = ctk.CTkLabel(top_row, text=f"{self.tr('matches')}: 0")
        self.batch_results_label.grid(row=0, column=0, sticky="w", padx=4)
        ctk.CTkButton(top_row, text=self.tr("select_all"), width=120, command=self.batch_select_all_matches).grid(
            row=0, column=1, padx=4
        )
        ctk.CTkButton(top_row, text=self.tr("clear_selection"), width=120, command=self.batch_clear_all_matches).grid(
            row=0, column=2, padx=4
        )

        self.batch_results_frame = ctk.CTkScrollableFrame(results)
        self.batch_results_frame.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 6))
        self.batch_results_frame.grid_columnconfigure(0, weight=1)
        self.batch_results_listbox = tk.Listbox(
            self.batch_results_frame,
            selectmode=tk.EXTENDED,
            exportselection=False,
            bg="#1f1f1f",
            fg="#f2f2f2",
            selectbackground="#1f6aa5",
            activestyle="none",
        )
        self.batch_results_listbox.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
        self.batch_results_scrollbar = tk.Scrollbar(
            self.batch_results_frame, orient="vertical", command=self.batch_results_listbox.yview
        )
        self.batch_results_scrollbar.grid(row=0, column=1, sticky="ns")
        self.batch_results_listbox.configure(yscrollcommand=self.batch_results_scrollbar.set)

        self.batch_status = ctk.CTkLabel(tab, text=self.tr("batch_ready"))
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

    def _apply_config_to_widgets(self) -> None:
        self.endpoint_entry.delete(0, "end")
        self.endpoint_entry.insert(0, self.config_endpoint)
        self.api_key_entry.delete(0, "end")
        self.api_key_entry.insert(0, self.config_api_key)
        self._update_language_buttons()

    def _update_language_buttons(self) -> None:
        active = "#1f6aa5"
        inactive = "#4a4d50"
        if hasattr(self, "lang_en_btn") and hasattr(self, "lang_de_btn"):
            self.lang_en_btn.configure(fg_color=active if self.lang_code == "en" else inactive)
            self.lang_de_btn.configure(fg_color=active if self.lang_code == "de" else inactive)

    def _save_config(self) -> None:
        cfg = {
            "endpoint": self.endpoint_entry.get().strip(),
            "api_key": self.api_key_entry.get().strip(),
            "language": self.lang_code,
        }
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        self.status_label.configure(text=self.tr("settings_saved"))

    def on_language_change(self, new_code: str) -> None:
        if new_code == self.lang_code:
            return
        endpoint_val = self.endpoint_entry.get().strip()
        api_key_val = self.api_key_entry.get().strip()
        search_val = self.scene_search_entry.get().strip() if hasattr(self, "scene_search_entry") else ""
        scene_id_val = self.scene_id_entry.get().strip() if hasattr(self, "scene_id_entry") else ""
        write_guard_val = self.write_guard_checkbox.get() if hasattr(self, "write_guard_checkbox") else 0
        self.lang_code = new_code
        self._save_config()
        for child in self.winfo_children():
            child.destroy()
        self._build_ui()
        self.endpoint_entry.delete(0, "end")
        self.endpoint_entry.insert(0, endpoint_val)
        self.api_key_entry.delete(0, "end")
        self.api_key_entry.insert(0, api_key_val)
        self.scene_search_entry.delete(0, "end")
        self.scene_search_entry.insert(0, search_val)
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, scene_id_val)
        if write_guard_val:
            self.write_guard_checkbox.select()
        else:
            self.write_guard_checkbox.deselect()
        self._update_language_buttons()
        self.status_label.configure(
            text="Language switched live"
            if self.lang_code == "en"
            else "Sprache live umgestellt"
        )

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
        endpoint = self.endpoint_entry.get().strip()
        api_key = self.api_key_entry.get().strip()
        self.client.configure(endpoint, api_key)
        self.endpoint_entry.delete(0, "end")
        self.endpoint_entry.insert(0, self.client.endpoint)
        try:
            version = self.client.ping()
            self.status_label.configure(text=f"Connected: Stash {version}")
            self._save_config()
            self._refresh_tags_master_list()
            self.scene_search_entry.delete(0, "end")
            self.search_scenes()
        except Exception as exc:
            self.status_label.configure(text=f"Error: {exc}")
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
        self.scene_option_to_id = {}
        self.scene_line_to_id = {}
        self.scene_count_label.configure(text=f"{len(scenes)} {self.tr('scene_count')}")
        self.scene_list_text.configure(state="normal")
        self.scene_list_text.delete("1.0", "end")
        options: List[str] = []
        for idx, scene in enumerate(scenes, start=1):
            display_title = self._scene_display_title(scene)
            line = f"{idx:03d} | id={scene.scene_id} | {display_title}\n"
            self.scene_list_text.insert("end", line)
            option = f"{idx:03d} | {display_title} | id={scene.scene_id}"
            options.append(option)
            self.scene_option_to_id[option] = scene.scene_id
            self.scene_line_to_id[idx] = scene.scene_id
        self.scene_list_text.configure(state="disabled")
        self.scene_quick_combo.configure(values=options or [""])
        if options:
            self.scene_quick_combo.set(options[0])
        else:
            self.scene_quick_combo.set("")

    def on_scene_quick_select(self, option: str) -> None:
        scene_id = self.scene_option_to_id.get(option, "")
        if scene_id:
            self.scene_id_entry.delete(0, "end")
            self.scene_id_entry.insert(0, scene_id)

    def on_scene_list_click(self, event: Any) -> None:
        try:
            index = self.scene_list_text.index(f"@{event.x},{event.y}")
            line = int(str(index).split(".", 1)[0])
        except Exception:
            return
        scene_id = self.scene_line_to_id.get(line, "")
        if not scene_id:
            return
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, scene_id)
        self.load_scene_by_id()

    def load_selected_scene_option(self) -> None:
        option = self.scene_quick_combo.get().strip()
        scene_id = self.scene_option_to_id.get(option, "")
        if not scene_id:
            return
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, scene_id)
        self.load_scene_by_id()

    def load_scene_by_id(self) -> None:
        scene_id = self.scene_id_entry.get().strip()
        if not scene_id:
            messagebox.showwarning("Scene ID missing", "Please enter a scene ID.")
            return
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

    def open_scene_in_stash(self) -> None:
        scene_id = self.scene_id_entry.get().strip()
        if not scene_id:
            messagebox.showwarning("Scene ID missing", "Please enter or select a scene ID first.")
            return
        endpoint = self.endpoint_entry.get().strip().rstrip("/")
        if not endpoint:
            messagebox.showwarning("URL missing", "Please enter a Stash URL first.")
            return
        if endpoint.lower().endswith("/graphql"):
            base = endpoint[: -len("/graphql")]
        else:
            base = endpoint
        url = f"{base}/scenes/{scene_id}"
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
        tag_id = self._resolve_tag_id_by_name(tag_name)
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
        scope = self.batch_apply_scope.get().strip()
        try:
            scenes = self.batch_scene_matches
            if not scenes:
                scenes = self.client.list_scenes_with_tags()
            selected_ids = set()
            if scope == self.tr("scope_selected"):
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
                if scope == self.tr("scope_selected"):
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
