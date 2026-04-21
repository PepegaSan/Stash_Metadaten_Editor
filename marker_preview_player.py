"""
Optional preview window: load local file path from Stash scene URL, scrub frames,
push start/end times into the main app's Marker tab (I / O keys).
"""

from __future__ import annotations

import math
import re
import time
from typing import Any, Callable, Optional

import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox, simpledialog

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


class MarkerPreviewPlayer(ctk.CTkToplevel):
    def __init__(self, app: Any, get_tr: Callable[[str], str]) -> None:
        super().__init__(app)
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
        self._playback_fps = 12
        self._last_tick = 0.0
        self._ctk_img: Optional[ctk.CTkImage] = None
        self._width = 640
        self._height = 360
        self._pending_start_sec: Optional[float] = None

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=12, pady=(12, 6))
        top.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(top, text=self._tr("marker_player_url_label"), font=("Segoe UI", 13)).grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        self.url_entry = ctk.CTkEntry(top, placeholder_text=self._tr("marker_player_url_ph"))
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=4)
        prefill = self._guess_scene_url()
        if prefill:
            self.url_entry.insert(0, prefill)
        self.url_entry.bind("<Return>", lambda e: self._load_video())
        ctk.CTkButton(top, text=self._tr("marker_player_load_btn"), width=100, command=self._load_video).grid(
            row=0, column=2, padx=(8, 0)
        )

        hint = ctk.CTkLabel(
            self,
            text=self._tr("marker_player_hint"),
            font=("Segoe UI", 11),
            text_color=("gray40", "gray65"),
            wraplength=900,
            justify="left",
        )
        hint.pack(fill="x", padx=12, pady=(0, 6))

        self.video_label = ctk.CTkLabel(self, text="", fg_color=("gray85", "gray18"))
        self.video_label.pack(fill="both", expand=True, padx=12, pady=8)
        self.video_label.bind("<Button-1>", lambda e: self.focus_set())

        self.time_label = ctk.CTkLabel(self, text="—", font=("Segoe UI Semibold", 14))
        self.time_label.pack(fill="x", padx=12, pady=(0, 4))

        self.slider = ctk.CTkSlider(self, from_=0, to=1, number_of_steps=1, command=self._on_slider)
        self.slider.pack(fill="x", padx=12, pady=(0, 8))

        transport = ctk.CTkFrame(self, fg_color="transparent")
        transport.pack(fill="x", padx=12, pady=(0, 8))
        for i, (txt, cmd) in enumerate(
            [
                ("−100", lambda: self._jump_frames(-100)),
                ("−1", lambda: self._jump_frames(-1)),
                ("▶ / ⏸", self._toggle_play),
                ("+1", lambda: self._jump_frames(1)),
                ("+100", lambda: self._jump_frames(100)),
            ]
        ):
            ctk.CTkButton(transport, text=txt, width=72, command=cmd).grid(row=0, column=i, padx=4)

        pf = ctk.CTkFrame(self, fg_color="transparent")
        pf.pack(fill="x", padx=12, pady=(0, 12))
        ctk.CTkLabel(pf, text=self._tr("marker_player_playback_fps")).pack(side="left", padx=(0, 8))
        self.fps_slider = ctk.CTkSlider(pf, from_=1, to=30, number_of_steps=29, width=180, command=self._on_fps_slider)
        self.fps_slider.set(self._playback_fps)
        self.fps_slider.pack(side="left")
        self.fps_val = ctk.CTkLabel(pf, text=str(self._playback_fps))
        self.fps_val.pack(side="left", padx=8)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<KeyPress>", self._on_key_press)
        self.after(100, self.focus_set)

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
        try:
            data = self.app.client.get_scene_details(sid)
            files = data.get("files") or []
            path = str(files[0].get("path", "")).strip() if files else ""
            if not path:
                messagebox.showerror(
                    self._tr("marker_player_no_path_title"),
                    self._tr("marker_player_no_path_body"),
                    parent=self,
                )
                return
        except Exception as exc:
            messagebox.showerror(self._tr("marker_player_load_fail_title"), str(exc), parent=self)
            return

        self._release_cap()
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            messagebox.showerror(
                self._tr("marker_player_open_fail_title"),
                self._tr("marker_player_open_fail_body").format(path=path),
                parent=self,
            )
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
        self.slider.configure(from_=0, to=max(0, self._total_frames - 1), number_of_steps=max(1, self._total_frames - 1))
        self.slider.set(0)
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
        self._release_cap()
        self.destroy()

    def _current_seconds(self) -> float:
        if self._fps > 0:
            return self._current_frame / self._fps
        return 0.0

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

        self.video_label.update_idletasks()
        disp_w = int(self.video_label.winfo_width())
        if disp_w < 80:
            disp_w = 800
        disp_h = int(disp_w * (self._height / max(1, self._width)))
        if disp_h < 60:
            disp_h = 360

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
        advance = max(1, int(self._playback_fps * dt))
        self._current_frame = min(self._total_frames - 1, self._current_frame + advance)
        self._draw_frame()
        if self._current_frame >= self._total_frames - 1:
            self._is_playing = False
            return
        delay_ms = max(1, int(1000 / max(1, self._playback_fps)))
        self.after(delay_ms, self._play_tick)

    def _on_key_press(self, event: tk.Event) -> None:
        if self._cap is None:
            return
        w = event.widget
        if isinstance(w, (ctk.CTkEntry, tk.Entry)):
            return
        keysym = event.keysym
        if keysym == "Left":
            self._jump_frames(-1)
            return
        if keysym == "Right":
            self._jump_frames(1)
            return
        ch = (event.char or "").lower()
        if ch == "i":
            self._set_marker_start()
        elif ch == "o":
            self._set_marker_end_and_title()

    def _set_marker_start(self) -> None:
        sec = self._current_seconds()
        self._pending_start_sec = sec
        self.app.new_marker_form()
        self.app.marker_start_entry.delete(0, "end")
        self.app.marker_start_entry.insert(0, _format_hhmmss(sec))
        self.app._set_nav("markers")
        self.app.marker_status.configure(text=self._tr("marker_player_status_i").format(t=_format_hhmmss(sec)))

    def _set_marker_end_and_title(self) -> None:
        end_sec = self._current_seconds()
        start_sec = self._pending_start_sec
        if start_sec is None:
            start_sec = 0.0
        if end_sec < start_sec:
            end_sec = start_sec
        self.app.marker_end_entry.delete(0, "end")
        self.app.marker_end_entry.insert(0, _format_hhmmss(end_sec))
        self.app.marker_start_entry.delete(0, "end")
        self.app.marker_start_entry.insert(0, _format_hhmmss(start_sec))
        self.app._set_nav("markers")
        title = simpledialog.askstring(
            self._tr("marker_player_title_dialog_title"),
            self._tr("marker_player_title_dialog_prompt"),
            parent=self.app,
        )
        if title is not None:
            self.app.marker_title_entry.delete(0, "end")
            self.app.marker_title_entry.insert(0, title.strip())
        base_status = self._tr("marker_player_status_o").format(
            a=_format_hhmmss(start_sec), b=_format_hhmmss(end_sec)
        )
        if self.app.prompt_marker_primary_tag_after_player():
            self.app.marker_status.configure(text=base_status)
        else:
            self.app.marker_status.configure(text=f"{base_status} {self._tr('marker_player_primary_cancel_hint')}")
        self._pending_start_sec = None
