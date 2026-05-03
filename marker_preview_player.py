"""
Optional preview window: load local file path from Stash scene URL, scrub frames,
push start/end times into the main app's Marker tab (I / O keys).
"""

from __future__ import annotations

import math
import re
import sys
import time
import tkinter as tk
from tkinter import messagebox, simpledialog
from typing import Any, Callable, Optional

import customtkinter as ctk

from app import BTN_HEIGHT_COMPACT, FONT_HINT, FONT_UI, FONT_UI_SM

try:
    import cv2
    from PIL import Image
except ImportError:  # pragma: no cover - runtime check
    cv2 = None  # type: ignore
    Image = None  # type: ignore


def _extract_scene_id(text: str) -> Optional[str]:
    raw = (text or "").strip()
    if not raw:
        return None
    m = re.search(r"/scenes/(\d+)", raw, re.IGNORECASE)
    if m:
        return m.group(1)
    if re.fullmatch(r"\d+", raw):
        return raw
    return None


def _format_hhmmss(total_sec: float) -> str:
    total = int(math.floor(float(total_sec)))
    if total < 0:
        total = 0
    hh = total // 3600
    mm = (total % 3600) // 60
    ss = total % 60
    return f"{hh:02d}:{mm:02d}:{ss:02d}"


_FINE_STEPS = (1, 5, 10)
_COARSE_STEPS = (30, 100, 300)
_SPEED_LABELS = ("0.5×", "1×", "2×")
_SPEED_FROM_LABEL = {"0.5×": 0.5, "1×": 1.0, "2×": 2.0}
_SPEED_TO_LABEL = {0.5: "0.5×", 1.0: "1×", 2.0: "2×"}


def _snap_to_choice(v: int, choices: tuple[int, ...]) -> int:
    v = int(max(1, v))
    return min(choices, key=lambda x: abs(x - v))


def _open_cv_video_capture(path: str) -> Any:
    """Open ``cv2.VideoCapture`` for a single file, preferring FFmpeg/MSMF so OpenCV does not pick CV_IMAGES (image sequence), which can assert on normal paths."""
    if cv2 is None:
        raise RuntimeError("OpenCV is not installed")
    p = str(path).strip()
    apis: list[int] = []
    ff = getattr(cv2, "CAP_FFMPEG", None)
    if ff is not None:
        apis.append(int(ff))
    if sys.platform == "win32":
        for attr in ("CAP_MSMF", "CAP_DSHOW"):
            c = getattr(cv2, attr, None)
            if c is not None:
                apis.append(int(c))
    seen: set[int] = set()
    ordered: list[int] = []
    for x in apis:
        if x not in seen:
            seen.add(x)
            ordered.append(x)
    for api in ordered:
        cap = None
        try:
            cap = cv2.VideoCapture(p, api)
            if cap.isOpened():
                return cap
        finally:
            if cap is not None and not cap.isOpened():
                try:
                    cap.release()
                except Exception:
                    pass
    return cv2.VideoCapture(p)


class MarkerPreviewPlayer(ctk.CTkToplevel):
    def __init__(self, app: Any, get_tr: Callable[[str], str]) -> None:
        super().__init__(app, fg_color=app._pal["bg"])
        self.app = app
        self._tr = get_tr
        self.title(self._tr("marker_player_window_title"))
        self.geometry("980x720")
        self.minsize(720, 560)
        self.transient(app)
        self._cap: Any = None
        self._fps = 30.0
        self._total_frames = 0
        self._current_frame = 0
        self._is_playing = False
        self._last_tick = 0.0
        self._ctk_img: Optional[ctk.CTkImage] = None
        self._width = 640
        self._height = 360
        self._pending_start_sec: Optional[float] = None
        self._fullscreen = False
        self._geom_before_fs = ""
        self._last_window_geometry = ""
        self._prefs_flush_job: Optional[Any] = None

        mp = getattr(app, "config_marker_player", None) or {}
        if not isinstance(mp, dict):
            mp = {}
        self._fine_step = _snap_to_choice(int(mp.get("fine_step", 1)), _FINE_STEPS)
        self._coarse_step = _snap_to_choice(int(mp.get("coarse_step", 30)), _COARSE_STEPS)
        try:
            sm = float(mp.get("speed_mult", 1.0))
        except (TypeError, ValueError):
            sm = 1.0
        if sm not in (0.5, 1.0, 2.0):
            sm = 1.0
        self._playback_speed = sm
        try:
            pbf = int(mp.get("playback_fps", 12))
        except (TypeError, ValueError):
            pbf = 12
        self._playback_fps = max(1, min(30, pbf))

        self._card = ctk.CTkFrame(self, corner_radius=10, border_width=1)
        self._card.pack(fill="both", expand=True, padx=12, pady=12)
        root = self._card

        top = ctk.CTkFrame(root, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(10, 6))
        top.grid_columnconfigure(1, weight=1)

        self._url_title_lbl = ctk.CTkLabel(
            top,
            text=self._tr("marker_player_url_label"),
            font=FONT_UI_SM,
            fg_color="transparent",
        )
        self._url_title_lbl.grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.url_entry = ctk.CTkEntry(top, placeholder_text=self._tr("marker_player_url_ph"))
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=4)
        prefill = self._guess_scene_url()
        if prefill:
            self.url_entry.insert(0, prefill)
        else:
            sid_only = self._current_editor_scene_id()
            if sid_only:
                self.url_entry.insert(0, sid_only)
        self.url_entry.bind("<Return>", lambda e: self._load_video())
        self.app._style_entry(self.url_entry)
        self.load_btn = self.app._mk_btn(
            top,
            "primary",
            text=self._tr("marker_player_load_btn"),
            command=self._load_video,
            width=100,
            height=BTN_HEIGHT_COMPACT,
        )
        self.load_btn.grid(row=0, column=2, padx=(8, 0))

        self._hint_lbl = ctk.CTkLabel(
            root,
            text=self._tr("marker_player_hint"),
            font=FONT_HINT,
            fg_color="transparent",
            wraplength=880,
            justify="left",
        )
        self._hint_lbl.pack(fill="x", padx=10, pady=(0, 6))

        self._tool_row = ctk.CTkFrame(root, fg_color="transparent")
        self._tool_row.pack(fill="x", padx=10, pady=(0, 4))
        self.fs_btn = self.app._mk_btn(
            self._tool_row,
            "ghost",
            text=self._tr("marker_player_fullscreen_btn"),
            command=self._toggle_fullscreen,
            width=100,
            height=BTN_HEIGHT_COMPACT,
        )
        self.fs_btn.pack(side="left", padx=(0, 6))
        self.copy_url_btn = self.app._mk_btn(
            self._tool_row,
            "ghost",
            text=self._tr("marker_player_copy_url_btn"),
            command=self._copy_scene_url_to_clipboard,
            width=100,
            height=BTN_HEIGHT_COMPACT,
        )
        self.copy_url_btn.pack(side="left", padx=(0, 6))
        self.keys_btn = self.app._mk_btn(
            self._tool_row,
            "ghost",
            text=self._tr("marker_player_keys_btn"),
            command=self._show_keys_help,
            width=88,
            height=BTN_HEIGHT_COMPACT,
        )
        self.keys_btn.pack(side="left", padx=(0, 0))

        self._opts_row = ctk.CTkFrame(root, fg_color="transparent")
        self._opts_row.pack(fill="x", padx=10, pady=(0, 6))
        self._fine_lbl = ctk.CTkLabel(
            self._opts_row,
            text=self._tr("marker_player_fine_step"),
            font=FONT_HINT,
            fg_color="transparent",
        )
        self._fine_lbl.pack(side="left", padx=(0, 4))
        self.fine_step_menu = ctk.CTkOptionMenu(
            self._opts_row,
            values=[str(x) for x in _FINE_STEPS],
            command=self._on_fine_pick,
            width=72,
            height=28,
        )
        self.fine_step_menu.set(str(self._fine_step))
        self.fine_step_menu.pack(side="left", padx=(0, 12))
        self._coarse_lbl = ctk.CTkLabel(
            self._opts_row,
            text=self._tr("marker_player_coarse_step"),
            font=FONT_HINT,
            fg_color="transparent",
        )
        self._coarse_lbl.pack(side="left", padx=(0, 4))
        self.coarse_step_menu = ctk.CTkOptionMenu(
            self._opts_row,
            values=[str(x) for x in _COARSE_STEPS],
            command=self._on_coarse_pick,
            width=84,
            height=28,
        )
        self.coarse_step_menu.set(str(self._coarse_step))
        self.coarse_step_menu.pack(side="left", padx=(0, 12))
        self._speed_lbl = ctk.CTkLabel(
            self._opts_row,
            text=self._tr("marker_player_playback_speed"),
            font=FONT_HINT,
            fg_color="transparent",
        )
        self._speed_lbl.pack(side="left", padx=(0, 6))
        self.speed_seg = ctk.CTkSegmentedButton(
            self._opts_row,
            values=list(_SPEED_LABELS),
            command=self._on_speed_pick,
            height=28,
            font=FONT_UI_SM,
        )
        self.speed_seg.set(_SPEED_TO_LABEL[self._playback_speed])
        self.speed_seg.pack(side="left", padx=(0, 0))

        self.video_label = ctk.CTkLabel(root, text="", corner_radius=8)
        self.video_label.pack(fill="both", expand=True, padx=10, pady=6)
        self.video_label.bind("<Button-1>", lambda e: self.focus_set())
        self.video_label.bind("<Button-3>", self._on_video_context_menu)
        self.video_label.bind("<Control-Button-1>", self._on_video_context_menu)
        self.video_label.bind("<KeyPress>", self._on_key_press)

        self.time_label = ctk.CTkLabel(
            root,
            text="—",
            font=("Segoe UI Semibold", 14),
            fg_color="transparent",
        )
        self.time_label.pack(fill="x", padx=10, pady=(0, 4))

        self.slider = ctk.CTkSlider(root, from_=0, to=1, number_of_steps=1, command=self._on_slider, height=18)
        self.slider.pack(fill="x", padx=10, pady=(0, 8))

        transport = ctk.CTkFrame(root, fg_color="transparent")
        transport.pack(fill="x", padx=10, pady=(0, 8))
        tw = self._transport_btn_w()
        self.btn_neg_c = self.app._mk_btn(
            transport,
            "ghost",
            text=self._neg_label(self._coarse_step),
            command=lambda: self._jump_frames(-self._coarse_step),
            width=tw,
            height=BTN_HEIGHT_COMPACT,
        )
        self.btn_neg_c.grid(row=0, column=0, padx=4)
        self.btn_neg_f = self.app._mk_btn(
            transport,
            "ghost",
            text=self._neg_label(self._fine_step),
            command=lambda: self._jump_frames(-self._fine_step),
            width=tw,
            height=BTN_HEIGHT_COMPACT,
        )
        self.btn_neg_f.grid(row=0, column=1, padx=4)
        self.play_btn = self.app._mk_btn(
            transport,
            "primary",
            text="▶ / ⏸",
            command=self._toggle_play,
            width=88,
            height=BTN_HEIGHT_COMPACT,
        )
        self.play_btn.grid(row=0, column=2, padx=4)
        self.btn_pos_f = self.app._mk_btn(
            transport,
            "ghost",
            text=self._pos_label(self._fine_step),
            command=lambda: self._jump_frames(self._fine_step),
            width=tw,
            height=BTN_HEIGHT_COMPACT,
        )
        self.btn_pos_f.grid(row=0, column=3, padx=4)
        self.btn_pos_c = self.app._mk_btn(
            transport,
            "ghost",
            text=self._pos_label(self._coarse_step),
            command=lambda: self._jump_frames(self._coarse_step),
            width=tw,
            height=BTN_HEIGHT_COMPACT,
        )
        self.btn_pos_c.grid(row=0, column=4, padx=4)

        self._fps_row = ctk.CTkFrame(root, fg_color="transparent")
        self._fps_row.pack(fill="x", padx=10, pady=(0, 10))
        self._fps_caption = ctk.CTkLabel(
            self._fps_row,
            text=self._tr("marker_player_playback_fps"),
            font=FONT_HINT,
            fg_color="transparent",
        )
        self._fps_caption.pack(side="left", padx=(0, 8))
        self.fps_slider = ctk.CTkSlider(
            self._fps_row, from_=1, to=30, number_of_steps=29, width=180, command=self._on_fps_slider, height=18
        )
        self.fps_slider.set(self._playback_fps)
        self.fps_slider.pack(side="left")
        self.fps_val = ctk.CTkLabel(self._fps_row, text=str(self._playback_fps), font=FONT_UI, fg_color="transparent")
        self.fps_val.pack(side="left", padx=8)

        geom = mp.get("geometry")
        if isinstance(geom, str) and geom.strip():
            try:
                self.geometry(geom.strip())
            except tk.TclError:
                pass
        self.after(1, self._remember_initial_geometry)

        self.sync_palette_from_app()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<KeyPress>", self._on_key_press)
        self.url_entry.bind("<KeyPress>", self._on_url_key_for_global)
        for _w in (
            self.slider,
            self.time_label,
            self._hint_lbl,
            self.fps_slider,
            self.btn_neg_c,
            self.btn_neg_f,
            self.play_btn,
            self.btn_pos_f,
            self.btn_pos_c,
            self.fs_btn,
            self.copy_url_btn,
            self.keys_btn,
            self.load_btn,
            self.fine_step_menu,
            self.coarse_step_menu,
        ):
            _w.bind("<KeyPress>", self._on_key_press)
        self.after(100, self.focus_set)
        if self.url_entry.get().strip():
            self.after(160, self._try_initial_autoload)
        self.bind("<Configure>", self._on_player_configure)

    def _transport_btn_w(self) -> int:
        m = max(len(str(self._fine_step)), len(str(self._coarse_step)))
        return max(68, 52 + 6 * m)

    @staticmethod
    def _neg_label(n: int) -> str:
        return f"−{n}"

    @staticmethod
    def _pos_label(n: int) -> str:
        return f"+{n}"

    def _refresh_transport_labels(self) -> None:
        tw = self._transport_btn_w()
        for b, neg, n in (
            (self.btn_neg_c, True, self._coarse_step),
            (self.btn_neg_f, True, self._fine_step),
            (self.btn_pos_f, False, self._fine_step),
            (self.btn_pos_c, False, self._coarse_step),
        ):
            try:
                b.configure(text=(self._neg_label(n) if neg else self._pos_label(n)), width=tw)
            except tk.TclError:
                pass

    def _on_fine_pick(self, value: str) -> None:
        try:
            self._fine_step = _snap_to_choice(int(value), _FINE_STEPS)
        except (TypeError, ValueError):
            self._fine_step = 1
        self._refresh_transport_labels()
        self._push_prefs_immediate()

    def _on_coarse_pick(self, value: str) -> None:
        try:
            self._coarse_step = _snap_to_choice(int(value), _COARSE_STEPS)
        except (TypeError, ValueError):
            self._coarse_step = 30
        self._refresh_transport_labels()
        self._push_prefs_immediate()

    def _on_speed_pick(self, value: str) -> None:
        self._playback_speed = float(_SPEED_FROM_LABEL.get(str(value), 1.0))
        self._push_prefs_immediate()

    def _remember_initial_geometry(self) -> None:
        try:
            self._last_window_geometry = self.winfo_geometry()
        except tk.TclError:
            pass

    def _on_url_key_for_global(self, event: tk.Event) -> None:
        if event.keysym in ("F11", "Escape"):
            self._on_key_press(event)
            return "break"
        return None

    def _toggle_fullscreen(self) -> None:
        self._fullscreen = not self._fullscreen
        if self._fullscreen:
            try:
                self._geom_before_fs = self.winfo_geometry()
            except tk.TclError:
                self._geom_before_fs = ""
            self.attributes("-fullscreen", True)
        else:
            self.attributes("-fullscreen", False)
            if self._geom_before_fs:
                try:
                    self.geometry(self._geom_before_fs)
                except tk.TclError:
                    pass

    def _show_keys_help(self) -> None:
        messagebox.showinfo(
            self._tr("marker_player_keys_title"),
            self._tr("marker_player_keys_body"),
            parent=self,
        )

    def _copy_scene_url_to_clipboard(self) -> None:
        sid = self._player_scene_id_for_stash()
        if not sid:
            messagebox.showinfo(
                self._tr("marker_player_copy_url_no_scene_title"),
                self._tr("marker_player_copy_url_no_scene_body"),
                parent=self,
            )
            return
        self.app._copy_stash_scene_url_menu(sid)

    def _collect_prefs_dict(self) -> dict[str, Any]:
        return {
            "fine_step": int(self._fine_step),
            "coarse_step": int(self._coarse_step),
            "playback_fps": int(self._playback_fps),
            "speed_mult": float(self._playback_speed),
        }

    def _geom_for_prefs(self) -> str:
        if self._fullscreen:
            return (self._geom_before_fs or self._last_window_geometry or "").strip()
        g = (self._last_window_geometry or "").strip()
        if not g:
            try:
                g = self.winfo_geometry().strip()
            except tk.TclError:
                g = ""
        return g

    def _push_prefs_immediate(self) -> None:
        d = self._collect_prefs_dict()
        d["geometry"] = self._geom_for_prefs()
        merged = dict(getattr(self.app, "config_marker_player", None) or {})
        merged.update(d)
        self.app.config_marker_player = merged
        self.app._flush_marker_player_config()

    def _schedule_prefs_flush(self) -> None:
        if self._prefs_flush_job is not None:
            try:
                self.after_cancel(self._prefs_flush_job)
            except (tk.TclError, ValueError):
                pass
            self._prefs_flush_job = None
        self._prefs_flush_job = self.after(450, self._run_prefs_flush)

    def _run_prefs_flush(self) -> None:
        self._prefs_flush_job = None
        self._push_prefs_immediate()

    def _persist_on_close(self) -> None:
        if self._prefs_flush_job is not None:
            try:
                self.after_cancel(self._prefs_flush_job)
            except (tk.TclError, ValueError):
                pass
            self._prefs_flush_job = None
        if self._fullscreen:
            try:
                self.attributes("-fullscreen", False)
            except tk.TclError:
                pass
            self._fullscreen = False
        self._push_prefs_immediate()

    def _on_player_configure(self, event: tk.Event) -> None:
        if getattr(event, "widget", None) is not self:
            return
        try:
            self._hint_lbl.configure(wraplength=max(320, int(self.winfo_width()) - 48))
        except tk.TclError:
            pass
        if not self._fullscreen:
            try:
                self._last_window_geometry = self.winfo_geometry()
            except tk.TclError:
                pass

    def _style_option_menus(self) -> None:
        p = self.app._pal
        for om in (self.fine_step_menu, self.coarse_step_menu):
            try:
                om.configure(
                    fg_color=p["panel_elev"],
                    button_color=p["cyan_dim"],
                    button_hover_color=p["cyan"],
                    text_color=p["text"],
                    dropdown_fg_color=p["panel"],
                    dropdown_hover_color=p["panel_elev"],
                    dropdown_text_color=p["text"],
                )
            except tk.TclError:
                pass

    def _style_speed_seg(self) -> None:
        p = self.app._pal
        try:
            self.speed_seg.configure(
                fg_color=p["border"],
                selected_color=p["cyan_dim"],
                selected_hover_color=p["cyan"],
                unselected_color=p["panel_elev"],
                unselected_hover_color=p["panel"],
                text_color=p["text"],
            )
        except tk.TclError:
            pass

    def _style_sliders(self) -> None:
        p = self.app._pal
        for s in (self.slider, self.fps_slider):
            try:
                s.configure(
                    fg_color=p["border"],
                    progress_color=p["cyan_dim"],
                    button_color=p["cyan"],
                    button_hover_color=p["cyan_hover"],
                )
            except tk.TclError:
                pass

    def sync_palette_from_app(self) -> None:
        p = dict(self.app._pal)
        try:
            self.configure(fg_color=p["bg"])
        except tk.TclError:
            return
        try:
            self._card.configure(fg_color=p["panel_elev"], border_color=p["border"])
        except tk.TclError:
            pass
        try:
            self.app._style_entry(self.url_entry)
        except tk.TclError:
            pass
        for w in (self._url_title_lbl, self.time_label, self.fps_val):
            try:
                w.configure(text_color=p["text"])
            except tk.TclError:
                pass
        for w in (self._hint_lbl, self._fps_caption, self._fine_lbl, self._coarse_lbl, self._speed_lbl):
            try:
                w.configure(text_color=p["muted"])
            except tk.TclError:
                pass
        try:
            self._hint_lbl.configure(wraplength=max(320, int(self.winfo_width()) - 48))
        except tk.TclError:
            pass
        try:
            # CTkLabel does not support border_width / border_color in this CTk version.
            self.video_label.configure(fg_color=p["panel"])
        except (tk.TclError, ValueError):
            pass
        self._style_option_menus()
        self._style_speed_seg()
        self._style_sliders()
        self._update_time_label()

    def _current_editor_scene_id(self) -> str:
        try:
            scene = getattr(self.app, "current_scene", None) or {}
            sid = str(scene.get("id", "")).strip()
            if sid:
                return sid
        except Exception:
            pass
        try:
            entry = getattr(self.app, "scene_id_entry", None)
            if entry is not None:
                raw = entry.get().strip()
                if re.fullmatch(r"\d+", raw):
                    return raw
        except Exception:
            pass
        return ""

    def _player_scene_id_for_stash(self) -> str:
        from_url = _extract_scene_id(self.url_entry.get().strip())
        if from_url:
            return from_url.strip()
        return (self._current_editor_scene_id() or "").strip()

    def _on_video_context_menu(self, event: tk.Event) -> str:
        menu = tk.Menu(self, tearoff=0)

        def _open() -> None:
            sid = self._player_scene_id_for_stash()
            if not sid:
                messagebox.showinfo(
                    self._tr("marker_player_open_stash_no_scene_title"),
                    self._tr("marker_player_open_stash_no_scene_body"),
                    parent=self,
                )
                return
            self.app.open_scene_in_stash(sid)

        menu.add_command(label=self._tr("context_open_stash"), command=_open)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass
        return "break"

    def _try_initial_autoload(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if not self.url_entry.get().strip():
            return
        self._load_video()

    def _guess_scene_url(self) -> str:
        try:
            scene = getattr(self.app, "current_scene", None) or {}
            sid = str(scene.get("id", "")).strip()
            if not sid:
                return ""
            ep = getattr(self.app.client, "endpoint", "") or ""
            base = ep.rstrip("/")
            if base.lower().endswith("/graphql"):
                base = base[: -len("/graphql")]
            if base:
                return f"{base}/scenes/{sid}"
        except Exception:
            pass
        return ""

    def _on_fps_slider(self, value: float) -> None:
        self._playback_fps = max(1, int(round(float(value))))
        self.fps_val.configure(text=str(self._playback_fps))
        self._schedule_prefs_flush()

    def _reset_url_entry_to_editor_scene(self) -> None:
        try:
            self.url_entry.delete(0, "end")
        except Exception:
            return
        prefill = self._guess_scene_url()
        if prefill:
            self.url_entry.insert(0, prefill)
        else:
            sid_only = self._current_editor_scene_id()
            if sid_only:
                self.url_entry.insert(0, sid_only)

    def sync_scene_from_editor(self) -> None:
        """Main window loaded a new scene (e.g. Tab Scenes): align player URL and reload the local file."""
        try:
            if cv2 is None or not self.winfo_exists():
                return
        except Exception:
            return
        self._reset_url_entry_to_editor_scene()
        raw = self.url_entry.get().strip()
        if not _extract_scene_id(raw):
            return
        self._load_video()

    def _load_video(self) -> None:
        raw = self.url_entry.get().strip()
        sid = _extract_scene_id(raw)
        if not sid:
            messagebox.showwarning(
                self._tr("marker_player_bad_url_title"),
                self._tr("marker_player_bad_url_body"),
                parent=self,
            )
            return
        cur_sid = str((getattr(self.app, "current_scene", None) or {}).get("id", "") or "").strip()

        if sid != cur_sid:
            if not self.app.switch_editor_scene_from_player(sid):
                messagebox.showinfo(
                    self._tr("marker_player_scene_switch_cancelled_title"),
                    self._tr("marker_player_scene_switch_cancelled_body"),
                    parent=self,
                )
                self._reset_url_entry_to_editor_scene()
                return
            data = getattr(self.app, "current_scene", None) or {}
            if str(data.get("id", "")).strip() != sid:
                messagebox.showerror(
                    self._tr("marker_player_load_fail_title"),
                    self._tr("marker_player_scene_sync_failed_body"),
                    parent=self,
                )
                return
        else:
            try:
                data = self.app.client.get_scene_details(sid)
            except Exception as exc:
                messagebox.showerror(self._tr("marker_player_load_fail_title"), str(exc), parent=self)
                return

        files = data.get("files") or []
        path = str(files[0].get("path", "")).strip() if files else ""
        if not path:
            messagebox.showerror(
                self._tr("marker_player_no_path_title"),
                self._tr("marker_player_no_path_body"),
                parent=self,
            )
            return

        self._release_cap()
        path_open = self.app.apply_marker_player_path_map(path)
        cap = _open_cv_video_capture(path_open)
        if not cap.isOpened():
            body = self._tr("marker_player_open_fail_body").format(path=path_open)
            if path_open != path.strip():
                body += "\n\n" + self._tr("marker_player_mapped_from").format(original=path.strip())
            if sys.platform == "win32":
                ps = path_open.strip()
                if ps.startswith("/") and not ps.startswith("//"):
                    body += self._tr("marker_player_remote_path_hint")
            messagebox.showerror(self._tr("marker_player_open_fail_title"), body, parent=self)
            cap.release()
            return

        self._cap = cap
        self._fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if self._fps <= 0.1:
            self._fps = 30.0
        self._total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if self._total_frames <= 0:
            self._total_frames = max(1, int(cap.get(cv2.CAP_PROP_POS_FRAMES) or 1))
        self._width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 640)
        self._height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 360)
        self._current_frame = 0
        self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        # CTkSlider divides by (to - from_) in set(); from_==to causes ZeroDivisionError (e.g. 1-frame clip).
        hi = max(0, self._total_frames - 1)
        to_val = max(1, hi)
        n_steps = max(1, self._total_frames - 1) if self._total_frames > 1 else 1
        self.slider.configure(from_=0, to=to_val, number_of_steps=n_steps)
        self.slider.set(0)
        self._style_sliders()
        self._is_playing = False
        self._pending_start_sec = None
        self._draw_frame()
        self.focus_set()

    def _release_cap(self) -> None:
        self._is_playing = False
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None

    def _on_close(self) -> None:
        self._persist_on_close()
        self._release_cap()
        self.destroy()

    def _current_seconds(self) -> float:
        if self._fps > 0:
            return self._current_frame / self._fps
        return 0.0

    def seek_to_seconds(self, sec: float) -> None:
        """Jump playback to a time (e.g. when a marker is selected in the main Markers tab)."""
        if self._cap is None:
            return
        try:
            s = max(0.0, float(sec))
        except (TypeError, ValueError):
            s = 0.0
        fps = self._fps if self._fps > 0.1 else 30.0
        frame = int(round(s * fps))
        tf = max(0, self._total_frames - 1)
        frame = max(0, min(tf, frame))
        self._current_frame = frame
        self._is_playing = False
        self.slider.configure(command=None)
        self.slider.set(frame)
        self.slider.configure(command=self._on_slider)
        self._draw_frame()

    def _update_time_label(self) -> None:
        sec = self._current_seconds()
        dur = (self._total_frames / self._fps) if self._fps > 0 else 0.0
        self.time_label.configure(
            text=f"{_format_hhmmss(sec)}  ({sec:.3f}s)  /  {_format_hhmmss(dur)}  ·  Frame {self._current_frame + 1}/{max(1, self._total_frames)}"
        )

    def _draw_frame(self) -> None:
        if self._cap is None:
            return
        self._cap.set(cv2.CAP_PROP_POS_FRAMES, self._current_frame)
        ok, frame = self._cap.read()
        if not ok or frame is None:
            return
        if frame.ndim == 2:
            frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2RGB)
        else:
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img_pil = Image.fromarray(frame)

        self.update_idletasks()
        self.video_label.update_idletasks()
        # Fit inside the window minus chrome (URL, hint, time, slider, transport, fps).
        # Old logic used a wide fallback (800px) when the label was still narrow; for
        # portrait/tall videos that made disp_h huge so the CTkLabel min-height pushed
        # all controls below the visible area (only top of the video visible).
        win_w = max(int(self.winfo_width()), 320)
        win_h = max(int(self.winfo_height()), 320)
        reserved_chrome = 420
        avail_w = max(120, win_w - 28)
        avail_h = max(120, win_h - reserved_chrome)
        src_w = max(1, int(self._width))
        src_h = max(1, int(self._height))
        ar = src_w / src_h
        disp_w = int(avail_w)
        disp_h = int(round(disp_w / ar))
        if disp_h > avail_h:
            disp_h = int(avail_h)
            disp_w = max(2, int(round(disp_h * ar)))
        disp_w = max(2, min(disp_w, avail_w))
        disp_h = max(2, min(disp_h, avail_h))

        self._ctk_img = ctk.CTkImage(light_image=img_pil, dark_image=img_pil, size=(disp_w, disp_h))
        self.video_label.configure(image=self._ctk_img)
        self.slider.configure(command=None)
        self.slider.set(self._current_frame)
        self.slider.configure(command=self._on_slider)
        self._update_time_label()

    def _on_slider(self, value: float) -> None:
        if self._cap is None:
            return
        self._is_playing = False
        self._current_frame = int(round(float(value)))
        self._current_frame = max(0, min(self._total_frames - 1, self._current_frame))
        self._draw_frame()

    def _jump_frames(self, delta: int) -> None:
        if self._cap is None:
            return
        self._is_playing = False
        self._current_frame = max(0, min(self._total_frames - 1, self._current_frame + delta))
        self._draw_frame()

    def _toggle_play(self) -> None:
        if self._cap is None:
            return
        self._is_playing = not self._is_playing
        if self._is_playing:
            self._last_tick = time.time()
            self._play_tick()
        else:
            self._draw_frame()

    def _play_tick(self) -> None:
        if not self._is_playing or self._cap is None:
            return
        now = time.time()
        dt = now - self._last_tick
        self._last_tick = now
        effective_fps = float(self._playback_fps) * float(self._playback_speed)
        advance = max(1, int(effective_fps * dt))
        self._current_frame = min(self._total_frames - 1, self._current_frame + advance)
        self._draw_frame()
        if self._current_frame >= self._total_frames - 1:
            self._is_playing = False
            return
        delay_ms = max(1, int(1000 / max(0.25, effective_fps)))
        self.after(delay_ms, self._play_tick)

    def _on_key_press(self, event: tk.Event) -> None:
        keysym = event.keysym
        if keysym == "Escape":
            if self._fullscreen:
                self._toggle_fullscreen()
            return
        if keysym == "F11":
            self._toggle_fullscreen()
            return
        w = event.widget
        if isinstance(w, (ctk.CTkEntry, tk.Entry)):
            return
        if self._cap is None:
            return
        shift = bool(event.state & 0x0001)
        if keysym == "Left":
            self._jump_frames(-(self._coarse_step if shift else self._fine_step))
            return
        if keysym == "Right":
            self._jump_frames(self._coarse_step if shift else self._fine_step)
            return
        ch = (event.char or "").lower()
        if ch == "i":
            self._set_marker_start()
        elif ch == "o":
            self._set_marker_end_and_title()

    def _set_marker_start(self) -> None:
        sec = self._current_seconds()
        self._pending_start_sec = sec
        self.app._set_nav("markers")
        if self.app.marker_editor_selected_marker_id():
            self.app.marker_start_entry.delete(0, "end")
            self.app.marker_start_entry.insert(0, _format_hhmmss(sec))
        else:
            self.app.new_marker_form()
            self.app.marker_start_entry.delete(0, "end")
            self.app.marker_start_entry.insert(0, _format_hhmmss(sec))
        self.app.marker_status.configure(text=self._tr("marker_player_status_i").format(t=_format_hhmmss(sec)))
        self.app._refresh_markers_dirty_ui()

    def _set_marker_end_and_title(self) -> None:
        self.app._set_nav("markers")
        end_sec = self._current_seconds()
        start_sec = self._pending_start_sec
        if start_sec is None:
            if self.app.marker_editor_selected_marker_id():
                start_sec = self.app.marker_form_start_seconds_safe()
            else:
                start_sec = 0.0
        if end_sec < start_sec:
            end_sec = start_sec
        self.app.marker_end_entry.delete(0, "end")
        self.app.marker_end_entry.insert(0, _format_hhmmss(end_sec))
        self.app.marker_start_entry.delete(0, "end")
        self.app.marker_start_entry.insert(0, _format_hhmmss(start_sec))
        init_title = ""
        if self.app.marker_editor_selected_marker_id():
            init_title = self.app.marker_title_entry.get().strip()
        title = simpledialog.askstring(
            self._tr("marker_player_title_dialog_title"),
            self._tr("marker_player_title_dialog_prompt"),
            parent=self.app,
            initialvalue=init_title,
        )
        if title is not None:
            self.app.marker_title_entry.delete(0, "end")
            self.app.marker_title_entry.insert(0, title.strip())
        base_status = self._tr("marker_player_status_o").format(
            a=_format_hhmmss(start_sec), b=_format_hhmmss(end_sec)
        )
        if self.app.marker_editor_selected_marker_id():
            self.app.marker_status.configure(text=base_status)
        elif self.app.prompt_marker_primary_tag_after_player():
            self.app.marker_status.configure(text=base_status)
        else:
            self.app.marker_status.configure(text=f"{base_status} {self._tr('marker_player_primary_cancel_hint')}")
        self._pending_start_sec = None
        self.app._refresh_markers_dirty_ui()
