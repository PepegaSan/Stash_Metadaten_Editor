import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any, Callable, Dict, List, Optional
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

DEFAULT_URL = "http://localhost:9999/graphql"


def app_config_path() -> Path:
    """Settings next to the EXE (frozen) or next to app.py (dev) so cwd does not matter."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "app_config.json"
    return Path(__file__).resolve().parent / "app_config.json"


def extract_stash_scene_id_from_clipboard(text: str) -> Optional[str]:
    """Parse Stash scene id from URL (browser address bar) or plain digits."""
    raw = (text or "").strip()
    if not raw:
        return None
    m = re.search(r"/scenes/(\d+)", raw, re.IGNORECASE)
    if m:
        return m.group(1)
    if re.fullmatch(r"\d+", raw):
        return raw
    return None


def stash_base_url_from_endpoint(endpoint: str) -> Optional[str]:
    ep = (endpoint or "").strip().rstrip("/")
    if not ep:
        return None
    if ep.lower().endswith("/graphql"):
        return ep[: -len("/graphql")]
    return ep


def stash_scene_browser_url(endpoint: str, scene_id: str) -> Optional[str]:
    base = stash_base_url_from_endpoint(endpoint)
    sid = (scene_id or "").strip()
    if not base or not sid:
        return None
    return f"{base}/scenes/{sid}"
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
for %%N in ("!DB_FILE!") do set "DB_BASENAME=%%~nxN"
copy /y "!DB_FILE!" "%WORK_DIR%\" >nul
if errorlevel 1 (
  echo ERROR: Failed to copy database.
  pause
  exit /b 1
)
if not exist "!WORK_DIR!\!DB_BASENAME!" (
  echo ERROR: Database file is not in the work folder after copy:
  echo   expected: !WORK_DIR!\!DB_BASENAME!
  echo   source was: !DB_FILE!
  echo Close Stash if the database is locked, then retry.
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
powershell -NoProfile -ExecutionPolicy Bypass -Command "& { $ErrorActionPreference='Stop'; $work=[IO.Path]::GetFullPath($env:PS_WORK); $zip=[IO.Path]::GetFullPath($env:PS_ZIP); if(-not(Test-Path -LiteralPath $work)){ Write-Host 'Work folder missing:' $work; exit 1 }; Add-Type -AssemblyName System.IO.Compression.FileSystem; if(Test-Path -LiteralPath $zip){ Remove-Item -LiteralPath $zip -Force }; try { [System.IO.Compression.ZipFile]::CreateFromDirectory($work,$zip,[System.IO.Compression.CompressionLevel]::Optimal,$false) } catch { Write-Host $_.Exception.Message; exit 1 }; if(-not(Test-Path -LiteralPath $zip)){ Write-Host 'ZIP not created.'; exit 1 }; $len=(Get-Item -LiteralPath $zip).Length; if($len -lt 64){ Write-Host 'ZIP too small, archive likely failed.'; exit 1 }; exit 0 }"
if errorlevel 1 (
  echo.
  echo ERROR: Creating the ZIP failed ^(see PowerShell message above^).
  echo Work folder was NOT removed so you can inspect:
  echo !WORK_DIR!
  pause
  exit /b 1
)
if not exist "!ZIP_FILE!" (
  echo ERROR: ZIP file missing after PowerShell step.
  pause
  exit /b 1
)

echo Cleaning temporary files...
rmdir /s /q "!WORK_DIR!" 2>nul

echo.
echo Backup created successfully:
echo !ZIP_FILE!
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
        "backup_info_title": "Backup: Stash-Datenordner",
        "backup_info_body": "Das Backup-Skript braucht den Windows-Pfad zu dem Ordner, in dem die Stash-Datenbank liegt (z. B. stash-go.sqlite sowie Unterordner wie blobs, metadata …).\n\nLiegt dieser Ordner auf einem NAS: per SMB als Freigabe bereitstellen und in Windows als Netzlaufwerk (z. B. S:) oder als UNC-Pfad (\\\\Server\\Freigabe\\…) einbinden. Im Skript genau diesen für Windows erreichbaren Pfad angeben — reine Linux-Pfade vom NAS funktionieren in der Windows-Eingabeaufforderung ohne solche Einbindung nicht.",
        "tab_scenes": "Szenen",
        "tab_tags": "Tags",
        "tab_markers": "Marker",
        "tab_batch": "Batch",
        "tab_cleanup": "Bereinigung",
        "cleanup_hint": "Findet Marker, deren Start- oder Endzeit über die Videolänge hinausgeht (z. B. durch fehlerhaften AI-Tagger).",
        "cleanup_scan_btn": "Scannen",
        "cleanup_status_scanning": "Scanne Szenen… (Seite {p})",
        "cleanup_status_done": "{n} ungültige Marker in {s} Szenen gefunden.",
        "cleanup_status_clean": "Keine überlaufenden Marker gefunden — alles in Ordnung.",
        "cleanup_delete_selected": "Ausgewählte löschen",
        "cleanup_delete_all": "Alle löschen",
        "cleanup_confirm_delete": "{n} Marker wirklich löschen?",
        "cleanup_deleted_done": "{n} Marker gelöscht.",
        "cleanup_deleting_progress": "Lösche… {done}/{total}",
        "cleanup_clamp_selected": "Ausgewählte kürzen",
        "cleanup_clamp_all": "Alle kürzen",
        "cleanup_clamping_progress": "Kürze… {done}/{total}",
        "cleanup_clamped_done": "{n} Marker auf Videolänge gekürzt.",
        "cleanup_confirm_clamp": "{n} Marker auf Videolänge kürzen?",
        "cleanup_tolerance_label": "Toleranz (Sek.)",
        "cleanup_tolerance_hint": "Marker bis zu dieser Überschreitung werden zum Kürzen vorgeschlagen statt zum Löschen.",
        "cleanup_section_clamp": "Kürzen (≤ Toleranz über Videolänge)",
        "cleanup_section_delete": "Löschen (weit über Videolänge)",
        "cleanup_ctx_open_stash": "Szene in Stash öffnen",
        "cleanup_ctx_open_player": "Im Player öffnen",
        "cleanup_col_header": "Szene-ID | Titel | Marker | Start → Ende | Dauer",
        "cleanup_no_selection": "Keine Marker ausgewählt.",
        "search_scene_ph": "Szene suchen (Titel oder Dateipfad)",
        "search": "Suchen",
        "reload": "Neu laden",
        "scene_count": "Szenen",
        "scene_id_ph": "Szene ID",
        "load": "Laden",
        "load_clipboard": "ID aus Zwischenablage",
        "clipboard_empty_title": "Zwischenablage",
        "clipboard_empty_body": "Kein Text in der Zwischenablage (zuerst URL oder Szenen-ID kopieren).",
        "clipboard_invalid_title": "Keine Szenen-ID erkannt",
        "clipboard_invalid_body": "Erwartet wird eine reine Ziffern-ID oder eine Stash-URL mit …/scenes/123",
        "scenes_section_search": "Suchen & Treffer",
        "scenes_section_results": "Trefferliste",
        "scenes_section_loaded": "Geladene Szene",
        "scene_search_empty": "Keine Treffer — Suchbegriff ändern oder Stash/Verbindung prüfen.",
        "scene_search_enter_hint": "Enter im Suchfeld startet die Suche.",
        "scene_id_row_hint": "Klick: Szenen-ID übernehmen · Shift+Klick: nur markieren · Doppelklick: laden. Rechtsklick: u. a. Stash-URL kopieren. Unten: Dateiname für Import ohne kompletten Pfad.",
        "scene_loaded_badge": "Geladen",
        "scenes_copied": "In Zwischenablage kopiert.",
        "context_copy_sid": "Szenen-ID kopieren",
        "context_copy_path": "Dateipfad kopieren",
        "context_copy_filename": "Dateiname kopieren",
        "context_copy_stash_url": "Stash-Szenen-URL kopieren",
        "ctx_copy_path_empty": "Kein Dateipfad für diese Zeile.",
        "scene_selected_filename_label": "Dateiname (Auswahl)",
        "scene_selected_filename_copy_btn": "Kopieren",
        "open_in_stash": "In Stash öffnen",
        "context_open_stash": "In Stash öffnen",
        "context_open_explorer": "Ordner im Explorer öffnen",
        "ctx_no_path_title": "Kein Dateipfad",
        "ctx_no_path_body": "Für diese Szene ist kein Dateipfad hinterlegt.",
        "ctx_open_folder_failed": "Ordner konnte nicht geöffnet werden",
        "no_scene_loaded": "Keine Szene geladen",
        "tags_loaded_scene": "Tags der geladenen Szene (eine pro Zeile)",
        "tags_section_scene": "Szene-Tags",
        "tags_section_global": "Stash-Tagverwaltung (Tag-Einträge)",
        "tags_global_scope_hint": "«Tag in Stash löschen» entfernt den Tag-Eintrag in Stash. Nur die Zuordnung «Szene hat diesen Tag» bei den passenden Szenen streichen, ohne den Eintrag zu löschen: Tab «Batch», untere Karte «Von Treffern abnehmen» (gleiche Suche/Liste wie «Tag anwenden»).",
        "tags_active_scene": "Aktive Szene: {id} · {title}",
        "tags_no_scene_hint": "Keine Szene geladen — im Tab «Szenen» eine Szene laden, dann hier «Aus Szene laden» oder diesen Tab erneut öffnen (wenn automatisches Laden aktiv ist).",
        "tags_autoload_label": "Tab öffnen: Tags aus Stash laden (nur ohne offene ungespeicherte Änderungen)",
        "markers_autoload_label": "Tab öffnen: Marker aus geladener Szene übernehmen (nur ohne offene Formular-Änderungen)",
        "markers_no_scene_hint": "Keine Szene geladen — im Tab «Szenen» eine Szene laden, dann «Marker aus Szene laden» oder diesen Tab erneut öffnen (wenn automatisches Laden aktiv ist).",
        "markers_discard_loadfrom_body": "Das Marker-Formular wurde geändert. Mit den Markern der geladenen Szene überschreiben?",
        "markers_discard_switch_body": "Das Marker-Formular wurde geändert und nicht gespeichert. Trotzdem die Szene wechseln?",
        "markers_discard_reload_body": "Das Marker-Formular wurde geändert. Mit den Daten aus Stash überschreiben?",
        "editors_discard_switch_both": "Tag-Liste und Marker-Formular wurden geändert und nicht gespeichert. Trotzdem die Szene wechseln?",
        "editors_discard_reload_both": "Tag-Liste und Marker-Formular wurden geändert. Mit den Daten aus Stash überschreiben?",
        "scene_editor_discard_title": "Ungespeicherte Änderungen",
        "markers_dirty_badge": "Marker ungespeichert",
        "markers_section_scene": "Szene",
        "markers_section_list": "Marker in dieser Szene",
        "markers_section_edit": "Marker bearbeiten",
        "markers_section_xfer": "Marker kopieren",
        "markers_count": "{n} Marker",
        "markers_count_zero": "Keine Marker geladen",
        "markers_go_scenes_tab": "Tab Szenen",
        "markers_field_select": "Auswahl",
        "markers_field_title": "Titel",
        "markers_field_start": "Start",
        "markers_field_end": "Ende",
        "markers_field_tag": "Primary-Tag",
        "markers_list_double_hint": "Doppelklick: Marker im Player ab Startzeit anzeigen (Player wird bei Bedarf ge\u00f6ffnet).",
        "context_open_markers_tab": "Im Marker-Tab öffnen",
        "tags_dirty_badge": "Ungespeichert",
        "tags_discard_title": "Tag-Editor",
        "tags_discard_switch_body": "Die Tag-Liste wurde geändert und nicht gespeichert. Trotzdem die Szene wechseln und den Editor verwerfen?",
        "tags_discard_reload_body": "Die Tag-Liste wurde geändert. Mit den Daten aus Stash überschreiben (Änderungen verwerfen)?",
        "tags_discard_loadfrom_body": "Die Tag-Liste wurde geändert. Mit den Tags aus der geladenen Szene überschreiben?",
        "tags_revert_title": "Änderungen verwerfen?",
        "tags_revert_body": "Editor auf den zuletzt geladenen Stand zurücksetzen?",
        "tags_unknown_hint": "Beim Speichern werden nur bereits in Stash existierende Tag-Namen akzeptiert.",
        "tags_esc_hint": "Esc im Tag-Editor: ungespeicherte Änderungen zurücksetzen.",
        "tags_reverted": "Tag-Liste zurückgesetzt.",
        "context_copy_tag_name": "Tag kopieren",
        "context_tags_remove_line": "Zeile aus Editor entfernen",
        "context_tags_use_for_remove": "Für «Entfernen» auswählen",
        "load_from_scene": "Aus Szene laden",
        "tags_load_scene_btn": "Szene laden",
        "tag_add_to_scene": "Tag zur Szene hinzufügen",
        "add_to_scene": "Zur Szene hinzufügen",
        "tag_remove_from_scene": "Tag aus Szene entfernen",
        "remove_from_scene": "Aus Szene entfernen",
        "remove_save": "Entfernen + speichern",
        "save_all_scene_tags": "Alle aktuellen Szene-Tags speichern (komplett übernehmen)",
        "new_global_tag_ph": "Neuen globalen Tag eingeben",
        "add_tag": "Tag hinzufügen",
        "select_global_tag_delete": "Tag-Eintrag in Stash zum Löschen wählen",
        "delete_tag": "Tag in Stash löschen",
        "replace_tag_section": "Tag auf allen Szenen ersetzen (nur Szene-Tags; Marker-Primary-Tags bleiben unverändert).",
        "replace_tag_old_ph": "Alter Tag …",
        "replace_tag_new_ph": "Neuer Tag …",
        "replace_tag_global_btn": "Global ersetzen",
        "replace_tag_bad_title": "Tag ersetzen",
        "replace_tag_bad_old": "Bitte einen existierenden Tag unter „Alter Tag“ wählen.",
        "replace_tag_bad_new": "Bitte einen neuen Tag-Namen wählen oder eintragen.",
        "replace_tag_same": "Alter und neuer Tag dürfen nicht identisch sein.",
        "replace_tag_confirm": "{n} Szenen haben den Tag „{old}“. Auf allen durch „{new}“ ersetzen?",
        "replace_tag_none": "Keine Szene hat diesen Tag — nichts geändert.",
        "replace_tag_done": "Tag auf {n} Szenen ersetzt.",
        "replace_tag_done_title": "Ersetzen abgeschlossen",
        "note_tag_marker": "Hinweis: Tags und Marker sind getrennt. Marker können ohne passenden Tag weiter existieren.",
        "load_markers_scene": "Marker aus Szene laden",
        "select_marker": "Marker auswählen",
        "marker_clear_pick_btn": "Auswahl löschen",
        "title_ph": "Titel",
        "start_ph": "Start (HH:MM:SS)",
        "end_ph": "Ende (HH:MM:SS)",
        "primary_tag_opt": "Primary Tag (optional)",
        "marker_tag_missing_title": "Tag existiert nicht",
        "marker_tag_missing_body": "Der Primary-Tag „{name}“ ist in Stash noch nicht vorhanden.\nSoll er jetzt automatisch angelegt werden?",
        "marker_primary_required_title": "Primary-Tag nötig",
        "marker_primary_required_body": "Stash verlangt für jeden neuen Marker einen Primary-Tag.\nBitte im Feld „Primary Tag“ einen Tag auswählen oder eintragen (Dropdown).",
        "new": "Neu",
        "save": "Speichern",
        "delete": "Löschen",
        "batch_ready": "Batch bereit",
        "batch_section_remove": "Von Treffern abnehmen (nur Szene-Tags)",
        "batch_section_search": "Tag per Dateiname / Pfad",
        "batch_section_results": "Trefferliste",
        "batch_keyword_enter_hint": "Enter im Suchfeld startet die Treffer-Suche.",
        "batch_results_double_hint": "Doppelklick auf eine Zeile: Szene in Stash öffnen.",
        "batch_scope_section": "Umfang (Tag anwenden & von Treffern abnehmen)",
        "batch_scope_shared_hint": "Gilt für «Tag anwenden» und «Von Treffern abnehmen»; bei «Nur ausgewählte» Zeilen in der Trefferliste markieren.",
        "batch_search_empty": "Keine Treffer — Suchbegriffe ändern oder ohne Filter alle Szenen laden.",
        "batch_no_scenes": "Keine Szenen von Stash geladen.",
        "batch_remove_confirm": "Tag „{tag}“ wirklich bei {n} Treffer-Szenen abnehmen (nur Szene-Listen, Tag bleibt in Stash)?",
        "batch_remove_confirm_and_delete": "Tag „{tag}“ wird bei {n} Szenen abgenommen UND danach endgültig aus Stash gelöscht! Fortfahren?",
        "batch_remove_none": "Im gewählten Umfang hat keine Szene diesen Tag — nichts geändert.",
        "batch_remove_done": "Tag bei {n} Treffer-Szenen abgenommen (Szene-Tags).",
        "batch_no_selection_title": "Keine Auswahl",
        "batch_no_selection_body": "„Nur ausgewählte“ ist aktiv, aber es ist keine Zeile markiert. Zeilen mit Klick oder Strg+Klick wählen.",
        "batch_idle_hint": "Suchbegriffe eintragen und «Treffer suchen» — leeres Feld lädt alle Szenen in die Liste.",
        "batch_tag_op_title": "Batch",
        "batch_tag_unknown": "Tag nicht in Stash gefunden — Dropdown oder exakten Namen verwenden.",
        "batch_status_search_done": "{n} Treffer (Filter: {terms})",
        "batch_terms_all": "alle Dateien",
        "batch_search_mode_tag": "Nach Tag",
        "batch_search_mode_path": "Nach Pfad",
        "batch_search_tag_ph": "Tag wählen …",
        "batch_tag_add_btn": "Hinzufügen",
        "batch_tag_remove_btn": "Entfernen",
        "batch_tag_action_label": "Tag-Aktion",
        "batch_add_done": "Tag \u201e{tag}\u201c bei {n} Szenen hinzugef\u00fcgt.",
        "batch_ctx_open_player": "Im Player öffnen",
        "remove_tag_all_scenes": "Gleiche Treffer wie bei «Tag anwenden»: Suchbegriffe im Pfad, «Alle Treffer» oder markierte Zeilen in der Liste darüber. Leeres Suchfeld = alle Szenen aus Stash (vorsichtig nutzen). Der Tag-Eintrag in Stash bleibt — löschen: Tab «Tags» → «Tag in Stash löschen». Marker-Primary-Tags bleiben unberührt.",
        "tag_name_freetext": "Tagname (frei eingeben oder Dropdown)",
        "select_tag_remove": "Tag zum Entfernen wählen",
        "batch_remove_also_delete": "Tag auch aus Stash l\u00f6schen",
        "batch_remove_also_delete_confirm": "Der Tag \u201e{tag}\u201c wird nach dem Abnehmen endg\u00fcltig aus Stash gel\u00f6scht. Fortfahren?",
        "batch_remove_also_delete_done": "Tag \u201e{tag}\u201c wurde aus Stash gel\u00f6scht.",
        "remove_tag_all_btn": "Von Treffern abnehmen",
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
        "settings_player_path_section": "Marker-Player: NAS-/Serverpfade",
        "settings_player_prefix_remote": "Pfadpräfix wie von Stash geliefert",
        "settings_player_prefix_remote_ph": "z. B. /data/",
        "settings_player_prefix_local": "Auf diesem PC ersetzen durch",
        "settings_player_prefix_local_ph": "z. B. S:\\Medien oder \\\\NAS\\Freigabe",
        "settings_player_path_hint": "Wenn Stash Linux-Pfade (Synology …) speichert und der Player auf Windows läuft: hier den Anfang des Serverpfads und den passenden lokalen Ordner eintragen (gemountete Freigabe).",
        "settings_player_path_info_title": "Pfadpräfixe für den Marker-Player",
        "settings_player_path_info_body": "Zwei Felder — es wird nur der Anfang des Dateipfads ersetzt, den Stash für die Videodatei meldet:\n\n• Erstes Feld («Pfadpräfix wie von Stash geliefert»): Der exakte Anfang des Pfads aus Stash, z. B. /data/… auf dem Linux-NAS.\n\n• Zweites Feld («Auf diesem PC ersetzen durch»): Wie dieselbe Datei auf deinem Windows-Rechner erreichbar ist — z. B. Laufwerk S:\\… oder UNC \\\\Server\\Freigabe\\…\n\nStash ändert den Pfad nicht; der Player ersetzt nur diesen Anfang, damit Windows die Datei öffnen kann.\n\nBeispiel:\nStash meldet: /data/film.mp4\nLokal: S:\\Medien\\film.mp4\n→ Remote: /data/\n→ Lokal: S:\\Medien\\",
        "markers_nav_prev": "← Vorherige Szene",
        "markers_nav_next": "Nächste Szene →",
        "markers_nav_title": "Szene wechseln",
        "markers_nav_no_scene": "Es ist keine Szene geladen.",
        "markers_nav_empty_list": "Die Trefferliste unter «Szenen» ist leer. Dort eine Suche starten und eine Szene aus der Liste laden — die Reihenfolge der Liste bestimmt «vorher» und «nachher».",
        "markers_nav_not_in_list": "Die geladene Szene steht nicht in der aktuellen Trefferliste unter «Szenen». Dort suchen und die Szene aus der Liste laden (Reihenfolge = Navigation).",
        "markers_nav_end": "In dieser Richtung gibt es keine weitere Szene in der aktuellen Trefferliste.",
        "markers_list_delete_hint": "In der Liste: Zeilen mit der Maus markieren, Entf oder Rücktaste löscht (mehrere möglich).",
        "markers_delete_none_title": "Keine Auswahl",
        "markers_delete_none_body": "Kein Marker ausgewählt. Einzeln in der Liste anklicken oder mehrere Zeilen mit der Maus markieren, dann Entf / Rücktaste oder «Löschen».",
        "markers_delete_confirm_title": "Marker löschen",
        "markers_delete_confirm_one": "Ausgewählten Marker wirklich löschen?",
        "markers_delete_confirm_many": "{n} Marker wirklich löschen?",
        "markers_delete_done": "{n} Marker gelöscht.",
        "graphql_ph": "z. B. http://localhost:9999/graphql",
        "api_key_ph": "optional",
        "stash_url_missing": "Bitte die GraphQL-URL in den Einstellungen (Zahnrad) eintragen.",
        "top_err_url": "GraphQL-URL fehlt — bitte unter Einstellungen (Zahnrad) eintragen.",
        "top_err_api": "API-Zugriff fehlgeschlagen — prüfen Sie den API-Key unter Einstellungen (Zahnrad).",
        "marker_player_btn": "Player",
        "marker_player_window_title": "Marker-Vorschau (lokale Datei)",
        "marker_player_url_label": "Stash-Szenen-URL",
        "marker_player_url_ph": "https://…/scenes/123 oder nur 123",
        "marker_player_load_btn": "Video laden",
        "marker_player_hint": "Slider scrubben, Pfeiltasten ±Feinschritt, Umschalt+Pfeil ±Grobschritt. I = Start ins Marker-Formular, O = Ende + Titel + Primary-Tag. F11 Vollbild, Esc beenden. Fenstergröße und Schritte werden gespeichert.",
        "marker_player_playback_fps": "Wiedergabe fps:",
        "marker_player_playback_speed": "Tempo:",
        "marker_player_fine_step": "Fein:",
        "marker_player_coarse_step": "Grob:",
        "marker_player_fullscreen_btn": "Vollbild",
        "marker_player_keys_btn": "Tasten…",
        "marker_player_copy_url_btn": "URL kopieren",
        "marker_player_copy_url_no_scene_title": "Keine Szenen-ID",
        "marker_player_copy_url_no_scene_body": "Trage oben eine Stash-Szenen-URL oder eine Ziffern-ID ein, oder lade eine Szene im Editor — sonst kann keine URL erzeugt werden.",
        "marker_player_keys_title": "Marker-Player: Tasten",
        "marker_player_keys_body": "• Pfeil links/rechts: ±Feinschritt (Menü „Fein“)\n• Umschalt + Pfeil: ±Grobschritt (Menü „Grob“)\n• I: Startzeit ins Marker-Formular\n• O: Ende + Titel-Dialog (+ Primary-Tag bei neuem Marker)\n• Enter in der URL-Zeile: Video laden\n• F11: Vollbild an/aus (Esc: Vollbild aus)\n• „URL kopieren“: Stash-Web-URL aus der aktuellen Szenen-ID in die Zwischenablage (wie Tab Szenen)",
        "marker_player_need_video_title": "Player",
        "marker_player_need_video_body": "Bitte zuerst ein Video laden.",
        "marker_player_bad_url_title": "URL",
        "marker_player_bad_url_body": "Bitte eine Stash-URL mit /scenes/… oder nur die numerische Szenen-ID einfügen.",
        "marker_player_open_stash_no_scene_title": "Keine Szenen-ID",
        "marker_player_open_stash_no_scene_body": "Trage oben eine Stash-Szenen-URL (…/scenes/123) oder eine Ziffern-ID ein, oder lade eine Szene im Editor.",
        "marker_player_no_path_title": "Kein Dateipfad",
        "marker_player_no_path_body": "Stash liefert für diese Szene keinen Videopfad.",
        "marker_player_load_fail_title": "Stash",
        "marker_player_open_fail_title": "Video",
        "marker_player_open_fail_body": "Konnte Datei nicht öffnen:\n{path}",
        "marker_player_mapped_from": "Stash lieferte: {original}",
        "marker_player_remote_path_hint": "\n\nHinweis: Der Pfad wirkt wie ein Linux-Pfad auf dem Stash-Server (z. B. Synology unter /data/…). Der Player läuft auf diesem Windows-Rechner und braucht eine hier sichtbare Datei — z. B. per SMB gemountet als Laufwerk oder UNC (\\\\Server\\Freigabe\\…). Stash speichert oft den NAS-internen Pfad; der PC muss dieselbe Datei unter einem Windows-Pfad erreichen können. Unter Einstellungen (Zahnrad) kannst du Präfix-Ersetzung für den Player eintragen.",
        "marker_player_missing_deps_title": "Fehlende Pakete",
        "marker_player_missing_deps_short": "Bitte installieren: pip install opencv-python-headless\n(Dann App neu starten.)",
        "marker_player_status_i": "Start aus Player: {t} — jetzt O drücken für Ende + Titel.",
        "marker_player_status_o": "Zeiten übernommen: {a} → {b} — Titel ggf. im Marker-Tab prüfen und speichern.",
        "marker_player_title_dialog_title": "Marker-Titel",
        "marker_player_title_dialog_prompt": "Name der Markierung:",
        "marker_player_primary_title": "Primary-Tag",
        "marker_player_primary_body": "Stash braucht einen Primary-Tag. Tippe zum Filtern (z. B. „pre“ → nur Tags die mit „pre“ beginnen). Klick auf einen Tag speichert den Marker sofort (wenn Backup-Häkchen aktiv ist).",
        "marker_player_primary_or_new_ph": "Neuer Tag (nicht in der Liste) — Enter oder Button",
        "marker_player_tag_search_ph": "Tag suchen (Präfix, z. B. pre)",
        "marker_player_new_tag_btn": "Neuen Tag übernehmen + speichern",
        "marker_player_primary_later": "Später",
        "marker_player_primary_empty": "Bitte einen Tag aus der Liste wählen oder einen neuen Namen eintragen.",
        "marker_player_primary_cancel_hint": "Primary-Tag noch offen — im Marker-Tab auswählen, sonst speichert Stash nicht.",
        "marker_player_list_truncated": "… {n} weitere — weiter eingrenzen.",
        "marker_player_autosave_blocked_title": "Speichern",
        "marker_player_autosave_blocked_body": "Marker ist im Formular gesetzt. Bitte zuerst das Backup-Häkchen setzen, dann „Speichern“ im Marker-Tab — oder Häkchen setzen und den Tag hier erneut wählen.",
        "marker_player_scene_switch_cancelled_title": "Szene unverändert",
        "marker_player_scene_switch_cancelled_body": "Der Editor bleibt bei der bisherigen Szene — das neue Video wurde nicht geladen. Passe die URL im Player an oder wechsle zuerst im Tab «Szenen» die Szene.",
        "marker_player_scene_sync_failed_body": "Die Szene im Editor ließ sich nicht mit der Player-URL abgleichen.",
        "marker_xfer_title": "Marker kopieren (URL → URL)",
        "marker_xfer_src_ph": "Quelle: Stash-URL oder Szenen-ID",
        "marker_xfer_dst_ph": "Ziel: Stash-URL oder Szenen-ID",
        "marker_xfer_btn": "Übertragen",
        "marker_xfer_bad": "Bitte gültige Quell- und Ziel-URL bzw. Szenen-ID eintragen.",
        "marker_xfer_same": "Quelle und Ziel dürfen nicht dieselbe Szene sein.",
        "marker_xfer_none_src": "Die Quell-Szene hat keine Marker.",
        "marker_xfer_confirm": "{n} Marker von der oberen Szene zur unteren Szene kopieren?",
        "marker_xfer_confirm_with_dest": "Ziel hat bereits {d} Marker. {n} Marker von der Quelle zusätzlich anlegen?",
        "marker_xfer_done": "{n} Marker übertragen.",
        "marker_xfer_partial": "{n} übertragen, {m} übersprungen/fehlgeschlagen.",
        "marker_xfer_skip_no_tag": "Übersprungen (ohne Primary-Tag): {t}",
        "marker_xfer_dur_placeholder": "Dauer-Vergleich: beide URLs/IDs eintragen.",
        "marker_xfer_dur_fetch_fail": "Dauer: Abruf von Stash fehlgeschlagen.",
        "marker_xfer_dur_unknown": "Dauer: Stash liefert für eine oder beide Dateien keinen Wert.",
        "marker_xfer_dur_line": "Quelle {sa} | Ziel {da} | Differenz {dd} ({pct:.1f}% der Quell-Länge)",
        "marker_xfer_dur_ok_hint": "Längen wirken ähnlich.",
        "marker_xfer_dur_warn_hint": "Hinweis: größere Längen-Differenz — Marker-Zeiten ggf. prüfen.",
        "marker_xfer_toggle_expand": "Marker kopieren (URL → URL) — Bereich einblenden",
        "marker_xfer_toggle_collapse": "Marker kopieren (URL → URL) — Bereich ausblenden",
        "marker_xfer_swap": "Tauschen",
    },
    "en": {
        "connect": "Connect",
        "save_settings": "Save settings",
        "not_connected": "Not connected",
        "write_guard": "I created a recent backup (required before write actions)",
        "start_backup": "Start backup",
        "backup_info_title": "Backup: Stash data folder",
        "backup_info_body": "The backup script needs the Windows path to the folder that contains the Stash database (e.g. stash-go.sqlite and subfolders such as blobs, metadata …).\n\nIf that folder lives on a NAS: share it with SMB, then connect it in Windows as a mapped drive (e.g. S:) or UNC path (\\\\server\\share\\…). Enter that reachable Windows path in the script — raw Linux paths from the NAS are not usable from Windows cmd without such a mount.",
        "tab_scenes": "Scenes",
        "tab_tags": "Tags",
        "tab_markers": "Markers",
        "tab_batch": "Batch",
        "tab_cleanup": "Cleanup",
        "cleanup_hint": "Finds markers whose start or end time exceeds the video duration (e.g. from a faulty AI tagger).",
        "cleanup_scan_btn": "Scan",
        "cleanup_status_scanning": "Scanning scenes… (page {p})",
        "cleanup_status_done": "{n} invalid markers in {s} scenes found.",
        "cleanup_status_clean": "No overflowing markers found — everything is fine.",
        "cleanup_delete_selected": "Delete selected",
        "cleanup_delete_all": "Delete all",
        "cleanup_confirm_delete": "Really delete {n} markers?",
        "cleanup_deleted_done": "{n} markers deleted.",
        "cleanup_deleting_progress": "Deleting… {done}/{total}",
        "cleanup_clamp_selected": "Clamp selected",
        "cleanup_clamp_all": "Clamp all",
        "cleanup_clamping_progress": "Clamping… {done}/{total}",
        "cleanup_clamped_done": "{n} markers clamped to video duration.",
        "cleanup_confirm_clamp": "Clamp {n} markers to video duration?",
        "cleanup_tolerance_label": "Tolerance (sec)",
        "cleanup_tolerance_hint": "Markers exceeding by up to this amount are suggested for clamping instead of deletion.",
        "cleanup_section_clamp": "Clamp (within tolerance of video duration)",
        "cleanup_section_delete": "Delete (far beyond video duration)",
        "cleanup_ctx_open_stash": "Open scene in Stash",
        "cleanup_ctx_open_player": "Open in Player",
        "cleanup_col_header": "Scene ID | Title | Marker | Start → End | Duration",
        "cleanup_no_selection": "No markers selected.",
        "search_scene_ph": "Search scene (title or filepath)",
        "search": "Search",
        "reload": "Reload",
        "scene_count": "scenes",
        "scene_id_ph": "Scene ID",
        "load": "Load",
        "load_clipboard": "ID from clipboard",
        "clipboard_empty_title": "Clipboard",
        "clipboard_empty_body": "Clipboard is empty (copy a Stash scene URL or numeric scene ID first).",
        "clipboard_invalid_title": "No scene ID found",
        "clipboard_invalid_body": "Expected digits only, or a Stash URL containing …/scenes/123",
        "scenes_section_search": "Search & results",
        "scenes_section_results": "Search results",
        "scenes_section_loaded": "Loaded scene",
        "scene_search_empty": "No matches — try different terms or check Stash/connection.",
        "scene_search_enter_hint": "Press Enter in the search field to run the search.",
        "scene_id_row_hint": "Click: apply scene ID · Shift+click: highlight only · Double-click: load. Right-click: copy Stash scene URL, etc. Bottom: file name only (avoids Open-with on Enter in some apps).",
        "scene_loaded_badge": "Loaded",
        "scenes_copied": "Copied to clipboard.",
        "context_copy_sid": "Copy scene ID",
        "context_copy_path": "Copy file path",
        "context_copy_filename": "Copy file name",
        "context_copy_stash_url": "Copy Stash scene URL",
        "ctx_copy_path_empty": "No file path for this row.",
        "scene_selected_filename_label": "File name (selection)",
        "scene_selected_filename_copy_btn": "Copy",
        "open_in_stash": "Open in Stash",
        "context_open_stash": "Open in Stash",
        "context_open_explorer": "Open folder in File Explorer",
        "ctx_no_path_title": "No file path",
        "ctx_no_path_body": "This scene has no file path in Stash.",
        "ctx_open_folder_failed": "Could not open folder",
        "no_scene_loaded": "No scene loaded",
        "tags_loaded_scene": "Loaded scene tags (one per line)",
        "tags_section_scene": "Scene tags",
        "tags_section_global": "Stash tag entries (library)",
        "tags_global_scope_hint": "“Delete tag in Stash” removes the tag entity from Stash. To detach a tag from scenes using the same search/selection as batch apply, use the Batch tab — bottom card (“Detach from matches”).",
        "tags_active_scene": "Active scene: {id} · {title}",
        "tags_no_scene_hint": "No scene loaded — load one in the Scenes tab, then use “Load from scene” here, or revisit this tab (if auto-load is enabled).",
        "tags_autoload_label": "When opening this tab: load tags from Stash (only if there are no unsaved edits)",
        "markers_autoload_label": "When opening this tab: load markers from the loaded scene (only if the marker form has no unsaved edits)",
        "markers_no_scene_hint": "No scene loaded — load one in the Scenes tab, then use “Load markers from scene”, or revisit this tab (if auto-load is enabled).",
        "markers_discard_loadfrom_body": "The marker form was edited. Overwrite with markers from the loaded scene?",
        "markers_discard_switch_body": "The marker form was edited but not saved. Switch scene anyway?",
        "markers_discard_reload_body": "The marker form was edited. Overwrite with data from Stash?",
        "editors_discard_switch_both": "Tags and the marker form were edited but not saved. Switch scene anyway?",
        "editors_discard_reload_both": "Tags and the marker form were edited. Overwrite with data from Stash?",
        "scene_editor_discard_title": "Unsaved changes",
        "markers_dirty_badge": "Unsaved markers",
        "markers_section_scene": "Scene",
        "markers_section_list": "Markers in this scene",
        "markers_section_edit": "Edit marker",
        "markers_section_xfer": "Copy markers",
        "markers_count": "{n} markers",
        "markers_count_zero": "No markers loaded",
        "markers_go_scenes_tab": "Scenes tab",
        "markers_field_select": "Selection",
        "markers_field_title": "Title",
        "markers_field_start": "Start",
        "markers_field_end": "End",
        "markers_field_tag": "Primary tag",
        "markers_list_double_hint": "Double-click: show marker at start time in the player (opens player if needed).",
        "context_open_markers_tab": "Open in Markers tab",
        "tags_dirty_badge": "Unsaved",
        "tags_discard_title": "Tag editor",
        "tags_discard_switch_body": "Tag list was edited but not saved. Switch scene anyway and discard editor changes?",
        "tags_discard_reload_body": "Tag list was edited. Overwrite with data from Stash (discard local changes)?",
        "tags_discard_loadfrom_body": "Tag list was edited. Overwrite with tags from the loaded scene?",
        "tags_revert_title": "Discard changes?",
        "tags_revert_body": "Reset the editor to the last loaded state?",
        "tags_unknown_hint": "Saving only accepts tag names that already exist in Stash.",
        "tags_esc_hint": "Esc in the tag editor: revert unsaved changes.",
        "tags_reverted": "Tag list reverted.",
        "context_copy_tag_name": "Copy tag name",
        "context_tags_remove_line": "Remove line from editor",
        "context_tags_use_for_remove": "Use for “Remove from scene”",
        "load_from_scene": "Load from scene",
        "tags_load_scene_btn": "Load scene",
        "tag_add_to_scene": "Tag to add to scene",
        "add_to_scene": "Add to scene",
        "tag_remove_from_scene": "Tag to remove from scene",
        "remove_from_scene": "Remove from scene",
        "remove_save": "Remove + save",
        "save_all_scene_tags": "Save all current scene tags (overwrite scene tags)",
        "new_global_tag_ph": "Enter new global tag",
        "add_tag": "Add tag",
        "select_global_tag_delete": "Pick tag entry to delete in Stash",
        "delete_tag": "Delete tag in Stash",
        "replace_tag_section": "Replace tag on all scenes (scene tags only; marker primary tags are not changed).",
        "replace_tag_old_ph": "Old tag …",
        "replace_tag_new_ph": "New tag …",
        "replace_tag_global_btn": "Replace globally",
        "replace_tag_bad_title": "Replace tag",
        "replace_tag_bad_old": "Pick an existing tag in “Old tag”.",
        "replace_tag_bad_new": "Enter or pick a new tag name.",
        "replace_tag_same": "Old and new tag must be different.",
        "replace_tag_confirm": "{n} scenes have tag “{old}”. Replace all with “{new}”?",
        "replace_tag_none": "No scene has this tag — nothing to do.",
        "replace_tag_done": "Tag replaced on {n} scenes.",
        "replace_tag_done_title": "Replace complete",
        "note_tag_marker": "Note: tags and markers are separate. Markers can still exist without a matching tag.",
        "load_markers_scene": "Load markers from scene",
        "select_marker": "Select marker",
        "marker_clear_pick_btn": "Clear selection",
        "title_ph": "Title",
        "start_ph": "Start (HH:MM:SS)",
        "end_ph": "End (HH:MM:SS)",
        "primary_tag_opt": "Primary Tag (optional)",
        "marker_tag_missing_title": "Tag does not exist",
        "marker_tag_missing_body": "The primary tag '{name}' does not exist in Stash yet.\nCreate it automatically now?",
        "marker_primary_required_title": "Primary tag required",
        "marker_primary_required_body": "Stash requires a primary tag for every new marker.\nPick or enter a tag in the Primary Tag field (dropdown).",
        "new": "New",
        "save": "Save",
        "delete": "Delete",
        "batch_ready": "Batch ready",
        "batch_section_remove": "Detach from matches (scene tags only)",
        "batch_section_search": "Add tag by filename / path filter",
        "batch_section_results": "Match list",
        "batch_keyword_enter_hint": "Press Enter in the search field to run the match search.",
        "batch_results_double_hint": "Double-click a row to open the scene in Stash.",
        "batch_scope_section": "Scope (apply tag & detach from matches)",
        "batch_scope_shared_hint": "Applies to “Apply tag” and “Detach from matches”; for “Only selected”, select rows in the match list.",
        "batch_search_empty": "No matches — change search terms, or search with an empty field to load all scenes.",
        "batch_no_scenes": "No scenes returned from Stash.",
        "batch_remove_confirm": "Really detach “{tag}” from {n} scenes in the current scope (scene tag lists only; tag entry stays in Stash)?",
        "batch_remove_confirm_and_delete": "Tag \"{tag}\" will be detached from {n} scenes AND permanently deleted from Stash! Continue?",
        "batch_remove_none": "No scene in the current scope has this tag — nothing changed.",
        "batch_remove_done": "Tag detached from {n} scenes in scope (scene tags).",
        "batch_no_selection_title": "No selection",
        "batch_no_selection_body": "“Only selected” is on, but no rows are selected. Click or Ctrl+click rows to select.",
        "batch_idle_hint": "Enter search terms and click “Search matches” — an empty field loads all scenes into the list.",
        "batch_tag_op_title": "Batch",
        "batch_tag_unknown": "Tag not found in Stash — use the dropdown or an exact name.",
        "batch_status_search_done": "{n} matches (filter: {terms})",
        "batch_terms_all": "all files",
        "batch_search_mode_tag": "By tag",
        "batch_search_mode_path": "By path",
        "batch_search_tag_ph": "Select tag …",
        "batch_tag_add_btn": "Add",
        "batch_tag_remove_btn": "Remove",
        "batch_tag_action_label": "Tag action",
        "batch_add_done": "Tag \"{tag}\" added to {n} scenes.",
        "batch_ctx_open_player": "Open in Player",
        "remove_tag_all_scenes": "Same scope as “Apply tag”: path keywords, “All matches” or checked rows in the list above. Empty search field = all scenes from Stash (use carefully). The tag entry in Stash remains — delete it under Tags → “Delete tag in Stash”. Marker primary tags are unchanged.",
        "tag_name_freetext": "Tag name (free text or dropdown)",
        "select_tag_remove": "Select tag to remove",
        "batch_remove_also_delete": "Also delete tag from Stash",
        "batch_remove_also_delete_confirm": "Tag \"{tag}\" will be permanently deleted from Stash after detaching. Continue?",
        "batch_remove_also_delete_done": "Tag \"{tag}\" deleted from Stash.",
        "remove_tag_all_btn": "Detach from matches",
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
        "settings_player_path_section": "Marker player: NAS / server paths",
        "settings_player_prefix_remote": "Path prefix as returned by Stash",
        "settings_player_prefix_remote_ph": "e.g. /data/",
        "settings_player_prefix_local": "Replace with on this PC",
        "settings_player_prefix_local_ph": "e.g. S:\\Media or \\\\NAS\\share",
        "settings_player_path_hint": "If Stash stores Linux paths (e.g. Synology) and the player runs on Windows: set the server path prefix and the matching local folder (mounted share).",
        "settings_player_path_info_title": "Path prefixes for the marker player",
        "settings_player_path_info_body": "Two fields — only the start of the file path returned by Stash is rewritten:\n\n• First field (“Path prefix as returned by Stash”): the exact beginning of Stash’s path, e.g. /data/… on a Linux NAS.\n\n• Second field (“Replace with on this PC”): how the same file is reachable on this Windows machine — e.g. S:\\… or \\\\server\\share\\…\n\nStash does not change paths; the player only replaces this prefix so Windows can open the file.\n\nExample:\nStash: /data/movie.mp4\nLocal: S:\\Media\\movie.mp4\n→ Remote: /data/\n→ Local: S:\\Media\\",
        "markers_nav_prev": "← Previous scene",
        "markers_nav_next": "Next scene →",
        "markers_nav_title": "Change scene",
        "markers_nav_no_scene": "No scene is loaded.",
        "markers_nav_empty_list": "The Scenes-tab result list is empty. Run a search there and load a scene from the list — list order defines “previous” and “next”.",
        "markers_nav_not_in_list": "The loaded scene is not in the current Scenes-tab result list. Search there and load from the list (order = navigation).",
        "markers_nav_end": "There is no further scene in that direction in the current result list.",
        "markers_list_delete_hint": "In the list: drag to select lines, then Delete or Backspace (multiple ok).",
        "markers_delete_none_title": "No selection",
        "markers_delete_none_body": "No marker selected. Click one line in the list, or drag to select several lines, then Delete / Backspace or “Delete”.",
        "markers_delete_confirm_title": "Delete marker(s)",
        "markers_delete_confirm_one": "Really delete the selected marker?",
        "markers_delete_confirm_many": "Really delete {n} markers?",
        "markers_delete_done": "{n} marker(s) deleted.",
        "graphql_ph": "e.g. http://localhost:9999/graphql",
        "api_key_ph": "optional",
        "stash_url_missing": "Enter the GraphQL URL in Settings (gear icon).",
        "top_err_url": "GraphQL URL missing — add it in Settings (gear).",
        "top_err_api": "API access failed — check your API key in Settings (gear).",
        "marker_player_btn": "Player",
        "marker_player_window_title": "Marker preview (local file)",
        "marker_player_url_label": "Stash scene URL",
        "marker_player_url_ph": "https://…/scenes/123 or numeric id only",
        "marker_player_load_btn": "Load video",
        "marker_player_hint": "Scrub with the slider; arrows ± fine step, Shift+arrows ± coarse step. I = start to Marker tab, O = end + title + primary tag. F11 fullscreen, Esc exits fullscreen. Window size and steps are saved.",
        "marker_player_playback_fps": "Playback fps:",
        "marker_player_playback_speed": "Speed:",
        "marker_player_fine_step": "Fine:",
        "marker_player_coarse_step": "Coarse:",
        "marker_player_fullscreen_btn": "Fullscreen",
        "marker_player_keys_btn": "Keys…",
        "marker_player_copy_url_btn": "Copy URL",
        "marker_player_copy_url_no_scene_title": "No scene id",
        "marker_player_copy_url_no_scene_body": "Enter a Stash scene URL or numeric id above, or load a scene in the editor — otherwise no URL can be built.",
        "marker_player_keys_title": "Marker player: keys",
        "marker_player_keys_body": "• Left/Right: ± fine step (Fine menu)\n• Shift + Left/Right: ± coarse step (Coarse menu)\n• I: start time to Marker form\n• O: end + title dialog (+ primary tag for new markers)\n• Enter in URL row: load video\n• F11: toggle fullscreen (Esc: exit fullscreen)\n• “Copy URL”: copy Stash web scene URL from the current scene id (same idea as Scenes tab)",
        "marker_player_need_video_title": "Player",
        "marker_player_need_video_body": "Load a video first.",
        "marker_player_bad_url_title": "URL",
        "marker_player_bad_url_body": "Paste a Stash URL containing /scenes/… or the numeric scene id.",
        "marker_player_open_stash_no_scene_title": "No scene id",
        "marker_player_open_stash_no_scene_body": "Enter a Stash scene URL (…/scenes/123) or a numeric id above, or load a scene in the editor.",
        "marker_player_no_path_title": "No file path",
        "marker_player_no_path_body": "Stash has no video path for this scene.",
        "marker_player_load_fail_title": "Stash",
        "marker_player_open_fail_title": "Video",
        "marker_player_open_fail_body": "Could not open file:\n{path}",
        "marker_player_mapped_from": "Stash path was: {original}",
        "marker_player_remote_path_hint": "\n\nNote: This path looks like a Linux path on the Stash host (e.g. Synology /data/...). The player runs on this Windows PC and needs a locally reachable file — mount the share (drive letter or \\\\server\\share\\...). Stash often stores the server-side path; Windows must still be able to open that file. In Settings (gear) you can set a prefix remap for the player.",
        "marker_player_missing_deps_title": "Missing packages",
        "marker_player_missing_deps_short": "Install: pip install opencv-python-headless\n(Then restart the app.)",
        "marker_player_status_i": "Start from player: {t} — press O for end + title.",
        "marker_player_status_o": "Times applied: {a} → {b} — check title in Markers tab and Save.",
        "marker_player_title_dialog_title": "Marker title",
        "marker_player_title_dialog_prompt": "Marker name:",
        "marker_player_primary_title": "Primary tag",
        "marker_player_primary_body": "Stash needs a primary tag. Type to filter (e.g. “pre” → tags starting with “pre”). Click a tag to save the marker immediately (if the backup checkbox is enabled).",
        "marker_player_primary_or_new_ph": "New tag name (not in list) — Enter or button",
        "marker_player_tag_search_ph": "Search tag prefix (e.g. pre)",
        "marker_player_new_tag_btn": "Use new tag + save",
        "marker_player_primary_later": "Later",
        "marker_player_primary_empty": "Pick a tag from the list or enter a new tag name.",
        "marker_player_primary_cancel_hint": "Primary tag still empty — choose one in the Markers tab or Save will fail.",
        "marker_player_list_truncated": "… {n} more — narrow your search.",
        "marker_player_autosave_blocked_title": "Save",
        "marker_player_autosave_blocked_body": "The marker form is filled. Enable the backup checkbox first, then click Save on the Markers tab — or enable it and pick the tag again here.",
        "marker_player_scene_switch_cancelled_title": "Scene unchanged",
        "marker_player_scene_switch_cancelled_body": "The editor stayed on the current scene — the new video was not loaded. Adjust the URL in the player or switch scene in the Scenes tab first.",
        "marker_player_scene_sync_failed_body": "Could not align the editor scene with the player URL.",
        "marker_xfer_title": "Copy markers (URL → URL)",
        "marker_xfer_src_ph": "Source: Stash URL or scene id",
        "marker_xfer_dst_ph": "Target: Stash URL or scene id",
        "marker_xfer_btn": "Transfer",
        "marker_xfer_bad": "Enter a valid source and target URL or scene id.",
        "marker_xfer_same": "Source and target must be different scenes.",
        "marker_xfer_none_src": "The source scene has no markers.",
        "marker_xfer_confirm": "Copy {n} markers from the top scene to the bottom scene?",
        "marker_xfer_confirm_with_dest": "Target already has {d} markers. Add {n} markers from the source?",
        "marker_xfer_done": "Transferred {n} markers.",
        "marker_xfer_partial": "Transferred {n}, skipped/failed {m}.",
        "marker_xfer_skip_no_tag": "Skipped (no primary tag): {t}",
        "marker_xfer_dur_placeholder": "Duration compare: enter both URLs/ids.",
        "marker_xfer_dur_fetch_fail": "Duration: Stash request failed.",
        "marker_xfer_dur_unknown": "Duration: Stash has no duration for one or both files.",
        "marker_xfer_dur_line": "Source {sa} | Target {da} | Diff {dd} ({pct:.1f}% of source length)",
        "marker_xfer_dur_ok_hint": "Lengths look similar.",
        "marker_xfer_dur_warn_hint": "Note: larger length mismatch — check marker times.",
        "marker_xfer_toggle_expand": "Copy markers (URL → URL) — show section",
        "marker_xfer_toggle_collapse": "Copy markers (URL → URL) — hide section",
        "marker_xfer_swap": "Swap",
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
              duration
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

    def get_scene_duration_seconds(self, scene_id: str) -> Optional[float]:
        """Primary file duration in seconds (GraphQL `files[0].duration`), or None."""
        query = """
        query FindSceneDur($id: ID!) {
          findScene(id: $id) {
            files {
              duration
            }
          }
        }
        """
        data = self.graphql(query, {"id": scene_id})
        scene = data.get("findScene")
        if not scene:
            return None
        files = scene.get("files") or []
        if not files:
            return None
        d = files[0].get("duration")
        if d is None:
            return None
        try:
            return float(d)
        except Exception:
            return None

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
        if not primary_tag_id:
            raise ValueError("primary_tag_id is required for sceneMarkerCreate in Stash.")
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

    def find_scenes_by_tag_name(self, tag_name: str, per_page: int = 200) -> List[Dict[str, Any]]:
        """Return all scenes that have a tag whose name matches (case-insensitive)."""
        tag_lower = (tag_name or "").strip().lower()
        if not tag_lower:
            return []
        all_scenes = self.list_scenes_with_tags(per_page=per_page)
        return [
            s for s in all_scenes
            if any(
                (t.get("name") or "").strip().lower() == tag_lower
                for t in (s.get("tags") or [])
                if isinstance(t, dict)
            )
        ]

    def find_overflowing_markers(
        self, per_page: int = 200, on_page: Optional[Callable[[int], None]] = None,
    ) -> List[Dict[str, Any]]:
        """Return markers whose seconds or end_seconds exceed scene file duration."""
        query = """
        query FindScenes($filter: FindFilterType) {
          findScenes(filter: $filter) {
            scenes {
              id
              title
              files {
                path
                duration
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
        }
        """
        results: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()
        page = 1
        max_pages = 500
        for _ in range(max_pages):
            if on_page:
                on_page(page)
            variables = {"filter": {"page": page, "per_page": per_page}}
            data = self.graphql(query, variables)
            rows = data.get("findScenes", {}).get("scenes", [])
            if not rows:
                break
            for scene in rows:
                sid = str(scene.get("id", ""))
                if not sid or sid in seen_ids:
                    continue
                seen_ids.add(sid)
                files = scene.get("files") or []
                if not files:
                    continue
                dur = files[0].get("duration")
                if dur is None:
                    continue
                try:
                    duration = float(dur)
                except (ValueError, TypeError):
                    continue
                if duration <= 0:
                    continue
                markers = scene.get("scene_markers") or []
                title = str(scene.get("title") or "")
                path = str((files[0].get("path") or ""))
                for m in markers:
                    secs = m.get("seconds")
                    end = m.get("end_seconds")
                    try:
                        s_val = float(secs) if secs is not None else 0.0
                    except (ValueError, TypeError):
                        s_val = 0.0
                    try:
                        e_val = float(end) if end is not None else 0.0
                    except (ValueError, TypeError):
                        e_val = 0.0
                    if s_val > duration or (e_val > 0 and e_val > duration):
                        pt = m.get("primary_tag") or {}
                        results.append({
                            "marker_id": str(m.get("id", "")),
                            "scene_id": sid,
                            "scene_title": title,
                            "scene_path": path,
                            "marker_title": str(m.get("title") or ""),
                            "primary_tag": str(pt.get("name") or ""),
                            "_primary_tag_id": str(pt.get("id") or ""),
                            "seconds": s_val,
                            "end_seconds": e_val,
                            "duration": duration,
                        })
            if len(rows) < per_page:
                break
            page += 1
        return results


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
        self._geom_save_after_id: Optional[str] = None
        self._last_saved_geometry: str = ""
        self._load_config()
        self._settings_dialog = None
        self._settings_appearance_seg = None
        self._settings_inner = None
        self._settings_endpoint_entry = None
        self._settings_api_key_entry = None
        self._settings_player_prefix_remote_entry = None
        self._settings_player_prefix_local_entry = None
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
        self.title("Stash Metadaten Editor")
        self._apply_window_geometry_from_config()

        self.client = StashClient(DEFAULT_URL, "")
        self.scene_rows: List[SceneItem] = []
        self.current_scene: Optional[Dict[str, Any]] = None
        self.tag_name_to_id: Dict[str, str] = {}
        self.marker_option_to_id: Dict[str, str] = {}
        # Stash marker id when editing an existing marker; None = new marker / none selected.
        # Do not rely on CTkComboBox.get() alone (readonly/placeholder quirks).
        self._marker_editor_target_id: Optional[str] = None
        self.scene_line_to_id: Dict[int, str] = {}
        self.marker_line_to_option: Dict[int, str] = {}
        self._marker_player_win: Any = None
        self._xfer_dur_after: Any = None
        self.batch_scene_matches: List[Dict[str, Any]] = []
        self.batch_index_to_scene_id: Dict[int, str] = {}
        _bss = bool(getattr(self, "config_batch_scope_selected_only", True))
        self.batch_scope_selected_var = tk.BooleanVar(value=_bss)
        self.batch_scope_all_var = tk.BooleanVar(value=not _bss)
        self.batch_remove_tag_delete_var = tk.BooleanVar(value=False)
        self._scene_list_selected_line: Optional[int] = None
        self._marker_list_selected_line: Optional[int] = None
        self._connection_ok = False
        self._tags_editor_snapshot = ""
        self.tags_autoload_var = tk.BooleanVar(value=getattr(self, "config_tags_autoload", True))
        self.markers_autoload_var = tk.BooleanVar(value=getattr(self, "config_markers_autoload", True))
        self._markers_form_snapshot = ""

        self._appearance = ctk.StringVar(value=self.config_appearance)
        self.status_var = tk.StringVar(value=self.tr("not_connected"))
        self._active_nav = "scenes"
        self._build_ui()
        self._apply_config_to_widgets()
        self._sync_palette()
        self.protocol("WM_DELETE_WINDOW", self._on_app_close_request)
        self.bind("<Configure>", self._on_app_configure_maybe_save_geom, add="+")
        if getattr(self, "_config_file_was_missing", False):
            self.after(200, self._save_initial_config_if_needed)

    def _save_initial_config_if_needed(self) -> None:
        if not getattr(self, "_config_file_was_missing", False):
            return
        try:
            self._save_config(notify=False)
        except Exception:
            pass
        self._config_file_was_missing = False

    def _apply_window_geometry_from_config(self) -> None:
        geo = str(getattr(self, "config_window_geometry", "") or "").strip()
        if not geo:
            self.geometry("1260x860")
            return
        try:
            self.geometry(geo)
        except tk.TclError:
            self.geometry("1260x860")

    def _on_app_configure_maybe_save_geom(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        aid = getattr(self, "_geom_save_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except (tk.TclError, ValueError):
                pass
        self._geom_save_after_id = self.after(500, self._flush_window_geometry_to_config)

    def _flush_window_geometry_to_config(self) -> None:
        self._geom_save_after_id = None
        try:
            if not self.winfo_exists() or not self.winfo_viewable():
                return
            w, h = self.winfo_width(), self.winfo_height()
            if w < 200 or h < 200:
                return
            g = self.geometry().strip()
            if g == getattr(self, "_last_saved_geometry", ""):
                return
            self._last_saved_geometry = g
            self.config_window_geometry = g
            self._save_config(notify=False)
        except tk.TclError:
            pass

    def _on_app_close_request(self) -> None:
        try:
            if self.winfo_exists() and self.winfo_viewable():
                w, h = self.winfo_width(), self.winfo_height()
                if w >= 200 and h >= 200:
                    self.config_window_geometry = self.geometry().strip()
        except tk.TclError:
            pass
        try:
            self._save_config(notify=False)
        except Exception:
            pass
        self.destroy()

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
        self._marker_editor_target_id = None
        self._marker_list_selected_line = None
        self._marker_list_kb_wired = False
        self._themed_buttons.clear()
        self._settings_dialog = None
        self._settings_appearance_seg = None
        self._settings_inner = None
        self._settings_endpoint_entry = None
        self._settings_api_key_entry = None
        self._settings_player_prefix_remote_entry = None
        self._settings_player_prefix_local_entry = None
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
            text="Stash Metadaten Editor",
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
            ("markers", self.tr("tab_markers")),
            ("cleanup", self.tr("tab_cleanup")),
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
        ).grid(row=0, column=1, sticky="e", padx=(4, 2), pady=4)
        self._mk_btn(
            guard_row,
            "ghost",
            text="(I)",
            width=36,
            command=self._show_backup_data_folder_info,
        ).grid(row=0, column=2, sticky="e", padx=(0, 4), pady=4)

        self._view_area = ctk.CTkFrame(self._content, fg_color="transparent")
        self._view_area.grid(row=1, column=0, sticky="nsew", padx=0, pady=(0, 8))
        self._view_area.grid_columnconfigure(0, weight=1)
        self._view_area.grid_rowconfigure(0, weight=1)

        self.page_scenes = ctk.CTkFrame(self._view_area, fg_color="transparent")
        self.page_markers = ctk.CTkFrame(self._view_area, fg_color="transparent")
        self.page_cleanup = ctk.CTkFrame(self._view_area, fg_color="transparent")
        self.page_batch = ctk.CTkFrame(self._view_area, fg_color="transparent")
        self._pages = {
            "scenes": self.page_scenes,
            "markers": self.page_markers,
            "cleanup": self.page_cleanup,
            "batch": self.page_batch,
        }
        for fr in self._pages.values():
            fr.grid_columnconfigure(0, weight=1)

        self._build_page_scenes(self.page_scenes)
        self._build_page_markers(self.page_markers)
        self._build_page_cleanup(self.page_cleanup)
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
        elif variant == "ghost_player":
            kw.update(
                fg_color=p["panel_elev"],
                hover_color=p["border"],
                text_color=p.get("player_btn", p["stop"]),
            )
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

    def _make_combo_filterable(self, combo: ctk.CTkComboBox,
                               all_values: Optional[List[str]] = None,
                               placeholder: Optional[str] = None) -> None:
        """Filterable combo with grey placeholder text (like CTkEntry)."""
        store_key = f"_filter_all_{id(combo)}"
        ph_key = f"_filter_ph_{id(combo)}"
        ph_active_key = f"_filter_ph_active_{id(combo)}"
        if all_values is not None:
            setattr(self, store_key, list(all_values))
        setattr(self, ph_key, placeholder or "")
        setattr(self, ph_active_key, False)

        entry = getattr(combo, "_entry", None)
        target = entry if entry is not None else combo

        def _show_placeholder() -> None:
            ph = getattr(self, ph_key, "")
            if not ph:
                return
            setattr(self, ph_active_key, True)
            if entry is not None:
                entry.configure(state="normal")
                entry.delete(0, "end")
                entry.insert(0, ph)
                entry.configure(fg=self._pal["muted"])
            else:
                combo.set(ph)

        def _clear_placeholder() -> None:
            if not getattr(self, ph_active_key, False):
                return
            setattr(self, ph_active_key, False)
            if entry is not None:
                entry.configure(fg=self._pal["text"])
                entry.delete(0, "end")
            else:
                combo.set("")

        _nav_keys = {"Escape", "Tab", "Up", "Down", "Left", "Right",
                     "Shift_L", "Shift_R", "Control_L", "Control_R",
                     "Alt_L", "Alt_R", "Caps_Lock"}

        def _on_key(_event: Any = None) -> None:
            ks = getattr(_event, "keysym", "") if _event else ""
            if ks in _nav_keys:
                return
            if getattr(self, ph_active_key, False):
                return
            stored = getattr(self, store_key, None) or []
            typed = combo.get().strip().lower()
            if ks == "Return":
                if typed:
                    exact = [v for v in stored if v.strip().lower() == typed]
                    if exact:
                        combo.set(exact[0])
                    else:
                        matches = [v for v in stored if typed in v.lower()]
                        if matches:
                            combo.set(matches[0])
                    if entry is not None:
                        entry.configure(fg=self._pal["text"])
                    selected = combo.get().strip().lower()
                    filtered = [v for v in stored if selected in v.lower()]
                    combo.configure(values=filtered if filtered else stored)
                return
            if not typed:
                combo.configure(values=stored)
                return
            filtered = [v for v in stored if typed in v.lower()]
            combo.configure(values=filtered if filtered else stored)

        def _on_focus_in(_event: Any = None) -> None:
            _clear_placeholder()

        def _on_focus_out(_event: Any = None) -> None:
            cur = combo.get().strip()
            if not cur:
                stored = getattr(self, store_key, None) or []
                combo.configure(values=stored)
                _show_placeholder()

        target.bind("<KeyRelease>", _on_key)
        target.bind("<FocusIn>", _on_focus_in)
        target.bind("<FocusOut>", _on_focus_out)

        setattr(combo, "_ph_show", _show_placeholder)
        setattr(combo, "_ph_clear", _clear_placeholder)
        if placeholder:
            _show_placeholder()

    def combo_get_real(self, combo: ctk.CTkComboBox) -> str:
        """Return combo value, but empty string if placeholder is active."""
        ph_active_key = f"_filter_ph_active_{id(combo)}"
        if getattr(self, ph_active_key, False):
            return ""
        return combo.get().strip()

    def combo_set_with_placeholder(self, combo: ctk.CTkComboBox, value: str) -> None:
        """Set a combo value; if empty, restore placeholder."""
        entry = getattr(combo, "_entry", None)
        if value:
            ph_active_key = f"_filter_ph_active_{id(combo)}"
            setattr(self, ph_active_key, False)
            if entry is not None:
                entry.configure(fg=self._pal["text"])
            combo.set(value)
        else:
            ph_show = getattr(combo, "_ph_show", None)
            if ph_show:
                ph_show()

    def _update_combo_filter_values(self, combo: ctk.CTkComboBox, all_values: List[str]) -> None:
        """Update the stored full value list for a filterable combo."""
        store_key = f"_filter_all_{id(combo)}"
        setattr(self, store_key, list(all_values))
        combo.configure(values=all_values)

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
        m_inner = self._marker_list_inner()
        if m_inner is not None:
            try:
                m_inner.configure(cursor="arrow")
            except tk.TclError:
                pass
        if hasattr(self, "marker_list_text"):
            try:
                self.marker_list_text.configure(cursor="arrow")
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
        self._settings_player_prefix_remote_entry = None
        self._settings_player_prefix_local_entry = None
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
        w_pr = getattr(self, "_settings_player_prefix_remote_entry", None)
        w_pl = getattr(self, "_settings_player_prefix_local_entry", None)
        if w_pr is not None and w_pl is not None:
            try:
                if w_pr.winfo_exists() and w_pl.winfo_exists():
                    mp = dict(getattr(self, "config_marker_player", None) or {})
                    mp["path_prefix_remote"] = w_pr.get().strip()
                    mp["path_prefix_local"] = w_pl.get().strip()
                    self.config_marker_player = mp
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
        w_pr = getattr(self, "_settings_player_prefix_remote_entry", None)
        w_pl = getattr(self, "_settings_player_prefix_local_entry", None)
        mp = dict(getattr(self, "config_marker_player", None) or {})
        if w_pr is not None:
            try:
                if w_pr.winfo_exists():
                    w_pr.delete(0, "end")
                    w_pr.insert(0, str(mp.get("path_prefix_remote", "") or ""))
            except tk.TclError:
                pass
        if w_pl is not None:
            try:
                if w_pl.winfo_exists():
                    w_pl.delete(0, "end")
                    w_pl.insert(0, str(mp.get("path_prefix_local", "") or ""))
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
        for name in (
            "_settings_endpoint_entry",
            "_settings_api_key_entry",
            "_settings_player_prefix_remote_entry",
            "_settings_player_prefix_local_entry",
        ):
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
        try:
            main_x = self.winfo_x()
            main_y = self.winfo_y()
            main_w = self.winfo_width()
            dlg_w, dlg_h = 520, 640
            dlg_x = main_x + (main_w - dlg_w) // 2
            dlg_y = max(main_y + 40, 20)
            self._settings_dialog.geometry(f"{dlg_w}x{dlg_h}+{dlg_x}+{dlg_y}")
        except Exception:
            self._settings_dialog.geometry("520x640")
        self._settings_dialog.minsize(460, 480)
        self._settings_dialog.transient(self)
        self._settings_dialog.configure(fg_color=p["bg"])
        self._settings_dialog.protocol("WM_DELETE_WINDOW", self._close_settings_dialog)
        self._settings_dialog.bind("<Destroy>", self._on_settings_dialog_destroy, add="+")

        self._settings_inner = ctk.CTkScrollableFrame(self._settings_dialog, fg_color=p["bg"])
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

        sec_path_map = ctk.CTkFrame(self._settings_inner, fg_color="transparent")
        sec_path_map.grid(row=r, column=0, sticky="ew", pady=(8, 4))
        sec_path_map.grid_columnconfigure(0, weight=1)
        lab_pp = ctk.CTkLabel(
            sec_path_map,
            text=self.tr("settings_player_path_section"),
            font=FONT_SECTION,
            text_color=p["text"],
            fg_color="transparent",
        )
        self._settings_dialog_labels.append((lab_pp, "text"))
        lab_pp.grid(row=0, column=0, sticky="w")
        self._mk_btn(
            sec_path_map,
            "ghost",
            text="(I)",
            width=36,
            command=self._show_settings_player_path_info,
        ).grid(row=0, column=1, sticky="e", padx=(8, 0))
        r += 1
        pr_lbl = ctk.CTkLabel(
            self._settings_inner,
            text=self.tr("settings_player_prefix_remote"),
            font=FONT_UI_SM,
            text_color=p["muted"],
            fg_color="transparent",
        )
        self._settings_dialog_labels.append((pr_lbl, "muted"))
        pr_lbl.grid(row=r, column=0, sticky="w", pady=(0, 2))
        r += 1
        self._settings_player_prefix_remote_entry = ctk.CTkEntry(
            self._settings_inner,
            placeholder_text=self.tr("settings_player_prefix_remote_ph"),
            height=36,
        )
        self._settings_player_prefix_remote_entry.grid(row=r, column=0, sticky="ew", pady=(0, 8))
        self._style_entry(self._settings_player_prefix_remote_entry)
        r += 1
        pl_lbl = ctk.CTkLabel(
            self._settings_inner,
            text=self.tr("settings_player_prefix_local"),
            font=FONT_UI_SM,
            text_color=p["muted"],
            fg_color="transparent",
        )
        self._settings_dialog_labels.append((pl_lbl, "muted"))
        pl_lbl.grid(row=r, column=0, sticky="w", pady=(0, 2))
        r += 1
        self._settings_player_prefix_local_entry = ctk.CTkEntry(
            self._settings_inner,
            placeholder_text=self.tr("settings_player_prefix_local_ph"),
            height=36,
        )
        self._settings_player_prefix_local_entry.grid(row=r, column=0, sticky="ew", pady=(0, 6))
        self._style_entry(self._settings_player_prefix_local_entry)
        r += 1
        ph_lab = ctk.CTkLabel(
            self._settings_inner,
            text=self.tr("settings_player_path_hint"),
            font=FONT_HINT,
            text_color=p["muted"],
            fg_color="transparent",
            justify="left",
            wraplength=460,
        )
        self._settings_dialog_labels.append((ph_lab, "muted"))
        ph_lab.grid(row=r, column=0, sticky="ew", pady=(0, 12))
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

    def _show_settings_player_path_info(self) -> None:
        messagebox.showinfo(self.tr("settings_player_path_info_title"), self.tr("settings_player_path_info_body"))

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
        p = self._pal
        for lb_name in ("batch_results_listbox", "cleanup_clamp_listbox", "cleanup_delete_listbox"):
            lb = getattr(self, lb_name, None)
            if lb is not None:
                lb.configure(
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
            ("scene_selected_file_entry", "entry"),
            ("new_global_tag_entry", "entry"),
            ("batch_remove_tag_entry", "entry"),
            ("batch_filename_keyword_entry", "entry"),
            ("batch_add_tag_entry", "entry"),
            ("marker_title_entry", "entry"),
            ("marker_start_entry", "entry"),
            ("marker_end_entry", "entry"),
            ("xfer_src_entry", "entry"),
            ("xfer_dst_entry", "entry"),
            ("cleanup_tolerance_entry", "entry"),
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
            "replace_tag_old_combo",
            "replace_tag_new_combo",
            "marker_selector",
            "marker_tag_combo",
            "batch_remove_tag_combo",
            "batch_add_tag_combo",
            "batch_search_tag_combo",
        ]
        for name in combos:
            w = getattr(self, name, None)
            if w is not None:
                self._style_combo(w)
                ph_active_key = f"_filter_ph_active_{id(w)}"
                if getattr(self, ph_active_key, False):
                    e = getattr(w, "_entry", None)
                    if e is not None:
                        e.configure(fg=self._pal["muted"])
        for name in ("scene_list_text", "tags_text", "marker_list_text"):
            w = getattr(self, name, None)
            if w is not None:
                self._style_textbox(w)
        for name in (
            "batch_scope_all_checkbox",
            "batch_scope_selected_checkbox",
            "batch_remove_tag_delete_checkbox",
            "tags_autoload_checkbox",
            "markers_autoload_checkbox",
        ):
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
        if hasattr(self, "markers_list_frame"):
            self.markers_list_frame.configure(fg_color=p["panel_elev"], border_color=p["border"])
        for name in (
            "scenes_search_card",
            "scenes_results_card",
            "scenes_loaded_card",
            "tags_scene_card",
            "tags_global_card",
            "batch_remove_card",
            "batch_scope_card",
            "batch_search_card",
            "batch_tag_card",
            "batch_results_card",
            "cleanup_top_card",
            "cleanup_clamp_card",
            "cleanup_clamp_list_card",
            "cleanup_delete_card",
            "cleanup_delete_list_card",
            "markers_scene_card",
            "markers_list_card",
            "markers_list_frame",
            "markers_edit_card",
            "markers_xfer_card",
        ):
            w = getattr(self, name, None)
            if w is not None:
                try:
                    w.configure(fg_color=p["panel_elev"], border_color=p["border"])
                except tk.TclError:
                    pass
        self._apply_scene_list_selection_style()
        self._apply_marker_list_selection_style()
        self._restyle_settings_dialog()
        mpw = getattr(self, "_marker_player_win", None)
        if mpw is not None:
            try:
                if mpw.winfo_exists() and hasattr(mpw, "sync_palette_from_app"):
                    mpw.sync_palette_from_app()
            except tk.TclError:
                pass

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
        if inner is not None:
            inner.tag_remove("scene_sel", "1.0", "end")
        self._refresh_scene_selection_filename_field(None)

    def _set_scene_list_selection_line(self, line: int) -> None:
        inner = self._scene_list_inner()
        if inner is not None:
            inner.tag_remove("scene_sel", "1.0", "end")
            inner.tag_add("scene_sel", f"{line}.0", f"{line}.end")
        self._refresh_scene_selection_filename_field(line)

    def _marker_list_inner(self) -> Optional[tk.Text]:
        if not hasattr(self, "marker_list_text"):
            return None
        inner = getattr(self.marker_list_text, "_textbox", None)
        return inner if isinstance(inner, tk.Text) else None

    def _apply_marker_list_selection_style(self) -> None:
        inner = self._marker_list_inner()
        if inner is None:
            return
        pal = self._pal
        ap = (self._appearance.get() or "dark").strip().lower()
        if ap == "light":
            inner.tag_configure(
                "marker_sel",
                background=pal["cyan_dim"],
                foreground=pal["text"],
                font=("Segoe UI Semibold", 12),
            )
        else:
            inner.tag_configure(
                "marker_sel",
                background=pal["cyan"],
                foreground=pal["bg"],
                font=("Segoe UI Semibold", 12),
            )
        ln = getattr(self, "_marker_list_selected_line", None)
        if ln is not None:
            try:
                inner.tag_remove("marker_sel", "1.0", "end")
                inner.tag_add("marker_sel", f"{ln}.0", f"{ln}.end")
            except tk.TclError:
                pass

    def _set_marker_list_selection_line(self, line: Optional[int]) -> None:
        self._marker_list_selected_line = line
        inner = self._marker_list_inner()
        if inner is None:
            return
        try:
            inner.tag_remove("marker_sel", "1.0", "end")
        except tk.TclError:
            return
        if line is None or line < 1:
            return
        try:
            inner.tag_remove(tk.SEL, "1.0", "end")
            inner.tag_add("marker_sel", f"{line}.0", f"{line}.end")
        except tk.TclError:
            pass

    def _marker_list_line_for_option(self, option: str) -> Optional[int]:
        opt = (option or "").strip()
        if not opt:
            return None
        for ln, o in (self.marker_line_to_option or {}).items():
            if o == opt:
                return int(ln)
        return None

    def _restyle_status_labels(self) -> None:
        p = self._pal
        mapping = (
            ("scene_count_label", "text"),
            ("scene_search_enter_hint", "muted"),
            ("scene_id_row_hint", "muted"),
            ("scene_empty_hint", "muted"),
            ("scene_selected_filename_label", "muted"),
            ("scene_loaded_badge", "cyan"),
            ("scene_meta_label", "muted"),
            ("markers_scene_context_label", "text"),
            ("markers_no_scene_hint", "muted"),
            ("markers_list_kb_hint", "muted"),
            ("markers_list_double_hint", "muted"),
            ("markers_count_label", "muted"),
            ("markers_dirty_badge", "gold"),
            ("marker_status", "muted"),
            ("xfer_duration_label", "muted"),
            ("batch_status", "muted"),
            ("batch_results_label", "text"),
            ("batch_empty_hint", "muted"),
            ("batch_keyword_enter_hint", "muted"),
            ("batch_results_double_hint", "muted"),
            ("cleanup_status_label", "muted"),
            ("cleanup_clamp_section_label", "muted"),
            ("cleanup_delete_section_label", "muted"),
        )
        for name, key in mapping:
            w = getattr(self, name, None)
            if w is not None:
                w.configure(text_color=p[key])
        if hasattr(self, "top_alert_label"):
            self.top_alert_label.configure(text_color=p["stop"])

    def _set_nav(self, key: str) -> None:
        prev_nav = getattr(self, "_active_nav", None)
        self._active_nav = key
        for k, fr in self._pages.items():
            if k == key:
                fr.grid(row=0, column=0, sticky="nsew")
            else:
                fr.grid_remove()
        self._refresh_nav_buttons_palette()
        if key == "markers":
            self._refresh_markers_scene_context_ui()
            if (
                getattr(self, "config_markers_autoload", True)
                and self.current_scene
                and not self._is_markers_dirty()
                and hasattr(self, "marker_list_text")
                and (prev_nav is None or prev_nav != "markers")
            ):
                self.load_markers_from_scene(skip_dirty_check=True)

    def _build_page_scenes(self, tab: ctk.CTkFrame) -> None:
        p = self._pal
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        self.scenes_search_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10, border_width=1, border_color=p["border"]
        )
        self.scenes_search_card.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 6))
        self.scenes_search_card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            self.scenes_search_card,
            text=self.tr("scenes_section_search"),
            font=FONT_SECTION,
            text_color=p["text"],
            fg_color="transparent",
        ).grid(row=0, column=0, columnspan=5, sticky="w", padx=10, pady=(8, 4))

        self.scene_search_entry = ctk.CTkEntry(self.scenes_search_card, placeholder_text=self.tr("search_scene_ph"))
        self.scene_search_entry.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        self._style_entry(self.scene_search_entry)
        self._mk_btn(self.scenes_search_card, "primary", text=self.tr("search"), command=self.search_scenes).grid(
            row=1, column=2, padx=8, pady=6
        )
        self._mk_btn(self.scenes_search_card, "ghost", text=self.tr("reload"), command=self.reload_current_scene).grid(
            row=1, column=3, padx=8, pady=6
        )
        self.scene_search_enter_hint = ctk.CTkLabel(
            self.scenes_search_card,
            text=self.tr("scene_search_enter_hint"),
            font=FONT_HINT,
            text_color=p["muted"],
            fg_color="transparent",
        )
        self.scene_search_enter_hint.grid(row=2, column=0, columnspan=5, sticky="w", padx=10, pady=(0, 4))

        self.scene_id_entry = ctk.CTkEntry(self.scenes_search_card, placeholder_text=self.tr("scene_id_ph"))
        self.scene_id_entry.grid(row=3, column=1, sticky="ew", padx=8, pady=(0, 6))
        self._style_entry(self.scene_id_entry)
        self.scene_id_entry.bind("<KeyRelease>", lambda _e: self._refresh_scene_loaded_indicator())
        self._mk_btn(self.scenes_search_card, "primary_emphasis", text=self.tr("load"), command=self.load_scene_by_id).grid(
            row=3, column=2, padx=8, pady=(0, 6)
        )
        self._mk_btn(self.scenes_search_card, "ghost", text=self.tr("open_in_stash"), command=self.open_scene_in_stash).grid(
            row=3, column=3, padx=8, pady=(0, 6)
        )
        self._mk_btn(self.scenes_search_card, "ghost", text=self.tr("load_clipboard"), command=self.load_scene_from_clipboard).grid(
            row=3, column=4, padx=8, pady=(0, 6)
        )
        self._mk_btn(
            self.scenes_search_card,
            "ghost_player",
            text=self.tr("marker_player_btn"),
            command=self.open_marker_preview_player,
        ).grid(row=3, column=5, padx=(4, 8), pady=(0, 6))
        self.scene_id_row_hint = ctk.CTkLabel(
            self.scenes_search_card,
            text=self.tr("scene_id_row_hint"),
            font=FONT_HINT,
            text_color=p["muted"],
            fg_color="transparent",
            justify="left",
            wraplength=780,
        )
        self.scene_id_row_hint.grid(row=4, column=0, columnspan=5, sticky="ew", padx=10, pady=(0, 8))

        self.scenes_results_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10, border_width=1, border_color=p["border"]
        )
        self.scenes_results_card.grid(row=1, column=0, sticky="nsew", padx=10, pady=6)
        self.scenes_results_card.grid_columnconfigure(0, weight=1)
        self.scenes_results_card.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(
            self.scenes_results_card,
            text=self.tr("scenes_section_results"),
            font=FONT_SECTION,
            text_color=p["text"],
            fg_color="transparent",
        ).grid(row=0, column=0, sticky="w", padx=10, pady=(8, 4))

        count_row = ctk.CTkFrame(self.scenes_results_card, fg_color="transparent")
        count_row.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))
        count_row.grid_columnconfigure(1, weight=1)
        self.scene_count_label = ctk.CTkLabel(
            count_row, text=f"0 {self.tr('scene_count')}", font=FONT_UI, text_color=p["text"], fg_color="transparent"
        )
        self.scene_count_label.grid(row=0, column=0, sticky="w", padx=2)
        self.scene_empty_hint = ctk.CTkLabel(
            count_row,
            text="",
            font=FONT_HINT,
            text_color=p["muted"],
            fg_color="transparent",
            justify="left",
        )
        self.scene_empty_hint.grid(row=0, column=1, sticky="w", padx=12)

        self.scene_list_text = ctk.CTkTextbox(self.scenes_results_card)
        self.scene_list_text.grid(row=3, column=0, sticky="nsew", padx=8, pady=(0, 4))
        self.scene_list_text.configure(state="normal")
        self._style_textbox(self.scene_list_text)
        self.scene_search_entry.bind("<Return>", self._on_scene_search_return)
        self.after(0, self._wire_scene_match_list)

        sel_file_row = ctk.CTkFrame(self.scenes_results_card, fg_color="transparent")
        sel_file_row.grid(row=4, column=0, sticky="ew", padx=8, pady=(0, 8))
        sel_file_row.grid_columnconfigure(1, weight=1)
        self.scene_selected_filename_label = ctk.CTkLabel(
            sel_file_row,
            text=self.tr("scene_selected_filename_label"),
            font=FONT_UI_SM,
            text_color=p["muted"],
            fg_color="transparent",
        )
        self.scene_selected_filename_label.grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.scene_selected_file_entry = ctk.CTkEntry(sel_file_row)
        self.scene_selected_file_entry.grid(row=0, column=1, sticky="ew")
        self._style_entry(self.scene_selected_file_entry)
        self._mk_btn(
            sel_file_row,
            "ghost",
            text=self.tr("scene_selected_filename_copy_btn"),
            command=self._copy_scene_selected_filename_clipboard,
            width=88,
        ).grid(row=0, column=2, padx=(8, 0))

        self.scenes_loaded_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10, border_width=1, border_color=p["border"]
        )
        self.scenes_loaded_card.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 8))
        self.scenes_loaded_card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            self.scenes_loaded_card,
            text=self.tr("scenes_section_loaded"),
            font=FONT_SECTION,
            text_color=p["text"],
            fg_color="transparent",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 4))

        loaded_row = ctk.CTkFrame(self.scenes_loaded_card, fg_color="transparent")
        loaded_row.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 8))
        loaded_row.grid_columnconfigure(1, weight=1)
        self.scene_loaded_badge = ctk.CTkLabel(
            loaded_row,
            text=self.tr("scene_loaded_badge"),
            font=FONT_UI_SM,
            text_color=p["cyan"],
            fg_color="transparent",
        )
        self.scene_loaded_badge.grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.scene_loaded_badge.grid_remove()

        self.scene_meta_label = ctk.CTkLabel(
            loaded_row,
            text=self.tr("no_scene_loaded"),
            font=FONT_UI,
            text_color=p["muted"],
            fg_color="transparent",
            justify="left",
            wraplength=920,
        )
        self.scene_meta_label.grid(row=0, column=1, sticky="ew")
        self._refresh_scene_loaded_indicator()

    def _build_page_markers(self, tab: ctk.CTkFrame) -> None:
        p = self._pal
        self._markers_dirty_wired = False
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_columnconfigure(1, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(tab, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)

        # ── Karte: Szene ──
        self.markers_scene_card = ctk.CTkFrame(
            left, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.markers_scene_card.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.markers_scene_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self.markers_scene_card, text=self.tr("markers_section_scene"),
            font=FONT_SECTION, text_color=p["text"], fg_color="transparent",
        ).grid(row=0, column=0, sticky="w", padx=10, pady=(8, 4))

        self.markers_scene_context_label = ctk.CTkLabel(
            self.markers_scene_card,
            text="",
            font=FONT_UI,
            text_color=p["text"],
            fg_color="transparent",
            justify="left",
            wraplength=520,
        )
        self.markers_scene_context_label.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 2))

        self.markers_no_scene_hint = ctk.CTkLabel(
            self.markers_scene_card,
            text=self.tr("markers_no_scene_hint"),
            font=FONT_HINT,
            text_color=p["muted"],
            fg_color="transparent",
            justify="left",
            wraplength=520,
        )
        self.markers_no_scene_hint.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 6))

        marker_top_btns = ctk.CTkFrame(self.markers_scene_card, fg_color="transparent")
        marker_top_btns.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 4))
        marker_top_btns.grid_columnconfigure((0, 1, 2, 3), weight=1)
        self._mk_btn(
            marker_top_btns, "primary", text=self.tr("load_markers_scene"),
            command=self.load_markers_from_scene,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=0)
        self._mk_btn(
            marker_top_btns, "ghost_player", text=self.tr("marker_player_btn"),
            command=self.open_marker_preview_player,
        ).grid(row=0, column=1, sticky="ew", padx=(0, 4), pady=0)
        self._mk_btn(
            marker_top_btns, "ghost", text=self.tr("markers_nav_prev"),
            command=lambda: self._markers_nav_adjacent_scene(-1),
        ).grid(row=0, column=2, sticky="ew", padx=(0, 4), pady=0)
        self._mk_btn(
            marker_top_btns, "ghost", text=self.tr("markers_nav_next"),
            command=lambda: self._markers_nav_adjacent_scene(1),
        ).grid(row=0, column=3, sticky="ew", pady=0)

        scene_nav_row = ctk.CTkFrame(self.markers_scene_card, fg_color="transparent")
        scene_nav_row.grid(row=4, column=0, sticky="ew", padx=8, pady=(0, 8))
        scene_nav_row.grid_columnconfigure(0, weight=1)
        self._mk_btn(
            scene_nav_row, "ghost", text=self.tr("markers_go_scenes_tab"),
            command=lambda: self._set_nav("scenes"), width=140,
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))
        markers_tool_row = ctk.CTkFrame(scene_nav_row, fg_color="transparent")
        markers_tool_row.grid(row=0, column=1, sticky="e")
        markers_tool_row.grid_columnconfigure(0, weight=1)
        self.markers_autoload_checkbox = ctk.CTkCheckBox(
            markers_tool_row,
            text=self.tr("markers_autoload_label"),
            variable=self.markers_autoload_var,
            command=self._on_markers_autoload_toggle,
            font=FONT_UI_SM,
        )
        self.markers_autoload_checkbox.grid(row=0, column=0, sticky="e", padx=(0, 8))
        self._style_scope_checkbox(self.markers_autoload_checkbox)
        self.markers_dirty_badge = ctk.CTkLabel(
            markers_tool_row,
            text=self.tr("markers_dirty_badge"),
            font=FONT_UI_SM,
            text_color=p["gold"],
            fg_color="transparent",
        )
        self.markers_dirty_badge.grid(row=0, column=1, sticky="e")
        self.markers_dirty_badge.grid_remove()

        # ── Karte: Marker-Liste ──
        self.markers_list_card = ctk.CTkFrame(
            left, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.markers_list_card.grid(row=1, column=0, sticky="nsew")
        self.markers_list_card.grid_columnconfigure(0, weight=1)
        self.markers_list_card.grid_rowconfigure(3, weight=1)

        list_hdr = ctk.CTkFrame(self.markers_list_card, fg_color="transparent")
        list_hdr.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 4))
        list_hdr.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            list_hdr, text=self.tr("markers_section_list"),
            font=FONT_SECTION, text_color=p["text"], fg_color="transparent",
        ).grid(row=0, column=0, sticky="w")
        self.markers_count_label = ctk.CTkLabel(
            list_hdr, text=self.tr("markers_count_zero"),
            font=FONT_UI_SM, text_color=p["muted"], fg_color="transparent",
        )
        self.markers_count_label.grid(row=0, column=1, sticky="e", padx=(8, 0))

        self.markers_list_kb_hint = ctk.CTkLabel(
            self.markers_list_card,
            text=self.tr("markers_list_delete_hint"),
            font=FONT_HINT,
            text_color=p["muted"],
            fg_color="transparent",
            justify="left",
            wraplength=520,
        )
        self.markers_list_kb_hint.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 2))

        self.markers_list_double_hint = ctk.CTkLabel(
            self.markers_list_card,
            text=self.tr("markers_list_double_hint"),
            font=FONT_HINT,
            text_color=p["muted"],
            fg_color="transparent",
            justify="left",
            wraplength=520,
        )
        self.markers_list_double_hint.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 4))

        self.markers_list_frame = ctk.CTkFrame(
            self.markers_list_card, fg_color=p["panel_elev"], corner_radius=8,
            border_width=1, border_color=p["border"],
        )
        self.markers_list_frame.grid(row=3, column=0, sticky="nsew", padx=8, pady=(0, 8))
        self.markers_list_frame.grid_columnconfigure(0, weight=1)
        self.markers_list_frame.grid_rowconfigure(0, weight=1)

        self.marker_list_text = ctk.CTkTextbox(self.markers_list_frame)
        self.marker_list_text.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
        self.marker_list_text.configure(state="normal")
        self._style_textbox(self.marker_list_text)

        # ── Rechte Spalte: Bearbeiten + Transfer ──
        right_col = ctk.CTkFrame(tab, fg_color="transparent")
        right_col.grid(row=0, column=1, sticky="nsew", padx=8, pady=8)
        right_col.grid_columnconfigure(0, weight=1)
        right_col.grid_rowconfigure(0, weight=1)

        self.markers_edit_card = ctk.CTkFrame(
            right_col, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.markers_edit_card.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
        self.markers_edit_card.grid_columnconfigure(1, weight=1)

        right = self.markers_edit_card
        ctk.CTkLabel(
            right, text=self.tr("markers_section_edit"),
            font=FONT_SECTION, text_color=p["text"], fg_color="transparent",
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=10, pady=(8, 8))

        def _fld_lbl(row: int, key: str) -> None:
            ctk.CTkLabel(
                right, text=self.tr(key), font=FONT_UI_SM,
                text_color=p["muted"], fg_color="transparent",
            ).grid(row=row, column=0, sticky="w", padx=(10, 8), pady=6)

        _fld_lbl(1, "markers_field_select")
        self.marker_selector = ctk.CTkComboBox(right, values=[], command=self.on_select_marker, state="readonly")
        self.marker_selector.grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=6)
        self.marker_selector.set(self.tr("select_marker"))
        self._style_combo(self.marker_selector)
        self._mk_btn(
            right, "ghost", text=self.tr("marker_clear_pick_btn"),
            command=self.new_marker_form, width=128, height=BTN_HEIGHT_COMPACT,
        ).grid(row=1, column=2, padx=(0, 10), pady=6, sticky="e")

        _fld_lbl(2, "markers_field_title")
        self.marker_title_entry = ctk.CTkEntry(right, placeholder_text=self.tr("title_ph"))
        self.marker_title_entry.grid(row=2, column=1, columnspan=2, sticky="ew", padx=(0, 10), pady=6)
        self._style_entry(self.marker_title_entry)

        _fld_lbl(3, "markers_field_start")
        self.marker_start_entry = ctk.CTkEntry(right, placeholder_text=self.tr("start_ph"))
        self.marker_start_entry.grid(row=3, column=1, columnspan=2, sticky="ew", padx=(0, 10), pady=6)
        self._style_entry(self.marker_start_entry)

        _fld_lbl(4, "markers_field_end")
        self.marker_end_entry = ctk.CTkEntry(right, placeholder_text=self.tr("end_ph"))
        self.marker_end_entry.grid(row=4, column=1, columnspan=2, sticky="ew", padx=(0, 10), pady=6)
        self._style_entry(self.marker_end_entry)

        _fld_lbl(5, "markers_field_tag")
        self.marker_tag_combo = ctk.CTkComboBox(right, values=[])
        self.marker_tag_combo.grid(row=5, column=1, columnspan=2, sticky="ew", padx=(0, 10), pady=6)
        self._style_combo(self.marker_tag_combo)
        self._make_combo_filterable(self.marker_tag_combo, placeholder=self.tr("primary_tag_opt"))

        btns = ctk.CTkFrame(right, fg_color="transparent")
        btns.grid(row=6, column=0, columnspan=3, sticky="ew", padx=8, pady=8)
        btns.grid_columnconfigure((0, 1, 2), weight=1)
        self._mk_btn(btns, "ghost", text=self.tr("new"), command=self.new_marker_form).grid(
            row=0, column=0, sticky="ew", padx=4, pady=4,
        )
        self._mk_btn(btns, "primary_emphasis", text=self.tr("save"), command=self.save_marker).grid(
            row=0, column=1, sticky="ew", padx=4, pady=4,
        )
        self._mk_btn(btns, "danger_soft", text=self.tr("delete"), command=self.delete_selected_marker).grid(
            row=0, column=2, sticky="ew", padx=4, pady=4,
        )

        self.marker_status = ctk.CTkLabel(
            right, text=self.tr("no_scene_loaded"), font=FONT_UI,
            text_color=p["muted"], fg_color="transparent",
        )
        self.marker_status.grid(row=7, column=0, columnspan=3, sticky="w", padx=10, pady=(0, 8))

        # ── Karte: Transfer ──
        self.markers_xfer_card = ctk.CTkFrame(
            right_col, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.markers_xfer_card.grid(row=1, column=0, sticky="ew")
        self.markers_xfer_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self.markers_xfer_card, text=self.tr("markers_section_xfer"),
            font=FONT_SECTION, text_color=p["text"], fg_color="transparent",
        ).grid(row=0, column=0, sticky="w", padx=10, pady=(8, 4))

        xfer_outer = ctk.CTkFrame(self.markers_xfer_card, fg_color="transparent")
        xfer_outer.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        xfer_outer.grid_columnconfigure(0, weight=1)
        self._marker_xfer_section_expanded = False
        self.marker_xfer_section_toggle = self._mk_btn(
            xfer_outer, "ghost", text=self.tr("marker_xfer_toggle_expand"),
            command=self._toggle_marker_xfer_section, height=BTN_HEIGHT_COMPACT,
        )
        self.marker_xfer_section_toggle.grid(row=0, column=0, sticky="ew")

        xfer = ctk.CTkFrame(xfer_outer, fg_color="transparent")
        self.marker_xfer_body = xfer
        xfer.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(xfer, text=self.tr("marker_xfer_title"), font=FONT_HINT, text_color=p["muted"]).grid(
            row=0, column=0, sticky="w", pady=(0, 2),
        )
        self.xfer_src_entry = ctk.CTkEntry(xfer, placeholder_text=self.tr("marker_xfer_src_ph"))
        self.xfer_src_entry.grid(row=1, column=0, sticky="ew", pady=(0, 2))
        self._style_entry(self.xfer_src_entry)

        mid = ctk.CTkFrame(xfer, fg_color="transparent")
        mid.grid(row=2, column=0, pady=2)
        self._mk_btn(mid, "ghost", text=self.tr("marker_xfer_swap"), command=self._xfer_swap_fields, width=100).pack(
            side="left", padx=(0, 8),
        )
        self._mk_btn(mid, "primary", text=self.tr("marker_xfer_btn"), command=self.transfer_markers_url_to_url).pack(side="left")
        self.xfer_dst_entry = ctk.CTkEntry(xfer, placeholder_text=self.tr("marker_xfer_dst_ph"))
        self.xfer_dst_entry.grid(row=3, column=0, sticky="ew", pady=(4, 4))
        self._style_entry(self.xfer_dst_entry)

        self.xfer_duration_label = ctk.CTkLabel(
            xfer, text=self.tr("marker_xfer_dur_placeholder"),
            font=FONT_HINT, text_color=p["muted"], wraplength=480, justify="left",
        )
        self.xfer_duration_label.grid(row=4, column=0, sticky="w", pady=(0, 2))
        self.xfer_src_entry.bind("<KeyRelease>", lambda _e: self._xfer_schedule_duration_refresh())
        self.xfer_src_entry.bind("<FocusOut>", lambda _e: self._xfer_schedule_duration_refresh())
        self.xfer_dst_entry.bind("<KeyRelease>", lambda _e: self._xfer_schedule_duration_refresh())
        self.xfer_dst_entry.bind("<FocusOut>", lambda _e: self._xfer_schedule_duration_refresh())

        self.after(0, self._init_markers_tab_after_build)

    # ── Marker-Cleanup tab ───────────────────────────────────────────────

    def _build_page_cleanup(self, tab: ctk.CTkFrame) -> None:
        p = self._pal
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)
        tab.grid_rowconfigure(4, weight=1)

        self._cleanup_clamp_items: List[Dict[str, Any]] = []
        self._cleanup_delete_items: List[Dict[str, Any]] = []
        self._cleanup_scanning = False

        # ── top card: hint + scan + tolerance ──
        self.cleanup_top_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.cleanup_top_card.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 6))
        self.cleanup_top_card.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            self.cleanup_top_card, text=self.tr("tab_cleanup"),
            font=FONT_SECTION, text_color=p["text"], fg_color="transparent",
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=10, pady=(8, 2))

        ctk.CTkLabel(
            self.cleanup_top_card, text=self.tr("cleanup_hint"),
            font=FONT_HINT, text_color=p["muted"], fg_color="transparent",
            justify="left", wraplength=780,
        ).grid(row=1, column=0, columnspan=4, sticky="w", padx=10, pady=(0, 6))

        self.cleanup_scan_btn = self._mk_btn(
            self.cleanup_top_card, "primary", text=self.tr("cleanup_scan_btn"),
            command=self._cleanup_start_scan, width=120,
        )
        self.cleanup_scan_btn.grid(row=2, column=0, padx=10, pady=(0, 8), sticky="w")

        tol_frame = ctk.CTkFrame(self.cleanup_top_card, fg_color="transparent")
        tol_frame.grid(row=2, column=1, padx=(8, 0), pady=(0, 8), sticky="w")
        ctk.CTkLabel(
            tol_frame, text=self.tr("cleanup_tolerance_label"),
            font=FONT_UI_SM, text_color=p["muted"], fg_color="transparent",
        ).pack(side="left", padx=(0, 4))
        self.cleanup_tolerance_entry = ctk.CTkEntry(tol_frame, width=60)
        self.cleanup_tolerance_entry.pack(side="left")
        self._style_entry(self.cleanup_tolerance_entry)
        self.cleanup_tolerance_entry.insert(0, "10")

        self.cleanup_status_label = ctk.CTkLabel(
            self.cleanup_top_card, text="", font=FONT_UI, text_color=p["muted"], fg_color="transparent",
        )
        self.cleanup_status_label.grid(row=2, column=2, padx=8, pady=(0, 8), sticky="w")

        # ── clamp card (within tolerance) ──
        self.cleanup_clamp_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.cleanup_clamp_card.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 3))
        self.cleanup_clamp_card.grid_columnconfigure(0, weight=1)

        self.cleanup_clamp_section_label = ctk.CTkLabel(
            self.cleanup_clamp_card, text=self.tr("cleanup_section_clamp"),
            font=FONT_UI_SM, text_color=p["muted"], fg_color="transparent",
        )
        self.cleanup_clamp_section_label.grid(row=0, column=0, sticky="w", padx=10, pady=(6, 2))

        self.cleanup_clamp_list_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.cleanup_clamp_list_card.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 6))
        self.cleanup_clamp_list_card.grid_columnconfigure(0, weight=1)
        self.cleanup_clamp_list_card.grid_rowconfigure(0, weight=1)

        clamp_lf = ctk.CTkFrame(self.cleanup_clamp_list_card, fg_color="transparent")
        clamp_lf.grid(row=0, column=0, sticky="nsew", padx=8, pady=(4, 4))
        clamp_lf.grid_columnconfigure(0, weight=1)
        clamp_lf.grid_rowconfigure(0, weight=1)

        self.cleanup_clamp_listbox = tk.Listbox(
            clamp_lf, selectmode=tk.EXTENDED,
            bg=p["bg"], fg=p["text"], selectbackground=p["cyan_dim"],
            selectforeground=p["text"], borderwidth=0, highlightthickness=0,
            font=("Segoe UI", 11),
        )
        self.cleanup_clamp_listbox.grid(row=0, column=0, sticky="nsew")
        self.cleanup_clamp_listbox.bind("<Button-3>", lambda e: self._cleanup_context_menu(e, "clamp"))
        clamp_sb = ttk.Scrollbar(clamp_lf, orient="vertical", command=self.cleanup_clamp_listbox.yview)
        clamp_sb.grid(row=0, column=1, sticky="ns")
        self.cleanup_clamp_listbox.configure(yscrollcommand=clamp_sb.set)

        clamp_btn_row = ctk.CTkFrame(self.cleanup_clamp_list_card, fg_color="transparent")
        clamp_btn_row.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 6))
        self.cleanup_clamp_sel_btn = self._mk_btn(
            clamp_btn_row, "primary", text=self.tr("cleanup_clamp_selected"),
            command=self._cleanup_clamp_selected, width=180,
        )
        self.cleanup_clamp_sel_btn.grid(row=0, column=0, padx=(0, 8), pady=4, sticky="w")
        self.cleanup_clamp_all_btn = self._mk_btn(
            clamp_btn_row, "primary", text=self.tr("cleanup_clamp_all"),
            command=self._cleanup_clamp_all, width=140,
        )
        self.cleanup_clamp_all_btn.grid(row=0, column=1, padx=(0, 8), pady=4, sticky="w")

        # ── delete card (beyond tolerance) ──
        self.cleanup_delete_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.cleanup_delete_card.grid(row=3, column=0, sticky="ew", padx=10, pady=(0, 3))
        self.cleanup_delete_card.grid_columnconfigure(0, weight=1)

        self.cleanup_delete_section_label = ctk.CTkLabel(
            self.cleanup_delete_card, text=self.tr("cleanup_section_delete"),
            font=FONT_UI_SM, text_color=p["muted"], fg_color="transparent",
        )
        self.cleanup_delete_section_label.grid(row=0, column=0, sticky="w", padx=10, pady=(6, 2))

        self.cleanup_delete_list_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.cleanup_delete_list_card.grid(row=4, column=0, sticky="nsew", padx=10, pady=(0, 6))
        self.cleanup_delete_list_card.grid_columnconfigure(0, weight=1)
        self.cleanup_delete_list_card.grid_rowconfigure(0, weight=1)

        del_lf = ctk.CTkFrame(self.cleanup_delete_list_card, fg_color="transparent")
        del_lf.grid(row=0, column=0, sticky="nsew", padx=8, pady=(4, 4))
        del_lf.grid_columnconfigure(0, weight=1)
        del_lf.grid_rowconfigure(0, weight=1)

        self.cleanup_delete_listbox = tk.Listbox(
            del_lf, selectmode=tk.EXTENDED,
            bg=p["bg"], fg=p["text"], selectbackground=p["cyan_dim"],
            selectforeground=p["text"], borderwidth=0, highlightthickness=0,
            font=("Segoe UI", 11),
        )
        self.cleanup_delete_listbox.grid(row=0, column=0, sticky="nsew")
        self.cleanup_delete_listbox.bind("<Button-3>", lambda e: self._cleanup_context_menu(e, "delete"))
        del_sb = ttk.Scrollbar(del_lf, orient="vertical", command=self.cleanup_delete_listbox.yview)
        del_sb.grid(row=0, column=1, sticky="ns")
        self.cleanup_delete_listbox.configure(yscrollcommand=del_sb.set)

        del_btn_row = ctk.CTkFrame(self.cleanup_delete_list_card, fg_color="transparent")
        del_btn_row.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 6))
        self.cleanup_del_sel_btn = self._mk_btn(
            del_btn_row, "stop", text=self.tr("cleanup_delete_selected"),
            command=self._cleanup_delete_selected, width=180,
        )
        self.cleanup_del_sel_btn.grid(row=0, column=0, padx=(0, 8), pady=4, sticky="w")
        self.cleanup_del_all_btn = self._mk_btn(
            del_btn_row, "stop", text=self.tr("cleanup_delete_all"),
            command=self._cleanup_delete_all, width=140,
        )
        self.cleanup_del_all_btn.grid(row=0, column=1, padx=(0, 8), pady=4, sticky="w")

    def _cleanup_get_tolerance(self) -> float:
        try:
            return max(0.0, float(self.cleanup_tolerance_entry.get().strip()))
        except (ValueError, AttributeError):
            return 10.0

    def _cleanup_format_row(self, it: Dict[str, Any]) -> str:
        start = seconds_to_mmss(it["seconds"])
        end = seconds_to_mmss(it["end_seconds"]) if it["end_seconds"] else "–"
        dur = seconds_to_mmss(it["duration"])
        tag = it["primary_tag"]
        return (
            f'{it["scene_id"]} | {it["scene_title"][:40]} | '
            f'{it["marker_title"] or tag} | {start} → {end} | {dur}'
        )

    def _cleanup_fill_listbox(self, listbox: tk.Listbox, items: List[Dict[str, Any]]) -> None:
        listbox.delete(0, tk.END)
        for it in items:
            listbox.insert(tk.END, self._cleanup_format_row(it))

    # ── context menu ──

    def _cleanup_context_menu(self, event: tk.Event, which: str) -> None:
        lb = self.cleanup_clamp_listbox if which == "clamp" else self.cleanup_delete_listbox
        items = self._cleanup_clamp_items if which == "clamp" else self._cleanup_delete_items
        idx = lb.nearest(event.y)
        if idx < 0 or idx >= lb.size() or idx >= len(items):
            return
        it = items[idx]
        menu = tk.Menu(self, tearoff=0)
        sid = it["scene_id"]
        menu.add_command(
            label=self.tr("cleanup_ctx_open_stash"),
            command=lambda s=sid: self.open_scene_in_stash(s),
        )
        menu.add_command(
            label=self.tr("cleanup_ctx_open_player"),
            command=lambda s=sid: self._cleanup_open_in_player(s),
        )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass

    def _cleanup_open_in_player(self, scene_id: str) -> None:
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, scene_id)
        self.load_scene_by_id()
        self.open_marker_preview_player()

    # ── scan ──

    def _cleanup_start_scan(self) -> None:
        if self._cleanup_scanning:
            return
        if not hasattr(self, "client") or self.client is None:
            messagebox.showwarning(self.tr("ctx_no_path_title"), self.tr("not_connected"))
            return
        self._cleanup_scanning = True
        self.cleanup_scan_btn.configure(state="disabled")
        self.cleanup_clamp_listbox.delete(0, tk.END)
        self.cleanup_delete_listbox.delete(0, tk.END)
        self._cleanup_clamp_items.clear()
        self._cleanup_delete_items.clear()
        self.cleanup_status_label.configure(text=self.tr("cleanup_status_scanning").format(p=1))
        tolerance = self._cleanup_get_tolerance()

        def _on_page(page: int) -> None:
            self.after(0, lambda: self.cleanup_status_label.configure(
                text=self.tr("cleanup_status_scanning").format(p=page),
            ))

        def _worker() -> None:
            try:
                items = self.client.find_overflowing_markers(on_page=_on_page)
            except Exception as exc:
                self.after(0, lambda: self._cleanup_scan_done([], [], str(exc)))
                return
            clamp_list = []
            delete_list = []
            for it in items:
                overflow_s = it["seconds"] - it["duration"]
                overflow_e = (it["end_seconds"] - it["duration"]) if it["end_seconds"] else 0.0
                max_overflow = max(overflow_s, overflow_e)
                if it["seconds"] <= it["duration"] and 0 < max_overflow <= tolerance:
                    clamp_list.append(it)
                else:
                    delete_list.append(it)
            self.after(0, lambda: self._cleanup_scan_done(clamp_list, delete_list, None))

        threading.Thread(target=_worker, daemon=True).start()

    def _cleanup_scan_done(
        self, clamp_items: List[Dict[str, Any]],
        delete_items: List[Dict[str, Any]], error: Optional[str],
    ) -> None:
        self._cleanup_scanning = False
        self.cleanup_scan_btn.configure(state="normal")
        if error:
            self.cleanup_status_label.configure(text=f"Error: {error}")
            return
        self._cleanup_clamp_items = clamp_items
        self._cleanup_delete_items = delete_items
        self._cleanup_fill_listbox(self.cleanup_clamp_listbox, clamp_items)
        self._cleanup_fill_listbox(self.cleanup_delete_listbox, delete_items)
        total = len(clamp_items) + len(delete_items)
        if total:
            all_sids = {it["scene_id"] for it in clamp_items} | {it["scene_id"] for it in delete_items}
            self.cleanup_status_label.configure(
                text=self.tr("cleanup_status_done").format(n=total, s=len(all_sids)),
            )
        else:
            self.cleanup_status_label.configure(text=self.tr("cleanup_status_clean"))

    # ── clamp ──

    def _cleanup_clamp_selected(self) -> None:
        if not self._is_write_enabled():
            return
        sel = list(self.cleanup_clamp_listbox.curselection())
        if not sel:
            messagebox.showinfo(self.tr("tab_cleanup"), self.tr("cleanup_no_selection"))
            return
        if not messagebox.askyesno(
            self.tr("tab_cleanup"),
            self.tr("cleanup_confirm_clamp").format(n=len(sel)),
        ):
            return
        self._cleanup_do_clamp(sel)

    def _cleanup_clamp_all(self) -> None:
        if not self._is_write_enabled():
            return
        if not self._cleanup_clamp_items:
            return
        n = len(self._cleanup_clamp_items)
        if not messagebox.askyesno(
            self.tr("tab_cleanup"),
            self.tr("cleanup_confirm_clamp").format(n=n),
        ):
            return
        self._cleanup_do_clamp(list(range(n)))

    def _cleanup_do_clamp(self, indices: List[int]) -> None:
        if getattr(self, "_cleanup_busy", False):
            return
        self._cleanup_busy = True
        self._cleanup_set_all_buttons("disabled")
        sorted_indices = sorted(indices, reverse=True)
        to_clamp = []
        for idx in sorted_indices:
            if 0 <= idx < len(self._cleanup_clamp_items):
                to_clamp.append((idx, self._cleanup_clamp_items[idx]))
        total = len(to_clamp)

        def _worker() -> None:
            clamped = 0
            for i, (idx, it) in enumerate(to_clamp):
                mid = it.get("marker_id", "")
                if not mid:
                    continue
                new_end = it["duration"]
                pt_id = None
                pt = it.get("_primary_tag_id")
                if pt:
                    pt_id = pt
                try:
                    self.client.update_marker(
                        marker_id=mid,
                        title=it.get("marker_title", ""),
                        seconds=it["seconds"],
                        end_seconds=new_end,
                        primary_tag_id=pt_id,
                    )
                    clamped += 1
                except Exception:
                    pass
                if (i + 1) % 20 == 0 or i + 1 == total:
                    done = i + 1
                    self.after(0, lambda d=done: self.cleanup_status_label.configure(
                        text=self.tr("cleanup_clamping_progress").format(done=d, total=total),
                    ))
            self.after(0, lambda: self._cleanup_clamp_done(sorted_indices, clamped))

        threading.Thread(target=_worker, daemon=True).start()

    def _cleanup_clamp_done(self, sorted_indices: List[int], clamped: int) -> None:
        self._cleanup_busy = False
        for idx in sorted_indices:
            if 0 <= idx < len(self._cleanup_clamp_items):
                self._cleanup_clamp_items.pop(idx)
        self._cleanup_fill_listbox(self.cleanup_clamp_listbox, self._cleanup_clamp_items)
        self._cleanup_set_all_buttons("normal")
        self.cleanup_status_label.configure(
            text=self.tr("cleanup_clamped_done").format(n=clamped),
        )

    # ── delete ──

    def _cleanup_delete_selected(self) -> None:
        if not self._is_write_enabled():
            return
        sel = list(self.cleanup_delete_listbox.curselection())
        if not sel:
            messagebox.showinfo(self.tr("tab_cleanup"), self.tr("cleanup_no_selection"))
            return
        if not messagebox.askyesno(
            self.tr("tab_cleanup"),
            self.tr("cleanup_confirm_delete").format(n=len(sel)),
        ):
            return
        self._cleanup_do_delete(sel)

    def _cleanup_delete_all(self) -> None:
        if not self._is_write_enabled():
            return
        if not self._cleanup_delete_items:
            return
        n = len(self._cleanup_delete_items)
        if not messagebox.askyesno(
            self.tr("tab_cleanup"),
            self.tr("cleanup_confirm_delete").format(n=n),
        ):
            return
        self._cleanup_do_delete(list(range(n)))

    def _cleanup_do_delete(self, indices: List[int]) -> None:
        if getattr(self, "_cleanup_busy", False):
            return
        self._cleanup_busy = True
        self._cleanup_set_all_buttons("disabled")
        sorted_indices = sorted(indices, reverse=True)
        to_delete = []
        for idx in sorted_indices:
            if 0 <= idx < len(self._cleanup_delete_items):
                to_delete.append((idx, self._cleanup_delete_items[idx].get("marker_id", "")))
        total = len(to_delete)

        def _worker() -> None:
            deleted = 0
            for i, (idx, mid) in enumerate(to_delete):
                if not mid:
                    continue
                try:
                    self.client.delete_marker(mid)
                    deleted += 1
                except Exception:
                    pass
                if (i + 1) % 20 == 0 or i + 1 == total:
                    done = i + 1
                    self.after(0, lambda d=done: self.cleanup_status_label.configure(
                        text=self.tr("cleanup_deleting_progress").format(done=d, total=total),
                    ))
            self.after(0, lambda: self._cleanup_delete_done(sorted_indices, deleted))

        threading.Thread(target=_worker, daemon=True).start()

    def _cleanup_delete_done(self, sorted_indices: List[int], deleted: int) -> None:
        self._cleanup_busy = False
        for idx in sorted_indices:
            if 0 <= idx < len(self._cleanup_delete_items):
                self._cleanup_delete_items.pop(idx)
        self._cleanup_fill_listbox(self.cleanup_delete_listbox, self._cleanup_delete_items)
        self._cleanup_set_all_buttons("normal")
        self.cleanup_status_label.configure(
            text=self.tr("cleanup_deleted_done").format(n=deleted),
        )

    def _cleanup_set_all_buttons(self, state: str) -> None:
        for btn_name in (
            "cleanup_scan_btn", "cleanup_clamp_sel_btn", "cleanup_clamp_all_btn",
            "cleanup_del_sel_btn", "cleanup_del_all_btn",
        ):
            btn = getattr(self, btn_name, None)
            if btn:
                btn.configure(state=state)

    # ── end Marker-Cleanup ───────────────────────────────────────────────

    def _build_page_batch(self, tab: ctk.CTkFrame) -> None:
        p = self._pal
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        self._batch_search_mode = "path"

        # ── Karte 1: Suche ──
        self.batch_search_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.batch_search_card.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 6))
        self.batch_search_card.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            self.batch_search_card, text=self.tr("batch_section_search"),
            font=FONT_SECTION, text_color=p["text"], fg_color="transparent",
        ).grid(row=0, column=0, columnspan=5, sticky="w", padx=10, pady=(8, 4))

        mode_frame = ctk.CTkFrame(self.batch_search_card, fg_color="transparent")
        mode_frame.grid(row=1, column=0, columnspan=5, sticky="w", padx=10, pady=(0, 6))
        self._batch_mode_path_btn = self._mk_btn(
            mode_frame, "nav_active", text=self.tr("batch_search_mode_path"),
            command=lambda: self._batch_set_search_mode("path"), width=100,
        )
        self._batch_mode_path_btn.pack(side="left", padx=(0, 4))
        self._batch_mode_tag_btn = self._mk_btn(
            mode_frame, "nav_idle", text=self.tr("batch_search_mode_tag"),
            command=lambda: self._batch_set_search_mode("tag"), width=100,
        )
        self._batch_mode_tag_btn.pack(side="left", padx=(0, 8))

        scope_frame = ctk.CTkFrame(mode_frame, fg_color="transparent")
        scope_frame.pack(side="left", padx=(16, 0))
        self.batch_scope_all_checkbox = ctk.CTkCheckBox(
            scope_frame, text=self.tr("scope_all"),
            variable=self.batch_scope_all_var,
            command=self._on_batch_scope_all_toggle, font=FONT_UI_SM,
        )
        self.batch_scope_all_checkbox.pack(side="left", padx=(0, 8))
        self._style_scope_checkbox(self.batch_scope_all_checkbox)
        self.batch_scope_selected_checkbox = ctk.CTkCheckBox(
            scope_frame, text=self.tr("scope_selected"),
            variable=self.batch_scope_selected_var,
            command=self._on_batch_scope_selected_toggle, font=FONT_UI_SM,
        )
        self.batch_scope_selected_checkbox.pack(side="left")
        self._style_scope_checkbox(self.batch_scope_selected_checkbox)

        input_row = ctk.CTkFrame(self.batch_search_card, fg_color="transparent")
        input_row.grid(row=2, column=0, columnspan=5, sticky="ew", padx=8, pady=(0, 8))
        input_row.grid_columnconfigure(0, weight=1)

        self.batch_filename_keyword_entry = ctk.CTkEntry(
            input_row, placeholder_text=self.tr("search_terms_ph"),
            height=BTN_HEIGHT_COMPACT,
        )
        self.batch_filename_keyword_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._style_entry(self.batch_filename_keyword_entry)
        self.batch_filename_keyword_entry.bind("<Return>", self._on_batch_keyword_return)

        self.batch_search_tag_combo = ctk.CTkComboBox(input_row, values=[""], width=300)
        self.batch_search_tag_combo.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._style_combo(self.batch_search_tag_combo)
        self._make_combo_filterable(self.batch_search_tag_combo, placeholder=self.tr("batch_search_tag_ph"))
        self.batch_search_tag_combo.grid_remove()

        self._mk_btn(
            input_row, "primary", text=self.tr("search"),
            command=self._batch_do_search, width=120,
        ).grid(row=0, column=1, sticky="e")

        # ── Karte 2: Tag-Aktionen ──
        self.batch_tag_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.batch_tag_card.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 6))
        self.batch_tag_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self.batch_tag_card, text=self.tr("batch_tag_action_label"),
            font=FONT_SECTION, text_color=p["text"], fg_color="transparent",
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=10, pady=(8, 4))

        action_row = ctk.CTkFrame(self.batch_tag_card, fg_color="transparent")
        action_row.grid(row=1, column=0, columnspan=4, sticky="ew", padx=8, pady=(0, 8))
        action_row.grid_columnconfigure(0, weight=0)
        action_row.grid_columnconfigure(1, weight=1)

        self.batch_add_tag_entry = ctk.CTkEntry(
            action_row, placeholder_text=self.tr("tag_name_freetext"), width=160,
        )
        self.batch_add_tag_entry.grid(row=0, column=0, sticky="w", padx=(0, 8))
        self._style_entry(self.batch_add_tag_entry)

        self.batch_add_tag_combo = ctk.CTkComboBox(action_row, values=[""], width=BATCH_TAG_COMBO_W)
        self.batch_add_tag_combo.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self._style_combo(self.batch_add_tag_combo)
        self._make_combo_filterable(self.batch_add_tag_combo, placeholder=self.tr("select_tag_add"))

        self._mk_btn(
            action_row, "primary_emphasis",
            text=self.tr("batch_tag_add_btn"),
            command=self.batch_add_tag_by_filename, width=110,
        ).grid(row=0, column=2, padx=(0, 4))

        self.batch_remove_tag_entry = ctk.CTkEntry(
            action_row, placeholder_text=self.tr("tag_name_freetext"), width=160,
        )
        self.batch_remove_tag_entry.grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.batch_remove_tag_entry.grid_remove()

        self.batch_remove_tag_delete_checkbox = ctk.CTkCheckBox(
            action_row, text=self.tr("batch_remove_also_delete"),
            variable=self.batch_remove_tag_delete_var, font=FONT_UI_SM,
        )
        self.batch_remove_tag_delete_checkbox.grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(6, 0))
        self._style_scope_checkbox(self.batch_remove_tag_delete_checkbox)

        self.batch_remove_tag_combo = ctk.CTkComboBox(action_row, values=[""], width=BATCH_TAG_COMBO_W)
        self.batch_remove_tag_combo.grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=(6, 0))
        self._style_combo(self.batch_remove_tag_combo)
        self._make_combo_filterable(self.batch_remove_tag_combo, placeholder=self.tr("select_tag_remove"))

        self._mk_btn(
            action_row, "danger_soft",
            text=self.tr("batch_tag_remove_btn"),
            command=self.batch_remove_tag_all_scenes, width=110,
        ).grid(row=1, column=2, padx=(0, 4), pady=(6, 0))

        # ── Karte 3: Trefferliste ──
        self.batch_results_card = ctk.CTkFrame(
            tab, fg_color=p["panel_elev"], corner_radius=10,
            border_width=1, border_color=p["border"],
        )
        self.batch_results_card.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 6))
        self.batch_results_card.grid_columnconfigure(0, weight=1)
        self.batch_results_card.grid_rowconfigure(2, weight=1)

        top_row = ctk.CTkFrame(self.batch_results_card, fg_color="transparent")
        top_row.grid(row=0, column=0, sticky="ew", padx=6, pady=(8, 4))
        top_row.grid_columnconfigure(1, weight=1)

        self.batch_results_label = ctk.CTkLabel(
            top_row, text=f"{self.tr('matches')}: 0",
            font=FONT_UI, text_color=p["text"], fg_color="transparent",
        )
        self.batch_results_label.grid(row=0, column=0, sticky="w", padx=4)
        self.batch_empty_hint = ctk.CTkLabel(
            top_row, text="", font=FONT_HINT,
            text_color=p["muted"], fg_color="transparent", justify="left",
        )
        self.batch_empty_hint.grid(row=0, column=1, sticky="w", padx=12)
        self._mk_btn(
            top_row, "ghost", text=self.tr("select_all"),
            command=self.batch_select_all_matches, width=120,
        ).grid(row=0, column=2, padx=4)
        self._mk_btn(
            top_row, "ghost", text=self.tr("clear_selection"),
            command=self.batch_clear_all_matches, width=120,
        ).grid(row=0, column=3, padx=4)

        self.batch_results_double_hint = ctk.CTkLabel(
            self.batch_results_card, text=self.tr("batch_results_double_hint"),
            font=FONT_HINT, text_color=p["muted"], fg_color="transparent",
            justify="left",
        )
        self.batch_results_double_hint.grid(row=1, column=0, sticky="w", padx=10, pady=(0, 2))

        self.batch_results_frame = ctk.CTkFrame(
            self.batch_results_card, fg_color=p["panel_elev"], corner_radius=8,
            border_width=1, border_color=p["border"],
        )
        self.batch_results_frame.grid(row=2, column=0, sticky="nsew", padx=6, pady=(0, 8))
        self.batch_results_frame.grid_columnconfigure(0, weight=1)
        self.batch_results_frame.grid_rowconfigure(0, weight=1)

        self.batch_results_listbox = tk.Listbox(
            self.batch_results_frame, selectmode=tk.EXTENDED,
            exportselection=False, activestyle="none",
        )
        self.batch_results_listbox.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
        self.batch_results_scrollbar = tk.Scrollbar(
            self.batch_results_frame, orient="vertical",
            command=self.batch_results_listbox.yview,
        )
        self.batch_results_scrollbar.grid(row=0, column=1, sticky="ns")
        self.batch_results_listbox.configure(yscrollcommand=self.batch_results_scrollbar.set)
        self.batch_results_listbox.bind("<Button-3>", self.on_batch_list_context_menu)
        self.after(0, self._wire_batch_listbox)

        # ── Statuszeile ──
        self.batch_status = ctk.CTkLabel(
            tab, text=self.tr("batch_ready"), font=FONT_UI,
            text_color=p["muted"], fg_color="transparent",
        )
        self.batch_status.grid(row=3, column=0, sticky="w", padx=10, pady=(0, 8))

    def _batch_set_search_mode(self, mode: str) -> None:
        self._batch_search_mode = mode
        if mode == "tag":
            self.batch_filename_keyword_entry.grid_remove()
            self.batch_search_tag_combo.grid()
            try:
                values = [""] + sorted(self.tag_name_to_id.keys(), key=str.lower)
                self._update_combo_filter_values(self.batch_search_tag_combo, values)
            except Exception:
                pass
            self._batch_mode_tag_btn.configure(**self._button_kw("nav_active", height=44))
            self._batch_mode_path_btn.configure(**self._button_kw("nav_idle", height=44))
        else:
            self.batch_search_tag_combo.grid_remove()
            self.batch_filename_keyword_entry.grid()
            self._batch_mode_path_btn.configure(**self._button_kw("nav_active", height=44))
            self._batch_mode_tag_btn.configure(**self._button_kw("nav_idle", height=44))

    def _batch_do_search(self) -> None:
        if self._batch_search_mode == "tag":
            self._batch_search_by_tag()
        else:
            self.batch_search_scenes_by_keyword()

    def _batch_search_by_tag(self) -> None:
        tag_name = self.combo_get_real(self.batch_search_tag_combo)
        if not tag_name:
            messagebox.showinfo(self.tr("batch_tag_op_title"), self.tr("batch_tag_unknown"))
            return
        try:
            scenes = self.client.find_scenes_by_tag_name(tag_name)
        except Exception as exc:
            messagebox.showerror("Search failed", str(exc))
            return
        self.batch_scene_matches = scenes
        self.batch_index_to_scene_id = {}
        self._render_batch_matches_listbox()
        n = len(scenes)
        self.batch_results_label.configure(text=f"{self.tr('matches')}: {n}")
        if n == 0:
            self.batch_empty_hint.configure(text=self.tr("batch_search_empty"))
        else:
            self.batch_empty_hint.configure(text="")
        self.batch_status.configure(
            text=self.tr("batch_status_search_done").format(n=n, terms=f"Tag: {tag_name}"),
        )
        self._refresh_batch_remove_tag_combo_scope()

    def _load_config(self) -> None:
        path = app_config_path()
        self._config_file_was_missing = not path.is_file()
        try:
            with open(path, "r", encoding="utf-8") as f:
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
        self.config_last_scene_search = str(cfg.get("last_scene_search", ""))
        self.config_tags_autoload = bool(cfg.get("tags_autoload_on_nav", True))
        self.config_markers_autoload = bool(cfg.get("markers_autoload_on_nav", True))
        self.config_last_batch_keyword = str(cfg.get("last_batch_keyword", ""))
        if "batch_scope_selected_only" in cfg:
            self.config_batch_scope_selected_only = bool(cfg["batch_scope_selected_only"])
        else:
            self.config_batch_scope_selected_only = True
        _mp = cfg.get("marker_player")
        self.config_marker_player: Dict[str, Any] = dict(_mp) if isinstance(_mp, dict) else {}
        self.config_window_geometry = str(cfg.get("window_geometry", "") or "").strip()

    def _flush_marker_player_config(self) -> None:
        """Merge ``config_marker_player`` into ``app_config.json`` (keeps other keys)."""
        path = app_config_path()
        if not path.is_file():
            try:
                self._save_config(notify=False)
            except Exception:
                pass
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
        mp = dict(cfg.get("marker_player") or {})
        incoming = getattr(self, "config_marker_player", None)
        if isinstance(incoming, dict):
            mp.update(incoming)
        cfg["marker_player"] = mp
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def _apply_config_to_widgets(self) -> None:
        self._endpoint_var.set(self.config_endpoint)
        self._api_key_var.set(self.config_api_key)
        self._update_language_buttons()
        if getattr(self, "config_last_scene_search", "") and hasattr(self, "scene_search_entry"):
            try:
                self.scene_search_entry.delete(0, "end")
                self.scene_search_entry.insert(0, self.config_last_scene_search)
            except tk.TclError:
                pass
        if hasattr(self, "tags_autoload_var"):
            try:
                self.tags_autoload_var.set(bool(getattr(self, "config_tags_autoload", True)))
            except tk.TclError:
                pass
        if hasattr(self, "markers_autoload_var"):
            try:
                self.markers_autoload_var.set(bool(getattr(self, "config_markers_autoload", True)))
            except tk.TclError:
                pass
        if getattr(self, "config_last_batch_keyword", "") and hasattr(self, "batch_filename_keyword_entry"):
            try:
                self.batch_filename_keyword_entry.delete(0, "end")
                self.batch_filename_keyword_entry.insert(0, self.config_last_batch_keyword)
            except tk.TclError:
                pass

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
        last_search = ""
        if hasattr(self, "scene_search_entry"):
            try:
                last_search = self.scene_search_entry.get().strip()
            except tk.TclError:
                last_search = ""
        last_batch_kw = ""
        if hasattr(self, "batch_filename_keyword_entry"):
            try:
                last_batch_kw = self.batch_filename_keyword_entry.get().strip()
            except tk.TclError:
                last_batch_kw = ""
        self.config_last_batch_keyword = last_batch_kw
        tags_autoload = bool(getattr(self, "config_tags_autoload", True))
        if hasattr(self, "tags_autoload_var"):
            try:
                tags_autoload = bool(self.tags_autoload_var.get())
            except tk.TclError:
                pass
        self.config_tags_autoload = tags_autoload
        markers_autoload = bool(getattr(self, "config_markers_autoload", True))
        if hasattr(self, "markers_autoload_var"):
            try:
                markers_autoload = bool(self.markers_autoload_var.get())
            except tk.TclError:
                pass
        self.config_markers_autoload = markers_autoload
        batch_scope_sel = bool(getattr(self, "config_batch_scope_selected_only", True))
        if hasattr(self, "batch_scope_selected_var"):
            try:
                batch_scope_sel = bool(self.batch_scope_selected_var.get())
            except tk.TclError:
                pass
        self.config_batch_scope_selected_only = batch_scope_sel
        win_geo = str(getattr(self, "config_window_geometry", "") or "").strip()
        try:
            if self.winfo_exists() and self.winfo_viewable():
                w, h = self.winfo_width(), self.winfo_height()
                if w >= 200 and h >= 200:
                    win_geo = self.geometry().strip()
                    self.config_window_geometry = win_geo
        except tk.TclError:
            pass
        cfg = {
            "endpoint": self._endpoint_var.get().strip(),
            "api_key": self._api_key_var.get().strip(),
            "language": self.lang_code,
            "appearance": appearance,
            "last_scene_search": last_search,
            "tags_autoload_on_nav": tags_autoload,
            "markers_autoload_on_nav": markers_autoload,
            "last_batch_keyword": last_batch_kw,
            "batch_scope_selected_only": batch_scope_sel,
            "marker_player": dict(getattr(self, "config_marker_player", {}) or {}),
            "window_geometry": win_geo,
        }
        with open(app_config_path(), "w", encoding="utf-8") as f:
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
        markers_autoload_val = self.markers_autoload_var.get() if hasattr(self, "markers_autoload_var") else None
        batch_kw_val = self.batch_filename_keyword_entry.get().strip() if hasattr(self, "batch_filename_keyword_entry") else ""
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
        if markers_autoload_val is not None and hasattr(self, "markers_autoload_var"):
            self.markers_autoload_var.set(bool(markers_autoload_val))
        if batch_kw_val and hasattr(self, "batch_filename_keyword_entry"):
            self.batch_filename_keyword_entry.delete(0, "end")
            self.batch_filename_keyword_entry.insert(0, batch_kw_val)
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

    def _show_backup_data_folder_info(self) -> None:
        messagebox.showinfo(self.tr("backup_info_title"), self.tr("backup_info_body"))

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
            if hasattr(self, "xfer_duration_label"):
                self._xfer_schedule_duration_refresh()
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

    def _tags_text_inner(self) -> Optional[tk.Text]:
        if not hasattr(self, "tags_text"):
            return None
        inner = getattr(self.tags_text, "_textbox", None)
        return inner if isinstance(inner, tk.Text) else None

    def _tags_editor_body(self) -> str:
        inner = self._tags_text_inner()
        if inner is None:
            return ""
        try:
            return inner.get("1.0", "end-1c")
        except tk.TclError:
            return ""

    def _tags_mark_clean_snapshot(self) -> None:
        self._tags_editor_snapshot = self._tags_editor_body()

    def _is_tags_dirty(self) -> bool:
        if not hasattr(self, "tags_text"):
            return False
        return self._tags_editor_body() != self._tags_editor_snapshot

    def _refresh_tags_dirty_ui(self) -> None:
        if not hasattr(self, "tags_dirty_badge"):
            return
        p = self._pal
        try:
            if self._is_tags_dirty():
                self.tags_dirty_badge.configure(text_color=p["gold"])
                self.tags_dirty_badge.grid(row=0, column=2, padx=12, pady=4, sticky="e")
            else:
                self.tags_dirty_badge.grid_remove()
        except tk.TclError:
            pass

    def _refresh_tags_scene_context_ui(self) -> None:
        if not hasattr(self, "tags_scene_context_label"):
            return
        if self.current_scene:
            sid = str(self.current_scene.get("id", "")).strip()
            title = str(self.current_scene.get("title") or "").strip() or "(untitled)"
            self.tags_scene_context_label.configure(text=self.tr("tags_active_scene").format(id=sid, title=title))
            try:
                self.tags_no_scene_hint.grid_remove()
            except tk.TclError:
                pass
        else:
            self.tags_scene_context_label.configure(text="")
            try:
                self.tags_no_scene_hint.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 6))
            except tk.TclError:
                pass

    def _on_tags_autoload_toggle(self) -> None:
        try:
            self.config_tags_autoload = bool(self.tags_autoload_var.get())
        except tk.TclError:
            return
        try:
            self._save_config(notify=False)
        except Exception:
            pass

    def _on_markers_autoload_toggle(self) -> None:
        try:
            self.config_markers_autoload = bool(self.markers_autoload_var.get())
        except tk.TclError:
            return
        try:
            self._save_config(notify=False)
        except Exception:
            pass

    def _markers_sel_normalized(self) -> str:
        mid = self.marker_editor_selected_marker_id()
        if mid:
            return f"id:{mid}"
        return ""

    def _markers_form_body(self) -> str:
        if not hasattr(self, "marker_title_entry"):
            return ""
        sel = self._markers_sel_normalized()
        title = self.marker_title_entry.get().strip()
        start = self.marker_start_entry.get().strip()
        end = self.marker_end_entry.get().strip()
        tag = self.combo_get_real(self.marker_tag_combo)
        return f"{sel}\x1f{title}\x1f{start}\x1f{end}\x1f{tag}"

    def _markers_mark_clean_snapshot(self) -> None:
        self._markers_form_snapshot = self._markers_form_body()

    def _is_markers_dirty(self) -> bool:
        if not hasattr(self, "marker_title_entry"):
            return False
        return self._markers_form_body() != getattr(self, "_markers_form_snapshot", "")

    def _refresh_markers_dirty_ui(self) -> None:
        if not hasattr(self, "markers_dirty_badge"):
            return
        p = self._pal
        try:
            if self._is_markers_dirty():
                self.markers_dirty_badge.configure(text_color=p["gold"])
                self.markers_dirty_badge.grid(row=0, column=1, sticky="e", padx=(8, 0), pady=0)
            else:
                self.markers_dirty_badge.grid_remove()
        except tk.TclError:
            pass

    def _refresh_markers_scene_context_ui(self) -> None:
        if not hasattr(self, "markers_scene_context_label"):
            return
        if self.current_scene:
            sid = str(self.current_scene.get("id", "")).strip()
            title = str(self.current_scene.get("title") or "").strip() or "(untitled)"
            self.markers_scene_context_label.configure(text=self.tr("tags_active_scene").format(id=sid, title=title))
            try:
                self.markers_no_scene_hint.grid_remove()
            except tk.TclError:
                pass
        else:
            self.markers_scene_context_label.configure(text="")
            try:
                self.markers_no_scene_hint.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 6))
            except tk.TclError:
                pass
            self._refresh_markers_count_label(0)

    def _init_markers_tab_after_build(self) -> None:
        self._markers_mark_clean_snapshot()
        self._refresh_markers_scene_context_ui()
        self._refresh_markers_dirty_ui()
        self._wire_marker_form_dirty_tracking()
        self.after(0, self._wire_marker_list_interactions)

    def _wire_marker_form_dirty_tracking(self) -> None:
        if getattr(self, "_markers_dirty_wired", False):
            return
        for wn in ("marker_title_entry", "marker_start_entry", "marker_end_entry"):
            w = getattr(self, wn, None)
            if w is not None:
                w.bind("<KeyRelease>", lambda _e, app=self: app._refresh_markers_dirty_ui(), add="+")
        if hasattr(self, "marker_tag_combo"):
            self.marker_tag_combo.configure(command=self._on_marker_tag_combo_user_pick)
        inner = getattr(self.marker_tag_combo, "_entry", None)
        if inner is not None:
            inner.bind("<KeyRelease>", lambda _e, app=self: app._refresh_markers_dirty_ui(), add="+")
        self._markers_dirty_wired = True

    def _on_marker_tag_combo_user_pick(self, _choice: str = "") -> None:
        self._refresh_markers_dirty_ui()

    def open_scene_in_markers_tab(self, scene_id: str) -> None:
        sid = (scene_id or "").strip()
        if not sid:
            return
        if not self._maybe_confirm_scene_editor_discard(sid):
            return
        try:
            self.scene_id_entry.delete(0, "end")
            self.scene_id_entry.insert(0, sid)
        except tk.TclError:
            return
        self.load_scene_by_id()
        self._set_nav("markers")

    def _wire_tags_editor(self) -> None:
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        inner = self._tags_text_inner()
        if inner is None:
            return
        inner.bind("<ButtonRelease-1>", self.on_tags_text_click)
        inner.bind("<Double-Button-1>", self._on_tags_text_double)
        inner.bind("<Button-3>", self._on_tags_text_context_menu)
        inner.bind("<KeyRelease>", lambda _e: self._refresh_tags_dirty_ui())
        inner.bind("<Escape>", self._on_tags_text_escape)

    def _on_scene_tag_add_combo_return(self, _event: Any) -> str:
        self.add_scene_tag_to_editor()
        return "break"

    def _on_new_global_tag_return(self, _event: Any) -> str:
        self.create_global_tag()
        return "break"

    def _on_ctrl_s_save_tags(self, _event: Any) -> Optional[str]:
        if getattr(self, "_active_nav", "") != "tags":
            return None
        self.save_scene_tags()
        return "break"

    def _on_tags_text_escape(self, _event: Any) -> str:
        if not self._is_tags_dirty():
            return "break"
        if not messagebox.askyesno(self.tr("tags_revert_title"), self.tr("tags_revert_body")):
            return "break"
        inner = self._tags_text_inner()
        if inner is None:
            return "break"
        inner.delete("1.0", "end")
        snap = self._tags_editor_snapshot or ""
        if snap:
            inner.insert("1.0", snap)
        self._refresh_scene_tag_remove_combo()
        self._refresh_tags_dirty_ui()
        try:
            self.tags_status.configure(text=self.tr("tags_reverted"))
        except tk.TclError:
            pass
        return "break"

    def _on_tags_text_double(self, event: tk.Event) -> str:
        w = getattr(event, "widget", None)
        if w is None or w is not self._tags_text_inner():
            return "break"
        try:
            index = w.index(f"@{event.x},{event.y}")
            line_no = int(str(index).split(".", 1)[0])
            line_text = w.get(f"{line_no}.0", f"{line_no}.end").strip()
        except Exception:
            return "break"
        if line_text:
            self._clipboard_set(line_text)
        return "break"

    def _on_tags_text_context_menu(self, event: tk.Event) -> str:
        inner = self._tags_text_inner()
        if inner is None or getattr(event, "widget", None) is not inner:
            return "break"
        try:
            index = inner.index(f"@{event.x},{event.y}")
            line_no = int(str(index).split(".", 1)[0])
            line_text = inner.get(f"{line_no}.0", f"{line_no}.end").strip()
        except Exception:
            return "break"
        if not line_text:
            return "break"
        tag = line_text
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label=self.tr("context_copy_tag_name"), command=lambda t=tag: self._clipboard_set(t))
        menu.add_command(
            label=self.tr("context_tags_use_for_remove"), command=lambda t=tag: self._tags_ctx_set_remove(t)
        )
        menu.add_command(
            label=self.tr("context_tags_remove_line"), command=lambda t=tag, ln=line_no: self._tags_ctx_remove_line(ln, t)
        )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass
        return "break"

    def _tags_ctx_set_remove(self, tag_name: str) -> None:
        name = (tag_name or "").strip()
        if not name or not hasattr(self, "scene_tag_remove_combo"):
            return
        try:
            self.scene_tag_remove_combo.set(name)
        except tk.TclError:
            pass

    def _tags_ctx_remove_line(self, line_no: int, tag_name: str) -> None:
        name = (tag_name or "").strip()
        if not name:
            return
        raw = self.tags_text.get("1.0", "end").splitlines()
        remaining: List[str] = []
        for i, line in enumerate(raw, start=1):
            s = line.strip()
            if not s:
                continue
            if i == line_no and s == name:
                continue
            if s not in remaining:
                remaining.append(s)
        self.tags_text.delete("1.0", "end")
        if remaining:
            self.tags_text.insert("1.0", "\n".join(remaining))
        self._refresh_scene_tag_remove_combo(sorted(remaining, key=str.lower))
        self._refresh_tags_dirty_ui()
        try:
            self.tags_status.configure(text=f"Removed from editor: {name}")
        except tk.TclError:
            pass

    def _maybe_confirm_scene_editor_discard(self, new_scene_id: str) -> bool:
        """Return True to proceed loading scene, False to cancel (tags and/or marker form)."""
        tags_dirty = self._is_tags_dirty()
        markers_dirty = self._is_markers_dirty() if hasattr(self, "marker_title_entry") else False
        if not tags_dirty and not markers_dirty:
            return True
        prior_id = str(self.current_scene.get("id", "")).strip() if self.current_scene else ""
        new_id = (new_scene_id or "").strip()
        same_scene = bool(prior_id and new_id and prior_id == new_id)
        if same_scene:
            if tags_dirty and markers_dirty:
                body = self.tr("editors_discard_reload_both")
            elif tags_dirty:
                body = self.tr("tags_discard_reload_body")
            else:
                body = self.tr("markers_discard_reload_body")
        else:
            if tags_dirty and markers_dirty:
                body = self.tr("editors_discard_switch_both")
            elif tags_dirty:
                body = self.tr("tags_discard_switch_body")
            else:
                body = self.tr("markers_discard_switch_body")
        title = (
            self.tr("tags_discard_title")
            if tags_dirty and not markers_dirty
            else self.tr("scene_editor_discard_title")
        )
        if messagebox.askyesno(title, body):
            return True
        if prior_id:
            try:
                self.scene_id_entry.delete(0, "end")
                self.scene_id_entry.insert(0, prior_id)
            except tk.TclError:
                pass
        return False

    def _refresh_tags_master_list(self) -> None:
        try:
            self.tag_name_to_id = self.client.list_tags_with_ids()
        except Exception as exc:
            self.marker_status.configure(text=f"Tag list error: {exc}")
            return
        values = [""] + sorted(self.tag_name_to_id.keys(), key=str.lower)
        self._update_combo_filter_values(self.marker_tag_combo, values)
        if hasattr(self, "delete_global_tag_combo"):
            self.delete_global_tag_combo.configure(values=values)
        if hasattr(self, "scene_tag_add_combo"):
            self.scene_tag_add_combo.configure(values=values)
        self._refresh_batch_remove_tag_combo_scope()
        self._update_combo_filter_values(self.batch_add_tag_combo, values)
        if hasattr(self, "replace_tag_old_combo"):
            self.replace_tag_old_combo.configure(values=values)
            self.replace_tag_old_combo.set(self.tr("replace_tag_old_ph"))
        if hasattr(self, "replace_tag_new_combo"):
            self.replace_tag_new_combo.configure(values=values)
            self.replace_tag_new_combo.set(self.tr("replace_tag_new_ph"))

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
        if len(scenes) == 0:
            self.scene_empty_hint.configure(text=self.tr("scene_search_empty"))
        else:
            self.scene_empty_hint.configure(text="")
        self.scene_list_text.delete("1.0", "end")
        for idx, scene in enumerate(scenes, start=1):
            display_title = self._scene_display_title(scene)
            line = f"{idx:03d} | id={scene.scene_id} | {display_title}\n"
            self.scene_list_text.insert("end", line)
            self.scene_line_to_id[idx] = scene.scene_id
        self._apply_scene_list_selection_style()
        self._refresh_scene_selection_filename_field(None)
        try:
            self._save_config(notify=False)
        except Exception:
            pass
        self.after(10, lambda: self.scene_id_entry.focus_set())

    def _on_scene_search_return(self, _event: Any = None) -> str:
        self.search_scenes()
        return "break"

    def _nav_scene_list_line(self, delta: int) -> None:
        if not self.scene_line_to_id:
            return
        lines = sorted(self.scene_line_to_id.keys())
        if not lines:
            return
        lo, hi = lines[0], lines[-1]
        cur = self._scene_list_selected_line
        if cur is None:
            cur = lo if delta > 0 else hi
        else:
            cur = int(cur) + int(delta)
        cur = max(lo, min(hi, cur))
        sid = self.scene_line_to_id.get(cur, "")
        if not sid:
            return
        self._scene_list_selected_line = cur
        self._set_scene_list_selection_line(cur)
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, sid)

    def _on_scene_list_key_press(self, event: tk.Event) -> Optional[str]:
        if event.keysym in ("Up", "Down"):
            self._nav_scene_list_line(-1 if event.keysym == "Up" else 1)
            return "break"
        if event.keysym in ("Return", "KP_Enter"):
            self.load_scene_by_id()
            return "break"
        if event.keysym in ("Tab", "ISO_Left_Tab", "Escape"):
            return None
        state = int(getattr(event, "state", 0) or 0)
        ctrl = (state & 0x0004) != 0
        if ctrl and event.keysym and str(event.keysym).lower() in ("c", "a", "insert"):
            return None
        return "break"

    def on_scene_list_release(self, event: tk.Event) -> Optional[str]:
        inner = self._scene_list_inner()
        if inner is None or getattr(event, "widget", None) is not inner:
            return None
        try:
            index = inner.index(f"@{event.x},{event.y}")
            line = int(str(index).split(".", 1)[0])
        except Exception:
            return None
        scene_id = self.scene_line_to_id.get(line, "")
        if not scene_id:
            self._clear_scene_list_selection()
            return "break"
        self._scene_list_selected_line = line
        self._set_scene_list_selection_line(line)
        shift = (getattr(event, "state", 0) & 0x0001) != 0
        if not shift:
            self.scene_id_entry.delete(0, "end")
            self.scene_id_entry.insert(0, scene_id)
        try:
            inner.focus_set()
        except tk.TclError:
            pass
        return "break"

    def on_scene_list_double(self, event: tk.Event) -> Optional[str]:
        inner = self._scene_list_inner()
        if inner is None or getattr(event, "widget", None) is not inner:
            return None
        try:
            index = inner.index(f"@{event.x},{event.y}")
            line = int(str(index).split(".", 1)[0])
        except Exception:
            return None
        scene_id = self.scene_line_to_id.get(line, "")
        if not scene_id:
            return "break"
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, scene_id)
        self._scene_list_selected_line = line
        self._set_scene_list_selection_line(line)
        self.load_scene_by_id()
        return "break"

    def _refresh_scene_loaded_indicator(self) -> None:
        if not hasattr(self, "scene_loaded_badge") or not hasattr(self, "scene_meta_label"):
            return
        p = self._pal
        try:
            self.scene_loaded_badge.configure(text_color=p["cyan"])
        except tk.TclError:
            return
        sid = self.scene_id_entry.get().strip() if hasattr(self, "scene_id_entry") else ""
        cur = self.current_scene
        if cur and sid and str(cur.get("id", "")) == sid:
            self.scene_loaded_badge.configure(text=self.tr("scene_loaded_badge"))
            self.scene_loaded_badge.grid(row=0, column=0, sticky="w", padx=(0, 8))
        else:
            self.scene_loaded_badge.grid_remove()

    def _clipboard_set(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        try:
            self.status_var.set(self.tr("scenes_copied"))
        except tk.TclError:
            pass

    def _copy_scene_id_menu(self, scene_id: str) -> None:
        sid = (scene_id or "").strip()
        if sid:
            self._clipboard_set(sid)

    def _copy_scene_path_menu(self, path: str) -> None:
        raw = (path or "").strip()
        if not raw:
            messagebox.showwarning(self.tr("ctx_no_path_title"), self.tr("ctx_copy_path_empty"))
            return
        mapped = self.apply_marker_player_path_map(raw)
        self._clipboard_set(mapped)

    def _refresh_scene_selection_filename_field(self, line: Optional[int]) -> None:
        if not hasattr(self, "scene_selected_file_entry"):
            return
        text = ""
        if line is not None and line >= 1:
            rows = getattr(self, "scene_rows", None) or []
            if line <= len(rows):
                raw = (rows[line - 1].path or "").strip()
                if raw:
                    mapped = self.apply_marker_player_path_map(raw)
                    try:
                        text = PurePath(mapped).name
                    except Exception:
                        text = ""
        try:
            self.scene_selected_file_entry.delete(0, "end")
            if text:
                self.scene_selected_file_entry.insert(0, text)
        except tk.TclError:
            pass

    def _copy_scene_selected_filename_clipboard(self) -> None:
        if not hasattr(self, "scene_selected_file_entry"):
            return
        try:
            fn = self.scene_selected_file_entry.get().strip()
        except tk.TclError:
            return
        if not fn:
            messagebox.showwarning(self.tr("ctx_no_path_title"), self.tr("ctx_copy_path_empty"))
            return
        self._clipboard_set(fn)

    def _copy_scene_filename_menu(self, path: str) -> None:
        raw = (path or "").strip()
        if not raw:
            messagebox.showwarning(self.tr("ctx_no_path_title"), self.tr("ctx_copy_path_empty"))
            return
        mapped = self.apply_marker_player_path_map(raw)
        try:
            base = PurePath(mapped).name
        except Exception:
            base = ""
        if not base:
            messagebox.showwarning(self.tr("ctx_no_path_title"), self.tr("ctx_copy_path_empty"))
            return
        self._clipboard_set(base)

    def _copy_stash_scene_url_menu(self, scene_id: str) -> None:
        sid = (scene_id or "").strip()
        if not sid:
            return
        url = stash_scene_browser_url(self._endpoint_var.get(), sid)
        if not url:
            self._set_top_banner(self.tr("top_err_url"))
            messagebox.showwarning("URL missing", self.tr("stash_url_missing"))
            return
        self._clipboard_set(url)

    def apply_marker_player_path_map(self, path: str) -> str:
        """If settings define a Stash-side prefix (e.g. /data/) and a local root, rewrite the path for OpenCV on this machine."""
        raw = (path or "").strip()
        if not raw:
            return raw
        mp = getattr(self, "config_marker_player", None) or {}
        pre = str(mp.get("path_prefix_remote", "") or "").strip()
        loc = str(mp.get("path_prefix_local", "") or "").strip()
        if not pre or not loc:
            return raw
        if not raw.startswith(pre):
            return raw
        suffix = raw[len(pre) :].lstrip("/")
        loc_base = loc.rstrip("/\\")
        if not suffix:
            return str(os.path.normpath(loc_base))
        if os.name == "nt":
            suffix = suffix.replace("/", "\\")
        return str(os.path.normpath(os.path.join(loc_base, suffix)))

    def load_scene_from_clipboard(self) -> None:
        try:
            raw = self.clipboard_get()
        except tk.TclError:
            messagebox.showwarning(self.tr("clipboard_empty_title"), self.tr("clipboard_empty_body"))
            return
        sid = extract_stash_scene_id_from_clipboard(raw)
        if not sid:
            messagebox.showwarning(self.tr("clipboard_invalid_title"), self.tr("clipboard_invalid_body"))
            return
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, sid)
        self.load_scene_by_id()

    def _markers_nav_adjacent_scene(self, delta: int) -> None:
        cs = getattr(self, "current_scene", None) or {}
        cur = str(cs.get("id", "") or "").strip()
        if not cur:
            messagebox.showinfo(self.tr("markers_nav_title"), self.tr("markers_nav_no_scene"))
            return
        rows = getattr(self, "scene_rows", None) or []
        if not rows:
            messagebox.showinfo(self.tr("markers_nav_title"), self.tr("markers_nav_empty_list"))
            return
        ids = [str(r.scene_id).strip() for r in rows]
        try:
            idx = ids.index(cur)
        except ValueError:
            messagebox.showinfo(self.tr("markers_nav_title"), self.tr("markers_nav_not_in_list"))
            return
        j = idx + int(delta)
        if j < 0 or j >= len(ids):
            messagebox.showinfo(self.tr("markers_nav_title"), self.tr("markers_nav_end"))
            return
        sid = ids[j]
        self.scene_id_entry.delete(0, "end")
        self.scene_id_entry.insert(0, sid)
        self.load_scene_by_id()

    def load_scene_by_id(self, skip_editor_discard_check: bool = False, from_marker_player: bool = False) -> None:
        scene_id = self.scene_id_entry.get().strip()
        if not scene_id:
            messagebox.showwarning("Scene ID missing", "Please enter a scene ID.")
            return
        if not skip_editor_discard_check and not self._maybe_confirm_scene_editor_discard(scene_id):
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
            if hasattr(self, "tags_status"):
                self.tags_status.configure(text="Scene loaded. Tags can be edited.")
            self.marker_status.configure(text="Scene loaded. Markers can be edited.")
            if hasattr(self, "tags_text"):
                self.load_tags_from_scene(skip_dirty_check=True)
            self.load_markers_from_scene(skip_dirty_check=True)
            if not from_marker_player:
                self._sync_marker_player_from_editor_scene()
        except Exception as exc:
            messagebox.showerror("Load failed", str(exc))
        finally:
            self._refresh_scene_loaded_indicator()
            self._refresh_tags_scene_context_ui()
            self._refresh_markers_scene_context_ui()

    def _wire_scene_match_list(self) -> None:
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        self._configure_scene_list_pointer_cursor()
        inner = self._scene_list_inner()
        if inner is not None:
            inner.bind("<Button-3>", self.on_scene_list_context_menu)
            inner.bind("<ButtonRelease-1>", self.on_scene_list_release)
            inner.bind("<Double-Button-1>", self.on_scene_list_double)
            inner.bind("<KeyPress>", self._on_scene_list_key_press)
            inner.bind("<<Paste>>", lambda _e: "break")

    def _wire_marker_list_interactions(self, attempt: int = 0) -> None:
        if getattr(self, "_marker_list_kb_wired", False):
            return
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        inner = self._marker_list_inner()
        if inner is None:
            if attempt < 25:
                self.after(50, lambda n=attempt + 1: self._wire_marker_list_interactions(n))
            return
        inner.bind("<ButtonRelease-1>", self.on_marker_list_click)
        inner.bind("<Double-Button-1>", self.on_marker_list_double)
        inner.bind("<KeyPress>", self._on_marker_list_key_press)
        inner.bind("<<Paste>>", lambda _e: "break")
        inner.bind("<<Cut>>", lambda _e: "break")
        self._marker_list_kb_wired = True
        self._configure_scene_list_pointer_cursor()

    def _marker_list_marker_lines_in_selection(self, inner: tk.Text) -> List[int]:
        try:
            if not inner.tag_ranges(tk.SEL):
                return []
            a = inner.index(tk.SEL_FIRST)
            b = inner.index(tk.SEL_LAST)
        except tk.TclError:
            return []
        la = int(str(a).split(".", 1)[0])
        lb = int(str(b).split(".", 1)[0])
        if la > lb:
            la, lb = lb, la
        mto = getattr(self, "marker_line_to_option", None) or {}
        return [ln for ln in range(la, lb + 1) if mto.get(ln)]

    def _marker_ids_from_line_numbers(self, line_nos: List[int]) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()
        mto = getattr(self, "marker_line_to_option", None) or {}
        moti = getattr(self, "marker_option_to_id", None) or {}
        for ln in line_nos:
            opt = mto.get(ln)
            if not opt:
                continue
            mid = str(moti.get(opt, "")).strip()
            if mid and mid not in seen:
                seen.add(mid)
                out.append(mid)
        return out

    def _marker_ids_from_list_selection(self, inner: tk.Text) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()
        moti = getattr(self, "marker_option_to_id", None) or {}
        mto = getattr(self, "marker_line_to_option", None) or {}
        for ln in self._marker_list_marker_lines_in_selection(inner):
            opt = mto.get(ln)
            if not opt:
                continue
            mid = str(moti.get(opt, "")).strip()
            if mid and mid not in seen:
                seen.add(mid)
                out.append(mid)
        return out

    def _marker_ids_targeted_for_delete(self) -> List[str]:
        bulk = getattr(self, "_marker_list_bulk_delete_ids", None) or []
        if bulk:
            return list(bulk)
        inner = self._marker_list_inner()
        if inner is not None:
            try:
                ids = self._marker_ids_from_list_selection(inner)
            except tk.TclError:
                ids = []
            if ids:
                return ids
        ln = getattr(self, "_marker_list_selected_line", None)
        mto = getattr(self, "marker_line_to_option", None) or {}
        moti = getattr(self, "marker_option_to_id", None) or {}
        if ln is not None:
            opt = mto.get(ln)
            if opt:
                mid = str(moti.get(opt, "")).strip()
                if mid:
                    return [mid]
        eid = self.marker_editor_selected_marker_id()
        if eid:
            return [eid]
        return []

    def _on_marker_list_key_press(self, event: tk.Event) -> Optional[str]:
        if event.keysym in ("Delete", "KP_Delete", "BackSpace"):
            self.delete_selected_marker()
            return "break"
        if event.keysym in ("Up", "Down", "Left", "Right", "Home", "End", "Next", "Prior"):
            return None
        if event.keysym in ("Tab", "ISO_Left_Tab", "Escape"):
            return None
        state = int(getattr(event, "state", 0) or 0)
        ctrl = (state & 0x0004) != 0
        if ctrl and event.keysym and str(event.keysym).lower() in ("c", "a", "insert"):
            return None
        return "break"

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
            label=self.tr("batch_ctx_open_player"),
            command=lambda s=sid: self._cleanup_open_in_player(s),
        )
        menu.add_command(
            label=self.tr("context_open_explorer"),
            command=lambda pt=pth: self._open_folder_in_explorer(pt),
        )
        menu.add_command(
            label=self.tr("context_open_markers_tab"),
            command=lambda s=sid: self.open_scene_in_markers_tab(s),
        )
        menu.add_separator()
        menu.add_command(label=self.tr("context_copy_sid"), command=lambda s=sid: self._copy_scene_id_menu(s))
        menu.add_command(label=self.tr("context_copy_path"), command=lambda pt=pth: self._copy_scene_path_menu(pt))
        menu.add_command(label=self.tr("context_copy_filename"), command=lambda pt=pth: self._copy_scene_filename_menu(pt))
        menu.add_command(
            label=self.tr("context_copy_stash_url"), command=lambda s=sid: self._copy_stash_scene_url_menu(s)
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
        mapped = self.apply_marker_player_path_map(raw)
        try:
            p = Path(mapped)
            folder = str(p) if p.is_dir() else str(p.parent)
        except Exception:
            folder = str(PurePath(mapped).parent)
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
        url = stash_scene_browser_url(self._endpoint_var.get(), sid)
        if not url:
            self._set_top_banner(self.tr("top_err_url"))
            messagebox.showwarning("URL missing", self.tr("stash_url_missing"))
            return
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

    def load_tags_from_scene(self, skip_dirty_check: bool = False) -> None:
        if not hasattr(self, "tags_text"):
            return
        scene_id = self._require_scene()
        if not scene_id:
            return
        if not skip_dirty_check and self._is_tags_dirty():
            if not messagebox.askyesno(self.tr("tags_discard_title"), self.tr("tags_discard_loadfrom_body")):
                return
        tags = self.current_scene.get("tags") or []
        names = [str(t.get("name", "")).strip() for t in tags if isinstance(t, dict)]
        names = sorted([n for n in names if n], key=str.lower)
        self.tags_text.delete("1.0", "end")
        if names:
            self.tags_text.insert("1.0", "\n".join(names))
        if hasattr(self, "tags_status"):
            self.tags_status.configure(text=f"{len(names)} tags loaded")
        self._refresh_scene_tag_remove_combo(names)
        self._tags_mark_clean_snapshot()
        self._refresh_tags_dirty_ui()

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
            self._tags_mark_clean_snapshot()
            self.reload_current_scene()
            self.after(10, lambda: self.tags_text.focus_set() if hasattr(self, "tags_text") else None)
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
        w = getattr(event, "widget", None)
        if w is None:
            w = self._tags_text_inner()
        if w is None:
            return
        try:
            index = w.index(f"@{event.x},{event.y}")
            line_no = int(str(index).split(".", 1)[0])
            line_text = w.get(f"{line_no}.0", f"{line_no}.end").strip()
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
        self._refresh_tags_dirty_ui()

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
        self._refresh_tags_dirty_ui()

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

    def replace_global_tag_on_all_scenes(self) -> None:
        if not self._is_write_enabled():
            return
        try:
            self.tag_name_to_id = self.client.list_tags_with_ids()
        except Exception as exc:
            messagebox.showerror(self.tr("replace_tag_bad_title"), str(exc))
            return
        old_ph = self.tr("replace_tag_old_ph")
        new_ph = self.tr("replace_tag_new_ph")
        old_name = self.replace_tag_old_combo.get().strip()
        if not old_name or old_name == old_ph:
            messagebox.showwarning(self.tr("replace_tag_bad_title"), self.tr("replace_tag_bad_old"))
            return
        new_name = self.replace_tag_new_combo.get().strip()
        if not new_name or new_name == new_ph:
            messagebox.showwarning(self.tr("replace_tag_bad_title"), self.tr("replace_tag_bad_new"))
            return
        if old_name.lower() == new_name.lower():
            messagebox.showwarning(self.tr("replace_tag_bad_title"), self.tr("replace_tag_same"))
            return
        if old_name not in self.tag_name_to_id:
            messagebox.showwarning(self.tr("replace_tag_bad_title"), self.tr("replace_tag_bad_old"))
            return
        canonical_new: Optional[str] = None
        for k in self.tag_name_to_id:
            if k.lower() == new_name.lower():
                canonical_new = k
                break
        if canonical_new is None:
            if not messagebox.askyesno(
                self.tr("marker_tag_missing_title"),
                self.tr("marker_tag_missing_body").format(name=new_name),
            ):
                return
            try:
                self.client.create_tag(new_name)
                self.tag_name_to_id = self.client.list_tags_with_ids()
            except Exception as exc:
                messagebox.showerror(self.tr("replace_tag_bad_title"), str(exc))
                return
            for k in self.tag_name_to_id:
                if k.lower() == new_name.lower():
                    canonical_new = k
                    break
            if canonical_new is None:
                messagebox.showerror(self.tr("replace_tag_bad_title"), self.tr("replace_tag_bad_new"))
                return
        new_name = canonical_new
        if old_name.lower() == new_name.lower():
            messagebox.showwarning(self.tr("replace_tag_bad_title"), self.tr("replace_tag_same"))
            return

        try:
            scenes = self.client.list_scenes_with_tags()
        except Exception as exc:
            messagebox.showerror(self.tr("replace_tag_bad_title"), str(exc))
            return

        old_lc = old_name.lower()
        updates: List[tuple[str, List[str]]] = []
        for scene in scenes:
            names = self._normalize_scene_tag_names(scene.get("tags"))
            if not any(n.lower() == old_lc for n in names):
                continue
            new_names = [n for n in names if n.lower() != old_lc]
            if not any(n.lower() == new_name.lower() for n in new_names):
                new_names.append(new_name)
            new_names = sorted(set(new_names), key=str.lower)
            missing = [n for n in new_names if n not in self.tag_name_to_id]
            if missing:
                continue
            tag_ids = [self.tag_name_to_id[n] for n in new_names]
            sid = str(scene.get("id", "")).strip()
            if sid:
                updates.append((sid, tag_ids))

        if not updates:
            messagebox.showinfo(self.tr("replace_tag_done_title"), self.tr("replace_tag_none"))
            return
        if not messagebox.askyesno(
            self.tr("replace_tag_bad_title"),
            self.tr("replace_tag_confirm").format(n=len(updates), old=old_name, new=new_name),
        ):
            return

        ok = 0
        for sid, tids in updates:
            try:
                self.client.scene_update(sid, tids)
                ok += 1
            except Exception:
                pass

        self._refresh_tags_master_list()
        cur = str(self.current_scene.get("id", "")) if self.current_scene else ""
        if cur and any(sid == cur for sid, _ in updates):
            self._tags_mark_clean_snapshot()
            self.reload_current_scene()
        try:
            self.tags_status.configure(text=self.tr("replace_tag_done").format(n=ok))
        except tk.TclError:
            pass
        messagebox.showinfo(self.tr("replace_tag_done_title"), self.tr("replace_tag_done").format(n=ok))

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

    def switch_editor_scene_from_player(self, scene_id: str) -> bool:
        """Load scene_id into the main editor so markers/tags match the player. False if user cancelled discard."""
        sid = (scene_id or "").strip()
        if not sid:
            return False
        cur = str(self.current_scene.get("id", "")).strip() if self.current_scene else ""
        if sid == cur:
            return True
        if not self._maybe_confirm_scene_editor_discard(sid):
            return False
        try:
            self.scene_id_entry.delete(0, "end")
            self.scene_id_entry.insert(0, sid)
        except tk.TclError:
            return False
        self.load_scene_by_id(skip_editor_discard_check=True, from_marker_player=True)
        now = str(self.current_scene.get("id", "")).strip() if self.current_scene else ""
        return now == sid

    def _marker_id_for_combo_selection(self, raw: str) -> Optional[str]:
        if not hasattr(self, "marker_option_to_id"):
            return None
        sel = (raw or "").strip()
        ph = self.tr("select_marker")
        if not sel or sel == ph:
            return None
        mid = self.marker_option_to_id.get(raw) or self.marker_option_to_id.get(sel)
        if mid:
            s = str(mid).strip()
            return s if s else None
        for k, v in self.marker_option_to_id.items():
            if k.strip() == sel:
                s = str(v).strip() if v else ""
                return s if s else None
        return None

    def marker_editor_selected_marker_id(self) -> Optional[str]:
        mid = getattr(self, "_marker_editor_target_id", None)
        if not mid:
            return None
        s = str(mid).strip()
        return s if s else None

    def marker_form_start_seconds_safe(self) -> float:
        if not hasattr(self, "marker_start_entry"):
            return 0.0
        try:
            return mmss_to_seconds(self.marker_start_entry.get().strip())
        except Exception:
            return 0.0

    def open_marker_preview_player(self) -> None:
        try:
            import cv2  # noqa: F401
        except ImportError:
            messagebox.showerror(
                self.tr("marker_player_missing_deps_title"), self.tr("marker_player_missing_deps_short")
            )
            return
        win = getattr(self, "_marker_player_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.destroy()
            except Exception:
                pass
        try:
            if hasattr(self, "new_marker_form"):
                self.new_marker_form()
        except Exception:
            pass
        from marker_preview_player import MarkerPreviewPlayer

        self._marker_player_win = MarkerPreviewPlayer(self, self.tr)

    def prompt_marker_primary_tag_after_player(self) -> bool:
        """Modal: search primary tag, click = set + auto-save. Returns False if user skipped."""
        try:
            self.tag_name_to_id = self.client.list_tags_with_ids()
        except Exception as exc:
            messagebox.showerror("Stash", str(exc), parent=self)
            return False

        all_names = sorted(self.tag_name_to_id.keys(), key=str.lower)
        MAX_VISIBLE = 150

        dlg = ctk.CTkToplevel(self)
        dlg.title(self.tr("marker_player_primary_title"))
        dlg.transient(self)
        dlg.grab_set()
        dlg.lift()

        ctk.CTkLabel(dlg, text=self.tr("marker_player_primary_body"), wraplength=480, justify="left").pack(
            padx=16, pady=(12, 6), anchor="w"
        )

        filter_entry = ctk.CTkEntry(dlg, placeholder_text=self.tr("marker_player_tag_search_ph"), width=480)
        filter_entry.pack(padx=16, pady=(4, 6))

        scroll = ctk.CTkScrollableFrame(dlg, height=240, width=500)
        scroll.pack(padx=16, pady=(0, 6), fill="both", expand=True)

        trunc_label = ctk.CTkLabel(dlg, text="", font=FONT_HINT, text_color=("gray35", "gray60"))
        trunc_label.pack(padx=16, pady=(0, 4), anchor="w")

        new_row = ctk.CTkFrame(dlg, fg_color="transparent")
        new_row.pack(fill="x", padx=16, pady=(4, 8))
        new_row.grid_columnconfigure(0, weight=1)
        new_tag_entry = ctk.CTkEntry(new_row, placeholder_text=self.tr("marker_player_primary_or_new_ph"))
        new_tag_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        outcome: Dict[str, bool] = {"ok": False}

        def _filtered_names(prefix: str) -> List[str]:
            p = prefix.strip().lower()
            if not p:
                return all_names
            return [n for n in all_names if n.lower().startswith(p)]

        def _apply_tag_and_autosave(tag_name: str) -> None:
            tag_name = tag_name.strip()
            if not tag_name:
                messagebox.showwarning(
                    self.tr("marker_player_primary_title"),
                    self.tr("marker_player_primary_empty"),
                    parent=dlg,
                )
                return
            self._update_combo_filter_values(self.marker_tag_combo, [""] + sorted(self.tag_name_to_id.keys(), key=str.lower))
            self.combo_set_with_placeholder(self.marker_tag_combo, tag_name)
            outcome["ok"] = True
            try:
                dlg.grab_release()
            except Exception:
                pass
            dlg.destroy()
            if self._is_write_enabled():
                self.save_marker()
            else:
                messagebox.showwarning(
                    self.tr("marker_player_autosave_blocked_title"),
                    self.tr("marker_player_autosave_blocked_body"),
                    parent=self,
                )

        def rebuild_list(*_a: Any) -> None:
            for w in scroll.winfo_children():
                w.destroy()
            prefix = filter_entry.get()
            matches = _filtered_names(prefix)
            extra = 0
            if len(matches) > MAX_VISIBLE:
                extra = len(matches) - MAX_VISIBLE
                matches = matches[:MAX_VISIBLE]
            trunc_label.configure(
                text=self.tr("marker_player_list_truncated").format(n=extra) if extra else ""
            )
            if not matches:
                ctk.CTkLabel(
                    scroll,
                    text="—",
                    font=FONT_UI_SM,
                    text_color=("gray45", "gray55"),
                ).pack(anchor="w", padx=4, pady=4)
                return
            for tag in matches:
                ctk.CTkButton(
                    scroll,
                    text=tag,
                    anchor="w",
                    height=32,
                    command=lambda t=tag: _apply_tag_and_autosave(t),
                ).pack(fill="x", padx=2, pady=2)

        def on_new_tag_commit(_e: Any = None) -> None:
            t = new_tag_entry.get().strip()
            if not t:
                messagebox.showwarning(
                    self.tr("marker_player_primary_title"),
                    self.tr("marker_player_primary_empty"),
                    parent=dlg,
                )
                return
            _apply_tag_and_autosave(t)

        def on_later() -> None:
            outcome["ok"] = False
            try:
                dlg.grab_release()
            except Exception:
                pass
            dlg.destroy()

        ctk.CTkButton(
            new_row,
            text=self.tr("marker_player_new_tag_btn"),
            width=200,
            command=on_new_tag_commit,
        ).grid(row=0, column=1, sticky="e")

        new_tag_entry.bind("<Return>", on_new_tag_commit)
        filter_entry.bind("<KeyRelease>", rebuild_list)

        bf = ctk.CTkFrame(dlg, fg_color="transparent")
        bf.pack(pady=(4, 12))
        ctk.CTkButton(bf, text=self.tr("marker_player_primary_later"), width=160, fg_color="gray40", command=on_later).pack(
            side="left", padx=8
        )

        def _focus_search() -> None:
            """Nach Zentrieren/Grab: Fokus ins Suchfeld (Windows setzt sonst oft den Dialog selbst)."""
            try:
                filter_entry.focus_force()
            except Exception:
                filter_entry.focus_set()
            try:
                inner = getattr(filter_entry, "_entry", None)
                if inner is not None:
                    inner.icursor(len(filter_entry.get()))
            except Exception:
                pass

        def _center_on_main() -> None:
            try:
                dlg.update_idletasks()
                dw = max(520, min(640, dlg.winfo_reqwidth()))
                dh = max(420, min(720, dlg.winfo_reqheight()))
                px, py = self.winfo_rootx(), self.winfo_rooty()
                pw, ph = self.winfo_width(), self.winfo_height()
                x = int(px + (pw - dw) / 2)
                y = int(py + (ph - dh) / 2)
                dlg.geometry(f"{dw}x{dh}+{x}+{y}")
            except Exception:
                dlg.geometry("560x480")
            dlg.after(10, _focus_search)

        rebuild_list()

        def _open_sequence() -> None:
            _center_on_main()
            dlg.after(60, _focus_search)
            dlg.after(200, _focus_search)

        self.after(20, _open_sequence)

        dlg.wait_window()
        self._refresh_markers_dirty_ui()
        return bool(outcome["ok"])

    def load_markers_from_scene(self, skip_dirty_check: bool = False) -> None:
        scene_id = self._require_scene()
        if not scene_id:
            return
        if not skip_dirty_check and self._is_markers_dirty():
            if not messagebox.askyesno(
                self.tr("scene_editor_discard_title"),
                self.tr("markers_discard_loadfrom_body"),
            ):
                return
        markers = self.current_scene.get("scene_markers") or []

        options: List[str] = []
        self._marker_list_last_clicked_option = None
        self._marker_list_bulk_delete_ids = None
        self.marker_option_to_id = {}
        for idx, marker in enumerate(markers, start=1):
            marker_id = str(marker.get("id", ""))
            title = str(marker.get("title") or "")
            sec = seconds_to_mmss(marker.get("seconds", 0))
            end_sec = seconds_to_mmss(marker.get("end_seconds", marker.get("seconds", 0)))
            option = f"{idx:03d} | {title} | {sec}->{end_sec} | id={marker_id}"
            options.append(option)
            self.marker_option_to_id[option] = marker_id

        ph = self.tr("select_marker")
        # Keep placeholder in the list so the user can clear the marker selection after picking one.
        display_values = [ph] + options if options else [ph]
        self.marker_selector.configure(values=display_values)
        # Do not auto-select the first marker: that blocks "new marker" + Player I/O on an empty selection
        # and overrides an intentional "Marker auswählen" state after reload.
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
        self.marker_list_text.configure(state="normal")
        self._configure_scene_list_pointer_cursor()
        self.marker_status.configure(text=f"{len(markers)} markers loaded")
        self._refresh_markers_count_label(markers_count)
        self._markers_mark_clean_snapshot()
        self._refresh_markers_dirty_ui()

    def _refresh_markers_count_label(self, n: Optional[int] = None) -> None:
        if not hasattr(self, "markers_count_label"):
            return
        if n is None:
            n = len((self.current_scene or {}).get("scene_markers") or [])
        try:
            if n <= 0:
                self.markers_count_label.configure(text=self.tr("markers_count_zero"))
            else:
                self.markers_count_label.configure(text=self.tr("markers_count").format(n=n))
        except tk.TclError:
            pass

    def on_marker_list_double(self, event: Any) -> None:
        inner = self._marker_list_inner()
        if inner is None:
            return
        try:
            index = inner.index(f"@{event.x},{event.y}")
            line = int(str(index).split(".", 1)[0])
        except Exception:
            return
        option = (getattr(self, "marker_line_to_option", None) or {}).get(line, "")
        if not option:
            return
        win = getattr(self, "_marker_player_win", None)
        player_open = False
        if win is not None:
            try:
                player_open = bool(win.winfo_exists())
            except tk.TclError:
                player_open = False
        if not player_open:
            self.open_marker_preview_player()
        self._marker_list_last_clicked_option = option
        self.marker_selector.set(option)
        self.on_select_marker(option)

    def on_marker_list_click(self, event: Any) -> None:
        inner = self._marker_list_inner()
        if inner is None:
            return

        def _line_from_xy() -> Optional[int]:
            try:
                index = inner.index(f"@{event.x},{event.y}")
                return int(str(index).split(".", 1)[0])
            except Exception:
                return None

        try:
            mlines = self._marker_list_marker_lines_in_selection(inner)
        except tk.TclError:
            mlines = []

        if len(mlines) > 1:
            self._set_marker_list_selection_line(None)
            self._marker_list_last_clicked_option = None
            self.new_marker_form()
            self._marker_list_bulk_delete_ids = self._marker_ids_from_line_numbers(mlines)
            try:
                inner.focus_set()
            except tk.TclError:
                pass
            return

        if len(mlines) == 1:
            line = mlines[0]
        else:
            line = _line_from_xy()
            if line is None:
                return

        option = (getattr(self, "marker_line_to_option", None) or {}).get(line, "")
        if not option:
            return
        self._marker_list_bulk_delete_ids = None
        last = getattr(self, "_marker_list_last_clicked_option", None)
        cur_id = self.marker_editor_selected_marker_id()
        if last == option and cur_id:
            try:
                mid = str((getattr(self, "marker_option_to_id", None) or {}).get(option, "")).strip()
            except Exception:
                mid = ""
            if mid and mid == cur_id:
                self._marker_list_last_clicked_option = None
                self.new_marker_form()
                return
        self._marker_list_last_clicked_option = option
        self.marker_selector.set(option)
        self.on_select_marker(option)
        try:
            inner.focus_set()
        except tk.TclError:
            pass

    def _find_marker_by_id(self, marker_id: str) -> Optional[Dict[str, Any]]:
        if not self.current_scene:
            return None
        markers = self.current_scene.get("scene_markers") or []
        for marker in markers:
            if str(marker.get("id", "")) == marker_id:
                return marker
        return None

    def _notify_marker_player_seek(self, seconds: float) -> None:
        win = getattr(self, "_marker_player_win", None)
        if win is None:
            return
        try:
            if not win.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            win.seek_to_seconds(seconds)
        except Exception:
            pass

    def _sync_marker_player_from_editor_scene(self) -> None:
        """If the marker preview player is open, match its URL/video to the scene loaded in the editor (Tab Scenes)."""
        win = getattr(self, "_marker_player_win", None)
        if win is None:
            return
        try:
            if not win.winfo_exists():
                return
        except tk.TclError:
            return
        fn = getattr(win, "sync_scene_from_editor", None)
        if not callable(fn):
            return
        try:
            fn()
        except Exception:
            pass

    def on_select_marker(self, option: str) -> None:
        self._marker_list_bulk_delete_ids = None
        ph = self.tr("select_marker")
        o = (option or "").strip()
        if not o or o == ph:
            self.new_marker_form()
            return
        marker_id = self._marker_id_for_combo_selection(option)
        if not marker_id:
            self.new_marker_form()
            return
        marker = self._find_marker_by_id(marker_id)
        if not marker:
            self.new_marker_form()
            return
        ln = self._marker_list_line_for_option(o)
        self._set_marker_list_selection_line(ln)
        self._marker_editor_target_id = marker_id
        self.marker_title_entry.delete(0, "end")
        self.marker_title_entry.insert(0, str(marker.get("title") or ""))
        self.marker_start_entry.delete(0, "end")
        self.marker_start_entry.insert(0, seconds_to_mmss(marker.get("seconds", 0)))
        self.marker_end_entry.delete(0, "end")
        self.marker_end_entry.insert(0, seconds_to_mmss(marker.get("end_seconds", marker.get("seconds", 0))))
        primary = marker.get("primary_tag") or {}
        self.combo_set_with_placeholder(self.marker_tag_combo, str(primary.get("name") or ""))
        try:
            self._notify_marker_player_seek(float(marker.get("seconds") or 0.0))
        except (TypeError, ValueError):
            self._notify_marker_player_seek(0.0)
        self._markers_mark_clean_snapshot()
        self._refresh_markers_dirty_ui()

    def new_marker_form(self) -> None:
        self._marker_editor_target_id = None
        self._marker_list_last_clicked_option = None
        self._marker_list_bulk_delete_ids = None
        self._set_marker_list_selection_line(None)
        ph = self.tr("select_marker")
        try:
            vals = list(self.marker_selector.cget("values") or ())
        except tk.TclError:
            vals = ()
        if ph in vals:
            self.marker_selector.set(ph)
        else:
            self.marker_selector.set("")
        self.marker_title_entry.delete(0, "end")
        self.marker_start_entry.delete(0, "end")
        self.marker_start_entry.insert(0, "00:00")
        self.marker_end_entry.delete(0, "end")
        self.marker_end_entry.insert(0, "00:00")
        self.combo_set_with_placeholder(self.marker_tag_combo, "")
        self._markers_mark_clean_snapshot()
        self._refresh_markers_dirty_ui()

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

        tag_name = self.combo_get_real(self.marker_tag_combo)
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
        marker_id = self.marker_editor_selected_marker_id()

        if marker_id and not tag_id:
            marker = self._find_marker_by_id(marker_id)
            if marker:
                pt = marker.get("primary_tag") or {}
                existing = pt.get("id")
                if existing:
                    tag_id = str(existing)

        if not marker_id and not tag_id:
            messagebox.showwarning(
                self.tr("marker_primary_required_title"),
                self.tr("marker_primary_required_body"),
            )
            return

        try:
            if marker_id:
                self.client.update_marker(marker_id, title, start_seconds, end_seconds, tag_id)
                self.marker_status.configure(text="Marker updated")
            else:
                self.client.create_marker(scene_id, title, start_seconds, end_seconds, tag_id)
                self.marker_status.configure(text="Marker created")
            self.reload_current_scene()
            self.new_marker_form()
        except Exception as exc:
            messagebox.showerror("Failed to save marker", str(exc))

    def _xfer_set_scene_id_field(self, entry: Any, scene_id: str) -> None:
        entry.delete(0, "end")
        entry.insert(0, scene_id.strip())
        self._schedule_entry_placeholder_refresh(entry)
        self._xfer_schedule_duration_refresh()

    def _toggle_marker_xfer_section(self) -> None:
        self._marker_xfer_section_expanded = not self._marker_xfer_section_expanded
        body = getattr(self, "marker_xfer_body", None)
        if body is None:
            return
        if self._marker_xfer_section_expanded:
            body.grid(row=1, column=0, sticky="ew", pady=(4, 0))
            self._xfer_schedule_duration_refresh()
        else:
            body.grid_remove()
        cap = (
            self.tr("marker_xfer_toggle_collapse")
            if self._marker_xfer_section_expanded
            else self.tr("marker_xfer_toggle_expand")
        )
        self.marker_xfer_section_toggle.configure(text=cap)

    def _xfer_swap_fields(self) -> None:
        a = self.xfer_src_entry.get()
        b = self.xfer_dst_entry.get()
        self._xfer_set_scene_id_field(self.xfer_src_entry, b)
        self._xfer_set_scene_id_field(self.xfer_dst_entry, a)

    def _xfer_schedule_duration_refresh(self) -> None:
        if not hasattr(self, "xfer_duration_label"):
            return
        if self._xfer_dur_after is not None:
            try:
                self.after_cancel(self._xfer_dur_after)
            except Exception:
                pass
            self._xfer_dur_after = None
        self._xfer_dur_after = self.after(450, self._xfer_refresh_duration_compare)

    def _xfer_refresh_duration_compare(self) -> None:
        self._xfer_dur_after = None
        if not hasattr(self, "xfer_duration_label"):
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return

        src_id = extract_stash_scene_id_from_clipboard(self.xfer_src_entry.get())
        dst_id = extract_stash_scene_id_from_clipboard(self.xfer_dst_entry.get())
        p = self._pal

        if not src_id or not dst_id:
            self.xfer_duration_label.configure(
                text=self.tr("marker_xfer_dur_placeholder"),
                text_color=p["muted"],
            )
            return

        try:
            ds = self.client.get_scene_duration_seconds(src_id)
            dd = self.client.get_scene_duration_seconds(dst_id)
        except Exception:
            self.xfer_duration_label.configure(
                text=self.tr("marker_xfer_dur_fetch_fail"),
                text_color=p["stop"],
            )
            return

        if ds is None or dd is None or ds <= 0 or dd <= 0:
            self.xfer_duration_label.configure(
                text=self.tr("marker_xfer_dur_unknown"),
                text_color=p["stop"],
            )
            return

        sa = seconds_to_mmss(ds)
        da = seconds_to_mmss(dd)
        delta = abs(float(ds) - float(dd))
        if delta < 60:
            dd_str = f"{delta:.1f}s"
        else:
            dd_str = seconds_to_mmss(int(round(delta)))
        pct = (delta / float(ds)) * 100.0 if ds > 0 else 0.0
        line = self.tr("marker_xfer_dur_line").format(sa=sa, da=da, dd=dd_str, pct=pct)
        warn = (delta >= 25.0) or (ds > 0 and (delta / float(ds)) >= 0.05) or (dd > 0 and (delta / float(dd)) >= 0.05)
        hint = self.tr("marker_xfer_dur_warn_hint") if warn else self.tr("marker_xfer_dur_ok_hint")
        self.xfer_duration_label.configure(
            text=f"{line}\n{hint}",
            text_color=p["stop"] if warn else p["muted"],
        )

    def transfer_markers_url_to_url(self) -> None:
        if not self._is_write_enabled():
            return
        src_id = extract_stash_scene_id_from_clipboard(self.xfer_src_entry.get())
        dst_id = extract_stash_scene_id_from_clipboard(self.xfer_dst_entry.get())
        if not src_id or not dst_id:
            messagebox.showwarning(self.tr("marker_xfer_title"), self.tr("marker_xfer_bad"))
            return
        if src_id == dst_id:
            messagebox.showwarning(self.tr("marker_xfer_title"), self.tr("marker_xfer_same"))
            return
        try:
            src_scene = self.client.get_scene_details(src_id)
            dst_scene = self.client.get_scene_details(dst_id)
        except Exception as exc:
            messagebox.showerror(self.tr("marker_xfer_title"), str(exc))
            return
        markers: List[Dict[str, Any]] = list(src_scene.get("scene_markers") or [])
        if not markers:
            messagebox.showinfo(self.tr("marker_xfer_title"), self.tr("marker_xfer_none_src"))
            return
        dest_existing = list(dst_scene.get("scene_markers") or [])
        n_src = len(markers)
        d_ct = len(dest_existing)
        if d_ct:
            msg = self.tr("marker_xfer_confirm_with_dest").format(n=n_src, d=d_ct)
        else:
            msg = self.tr("marker_xfer_confirm").format(n=n_src)
        if not messagebox.askyesno(self.tr("marker_xfer_title"), msg):
            return

        ok_count = 0
        skip = 0
        skip_titles: List[str] = []
        for m in markers:
            title = str(m.get("title") or "").strip() or "Marker"
            try:
                sec = float(m.get("seconds") or 0.0)
            except Exception:
                sec = 0.0
            raw_end = m.get("end_seconds")
            end_seconds: Optional[float]
            if raw_end is None:
                end_seconds = None
            else:
                try:
                    end_seconds = float(raw_end)
                except Exception:
                    end_seconds = None
            pt = m.get("primary_tag") or {}
            tid = pt.get("id")
            if not tid:
                skip += 1
                skip_titles.append(title[:48])
                continue
            try:
                self.client.create_marker(dst_id, title, sec, end_seconds, str(tid))
                ok_count += 1
            except Exception:
                skip += 1
                skip_titles.append(title[:48])

        cur = str(self.current_scene.get("id", "")) if self.current_scene else ""
        if cur and (cur == str(dst_id) or cur == str(src_id)):
            self.reload_current_scene()

        if skip == 0:
            messagebox.showinfo(self.tr("marker_xfer_title"), self.tr("marker_xfer_done").format(n=ok_count))
        else:
            hint = ""
            if skip_titles:
                hint = "\n" + self.tr("marker_xfer_skip_no_tag").format(t=", ".join(skip_titles[:10]))
            messagebox.showwarning(
                self.tr("marker_xfer_title"),
                self.tr("marker_xfer_partial").format(n=ok_count, m=skip) + hint,
            )
        self._xfer_schedule_duration_refresh()

    def delete_selected_marker(self) -> None:
        if not self._is_write_enabled():
            return
        ids = self._marker_ids_targeted_for_delete()
        if not ids:
            messagebox.showwarning(self.tr("markers_delete_none_title"), self.tr("markers_delete_none_body"))
            return
        if len(ids) == 1:
            ok = messagebox.askyesno(self.tr("markers_delete_confirm_title"), self.tr("markers_delete_confirm_one"))
        else:
            ok = messagebox.askyesno(
                self.tr("markers_delete_confirm_title"),
                self.tr("markers_delete_confirm_many").format(n=len(ids)),
            )
        if not ok:
            return
        try:
            for mid in ids:
                self.client.delete_marker(mid)
            self.marker_status.configure(text=self.tr("markers_delete_done").format(n=len(ids)))
            self.reload_current_scene()
        except Exception as exc:
            messagebox.showerror(self.tr("markers_delete_confirm_title"), str(exc))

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
        val = self.combo_get_real(self.batch_remove_tag_combo)
        return val if val else ""

    def _get_batch_add_tag_name(self) -> str:
        typed = self.batch_add_tag_entry.get().strip()
        if typed:
            return typed
        val = self.combo_get_real(self.batch_add_tag_combo)
        return val if val else ""

    def _on_batch_scope_all_toggle(self) -> None:
        if self.batch_scope_all_var.get():
            self.batch_scope_selected_var.set(False)
        elif not self.batch_scope_selected_var.get():
            self.batch_scope_all_var.set(True)
        self._persist_batch_scope()
        self._refresh_batch_remove_tag_combo_scope()

    def _on_batch_scope_selected_toggle(self) -> None:
        if self.batch_scope_selected_var.get():
            self.batch_scope_all_var.set(False)
        elif not self.batch_scope_all_var.get():
            self.batch_scope_selected_var.set(True)
        self._persist_batch_scope()
        self._refresh_batch_remove_tag_combo_scope()

    def _persist_batch_scope(self) -> None:
        try:
            self.config_batch_scope_selected_only = bool(self.batch_scope_selected_var.get())
        except tk.TclError:
            return
        try:
            self._save_config(notify=False)
        except Exception:
            pass

    def _on_batch_keyword_return(self, _event: Any = None) -> str:
        self.batch_search_scenes_by_keyword()
        return "break"

    def _wire_batch_listbox(self) -> None:
        if hasattr(self, "batch_results_listbox"):
            self.batch_results_listbox.bind("<Double-Button-1>", self._on_batch_list_double)
            self.batch_results_listbox.bind("<<ListboxSelect>>", self._on_batch_listbox_select)
        self._refresh_batch_empty_hint(len(getattr(self, "batch_scene_matches", []) or []), None, False)

    def _on_batch_list_double(self, event: tk.Event) -> Optional[str]:
        if not hasattr(self, "batch_results_listbox"):
            return None
        idx = self.batch_results_listbox.nearest(event.y)
        if idx < 0 or idx >= self.batch_results_listbox.size():
            return None
        sid = self.batch_index_to_scene_id.get(idx, "")
        if sid:
            self.open_scene_in_stash(sid)
        return None

    def _resolve_batch_tag_key(self, raw: str) -> Optional[str]:
        s = (raw or "").strip()
        if not s:
            return None
        for k in self.tag_name_to_id:
            if k.lower() == s.lower():
                return k
        return None

    def _batch_remove_tag_combo_value_list(self) -> List[str]:
        """Detach combo: full tag list, or — if scope is «selected only» and rows are selected — union of tags on those scenes."""
        master = sorted(self.tag_name_to_id.keys(), key=str.lower) if self.tag_name_to_id else []
        full_vals = [""] + master
        if not hasattr(self, "batch_scope_selected_var") or not self.batch_scope_selected_var.get():
            return full_vals
        try:
            sel = list(self.batch_results_listbox.curselection())
        except tk.TclError:
            sel = []
        if not sel:
            return full_vals
        union: set[str] = set()
        for idx in sel:
            if 0 <= idx < len(self.batch_scene_matches):
                for n in self._normalize_scene_tag_names(self.batch_scene_matches[idx].get("tags")):
                    ck = self._resolve_batch_tag_key(n)
                    if ck:
                        union.add(ck)
        if not union:
            return [""]
        return [""] + sorted(union, key=str.lower)

    def _refresh_batch_remove_tag_combo_scope(self) -> None:
        if not hasattr(self, "batch_remove_tag_combo"):
            return
        try:
            vals = self._batch_remove_tag_combo_value_list()
            self._update_combo_filter_values(self.batch_remove_tag_combo, vals)
            cur = self.combo_get_real(self.batch_remove_tag_combo)
            if cur:
                typed_lc = cur.strip().lower()
                filtered = [v for v in vals if typed_lc in v.lower()]
                self.batch_remove_tag_combo.configure(values=filtered if filtered else vals)
                if cur not in vals:
                    if not any((v or "").strip().lower() == typed_lc for v in vals if isinstance(v, str)):
                        self.combo_set_with_placeholder(self.batch_remove_tag_combo, "")
        except tk.TclError:
            pass

    def _on_batch_listbox_select(self, _event: Any = None) -> None:
        self._refresh_batch_remove_tag_combo_scope()

    def _refresh_batch_empty_hint(self, n: int, terms: Optional[List[str]], searched: bool) -> None:
        if not hasattr(self, "batch_empty_hint"):
            return
        try:
            if not searched:
                self.batch_empty_hint.configure(text=self.tr("batch_idle_hint"))
                return
            if n == 0:
                self.batch_empty_hint.configure(
                    text=self.tr("batch_search_empty") if terms else self.tr("batch_no_scenes")
                )
            else:
                self.batch_empty_hint.configure(text="")
        except tk.TclError:
            pass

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

    def _batch_collect_target_scenes(self) -> List[Dict[str, Any]]:
        """Scenes matching the batch keyword filter and scope (same rules as apply-tag)."""
        keyword_raw = self.batch_filename_keyword_entry.get().strip()
        terms = self._parse_keyword_terms(keyword_raw)
        selected_only = self.batch_scope_selected_var.get()
        selected_indices: set[int] = set()
        if selected_only:
            selected_indices = set(self.batch_results_listbox.curselection())
            if not selected_indices:
                raise ValueError("__BATCH_NO_SELECTION__")
        scenes = self.batch_scene_matches
        if not scenes:
            scenes = self.client.list_scenes_with_tags()
        selected_ids: set[str] = set()
        if selected_only:
            selected_ids = {
                self.batch_index_to_scene_id[i]
                for i in selected_indices
                if i in self.batch_index_to_scene_id
            }
        out: List[Dict[str, Any]] = []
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
            if selected_only and scene_id not in selected_ids:
                continue
            out.append(scene)
        return out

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
            term_display = ", ".join(terms) if terms else self.tr("batch_terms_all")
            self.batch_status.configure(
                text=self.tr("batch_status_search_done").format(n=len(matches), terms=term_display)
            )
            self._refresh_batch_empty_hint(len(matches), terms, True)
            try:
                self._save_config(notify=False)
            except Exception:
                pass
            self.after(10, lambda: self.batch_results_listbox.focus_set() if hasattr(self, "batch_results_listbox") else None)
        except Exception as exc:
            messagebox.showerror(self.tr("batch_tag_op_title"), str(exc))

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
        self._refresh_batch_remove_tag_combo_scope()

    def batch_select_all_matches(self) -> None:
        if self.batch_results_listbox.size() > 0:
            self.batch_results_listbox.selection_set(0, tk.END)
        self._refresh_batch_remove_tag_combo_scope()

    def batch_clear_all_matches(self) -> None:
        self.batch_results_listbox.selection_clear(0, tk.END)
        self._refresh_batch_remove_tag_combo_scope()

    def batch_remove_tag_all_scenes(self) -> None:
        if not self._is_write_enabled():
            return
        raw_tag = self._get_batch_remove_tag_name()
        if not raw_tag:
            messagebox.showwarning(self.tr("batch_tag_op_title"), self.tr("batch_tag_unknown"))
            return
        try:
            self.tag_name_to_id = self.client.list_tags_with_ids()
        except Exception as exc:
            messagebox.showerror(self.tr("batch_tag_op_title"), str(exc))
            return
        tag_key = self._resolve_batch_tag_key(raw_tag)
        if not tag_key:
            messagebox.showwarning(self.tr("batch_tag_op_title"), self.tr("batch_tag_unknown"))
            return
        tag_lc = tag_key.lower()
        try:
            scenes = self._batch_collect_target_scenes()
        except ValueError as exc:
            if str(exc) == "__BATCH_NO_SELECTION__":
                messagebox.showwarning(self.tr("batch_no_selection_title"), self.tr("batch_no_selection_body"))
                return
            raise
        except Exception as exc:
            messagebox.showerror(self.tr("batch_tag_op_title"), str(exc))
            return
        n_targets = 0
        for scene in scenes:
            names = self._normalize_scene_tag_names(scene.get("tags"))
            if any(n.lower() == tag_lc for n in names):
                n_targets += 1
        if n_targets == 0:
            messagebox.showinfo(self.tr("batch_tag_op_title"), self.tr("batch_remove_none"))
            return
        also_delete = self.batch_remove_tag_delete_var.get()
        confirm_key = "batch_remove_confirm_and_delete" if also_delete else "batch_remove_confirm"
        if not messagebox.askyesno(
            self.tr("batch_tag_op_title"),
            self.tr(confirm_key).format(tag=tag_key, n=n_targets),
        ):
            return
        try:
            updates = 0
            for scene in scenes:
                scene_id = str(scene.get("id", ""))
                if not scene_id:
                    continue
                names = self._normalize_scene_tag_names(scene.get("tags"))
                if not any(n.lower() == tag_lc for n in names):
                    continue
                new_names = [n for n in names if n.lower() != tag_lc]
                missing = [n for n in new_names if n not in self.tag_name_to_id]
                if missing:
                    continue
                tag_ids = [self.tag_name_to_id[n] for n in new_names]
                self.client.scene_update(scene_id, tag_ids)
                raw_tags = scene.get("tags") or []
                scene["tags"] = [
                    t
                    for t in raw_tags
                    if isinstance(t, dict) and str(t.get("name", "")).strip().lower() != tag_lc
                ]
                updates += 1
            self.batch_status.configure(text=self.tr("batch_remove_done").format(n=updates))
            if also_delete:
                tag_id = self.tag_name_to_id.get(tag_key)
                if tag_id:
                    self.client.delete_tag(tag_id)
                    self.tag_name_to_id.pop(tag_key, None)
                    self.batch_status.configure(
                        text=self.tr("batch_remove_also_delete_done").format(tag=tag_key),
                    )
            if self.current_scene:
                self.reload_current_scene()
            self._refresh_batch_remove_tag_combo_scope()
        except Exception as exc:
            messagebox.showerror(self.tr("batch_tag_op_title"), str(exc))

    def batch_add_tag_by_filename(self) -> None:
        if not self._is_write_enabled():
            return
        raw_add = self._get_batch_add_tag_name()
        if not raw_add:
            messagebox.showwarning(self.tr("batch_tag_op_title"), self.tr("batch_tag_unknown"))
            return
        try:
            self.tag_name_to_id = self.client.list_tags_with_ids()
        except Exception as exc:
            messagebox.showerror(self.tr("batch_tag_op_title"), str(exc))
            return
        tag_key = self._resolve_batch_tag_key(raw_add)
        if tag_key is None:
            if not messagebox.askyesno(
                self.tr("marker_tag_missing_title"),
                self.tr("marker_tag_missing_body").format(name=raw_add),
            ):
                return
            try:
                self.client.create_tag(raw_add)
                self._refresh_tags_master_list()
            except Exception as exc:
                messagebox.showerror(self.tr("batch_tag_op_title"), str(exc))
                return
            tag_key = self._resolve_batch_tag_key(raw_add)
        if not tag_key:
            messagebox.showerror(self.tr("batch_tag_op_title"), self.tr("batch_tag_unknown"))
            return
        tag_lc = tag_key.lower()
        try:
            scenes = self._batch_collect_target_scenes()
        except ValueError as exc:
            if str(exc) == "__BATCH_NO_SELECTION__":
                messagebox.showwarning(self.tr("batch_no_selection_title"), self.tr("batch_no_selection_body"))
                return
            raise
        except Exception as exc:
            messagebox.showerror(self.tr("batch_tag_op_title"), str(exc))
            return
        try:
            matches = len(scenes)
            updates = 0
            for scene in scenes:
                scene_id = str(scene.get("id", ""))
                if not scene_id:
                    continue
                names = self._normalize_scene_tag_names(scene.get("tags"))
                if any(n.lower() == tag_lc for n in names):
                    continue
                new_names = sorted(set(names + [tag_key]), key=str.lower)
                missing = [n for n in new_names if n not in self.tag_name_to_id]
                if missing:
                    continue
                tag_ids = [self.tag_name_to_id[n] for n in new_names]
                self.client.scene_update(scene_id, tag_ids)
                updates += 1
            self.batch_status.configure(
                text=f"Batch complete: updated {updates} of {matches} matching scenes with tag '{tag_key}'"
            )
            if self.current_scene:
                self.reload_current_scene()
        except Exception as exc:
            messagebox.showerror(self.tr("batch_tag_op_title"), str(exc))


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    app = App()
    app.mainloop()
