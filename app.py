"""FrameFlow — a local desktop tool that turns any video into GIF or audio.

Run with:  python app.py
"""

from __future__ import annotations

import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk


ROOT_DIR = Path(__file__).resolve().parent
VENDOR_DIR = ROOT_DIR / "vendor"
if str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _DND_OK = True
    _BaseTk = TkinterDnD.Tk
except Exception:  # pragma: no cover - drag & drop is optional
    _DND_OK = False
    DND_FILES = None
    _BaseTk = tk.Tk

from PIL import Image, ImageTk

import artwork
import engine
from engine import (
    AUDIO_FORMAT_ORDER,
    AUDIO_FORMATS,
    GIF_QUALITIES,
    GIF_QUALITY_ORDER,
    ConversionError,
    ConversionJob,
    ConversionResult,
    ConvertOptions,
    MediaInfo,
    Progress,
    format_bytes,
    format_time,
    parse_time,
)
from theme import (
    ACCENT,
    ACCENT_DIM,
    ACCENT_HOVER,
    ACCENT_INK,
    ACCENT_PRESS,
    ACCENT_SOFT,
    AMBER,
    BG,
    BG_DEEP,
    BLUE,
    BORDER,
    BORDER_HI,
    BORDER_SOFT,
    CARD,
    CARD_ALT,
    DIM,
    FIELD,
    FONT_FAMILY,
    FONT_LATIN,
    FONT_MONO,
    GREEN,
    MUTED,
    RED,
    TEXT,
    TEXT_SOFT,
)
from ui_kit import (
    DropZone,
    ProgressBar,
    RoundedButton,
    Segmented,
    Tooltip,
    bg_of,
    draw_round_rect,
)


APP_NAME = "帧音 FrameFlow"

CODEC_NAMES = {
    "h264": "H.264",
    "hevc": "H.265",
    "h265": "H.265",
    "vp8": "VP8",
    "vp9": "VP9",
    "av1": "AV1",
    "mpeg4": "MPEG-4",
    "mpeg2video": "MPEG-2",
    "mpeg1video": "MPEG-1",
    "msmpeg4v3": "MS MPEG-4",
    "wmv1": "WMV1",
    "wmv2": "WMV2",
    "wmv3": "WMV3 / VC-1",
    "vc1": "VC-1",
    "flv1": "FLV1",
    "h263": "H.263",
    "theora": "Theora",
    "prores": "ProRes",
    "dnxhd": "DNxHD",
    "mjpeg": "MJPEG",
    "gif": "GIF",
    "apng": "APNG",
    "webp": "WebP",
    "rawvideo": "RAW",
    "aac": "AAC",
    "mp3": "MP3",
    "mp2": "MP2",
    "opus": "Opus",
    "vorbis": "Vorbis",
    "flac": "FLAC",
    "pcm_s16le": "PCM 16-bit",
    "pcm_s24le": "PCM 24-bit",
    "pcm_s32le": "PCM 32-bit",
    "pcm_f32le": "PCM 32-bit float",
    "pcm_u8": "PCM 8-bit",
    "wmav1": "WMA v1",
    "wmav2": "WMA v2",
    "alac": "ALAC",
    "ac3": "AC-3",
    "eac3": "E-AC-3",
    "dts": "DTS",
    "amr_nb": "AMR-NB",
    "adpcm_ms": "ADPCM",
}


def codec_label(codec: str, fallback: str = "未知编码") -> str:
    if not codec:
        return fallback
    return CODEC_NAMES.get(codec.lower(), codec.upper())


def channel_label(audio) -> str:
    if audio is None:
        return ""
    layout = (audio.channel_layout or "").lower()
    if layout == "mono" or audio.channels == 1:
        return "单声道"
    if layout == "stereo" or audio.channels == 2:
        return "立体声"
    base = layout.split("(")[0].strip()
    if base and base not in ("unknown", "0 channels"):
        return f"{base} 声道"
    return f"{audio.channels} 声道" if audio.channels else ""


def rate_label(sample_rate: int) -> str:
    if not sample_rate:
        return ""
    return f"{sample_rate / 1000.0:.1f} kHz"


def fps_text(fps: Optional[float]) -> str:
    """Short human friendly fps: 24, 29.97, 23.976."""
    if not fps:
        return ""
    text = f"{float(fps):.3f}".rstrip("0").rstrip(".")
    return text or "0"


def fps_label(fps: Optional[float]) -> str:
    return f"{fps_text(fps)} fps" if fps else "原始帧率"


def output_audio_profile(fmt_key: str, audio) -> tuple[str, int]:
    """Channels / sample rate the chosen output format will actually have."""
    if audio is None:
        return "", 0
    label = channel_label(audio)
    rate = audio.sample_rate or 0
    if fmt_key == "MP3":
        if audio.channels and audio.channels > 2:
            label = "立体声"
        if rate > 48000:
            rate = 48000
    elif fmt_key == "OGG":
        if rate > 48000:
            rate = 48000
    elif fmt_key == "OPUS":
        rate = 48000
    return label, rate


def elide_end_px(text: str, font: tkfont.Font, max_px: float) -> str:
    if font.measure(text) <= max_px:
        return text
    ell = "…"
    if font.measure(ell) > max_px:
        return ""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(text[:mid] + ell) <= max_px:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ell


def elide_middle_px(text: str, font: tkfont.Font, max_px: float) -> str:
    if font.measure(text) <= max_px:
        return text
    ell = "…"
    if max_px <= font.measure(ell) + 10:
        return ell
    # Keep a useful chunk of the end (usually the file name) and of the front.
    tail_budget = (max_px - font.measure(ell)) * 0.58
    tail = ""
    for ch in reversed(text):
        cand = ch + tail
        if font.measure(cand) > tail_budget:
            break
        tail = cand
    head = ""
    for ch in text[: len(text) - len(tail)]:
        cand = head + ch + ell + tail
        if font.measure(cand) > max_px:
            break
        head += ch
    if not tail and not head:
        return ell
    return head.rstrip() + ell + tail


class FrameFlowApp:
    PREVIEW_W, PREVIEW_H = artwork.PREVIEW_SIZE
    MAX_PREVIEW_FRAMES = 120
    MAX_SOURCE_FRAMES = 1260
    MAX_ANIM_SOURCE_PIXELS = 210_000_000

    MEDIA_FILETYPES = [
        (
            "所有支持的媒体",
            "*.mp4 *.mov *.mkv *.avi *.webm *.flv *.wmv *.m4v *.mpg *.mpeg *.mts *.m2ts *.ts "
            "*.3gp *.ogv *.vob *.asf *.rm *.rmvb *.gif *.apng *.webp *.mp3 *.wav *.m4a *.aac "
            "*.flac *.ogg *.opus *.wma *.aiff *.aif *.amr",
        ),
        (
            "视频文件",
            "*.mp4 *.mov *.mkv *.avi *.webm *.flv *.wmv *.m4v *.mpg *.mpeg *.mts *.m2ts *.ts "
            "*.3gp *.ogv *.vob *.asf *.rm *.rmvb *.gif *.apng *.webp",
        ),
        ("音频文件", "*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus *.wma *.aiff *.aif *.amr"),
        ("所有文件", "*.*"),
    ]

    # ------------------------------------------------------------------ init

    def __init__(self, root: tk.Tk):
        self.root = root
        self._closing = False
        self._close_ticks = 0
        self._source_mode: Optional[str] = None
        self._drag_active = False
        self._preview_photo = None
        self._anim_after: Optional[str] = None

        # Data state.
        self.info: Optional[MediaInfo] = None
        self.result: Optional[ConversionResult] = None
        self.mode = "gif"
        self.audio_format_key = "MP3"
        self.audio_bitrate_choice = 192
        self.running = False
        self._cancelling = False
        self.job: Optional[ConversionJob] = None
        self._run_started = 0.0
        self._run_opts: Optional[ConvertOptions] = None
        self._run_output = ""
        self.output_path = ""
        self.manual_output = False
        self._overwrite_confirmed: Optional[str] = None
        self._view = "source"
        self._validated_options: Optional[ConvertOptions] = None
        self._summary_error = ""
        self._last_log = ""
        self._last_dir = ""
        self._thumb_token = 0
        self.gif_photoimages: list[ImageTk.PhotoImage] = []
        self.gif_durations: list[float] = []
        self.gif_note = ""
        self._anim_index = 0
        self._anim_paused = False
        self.source_pil: Optional[Image.Image] = None
        self.source_art: Optional[Image.Image] = None
        self.result_art: Optional[Image.Image] = None
        self.result_gif_info: dict = {}
        self._log_win: Optional[tk.Toplevel] = None

        # Running-info widget references.
        self.run_stage_label: Optional[tk.Label] = None
        self.run_percent_label: Optional[tk.Label] = None
        self.run_bar: Optional[ProgressBar] = None
        self.run_stats_label: Optional[tk.Label] = None
        self.info_hint_label: Optional[tk.Label] = None
        self.copy_btn: Optional[RoundedButton] = None

        self.events: "queue.Queue[tuple]" = queue.Queue()
        self._ffmpeg_ok = engine.ffmpeg_available()
        self._ffmpeg_version = engine.ffmpeg_version() if self._ffmpeg_ok else ""

        self._init_fonts()
        self._init_window()
        self._init_style()
        self.empty_art = artwork.make_empty_banner((self.PREVIEW_W, self.PREVIEW_H))
        self._build_ui()
        self._bind_shortcuts()
        self._setup_dnd()
        self._show_empty_state()
        self._refresh_summary()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(40, self._poll_events)
        self._clean_cache_async()

    def _init_fonts(self) -> None:
        f = FONT_FAMILY
        self.f_title = tkfont.Font(family=f, size=17, weight="bold")
        self.f_brand = tkfont.Font(family=FONT_LATIN, size=9, weight="bold")
        self.f_sub = tkfont.Font(family=f, size=9)
        self.f_card = tkfont.Font(family=f, size=11, weight="bold")
        self.f_body = tkfont.Font(family=f, size=10)
        self.f_body_bold = tkfont.Font(family=f, size=10, weight="bold")
        self.f_small = tkfont.Font(family=f, size=9)
        self.f_small_bold = tkfont.Font(family=f, size=9, weight="bold")
        self.f_tiny = tkfont.Font(family=f, size=8)
        self.f_tiny_bold = tkfont.Font(family=f, size=8, weight="bold")
        self.f_h1 = tkfont.Font(family=f, size=13, weight="bold")
        self.f_h2 = tkfont.Font(family=f, size=12, weight="bold")
        self.f_h3 = tkfont.Font(family=f, size=11, weight="bold")
        self.f_btn = tkfont.Font(family=f, size=10, weight="bold")
        self.f_btn_sm = tkfont.Font(family=f, size=9, weight="bold")
        self.f_percent = tkfont.Font(family=FONT_LATIN, size=22, weight="bold")
        self.f_mono = tkfont.Font(family=FONT_MONO, size=9)
        self.f_combo = (f, 10)
        self.f_combo_small = (f, 9)

    def _init_window(self) -> None:
        root = self.root
        root.title(f"{APP_NAME} · 视频转 GIF / 音频")
        root.configure(bg=BG)
        w, h = 1180, 820
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        x = max((sw - w) // 2, 0)
        y = max((sh - h) // 2 - 16, 0)
        root.geometry(f"{w}x{h}+{x}+{y}")
        root.minsize(w, h)
        root.resizable(False, False)
        try:
            self._icon_photo = ImageTk.PhotoImage(artwork.make_logo(64))
            root.iconphoto(True, self._icon_photo)
        except Exception:
            pass

    def _init_style(self) -> None:
        root = self.root
        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        self.style = style
        style.configure(
            "Dark.TCombobox",
            fieldbackground=FIELD,
            background="#172635",
            foreground=TEXT,
            arrowcolor=MUTED,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=(9, 5, 4, 5),
            arrowsize=13,
            relief="flat",
            selectbackground=FIELD,
            selectforeground=TEXT,
            font=self.f_combo,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[
                ("disabled", "#0E1924"),
                ("readonly", FIELD),
                ("focus", FIELD),
                ("!disabled", FIELD),
            ],
            foreground=[
                ("disabled", "#52657A"),
                ("readonly", TEXT),
                ("focus", TEXT),
                ("!disabled", TEXT),
            ],
            selectbackground=[("readonly", FIELD), ("focus", FIELD), ("!disabled", FIELD)],
            selectforeground=[("readonly", TEXT), ("focus", TEXT), ("!disabled", TEXT)],
            bordercolor=[
                ("disabled", "#182636"),
                ("focus", ACCENT),
                ("active", BORDER_HI),
                ("!disabled", BORDER),
            ],
            lightcolor=[
                ("disabled", "#182636"),
                ("focus", ACCENT),
                ("active", BORDER_HI),
                ("!disabled", BORDER),
            ],
            darkcolor=[
                ("disabled", "#182636"),
                ("focus", ACCENT),
                ("active", BORDER_HI),
                ("!disabled", BORDER),
            ],
            arrowcolor=[("disabled", "#3C4E61"), ("active", ACCENT_HOVER), ("!disabled", MUTED)],
            background=[
                ("disabled", "#111D29"),
                ("active", "#21374D"),
                ("pressed", "#142333"),
                ("!disabled", "#172635"),
            ],
        )
        style.configure(
            "Dark.Vertical.TScrollbar",
            troughcolor=FIELD,
            background="#2A3D52",
            bordercolor=FIELD,
            lightcolor="#2A3D52",
            darkcolor="#2A3D52",
            arrowcolor=MUTED,
            gripcount=0,
            relief="flat",
            width=10,
        )
        style.map(
            "Dark.Vertical.TScrollbar",
            background=[("active", "#3A5673"), ("pressed", ACCENT_DIM)],
            arrowcolor=[("active", ACCENT)],
        )
        for option, value in (
            ("*TCombobox*Listbox.background", "#101B27"),
            ("*TCombobox*Listbox.foreground", TEXT),
            ("*TCombobox*Listbox.selectBackground", ACCENT_DIM),
            ("*TCombobox*Listbox.selectForeground", "#FFFFFF"),
            ("*TCombobox*Listbox.font", self.f_combo),
            ("*TCombobox*Listbox.borderWidth", 0),
            ("*TCombobox*Listbox.highlightThickness", 0),
            ("*TCombobox*Listbox.activeStyle", "none"),
        ):
            root.option_add(option, value)

    # ------------------------------------------------------------------ UI build

    def _build_ui(self) -> None:
        self._build_header()
        self._build_statusbar()
        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=22, pady=(14, 4))
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_columnconfigure(0, minsize=430, weight=0)
        self.body.grid_columnconfigure(1, minsize=688, weight=1)
        self._build_left()
        self._build_right()

    def _build_header(self) -> None:
        header = tk.Frame(self.root, bg=BG, height=72)
        header.pack(fill="x")
        header.pack_propagate(False)
        inner = tk.Frame(header, bg=BG)
        inner.pack(fill="both", expand=True, padx=24)

        self._logo_photo = ImageTk.PhotoImage(artwork.make_logo(42))
        tk.Label(inner, image=self._logo_photo, bg=BG, bd=0).pack(side="left", pady=15)

        title_box = tk.Frame(inner, bg=BG)
        title_box.pack(side="left", padx=(12, 0), pady=13)
        row = tk.Frame(title_box, bg=BG)
        row.pack(anchor="w")
        tk.Label(row, text="帧音", font=self.f_title, fg=TEXT, bg=BG).pack(side="left")
        tk.Label(row, text="FrameFlow", font=self.f_brand, fg=ACCENT, bg=BG).pack(
            side="left", padx=(8, 0), pady=(7, 0)
        )
        tk.Label(
            title_box,
            text="视频转 GIF · 音频提取 · 任意格式与大小",
            font=self.f_sub,
            fg=MUTED,
            bg=BG,
        ).pack(anchor="w", pady=(1, 0))

        right = tk.Frame(inner, bg=BG)
        right.pack(side="right", fill="y")
        self.ffmpeg_pill = tk.Frame(right, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        self.ffmpeg_pill.pack(anchor="e", pady=20)
        pill_inner = tk.Frame(self.ffmpeg_pill, bg=CARD)
        pill_inner.pack(padx=12, pady=5)
        self.ffmpeg_dot = tk.Canvas(
            pill_inner, width=10, height=10, bg=CARD, bd=0, highlightthickness=0
        )
        self.ffmpeg_dot.pack(side="left", padx=(0, 7))
        self._ffmpeg_dot_id = self.ffmpeg_dot.create_oval(1, 1, 9, 9, fill=GREEN, outline="")
        self.ffmpeg_pill_label = tk.Label(
            pill_inner,
            text="",
            font=self.f_small,
            fg=TEXT_SOFT,
            bg=CARD,
            cursor="hand2" if not self._ffmpeg_ok else "",
        )
        self.ffmpeg_pill_label.pack(side="left")
        for widget in (self.ffmpeg_pill, pill_inner, self.ffmpeg_dot, self.ffmpeg_pill_label):
            widget.bind("<Button-1>", self._on_ffmpeg_pill_click)
        if self._ffmpeg_ok:
            self.ffmpeg_pill_label.configure(text=f"FFmpeg {self._ffmpeg_version} · 本地运行")
        else:
            self.ffmpeg_dot.itemconfigure(self._ffmpeg_dot_id, fill=RED)
            self.ffmpeg_pill.configure(highlightbackground="#5B2D35", bg="#1F151A")
            pill_inner.configure(bg="#1F151A")
            self.ffmpeg_dot.configure(bg="#1F151A")
            self.ffmpeg_pill_label.configure(
                text="未找到 FFmpeg · 点击查看安装说明", fg="#FFA0A0", bg="#1F151A"
            )

        tk.Frame(self.root, bg=BORDER_SOFT, height=1).pack(fill="x")

    def _build_statusbar(self) -> None:
        bar = tk.Frame(self.root, bg=BG, height=30)
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)
        inner = tk.Frame(bar, bg=BG)
        inner.pack(fill="both", expand=True, padx=24)
        self.status_dot = tk.Canvas(inner, width=8, height=8, bg=BG, bd=0, highlightthickness=0)
        self.status_dot.pack(side="left")
        self._status_dot_id = self.status_dot.create_oval(0, 0, 7, 7, fill=DIM, outline="")
        self.status_label = tk.Label(inner, text="就绪", font=self.f_small, fg=MUTED, bg=BG)
        self.status_label.pack(side="left", padx=(7, 0))
        right = tk.Frame(inner, bg=BG)
        right.pack(side="right")
        self.log_link = tk.Label(right, text="转换日志", font=self.f_small, fg=DIM, bg=BG, cursor="hand2")
        self.log_link.pack(side="right")
        self.log_link.bind("<Button-1>", lambda _e: self._open_log_window())
        self.log_link.bind("<Enter>", lambda _e: self.log_link.configure(fg=ACCENT_HOVER))
        self.log_link.bind("<Leave>", lambda _e: self._update_log_link())
        # Packed right-to-left: [info text] | [log link]
        sep = tk.Frame(right, bg=BORDER, width=1, height=12)
        sep.pack(side="right", padx=12)
        tk.Label(
            right,
            text="任意格式 · 任意大小 · 全程本地处理",
            font=self.f_tiny,
            fg=DIM,
            bg=BG,
        ).pack(side="right")

    def _build_left(self) -> None:
        self.left = tk.Frame(self.body, bg=BG)
        self.left.grid(row=0, column=0, sticky="new")

        # ---- source card -------------------------------------------------
        self.source_card = tk.Frame(
            self.left,
            bg=CARD,
            width=430,
            height=122,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        self.source_card.pack(fill="x")
        self.source_card.pack_propagate(False)

        self.drop_container = tk.Frame(self.source_card, bg=CARD)
        self.drop_zone = DropZone(self.drop_container, self.choose_file, height=100)
        self.drop_zone.pack(fill="both", expand=True, padx=8, pady=8)

        self.source_loaded = tk.Frame(self.source_card, bg=CARD)
        self.src_thumb_frame = tk.Frame(
            self.source_loaded,
            bg="#080E15",
            width=148,
            height=84,
            highlightbackground=BORDER_SOFT,
            highlightthickness=1,
        )
        self.src_thumb_frame.pack(side="left", padx=(12, 12), pady=12)
        self.src_thumb_frame.pack_propagate(False)
        self.src_thumb_label = tk.Label(self.src_thumb_frame, bg="#080E15", bd=0)
        self.src_thumb_label.place(relx=0.5, rely=0.5, anchor="center")

        self.src_meta = tk.Frame(self.source_loaded, bg=CARD)
        self.src_meta.pack(side="left", fill="both", expand=True, padx=(0, 12), pady=12)
        self.src_name_label = tk.Label(
            self.src_meta,
            text="",
            font=self.f_h3,
            fg=TEXT,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=238,
        )
        self.src_name_label.pack(fill="x", anchor="w")
        self.src_line1 = tk.Label(
            self.src_meta, text="", font=self.f_small, fg=ACCENT_SOFT, bg=CARD, anchor="w"
        )
        self.src_line1.pack(fill="x", anchor="w", pady=(3, 0))
        row = tk.Frame(self.src_meta, bg=CARD)
        row.pack(fill="x", pady=(2, 0))
        self.src_line2 = tk.Label(
            row, text="", font=self.f_small, fg=MUTED, bg=CARD, anchor="w"
        )
        self.src_line2.pack(side="left")
        self.replace_link = tk.Label(
            row, text="更换文件 ›", font=self.f_small_bold, fg=ACCENT, bg=CARD, cursor="hand2"
        )
        self.replace_link.pack(side="right")
        self.replace_link.bind("<Button-1>", lambda _e: self._on_replace_clicked())
        self.replace_link.bind(
            "<Enter>",
            lambda _e: self.replace_link.configure(fg=ACCENT_HOVER) if not self.running else None,
        )
        self.replace_link.bind(
            "<Leave>",
            lambda _e: self.replace_link.configure(fg=DIM if self.running else ACCENT),
        )
        self._src_name_tip = Tooltip(self.src_name_label, "", wraplength=640)

        # ---- settings card -----------------------------------------------
        self.settings_card = tk.Frame(
            self.left, bg=CARD, highlightbackground=BORDER, highlightthickness=1
        )
        self.settings_card.pack(fill="x", pady=(12, 0))
        s = tk.Frame(self.settings_card, bg=CARD)
        s.pack(fill="x", padx=18, pady=(16, 16))

        title_row = tk.Frame(s, bg=CARD)
        title_row.pack(fill="x")
        tk.Label(title_row, text="转换设置", font=self.f_card, fg=TEXT, bg=CARD).pack(side="left")
        self.reset_link = tk.Label(
            title_row, text="恢复默认", font=self.f_small, fg=DIM, bg=CARD, cursor="hand2"
        )
        self.reset_link.pack(side="right")
        self.reset_link.bind("<Button-1>", lambda _e: self._on_reset_clicked())
        self.reset_link.bind(
            "<Enter>",
            lambda _e: self.reset_link.configure(fg=TEXT_SOFT) if not self.running else None,
        )
        self.reset_link.bind("<Leave>", lambda _e: self.reset_link.configure(fg=DIM))

        self.mode_seg = Segmented(
            s,
            [("gif", "转为 GIF"), ("audio", "提取音频")],
            selected="gif",
            command=self._on_mode_change,
            height=38,
        )
        self.mode_seg.pack(fill="x", pady=(12, 14))

        self.options_stack = tk.Frame(s, bg=CARD, height=134)
        self.options_stack.pack(fill="x")
        self.options_stack.pack_propagate(False)
        self._build_gif_panel()
        self._build_audio_panel()

        self.summary_wrap = tk.Frame(
            s, bg="#0D1B20", highlightbackground="#1E3C40", highlightthickness=1
        )
        self.summary_wrap.pack(fill="x", pady=(12, 0))
        self.summary_label = tk.Label(
            self.summary_wrap,
            text="",
            font=self.f_small,
            fg=ACCENT_SOFT,
            bg="#0D1B20",
            anchor="w",
            justify="left",
            wraplength=362,
            padx=10,
            pady=6,
        )
        self.summary_label.pack(fill="x")

        trim_cap = tk.Label(
            s,
            text="截取片段  ·  格式 00:05 / 1:23.5，结束留空到结尾",
            font=self.f_tiny,
            fg=MUTED,
            bg=CARD,
            anchor="w",
        )
        trim_cap.pack(fill="x", pady=(12, 4))
        trow = tk.Frame(s, bg=CARD)
        trow.pack(fill="x")
        trow.grid_columnconfigure(0, weight=1, uniform="trim")
        trow.grid_columnconfigure(2, weight=1, uniform="trim")
        self.start_entry = self._make_entry(trow)
        self.start_entry.grid(row=0, column=0, sticky="ew", ipady=5)
        tk.Label(trow, text="至", font=self.f_small, fg=MUTED, bg=CARD).grid(
            row=0, column=1, padx=8
        )
        self.end_entry = self._make_entry(trow)
        self.end_entry.grid(row=0, column=2, sticky="ew", ipady=5)
        self.clip_label = tk.Label(
            trow, text="片段 —", font=self.f_tiny, fg=DIM, bg=CARD, anchor="e", width=11
        )
        self.clip_label.grid(row=0, column=3, sticky="e", padx=(8, 0))
        for entry in (self.start_entry, self.end_entry):
            entry.bind("<KeyRelease>", self._on_trim_change)
            entry.bind("<FocusOut>", self._on_trim_change)
            entry.bind("<Return>", lambda _e: self._refresh_summary())

        out_cap = tk.Label(s, text="输出文件", font=self.f_tiny, fg=MUTED, bg=CARD, anchor="w")
        out_cap.pack(fill="x", pady=(12, 4))
        orow = tk.Frame(s, bg=CARD)
        orow.pack(fill="x")
        self.output_label = tk.Label(
            orow, text="—", font=self.f_small, fg=TEXT_SOFT, bg=CARD, anchor="w"
        )
        self.output_label.pack(side="left", fill="x", expand=True)
        self.output_tip = Tooltip(self.output_label, "", wraplength=760)
        self.save_btn = RoundedButton(
            orow,
            "另存为…",
            self.choose_output,
            width=74,
            height=30,
            style="secondary",
            font=self.f_small_bold,
            radius=8,
        )
        self.save_btn.pack(side="right", padx=(8, 0))

        # ---- primary button ---------------------------------------------
        self.convert_btn = RoundedButton(
            self.left,
            "开始转换",
            self._on_primary_button,
            width=430,
            height=50,
            style="primary",
            icon="play",
            font=self.f_btn,
            radius=13,
        )
        self.convert_btn.pack(fill="x", pady=(12, 0))
        hint_row = tk.Frame(self.left, bg=BG)
        hint_row.pack(fill="x", pady=(8, 0))
        tk.Label(
            hint_row,
            text="Ctrl+O 选择文件  ·  Ctrl+Enter 开始  ·  Esc 取消",
            font=self.f_tiny,
            fg=DIM,
            bg=BG,
        ).pack(side="left")
        tk.Label(hint_row, text="FFmpeg 驱动", font=self.f_tiny, fg=DIM, bg=BG).pack(side="right")

    def _make_entry(self, parent: tk.Misc) -> tk.Entry:
        return tk.Entry(
            parent,
            bg=FIELD,
            fg=TEXT,
            insertbackground=ACCENT,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=self.f_body,
            selectbackground=ACCENT_DIM,
            selectforeground="#FFFFFF",
            disabledbackground="#0E1924",
            disabledforeground="#52657A",
            width=8,
        )

    def _build_gif_panel(self) -> None:
        panel = tk.Frame(self.options_stack, bg=CARD)
        self.gif_panel = panel
        panel.grid_columnconfigure(0, weight=5, uniform="gifcol")
        panel.grid_columnconfigure(1, weight=4, uniform="gifcol")

        tk.Label(panel, text="宽度（像素）", font=self.f_tiny, fg=MUTED, bg=CARD, anchor="w").grid(
            row=0, column=0, sticky="w", pady=(0, 4)
        )
        self.gif_width_cb = ttk.Combobox(
            panel,
            style="Dark.TCombobox",
            font=self.f_combo,
            values=["原始", "640", "480", "360", "240"],
            state="normal",
            width=10,
        )
        self.gif_width_cb.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        tk.Label(panel, text="帧率（fps）", font=self.f_tiny, fg=MUTED, bg=CARD, anchor="w").grid(
            row=0, column=1, sticky="w", pady=(0, 4)
        )
        self.gif_fps_cb = ttk.Combobox(
            panel,
            style="Dark.TCombobox",
            font=self.f_combo,
            values=["原始", "24", "15", "12", "10", "8", "6", "5"],
            state="normal",
            width=8,
        )
        self.gif_fps_cb.grid(row=1, column=1, sticky="ew")
        tk.Label(panel, text="画质", font=self.f_tiny, fg=MUTED, bg=CARD, anchor="w").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(10, 4)
        )
        self.gif_quality_cb = ttk.Combobox(
            panel,
            style="Dark.TCombobox",
            font=self.f_combo,
            values=[GIF_QUALITIES[k]["label"] for k in GIF_QUALITY_ORDER],
            state="readonly",
            width=20,
        )
        self.gif_quality_cb.grid(row=3, column=0, columnspan=2, sticky="ew")
        self.gif_width_cb.set("640")
        self.gif_fps_cb.set("10")
        self.gif_quality_cb.current(1)
        for cb in (self.gif_width_cb, self.gif_fps_cb, self.gif_quality_cb):
            cb.bind("<<ComboboxSelected>>", self._on_gif_option_change)
        for cb in (self.gif_width_cb, self.gif_fps_cb):
            cb.bind("<KeyRelease>", self._on_gif_option_change)
            cb.bind("<FocusOut>", self._on_gif_option_change)
            cb.bind("<Return>", self._on_gif_option_change)

    def _build_audio_panel(self) -> None:
        panel = tk.Frame(self.options_stack, bg=CARD)
        self.audio_panel = panel
        panel.grid_columnconfigure(0, weight=5, uniform="audiocol")
        panel.grid_columnconfigure(1, weight=4, uniform="audiocol")
        tk.Label(panel, text="音频格式", font=self.f_tiny, fg=MUTED, bg=CARD, anchor="w").grid(
            row=0, column=0, sticky="w", pady=(0, 4)
        )
        self.audio_format_cb = ttk.Combobox(
            panel,
            style="Dark.TCombobox",
            font=self.f_combo,
            values=[AUDIO_FORMATS[k]["label"] for k in AUDIO_FORMAT_ORDER],
            state="readonly",
            width=14,
        )
        self.audio_format_cb.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        tk.Label(panel, text="音质（码率）", font=self.f_tiny, fg=MUTED, bg=CARD, anchor="w").grid(
            row=0, column=1, sticky="w", pady=(0, 4)
        )
        self.audio_bitrate_cb = ttk.Combobox(
            panel,
            style="Dark.TCombobox",
            font=self.f_combo,
            values=["192 kbps"],
            state="readonly",
            width=10,
        )
        self.audio_bitrate_cb.grid(row=1, column=1, sticky="ew")
        self.audio_format_cb.current(0)
        self.audio_bitrate_cb.set("192 kbps")
        tk.Label(
            panel,
            text="无损格式（WAV / FLAC）体积较大；MP3 / M4A 兼容性最好，Opus 体积最小。",
            font=self.f_tiny,
            fg=DIM,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=376,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.audio_format_cb.bind("<<ComboboxSelected>>", self._on_audio_format_change)
        self.audio_bitrate_cb.bind("<<ComboboxSelected>>", self._on_bitrate_change)

    def _build_right(self) -> None:
        self.preview_card = tk.Frame(
            self.body, bg=CARD, highlightbackground=BORDER, highlightthickness=1
        )
        self.preview_card.grid(row=0, column=1, sticky="nsew", padx=(16, 0))
        inner = tk.Frame(self.preview_card, bg=CARD)
        inner.pack(fill="both", expand=True, padx=18, pady=(13, 14))

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text="预览与结果", font=self.f_card, fg=TEXT, bg=CARD).pack(side="left")
        self.view_seg = Segmented(
            head,
            [("source", "原文件"), ("result", "转换结果")],
            selected="source",
            command=self._on_view_change,
            height=28,
            variant="subtle",
            font_size=9,
        )
        # Packed into `head` on the right once a file is loaded.

        self.preview_stack = tk.Frame(inner, bg="#070C12", width=652, height=366)
        self.preview_stack.pack(fill="x", pady=(11, 0))
        self.preview_stack.pack_propagate(False)
        self.preview_label = tk.Label(self.preview_stack, bg="#070C12", bd=0, highlightthickness=0)
        self.preview_label.place(x=0, y=0, relwidth=1, relheight=1)
        self.preview_label.bind("<Button-1>", self._on_preview_click)

        self.info_panel = tk.Frame(inner, bg=CARD)
        self.info_panel.pack(fill="both", expand=True, pady=(11, 0))

    # ------------------------------------------------------------------ shortcuts / DnD

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-o>", self._shortcut_open)
        self.root.bind("<Control-O>", self._shortcut_open)
        self.root.bind("<Control-Return>", self._shortcut_start)
        self.root.bind("<Escape>", self._shortcut_escape)

    def _shortcut_open(self, _event=None):
        self.choose_file()
        return "break"

    def _shortcut_start(self, _event=None):
        self._on_primary_button()
        return "break"

    def _shortcut_escape(self, _event=None):
        if self.running:
            self._cancel_conversion()
        return "break"

    def _setup_dnd(self) -> None:
        if not _DND_OK:
            return
        try:
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self._on_drop)
            self.root.dnd_bind("<<DropEnter>>", self._on_drop_enter)
            self.root.dnd_bind("<<DropLeave>>", self._on_drop_leave)
        except Exception as exc:
            self._set_status(f"拖放功能不可用，请用 Ctrl+O 选择文件（{exc}）", "warning")

    def _on_drop_enter(self, _event=None):
        if not self.running:
            self._set_drag_active(True)

    def _on_drop_leave(self, _event=None):
        if self._drag_active:
            self._set_drag_active(False)
            if self.info is not None:
                self._set_status(f"已载入 {self.info.name}")
            else:
                self._set_status("就绪")

    def _on_drop(self, event):
        raw = getattr(event, "data", "")
        self._set_drag_active(False)
        if self.running:
            self._set_status("正在转换中，请先完成或取消当前任务，再拖入新文件", "warning")
            return
        paths: list[str] = []
        try:
            paths = list(self.root.tk.splitlist(raw))
        except Exception:
            paths = [raw] if raw else []
        files = [p for p in paths if p and os.path.isfile(p)]
        if not files:
            self._set_status("没有找到可读取的文件（请拖入本地媒体文件）", "error")
            return
        multiple = len(files) > 1
        self.load_file(files[0], multi=multiple)

    def _set_drag_active(self, active: bool) -> None:
        self._drag_active = bool(active)
        self.drop_zone.set_drag_active(self._drag_active)
        self.source_card.configure(highlightbackground=ACCENT if self._drag_active else BORDER)
        if self._drag_active:
            self._set_status("松开鼠标即可载入文件", "warning")
        else:
            if self.info is not None:
                self._set_status(f"已载入 {self.info.name}", "success")
            else:
                self._set_status("就绪")

    # ------------------------------------------------------------------ helpers

    def _set_status(self, text: str, tone: str = "normal") -> None:
        colors = {"normal": MUTED, "success": ACCENT, "warning": AMBER, "error": RED}
        dots = {"normal": DIM, "success": GREEN, "warning": AMBER, "error": RED}
        try:
            self.status_label.configure(text=text, fg=colors.get(tone, MUTED))
            self.status_dot.itemconfigure(self._status_dot_id, fill=dots.get(tone, DIM))
        except Exception:
            pass

    def _update_log_link(self) -> None:
        try:
            self.log_link.configure(fg=ACCENT_SOFT if self._last_log.strip() else DIM)
        except Exception:
            pass

    def _link(self, parent: tk.Misc, text: str, command, font=None, fg: str = ACCENT_SOFT):
        lbl = tk.Label(
            parent,
            text=text,
            font=font or self.f_small,
            fg=fg,
            bg=bg_of(parent),
            cursor="hand2",
        )
        lbl.bind("<Button-1>", lambda _e: command())
        lbl.bind("<Enter>", lambda _e: lbl.configure(fg=ACCENT_HOVER))
        lbl.bind("<Leave>", lambda _e: lbl.configure(fg=fg))
        return lbl

    def _footer_button(self, parent: tk.Misc, text: str, command, style: str, width: int) -> RoundedButton:
        btn = RoundedButton(
            parent,
            text,
            command,
            width=width,
            height=34,
            style=style,
            font=self.f_btn_sm,
            radius=9,
        )
        btn.pack(side="left", padx=(0, 8))
        return btn

    def _chip_row(self, parent: tk.Misc, chips: list[tuple[str, str, str]]) -> tk.Frame:
        row = tk.Frame(parent, bg=CARD)
        for text, fg, bg in chips:
            tk.Label(
                row,
                text=text,
                font=self.f_small,
                fg=fg,
                bg=bg,
                padx=8,
                pady=2,
                bd=0,
            ).pack(side="left", padx=(0, 6))
        return row

    def _clear_info(self) -> None:
        for child in self.info_panel.winfo_children():
            child.destroy()
        self.run_stage_label = None
        self.run_percent_label = None
        self.run_bar = None
        self.run_stats_label = None
        self.info_hint_label = None
        self.copy_btn = None

    def _set_source_mode(self, mode: str) -> None:
        if mode == self._source_mode:
            return
        self._source_mode = mode
        self.drop_container.pack_forget()
        self.source_loaded.pack_forget()
        if mode == "loaded":
            self.source_loaded.pack(fill="both", expand=True)
        else:
            self.drop_container.pack(fill="both", expand=True)

    def _show_pil_image(self, pil_img: Optional[Image.Image]) -> None:
        if pil_img is None:
            pil_img = self.empty_art
        if pil_img.size != (self.PREVIEW_W, self.PREVIEW_H):
            pil_img = pil_img.resize((self.PREVIEW_W, self.PREVIEW_H), Image.LANCZOS)
        photo = ImageTk.PhotoImage(pil_img)
        self._preview_photo = photo
        self.preview_label.configure(image=photo)

    def _codec_summary(self, info: MediaInfo) -> str:
        parts = []
        if info.has_video and info.video:
            parts.append(codec_label(info.video.codec))
        if info.has_audio and info.audio:
            parts.append(codec_label(info.audio.codec))
        return " / ".join(parts) if parts else "媒体文件"

    def _update_source_card(self, info: MediaInfo) -> None:
        name = info.name
        display = name if self.f_h3.measure(name) <= 470 else elide_middle_px(name, self.f_h3, 460)
        self.src_name_label.configure(text=display)
        self._src_name_tip.set_text(info.path)
        if info.has_video and info.width:
            line1 = f"{info.width} × {info.height}  ·  {fps_label(info.fps)}"
        elif info.has_audio and info.audio:
            line1 = f"{channel_label(info.audio)}  ·  {rate_label(info.audio.sample_rate)}"
        else:
            line1 = ""
        self.src_line1.configure(text=line1)
        line2 = f"{self._duration_of(info)}  ·  {format_bytes(info.size)}"
        self.src_line2.configure(text=line2)

    def _make_source_thumbnail(self, img: Image.Image) -> None:
        target = (146, 82)
        src = img.convert("RGB")
        bg = artwork.make_blur_backdrop(src, target)
        fg = src.copy()
        fg.thumbnail((target[0] - 8, target[1] - 8), Image.LANCZOS)
        mask = artwork.rounded_mask(fg.size, 5)
        alpha = fg.convert("RGBA")
        alpha.putalpha(mask)
        bg.paste(alpha.convert("RGB"), ((target[0] - fg.width) // 2, (target[1] - fg.height) // 2), mask)
        photo = ImageTk.PhotoImage(bg)
        self._src_thumb_photo = photo
        self.src_thumb_label.configure(image=photo)

    def _duration_of(self, info: MediaInfo) -> str:
        return format_time(info.duration) if info.duration_known else "时长未知"

    def _result_duration_text(self, result: ConversionResult) -> str:
        return format_time(result.duration) if result.duration > 0.0005 else "时长未知"

    def _show_empty_state(self) -> None:
        self._stop_animation()
        self._set_source_mode("drop")
        self._show_mode_panel()
        self.view_seg.pack_forget()
        self._show_pil_image(self.empty_art)
        self.preview_label.configure(cursor="")
        self._show_empty_info()
        self._update_convert_button()

    # ------------------------------------------------------------------ info panel builders

    def _show_empty_info(self) -> None:
        self._clear_info()
        row = tk.Frame(self.info_panel, bg=CARD)
        row.pack(fill="x", pady=(8, 0))
        cards = [
            ("GIF ENGINE", "两遍调色板", "画质干净，体积更小"),
            ("AUDIO", "6 种音频格式", "MP3 / WAV / FLAC / M4A 等 6 种"),
            ("ANY SIZE", "任意格式与大小", "流式处理，不占内存、不上传"),
        ]
        for i, (tag, title, sub) in enumerate(cards):
            row.grid_columnconfigure(i, weight=1, uniform="feature")
            card = tk.Frame(row, bg=CARD_ALT, highlightbackground=BORDER_SOFT, highlightthickness=1)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            inner = tk.Frame(card, bg=CARD_ALT)
            inner.pack(fill="x", padx=12, pady=11)
            tk.Label(inner, text=tag, font=self.f_tiny_bold, fg=ACCENT, bg=CARD_ALT, anchor="w").pack(fill="x")
            tk.Label(inner, text=title, font=self.f_body_bold, fg=TEXT, bg=CARD_ALT, anchor="w").pack(
                fill="x", pady=(4, 0)
            )
            tk.Label(
                inner, text=sub, font=self.f_tiny, fg=MUTED, bg=CARD_ALT, anchor="w", justify="left",
                wraplength=176,
            ).pack(fill="x", pady=(3, 0))
        tk.Label(
            self.info_panel,
            text="一次处理一个文件  ·  不限制时长与分辨率  ·  不收集、不上传任何内容",
            font=self.f_tiny,
            fg=DIM,
            bg=CARD,
        ).pack(pady=(16, 0))

    def _show_source_info(self) -> None:
        if self.info is None:
            return
        info = self.info
        self._clear_info()
        footer = tk.Frame(self.info_panel, bg=CARD)
        footer.pack(side="bottom", fill="x")
        self._footer_button(footer, "打开原文件", self._open_source, "secondary", 108)
        self._footer_button(footer, "打开所在文件夹", self._reveal_source, "secondary", 142)
        tk.Label(
            footer,
            text="在左侧调整参数，然后点击「开始转换」",
            font=self.f_tiny,
            fg=DIM,
            bg=CARD,
        ).pack(side="right")

        name_text = elide_middle_px(info.name, self.f_h2, 612)
        name_lbl = tk.Label(
            self.info_panel, text=name_text, font=self.f_h2, fg=TEXT, bg=CARD, anchor="w"
        )
        name_lbl.pack(fill="x")
        Tooltip(name_lbl, info.path)

        chips: list[tuple[str, str, str]] = []
        if info.has_video:
            if info.width and info.height:
                chips.append((f"{info.width} × {info.height}", TEXT_SOFT, CARD_ALT))
            if info.fps:
                chips.append((fps_label(info.fps), TEXT_SOFT, CARD_ALT))
            chips.append((codec_label(info.video.codec), TEXT_SOFT, CARD_ALT))
        chips.append((self._duration_of(info), TEXT_SOFT, CARD_ALT))
        chips.append((format_bytes(info.size), TEXT_SOFT, CARD_ALT))
        if info.has_audio and info.audio:
            chips.append(
                (
                    f"{codec_label(info.audio.codec)} · {channel_label(info.audio)}",
                    ACCENT_SOFT,
                    "#11302C",
                )
            )
        elif info.has_video:
            chips.append(("无音轨", DIM, CARD_ALT))
        self._chip_row(self.info_panel, chips).pack(fill="x", pady=(9, 0))

        path_lbl = tk.Label(
            self.info_panel,
            text=elide_middle_px(info.path, self.f_small, 620),
            font=self.f_small,
            fg=DIM,
            bg=CARD,
            anchor="w",
        )
        path_lbl.pack(fill="x", pady=(9, 0))
        Tooltip(path_lbl, info.path)

    def _check_icon(self, parent: tk.Misc) -> tk.Canvas:
        c = tk.Canvas(parent, width=22, height=22, bg=CARD, bd=0, highlightthickness=0)
        c.create_oval(1, 1, 21, 21, fill="#143A32", outline="#2C7E69", width=1)
        c.create_line(6.5, 11.5, 10, 15, 15.5, 8, fill="#92F0D9", width=2.2, capstyle="round", joinstyle="round")
        return c

    def _show_result_info(self) -> None:
        res = self.result
        if res is None or self.info is None:
            return
        info = self.info
        self._clear_info()
        footer = tk.Frame(self.info_panel, bg=CARD)
        footer.pack(side="bottom", fill="x")
        if res.mode == "gif":
            primary_text = "打开 GIF"
            open_cmd = self._open_output
        else:
            primary_text = "播放音频"
            open_cmd = self._open_output
        self._footer_button(footer, primary_text, open_cmd, "primary", 104)
        self._footer_button(footer, "打开所在文件夹", self._reveal_output, "secondary", 142)
        self.copy_btn = self._footer_button(footer, "复制路径", self._copy_output_path, "ghost", 86)
        self.info_hint_label = tk.Label(
            footer, text="", font=self.f_tiny, fg=DIM, bg=CARD, anchor="e"
        )
        self.info_hint_label.pack(side="right")
        self._update_anim_hint()

        top = tk.Frame(self.info_panel, bg=CARD)
        top.pack(fill="x")
        self._check_icon(top).pack(side="left")
        tk.Label(top, text="转换完成", font=self.f_h3, fg=ACCENT_SOFT, bg=CARD).pack(
            side="left", padx=(8, 0)
        )
        elapsed_text = f"耗时 {res.elapsed:.1f} 秒" if res.elapsed >= 0.95 else f"耗时 {res.elapsed:.2f} 秒"
        tk.Label(top, text=elapsed_text, font=self.f_small, fg=MUTED, bg=CARD).pack(side="right")

        name_text = elide_middle_px(os.path.basename(res.output_path), self.f_h3, 612)
        name_lbl = tk.Label(
            self.info_panel, text=name_text, font=self.f_h3, fg=TEXT, bg=CARD, anchor="w"
        )
        name_lbl.pack(fill="x", pady=(7, 0))
        Tooltip(name_lbl, res.output_path)

        chips: list[tuple[str, str, str]] = []
        if res.mode == "gif":
            meta = self.result_gif_info or {}
            w = meta.get("width") or res.width
            h = meta.get("height") or res.height
            frames = meta.get("frames") or res.frames
            if w and h:
                chips.append((f"{w} × {h}", TEXT_SOFT, CARD_ALT))
            if res.fps:
                chips.append((fps_label(res.fps), TEXT_SOFT, CARD_ALT))
            if frames:
                chips.append((f"{frames} 帧", TEXT_SOFT, CARD_ALT))
            chips.append((format_bytes(res.size), ACCENT_SOFT, "#11302C"))
            if info.size > 0 and res.size != info.size:
                diff = res.size - info.size
                pct = round(abs(diff) / info.size * 100)
                if pct >= 1:
                    if diff < 0:
                        chips.append((f"较原文件小 {pct}%", ACCENT_SOFT, "#11302C"))
                    else:
                        chips.append((f"较原文件大 {pct}%", AMBER, "#2B2113"))
        else:
            spec = AUDIO_FORMATS.get(res.audio_format, AUDIO_FORMATS["MP3"])
            au = info.audio
            fmt_chip = res.audio_format or spec["label"]
            if not spec["lossless"] and res.audio_bitrate:
                fmt_chip = f"{fmt_chip} · {res.audio_bitrate} kbps"
            chips.append((fmt_chip, ACCENT_SOFT, "#11302C"))
            if spec["lossless"]:
                chips.append(("无损", ACCENT_SOFT, "#11302C"))
            if au:
                ch_out, rate_out = output_audio_profile(res.audio_format, au)
                if ch_out:
                    chips.append((ch_out, TEXT_SOFT, CARD_ALT))
                if rate_out:
                    chips.append((rate_label(rate_out), TEXT_SOFT, CARD_ALT))
            chips.append((self._result_duration_text(res), TEXT_SOFT, CARD_ALT))
            chips.append((format_bytes(res.size), TEXT_SOFT, CARD_ALT))
            if info.size > 0 and res.size != info.size:
                diff = res.size - info.size
                pct = round(abs(diff) / info.size * 100)
                if pct >= 1:
                    if diff < 0:
                        chips.append((f"较原文件小 {pct}%", ACCENT_SOFT, "#11302C"))
                    else:
                        chips.append((f"较原文件大 {pct}%", AMBER, "#2B2113"))
        self._chip_row(self.info_panel, chips).pack(fill="x", pady=(9, 0))

        path_lbl = tk.Label(
            self.info_panel,
            text=elide_middle_px(res.output_path, self.f_small, 620),
            font=self.f_small,
            fg=DIM,
            bg=CARD,
            anchor="w",
        )
        path_lbl.pack(fill="x", pady=(9, 0))
        Tooltip(path_lbl, res.output_path)

    def _show_error_info(self, friendly: str, action: str = "retry") -> None:
        self._clear_info()
        footer = tk.Frame(self.info_panel, bg=CARD)
        footer.pack(side="bottom", fill="x")
        if action == "reselect":
            self._footer_button(footer, "重新选择文件", self.choose_file, "primary", 132)
        self._footer_button(footer, "查看日志", self._open_log_window, "secondary", 108)
        tk.Label(
            footer,
            text="调整左侧参数或更换文件后，再点击「开始转换」" if action != "reselect" else "",
            font=self.f_tiny,
            fg=DIM,
            bg=CARD,
        ).pack(side="right")

        top = tk.Frame(self.info_panel, bg=CARD)
        top.pack(fill="x")
        dot = tk.Canvas(top, width=22, height=22, bg=CARD, bd=0, highlightthickness=0)
        dot.create_oval(1, 1, 21, 21, fill="#3B1E26", outline="#7B3542", width=1)
        dot.create_line(8, 8, 14, 14, fill="#FF9C9C", width=2.2, capstyle="round")
        dot.create_line(14, 8, 8, 14, fill="#FF9C9C", width=2.2, capstyle="round")
        dot.pack(side="left")
        tk.Label(
            top,
            text="无法读取这个文件" if action == "reselect" else "转换失败",
            font=self.f_h3,
            fg="#FF9C9C",
            bg=CARD,
        ).pack(side="left", padx=(8, 0))
        tk.Label(
            self.info_panel,
            text=friendly,
            font=self.f_body,
            fg=TEXT_SOFT,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=620,
        ).pack(fill="x", pady=(10, 0))

    def _show_running_info(self) -> None:
        self._clear_info()
        footer = tk.Frame(self.info_panel, bg=CARD)
        footer.pack(side="bottom", fill="x")
        tk.Label(
            footer,
            text="点击左侧「取消转换」可随时中止，不会留下未完成的文件",
            font=self.f_tiny,
            fg=DIM,
            bg=CARD,
        ).pack(side="left")

        top = tk.Frame(self.info_panel, bg=CARD, height=38)
        top.pack(fill="x")
        top.pack_propagate(False)
        self.run_stage_label = tk.Label(top, text="准备转换…", font=self.f_h3, fg=TEXT, bg=CARD)
        self.run_stage_label.pack(side="left")
        self.run_percent_label = tk.Label(top, text="…", font=self.f_percent, fg=ACCENT, bg=CARD)
        self.run_percent_label.pack(side="right")
        self.run_bar = ProgressBar(self.info_panel, height=11)
        self.run_bar.pack(fill="x", pady=(12, 10))
        self.run_stats_label = tk.Label(
            self.info_panel, text="已用时 00:00", font=self.f_small, fg=MUTED, bg=CARD, anchor="w"
        )
        self.run_stats_label.pack(fill="x")
        note = (
            "GIF 使用两遍调色板算法：先分析色彩，再编码动图。"
            if (self._run_opts is None or self._run_opts.mode == "gif")
            else "正在解码原始音轨并重新编码为所选格式。"
        )
        tk.Label(
            self.info_panel,
            text=note + "全程本地流式处理，大文件也不会占用大量内存。",
            font=self.f_small,
            fg=DIM,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=624,
        ).pack(fill="x", pady=(14, 0))

    # ------------------------------------------------------------------ summary / options

    def _analyze_options(self):
        info = self.info
        if info is None:
            self._summary_error = ""
            return None, "载入文件后，这里会显示输出参数", "dim", "片段 —"
        if not self._ffmpeg_ok:
            msg = "未找到 FFmpeg，无法转换。请点击右上角状态查看安装说明。"
            self._summary_error = msg
            return None, msg, "error", "片段 —"
        try:
            start_s = parse_time(self.start_entry.get())
            end_s = parse_time(self.end_entry.get())
        except ValueError as exc:
            msg = f"截取时间无效：{exc}"
            self._summary_error = msg
            return None, msg, "error", "片段 —"
        try:
            start_v, end_v, clip = engine.normalize_clip(info, start_s, end_s)
        except ValueError as exc:
            msg = str(exc)
            self._summary_error = msg
            return None, msg, "error", "片段 —"
        clip_text = f"片段 {format_time(clip)}" if clip is not None else "片段 时长未知"

        if self.mode == "gif":
            if not info.has_video:
                msg = "这个文件里没有视频画面，无法转换为 GIF。请切换到「提取音频」。"
                self._summary_error = msg
                return None, msg, "error", clip_text
            raw_w = self.gif_width_cb.get().strip().lower().replace("px", "").strip()
            if raw_w in ("", "原始", "original", "源", "默认", "auto"):
                width = None
            else:
                if not re.fullmatch(r"\d+", raw_w) or not (16 <= int(raw_w) <= 8192):
                    msg = "宽度请输入「原始」或 16–8192 之间的整数（像素）"
                    self._summary_error = msg
                    return None, msg, "error", clip_text
                width = int(raw_w)
            raw_f = self.gif_fps_cb.get().strip().lower().replace("fps", "").strip()
            if raw_f in ("", "原始", "original", "源", "默认", "auto"):
                fps = None
            else:
                try:
                    fps = float(raw_f)
                except ValueError:
                    fps = -1.0
                if not (fps is not None and 1.0 <= fps <= 60.0):
                    msg = "帧率请输入「原始」或 1–60 之间的数字"
                    self._summary_error = msg
                    return None, msg, "error", clip_text
            qidx = self.gif_quality_cb.current()
            qkey = GIF_QUALITY_ORDER[qidx if 0 <= qidx < len(GIF_QUALITY_ORDER) else 1]
            opts = ConvertOptions(
                mode="gif", gif_quality=qkey, gif_width=width, gif_fps=fps, start=start_v, end=end_v
            )
            est = engine.estimate_gif(info, opts, clip)
            parts: list[str] = []
            if est["width"] and est["height"]:
                parts.append(f"输出 {est['width']} × {est['height']}")
            if est["fps"]:
                parts.append(f"{fps_text(est['fps'])} fps")
            if est["frames"]:
                parts.append(f"约 {est['frames']} 帧")
            text = " · ".join(parts) if parts else "按原始参数输出 GIF 动图"
            frames = est["frames"] or 0
            pixels = est["pixels"] or 0
            heavy = (
                frames > 360
                or (frames > 0 and pixels * frames > 420_000_000)
                or (pixels > 8_500_000 and frames == 0)
            )
            if heavy:
                text += "\n片段较长或画面较大，GIF 体积会很大；可降低帧率 / 宽度或缩短片段。"
                self._summary_error = ""
                return opts, text, "warning", clip_text
            self._summary_error = ""
            return opts, text, "normal", clip_text

        # Audio mode.
        if not info.has_audio:
            msg = "这个文件没有音轨，无法提取音频。"
            self._summary_error = msg
            return None, msg, "error", clip_text
        fidx = self.audio_format_cb.current()
        key = AUDIO_FORMAT_ORDER[fidx if 0 <= fidx < len(AUDIO_FORMAT_ORDER) else 0]
        spec = AUDIO_FORMATS[key]
        bitrate: Optional[int] = None
        if not spec["lossless"]:
            try:
                bitrate = int(self.audio_bitrate_cb.get().split(" ")[0])
            except ValueError:
                bitrate = spec["default_bitrate"]
            if bitrate not in spec["bitrates"]:
                bitrate = spec["default_bitrate"]
        opts = ConvertOptions(
            mode="audio", audio_format=key, audio_bitrate=bitrate, start=start_v, end=end_v
        )
        au = info.audio
        parts = [spec["label"]]
        if (not spec["lossless"]) and bitrate:
            parts.append(f"{bitrate} kbps")
        if au:
            ch_out, rate_out = output_audio_profile(key, au)
            if ch_out:
                parts.append(ch_out)
            if rate_out:
                parts.append(rate_label(rate_out))
        self._summary_error = ""
        return opts, " · ".join(parts), "normal", clip_text

    def _refresh_summary(self) -> None:
        opts, text, tone, clip_text = self._analyze_options()
        self._validated_options = opts
        palette = {
            "normal": ("#9DEBDC", "#0D1B20", "#1E3C40"),
            "warning": (AMBER, "#231C12", "#54411F"),
            "error": ("#FFA0A0", "#2A171C", "#5C2C33"),
            "dim": (DIM, "#0D1A20", "#1A2E33"),
        }
        fg, bg, border = palette.get(tone, palette["normal"])
        try:
            self.summary_label.configure(text=text, fg=fg, bg=bg)
            self.summary_wrap.configure(bg=bg, highlightbackground=border)
            if clip_text == "片段 —":
                self.clip_label.configure(text=clip_text, fg=DIM)
            else:
                self.clip_label.configure(text=clip_text, fg=ACCENT if tone != "error" else "#FFA0A0")
        except Exception:
            pass
        self._update_convert_button()

    def _update_convert_button(self) -> None:
        if self.running:
            self.convert_btn.set_style("danger")
            self.convert_btn.set_icon("stop")
            self.convert_btn.set_text("取消转换")
            self.convert_btn.set_enabled(not self._cancelling)
        else:
            self.convert_btn.set_style("primary")
            self.convert_btn.set_icon("play")
            self.convert_btn.set_text("开始转换")
            self.convert_btn.set_enabled(
                bool(self._ffmpeg_ok and self.info is not None and self._validated_options is not None)
            )

    def _on_trim_change(self, _event=None) -> None:
        self._refresh_summary()

    def _on_gif_option_change(self, _event=None) -> None:
        if self.running:
            return
        idx = self.gif_quality_cb.current()
        if 0 <= idx < len(GIF_QUALITY_ORDER):
            self.gif_quality_key = GIF_QUALITY_ORDER[idx]
        self._refresh_summary()

    def _current_ext(self) -> str:
        if self.mode == "gif":
            return "gif"
        return AUDIO_FORMATS[self.audio_format_key]["ext"]

    def _recompute_output_path(self, force_auto: bool = False) -> None:
        if self.info is None:
            return
        if force_auto:
            self.manual_output = False
        default = engine.default_output_path(self.info.path, self.mode, self.audio_format_key)
        if not self.manual_output or not self.output_path:
            self.output_path = default
            return
        ext = "." + self._current_ext()
        if os.path.splitext(self.output_path)[1].lower() != ext:
            self.output_path = default
            self.manual_output = False
        self._overwrite_confirmed = None if self._overwrite_confirmed != self.output_path else self._overwrite_confirmed

    def _refresh_output_label(self) -> None:
        path = self.output_path or "—"
        self.output_label.configure(text=elide_middle_px(path, self.f_small, 294))
        self.output_tip.set_text(path if self.output_path else "")

    def _show_mode_panel(self) -> None:
        self.gif_panel.place_forget()
        self.audio_panel.place_forget()
        panel = self.gif_panel if self.mode == "gif" else self.audio_panel
        panel.place(x=0, y=0, relwidth=1, relheight=1)

    def _populate_bitrate_combo(self, key: str, reset_choice: bool = False) -> None:
        spec = AUDIO_FORMATS[key]
        if spec["lossless"]:
            self.audio_bitrate_cb.configure(values=["无损"], state="disabled")
            self.audio_bitrate_cb.set("无损")
            return
        if reset_choice or self.audio_bitrate_choice not in spec["bitrates"]:
            self.audio_bitrate_choice = spec["default_bitrate"]
        self.audio_bitrate_cb.configure(
            values=[f"{b} kbps" for b in spec["bitrates"]], state="readonly"
        )
        self.audio_bitrate_cb.set(f"{self.audio_bitrate_choice} kbps")

    def _reset_controls_for_file(self, info: MediaInfo) -> None:
        disabled: set[str] = set()
        if not info.has_video:
            disabled.add("gif")
        if not info.has_audio:
            disabled.add("audio")
        self.mode_seg.set_disabled(disabled)
        if self.mode in disabled:
            self.mode = "audio" if "audio" not in disabled else "gif"
        self.mode_seg.set_selected(self.mode)
        self._show_mode_panel()

        if info.has_video:
            self.gif_width_cb.set("640" if (info.width and info.width > 640) else "原始")
            self.gif_fps_cb.set("10" if (info.fps and info.fps > 10.5) else "原始")
            self.gif_quality_cb.current(1)
            self.gif_quality_key = "balanced"
        self.audio_format_cb.current(AUDIO_FORMAT_ORDER.index(self.audio_format_key))
        self._populate_bitrate_combo(self.audio_format_key)
        self.start_entry.configure(state="normal")
        self.end_entry.configure(state="normal")
        self.start_entry.delete(0, "end")
        self.start_entry.insert(0, "00:00")
        self.end_entry.delete(0, "end")

    def _on_mode_change(self, value: str) -> None:
        if self.running:
            self.mode_seg.set_selected(self.mode)
            return
        self.mode = value
        self._show_mode_panel()
        self._recompute_output_path()
        self._refresh_output_label()
        self._refresh_summary()

    def _on_audio_format_change(self, _event=None) -> None:
        if self.running:
            return
        idx = self.audio_format_cb.current()
        if 0 <= idx < len(AUDIO_FORMAT_ORDER):
            self.audio_format_key = AUDIO_FORMAT_ORDER[idx]
        self._populate_bitrate_combo(self.audio_format_key)
        self._recompute_output_path()
        self._refresh_output_label()
        self._refresh_summary()

    def _on_bitrate_change(self, _event=None) -> None:
        if self.running:
            return
        try:
            self.audio_bitrate_choice = int(self.audio_bitrate_cb.get().split(" ")[0])
        except ValueError:
            pass
        self._refresh_summary()

    def _on_reset_clicked(self) -> None:
        if self.running or self.info is None:
            return
        info = self.info
        self.start_entry.configure(state="normal")
        self.end_entry.configure(state="normal")
        self.start_entry.delete(0, "end")
        self.start_entry.insert(0, "00:00")
        self.end_entry.delete(0, "end")
        if info.has_video:
            self.gif_width_cb.set("640" if (info.width and info.width > 640) else "原始")
            self.gif_fps_cb.set("10" if (info.fps and info.fps > 10.5) else "原始")
            self.gif_quality_cb.current(1)
            self.gif_quality_key = "balanced"
        self.audio_format_key = "MP3"
        self.audio_format_cb.current(0)
        self.audio_bitrate_choice = AUDIO_FORMATS["MP3"]["default_bitrate"]
        self.audio_bitrate_cb.configure(state="readonly")
        self._populate_bitrate_combo("MP3", reset_choice=True)
        self._recompute_output_path(force_auto=True)
        self._refresh_output_label()
        self._refresh_summary()
        self._set_status("已恢复默认设置")

    # ------------------------------------------------------------------ file selection / loading

    def choose_file(self) -> None:
        if self.running:
            return
        initial = self._last_dir if (self._last_dir and os.path.isdir(self._last_dir)) else (
            os.path.dirname(self.info.path) if self.info else str(Path.cwd())
        )
        path = filedialog.askopenfilename(
            parent=self.root,
            title="选择视频或音频文件",
            filetypes=self.MEDIA_FILETYPES,
            initialdir=initial,
        )
        if path:
            self.load_file(path)

    def _on_replace_clicked(self) -> None:
        if self.running:
            return
        self.choose_file()

    def choose_output(self) -> None:
        if self.running or self.info is None:
            return
        if self.mode == "gif":
            ext = "gif"
            filetypes = [("GIF 动图 (*.gif)", "*.gif"), ("所有文件", "*.*")]
        else:
            spec = AUDIO_FORMATS[self.audio_format_key]
            ext = spec["ext"]
            filetypes = [(f"{spec['label']} (*.{ext})", f"*.{ext}"), ("所有文件", "*.*")]
        if not self.output_path:
            self._recompute_output_path(force_auto=True)
        initial = self.output_path or engine.default_output_path(
            self.info.path, self.mode, self.audio_format_key
        )
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="选择输出位置",
            initialdir=os.path.dirname(os.path.abspath(initial)),
            initialfile=os.path.basename(initial),
            defaultextension="." + ext,
            filetypes=filetypes,
        )
        if not path:
            return
        path = os.path.abspath(path)
        if not path.lower().endswith("." + ext):
            path += "." + ext
        self.output_path = path
        self.manual_output = True
        self._overwrite_confirmed = path if os.path.exists(path) else None
        self._refresh_output_label()
        self._refresh_summary()

    def _make_source_placeholder(self, info: MediaInfo) -> Image.Image:
        badge = (info.ext or "FILE").upper()[:6]
        if info.has_video:
            sub_parts = []
            if info.width and info.height:
                sub_parts.append(f"{info.width} × {info.height}")
            if info.fps:
                sub_parts.append(fps_label(info.fps))
            sub_parts.append(self._duration_of(info))
            return artwork.make_audio_art(
                badge, " · ".join(sub_parts), caption="视频文件 · 正在载入画面预览"
            )
        au = info.audio
        parts = []
        if au:
            if codec_label(au.codec):
                parts.append(codec_label(au.codec))
            if channel_label(au):
                parts.append(channel_label(au))
            if au.sample_rate:
                parts.append(rate_label(au.sample_rate))
        parts.append(self._duration_of(info))
        return artwork.make_audio_art(badge, " · ".join(parts), caption="原始音频文件")

    def load_file(self, path: str, multi: bool = False) -> None:
        if self.running:
            self._set_status("正在转换中，请先完成或取消当前任务", "warning")
            return
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            self._set_status("没有找到该文件", "error")
            return
        self._set_status("正在读取媒体信息…")
        self.root.configure(cursor="watch")
        try:
            self.root.update_idletasks()
        except Exception:
            pass
        try:
            info = engine.probe(path)
        except ConversionError as exc:
            self.root.configure(cursor="")
            self._last_log = exc.detail or exc.friendly
            self._update_log_link()
            if self.info is None:
                self._clear_info()
                self._show_error_info(exc.friendly, action="reselect")
                self.preview_label.configure(image=self._preview_photo or "")
                if not self._preview_photo:
                    self._show_pil_image(self.empty_art)
                self._set_status(f"读取失败：{exc.friendly}", "error")
            else:
                messagebox.showwarning("无法载入文件", exc.friendly, parent=self.root)
                self._set_status("载入失败，已保留当前文件", "error")
            self._update_convert_button()
            return
        except Exception as exc:
            self.root.configure(cursor="")
            self._last_log = traceback.format_exc()
            self._update_log_link()
            if self.info is None:
                self._show_error_info(f"读取文件时发生意外错误：{exc}", action="reselect")
                self._set_status("读取失败", "error")
            else:
                messagebox.showwarning("无法载入文件", f"读取文件时发生意外错误：{exc}", parent=self.root)
            return
        self.root.configure(cursor="")

        # Reset result / animation state for the new file.
        self._stop_animation()
        self.gif_photoimages = []
        self.gif_durations = []
        self.gif_note = ""
        self.result = None
        self.result_art = None
        self.result_gif_info = {}
        self._anim_paused = False
        self._view = "source"
        self._last_dir = os.path.dirname(path)
        self.info = info
        self.manual_output = False
        self._overwrite_confirmed = None
        self._thumb_token += 1
        token = self._thumb_token

        self._set_source_mode("loaded")
        self._update_source_card(info)
        self._set_status("正在准备预览…")
        try:
            self.root.update_idletasks()
        except Exception:
            pass
        self._reset_controls_for_file(info)
        self._recompute_output_path(force_auto=True)
        self._refresh_output_label()

        self.src_thumb_label.configure(image="")
        self._src_thumb_photo = None
        self.view_seg.pack_forget()
        self.view_seg.pack(side="right")
        self.view_seg.set_selected("source")
        self.view_seg.set_disabled({"result"})
        self.view_seg.set_enabled(True)

        self.source_pil = None
        self.source_art = self._make_source_placeholder(info)
        self._show_pil_image(self.source_art)
        self.preview_label.configure(cursor="")
        self._show_source_info()
        self._refresh_summary()
        suffix = " · 一次处理一个文件，已取第一个" if multi else ""
        self._set_status(f"已载入 {info.name}{suffix}", "success")

        if info.has_video:
            self._start_thumb_worker(info, token)
        else:
            self._set_audio_thumb(info)

    def _set_audio_thumb(self, info: MediaInfo) -> None:
        au = info.audio
        art = artwork.make_audio_art(
            (info.ext or "audio").upper()[:6],
            " · ".join(
                p for p in (channel_label(au) if au else "", rate_label(au.sample_rate) if au else "") if p
            )
            or "音频文件",
            caption="原始音频",
            size=(146, 82),
        )
        photo = ImageTk.PhotoImage(art)
        self.src_thumb_label.configure(image=photo)
        self._src_thumb_photo = photo

    def _start_thumb_worker(self, info: MediaInfo, token: int) -> None:
        def worker() -> None:
            thumb_path = None
            try:
                thumb_path = engine.extract_thumbnail(info.path, info, max_width=1280)
            except Exception:
                thumb_path = None
            self.events.put(("thumb", info, token, thumb_path))

        threading.Thread(target=worker, daemon=True, name="thumbnail").start()

    def _handle_thumb(self, info: MediaInfo, token: int, thumb_path: Optional[str]) -> None:
        if token != self._thumb_token or self.info is not info:
            if thumb_path:
                try:
                    os.remove(thumb_path)
                except OSError:
                    pass
            return
        if thumb_path and os.path.isfile(thumb_path):
            try:
                with Image.open(thumb_path) as im:
                    img = im.convert("RGB").copy()
                try:
                    self.source_pil = img
                    self.source_art = artwork.compose_media(img, (self.PREVIEW_W, self.PREVIEW_H))
                except Exception:
                    self.source_art = None
            except Exception:
                self.source_art = None
            finally:
                try:
                    os.remove(thumb_path)
                except OSError:
                    pass
        if self.source_art is None:
            self.source_art = self._make_source_placeholder(info)
        if self.source_pil is not None:
            try:
                self._make_source_thumbnail(self.source_pil)
            except Exception:
                pass
        if self._view == "source" and self.info is info:
            self._show_pil_image(self.source_art)
        if self.info is info and not self.running:
            self._set_status(f"已载入 {info.name}", "success")

    # ------------------------------------------------------------------ conversion control

    def _on_primary_button(self) -> None:
        if self.running:
            self._cancel_conversion()
        else:
            self._start_conversion()

    def _start_conversion(self) -> None:
        if self.running:
            return
        if self.info is None:
            self.choose_file()
            return
        self._refresh_summary()
        opts = self._validated_options
        if opts is None:
            messagebox.showwarning(
                "参数需要调整", self._summary_error or "请检查左侧的转换设置。", parent=self.root
            )
            return
        if not self._ffmpeg_ok:
            self._ffmpeg_missing_dialog()
            return
        out = self.output_path
        if not out:
            self._recompute_output_path(force_auto=True)
            out = self.output_path
            self._refresh_output_label()
        if not out:
            return
        folder = os.path.dirname(os.path.abspath(out))
        if not os.path.isdir(folder):
            messagebox.showerror(
                "输出位置无效",
                f"输出文件夹不存在：\n{folder}\n\n请点击「另存为…」重新选择输出位置。",
                parent=self.root,
            )
            return
        if os.path.exists(out) and self._overwrite_confirmed != out:
            overwrite = messagebox.askyesno(
                "覆盖已有文件",
                f"输出文件已经存在：\n{out}\n\n是否覆盖它？",
                parent=self.root,
            )
            if not overwrite:
                return
        self._overwrite_confirmed = None

        # Enter running state.
        self._stop_animation()
        self.gif_photoimages = []
        self.gif_durations = []
        self.gif_note = ""
        self.result = None
        self.result_art = None
        self.result_gif_info = {}
        self._anim_paused = False
        self._view = "source"
        self._validated_options = None
        self._run_opts = opts
        self._run_output = out
        self._run_started = time.monotonic()
        self.running = True
        self._cancelling = False
        self.job = ConversionJob()
        self.view_seg.set_selected("source")
        self._set_controls_enabled(False)
        self._update_convert_button()
        self.preview_label.configure(cursor="")
        if self.source_art is not None:
            self._show_pil_image(self.source_art)
        self._show_running_info()
        self._set_status("正在转换…")

        job = self.job
        info = self.info
        input_path = info.path

        def on_progress(progress: Progress) -> None:
            self.events.put(("progress", job, progress))

        def worker() -> None:
            try:
                result = engine.convert(
                    input_path, out, opts, info=info, job=job, on_progress=on_progress
                )
                self.events.put(("done", job, result))
            except engine.CancelledError:
                self.events.put(("cancelled", job, None))
            except ConversionError as exc:
                self.events.put(
                    ("error", job, (exc.friendly, exc.detail or "\n".join(job.log_lines)))
                )
            except Exception as exc:  # keep the UI alive
                self.events.put(
                    ("error", job, (f"转换时发生意外错误：{exc}", traceback.format_exc()))
                )

        threading.Thread(target=worker, daemon=True, name="convert").start()

    def _cancel_conversion(self) -> None:
        if not self.running or self.job is None or self._cancelling:
            return
        self._cancelling = True
        self._set_status("正在取消…", "warning")
        try:
            self.job.cancel()
        except Exception:
            pass
        self._update_convert_button()

    def _set_controls_enabled(self, enabled: bool) -> None:
        state_normal = "normal" if enabled else "disabled"
        state_ro = "readonly" if enabled else "disabled"
        self.mode_seg.set_enabled(enabled)
        self.gif_width_cb.configure(state=state_normal)
        self.gif_fps_cb.configure(state=state_normal)
        self.gif_quality_cb.configure(state=state_ro)
        self.audio_format_cb.configure(state=state_ro)
        if AUDIO_FORMATS[self.audio_format_key]["lossless"]:
            self.audio_bitrate_cb.configure(state="disabled")
        else:
            self.audio_bitrate_cb.configure(state=state_ro)
        for entry in (self.start_entry, self.end_entry):
            entry.configure(state=state_normal)
        self.save_btn.set_enabled(enabled)
        self.reset_link.configure(cursor="hand2" if enabled else "arrow")
        self.replace_link.configure(cursor="hand2" if enabled else "arrow")
        self.replace_link.configure(fg=ACCENT if enabled else DIM)
        self.reset_link.configure(fg=DIM)
        self.view_seg.set_enabled(enabled)
        if enabled:
            self.view_seg.set_disabled(set() if self.result is not None else {"result"})
        else:
            self.view_seg.set_disabled({"source", "result"})

    # ------------------------------------------------------------------ events

    def _poll_events(self) -> None:
        if self._closing and not self.root.winfo_exists():
            return
        try:
            while True:
                event = self.events.get_nowait()
                self._handle_event(event)
        except queue.Empty:
            pass
        except Exception:
            traceback.print_exc()
        try:
            self.root.after(40, self._poll_events)
        except Exception:
            pass

    def _handle_event(self, event: tuple) -> None:
        kind = event[0]
        if kind == "thumb":
            _, info, token, thumb_path = event
            self._handle_thumb(info, token, thumb_path)
            return
        if kind not in ("progress", "done", "cancelled", "error"):
            return
        job = event[1]
        if job is not self.job:
            return
        if kind == "progress":
            self._handle_progress(event[2])
        elif kind == "done":
            self._handle_done(event[2])
        elif kind == "cancelled":
            self._handle_cancelled()
        elif kind == "error":
            friendly, detail = event[2]
            self._handle_error(friendly, detail)

    def _handle_progress(self, progress: Progress) -> None:
        if not self.running or self._cancelling or self._closing:
            return
        if self.run_stage_label is None or not self.run_stage_label.winfo_exists():
            return
        stage = progress.stage
        if stage == "palette":
            title = "第 1/2 步 · 分析画面并生成调色板"
        elif stage == "encode":
            title = "第 2/2 步 · 编码 GIF 动图"
        elif stage == "audio":
            title = "正在提取并编码音频"
        elif stage == "done":
            title = "转换完成，正在收尾"
        else:
            title = "正在处理…"
        self.run_stage_label.configure(text=title)
        if progress.overall is None:
            self.run_percent_label.configure(
                text="分析中…" if stage == "palette" else "处理中…",
                font=self.f_small_bold,
            )
        else:
            self.run_percent_label.configure(
                text=f"{int(round(progress.overall))}%", font=self.f_percent
            )
        if self.run_bar is not None:
            self.run_bar.set_progress(progress.overall)
        parts = [f"已用时 {format_time(progress.elapsed)}"]
        if progress.speed is not None:
            parts.append(f"速度 {progress.speed:.1f}×")
        if progress.eta is not None and progress.overall is not None:
            parts.append(f"剩余约 {format_time(progress.eta)}")
        if self.run_stats_label is not None:
            self.run_stats_label.configure(text="   ·   ".join(parts))

    def _handle_cancelled(self) -> None:
        self.running = False
        self._cancelling = False
        self.job = None
        self._run_opts = None
        if self._closing:
            return
        self._set_controls_enabled(True)
        self._view = "source"
        self.view_seg.set_selected("source")
        self._stop_animation()
        if self.info is not None:
            if self.source_art is not None:
                self._show_pil_image(self.source_art)
            self._show_source_info()
        self._refresh_summary()
        self._set_status("已取消转换", "warning")

    def _handle_error(self, friendly: str, detail: str) -> None:
        self.running = False
        self._cancelling = False
        self.job = None
        self._run_opts = None
        self._last_log = detail or friendly
        self._update_log_link()
        if self._closing:
            return
        self._set_controls_enabled(True)
        self._view = "source"
        self.view_seg.set_selected("source")
        self._stop_animation()
        if self.info is not None:
            if self.source_art is not None:
                self._show_pil_image(self.source_art)
            self._show_error_info(friendly, action="retry")
        self._refresh_summary()
        self._set_status("转换失败，详情请查看日志", "error")

    def _handle_done(self, result: ConversionResult) -> None:
        self._last_log = result.log or ""
        self._update_log_link()
        # Build the preview before flipping flags so controls stay disabled meanwhile.
        self._prepare_result_media(result)
        self.running = False
        self._cancelling = False
        self.job = None
        self._run_opts = None
        self.result = result
        if self._closing:
            return
        self._set_controls_enabled(True)
        self._view = "result"
        self.view_seg.set_selected("result")
        self._apply_result_preview()
        self._show_result_info()
        self._refresh_summary()
        self._set_status(f"转换完成 · {os.path.basename(result.output_path)}", "success")

    # ------------------------------------------------------------------ result previews

    def _prepare_result_media(self, result: ConversionResult) -> None:
        self._stop_animation()
        self.gif_photoimages = []
        self.gif_durations = []
        self.result_art = None
        self.gif_note = ""
        self._anim_paused = False
        self.result_gif_info = {}
        if result.mode == "audio":
            spec = AUDIO_FORMATS.get(result.audio_format, AUDIO_FORMATS["MP3"])
            au = self.info.audio if self.info else None
            parts: list[str] = []
            if spec["lossless"]:
                parts.append("无损音频")
            elif result.audio_bitrate:
                parts.append(f"{result.audio_bitrate} kbps")
            if au:
                ch_out, rate_out = output_audio_profile(result.audio_format, au)
                if ch_out:
                    parts.append(ch_out)
                if rate_out:
                    parts.append(rate_label(rate_out))
            parts.append(self._result_duration_text(result))
            self.result_art = artwork.make_audio_art(
                result.audio_format or "AUDIO", " · ".join(parts), caption="转换结果"
            )
            return
        self._prepare_gif_media(result)

    def _prepare_gif_media(self, result: ConversionResult) -> None:
        path = result.output_path
        w, h = self.PREVIEW_W, self.PREVIEW_H
        n_frames = 0
        src_w = src_h = 0
        try:
            with Image.open(path) as im:
                n_frames = int(getattr(im, "n_frames", 1) or 1)
                src_w, src_h = im.size
        except Exception:
            n_frames = 0
        self.result_gif_info = {
            "width": src_w or result.width,
            "height": src_h or result.height,
            "frames": n_frames or result.frames,
        }
        can_animate = (
            n_frames > 1
            and n_frames <= self.MAX_SOURCE_FRAMES
            and src_w * src_h * n_frames <= self.MAX_ANIM_SOURCE_PIXELS
        )
        if can_animate:
            try:
                step = max(1, math.ceil(n_frames / self.MAX_PREVIEW_FRAMES))
                photos: list[ImageTk.PhotoImage] = []
                durations: list[float] = []
                backdrop = None
                first_comp = None
                with Image.open(path) as im:
                    for idx in range(0, n_frames, step):
                        im.seek(idx)
                        raw_duration = im.info.get("duration", 80) or 80
                        try:
                            dur = float(raw_duration) * step
                        except (TypeError, ValueError):
                            dur = 80.0 * step
                        durations.append(min(max(dur, 20.0), 5000.0))
                        frame = im.convert("RGBA")
                        if backdrop is None:
                            flat = Image.new("RGB", frame.size, (10, 14, 20))
                            flat.paste(frame.convert("RGB"), (0, 0), frame.getchannel("A"))
                            backdrop = artwork.make_blur_backdrop(flat, (w, h))
                        comp = artwork.compose_media(frame, (w, h), backdrop=backdrop)
                        if first_comp is None:
                            first_comp = comp
                        photos.append(ImageTk.PhotoImage(comp))
                        del frame, comp
                if photos:
                    self.gif_photoimages = photos
                    self.gif_durations = durations
                    self.result_art = first_comp
                    self.gif_note = "sampled" if step > 1 else "animated"
                    return
            except Exception:
                self.gif_photoimages = []
                self.gif_durations = []
                self.result_art = None
                self.gif_note = ""
        self._static_gif_fallback(result)

    def _static_gif_fallback(self, result: ConversionResult) -> None:
        self.gif_photoimages = []
        self.gif_durations = []
        self.gif_note = "static"
        poster = engine.extract_gif_poster(result.output_path)
        if poster:
            try:
                with Image.open(poster) as im:
                    img = im.convert("RGB").copy()
                self.result_art = artwork.compose_media(img, (self.PREVIEW_W, self.PREVIEW_H))
            except Exception:
                self.result_art = None
            finally:
                try:
                    os.remove(poster)
                except OSError:
                    pass
        if self.result_art is None:
            self.result_art = artwork.make_audio_art(
                "GIF",
                f"{format_bytes(result.size)} · {self._result_duration_text(result)}",
                caption="转换结果",
            )

    # ------------------------------------------------------------------ animation / view switching

    def _stop_animation(self) -> None:
        if self._anim_after is not None:
            try:
                self.root.after_cancel(self._anim_after)
            except Exception:
                pass
            self._anim_after = None

    def _schedule_anim(self) -> None:
        self._stop_animation()
        if (
            not self.gif_photoimages
            or self._view != "result"
            or self.running
            or self._anim_paused
            or self._closing
            or self.result is None
            or self.result.mode != "gif"
        ):
            return
        idx = self._anim_index
        if idx >= len(self.gif_photoimages):
            idx = 0
            self._anim_index = 0
        delay = self.gif_durations[idx] if idx < len(self.gif_durations) else 80.0
        self._anim_after = self.root.after(max(20, int(delay)), self._advance_anim)

    def _advance_anim(self) -> None:
        self._anim_after = None
        if (
            self.running
            or self._view != "result"
            or not self.gif_photoimages
            or self._anim_paused
            or self.result is None
            or self.result.mode != "gif"
        ):
            return
        self._anim_index = (self._anim_index + 1) % len(self.gif_photoimages)
        self._preview_photo = self.gif_photoimages[self._anim_index]
        self.preview_label.configure(image=self._preview_photo)
        self._schedule_anim()

    def _on_preview_click(self, _event=None) -> None:
        if (
            self.running
            or self._view != "result"
            or self.result is None
            or self.result.mode != "gif"
            or not self.gif_photoimages
        ):
            return
        self._anim_paused = not self._anim_paused
        if self._anim_paused:
            self._stop_animation()
        else:
            self._schedule_anim()
        self._update_anim_hint()

    def _update_anim_hint(self) -> None:
        lbl = self.info_hint_label
        if lbl is None or not lbl.winfo_exists():
            return
        if self.result is None or self.result.mode != "gif":
            lbl.configure(text="")
            return
        if not self.gif_photoimages:
            text = "仅显示首帧预览"
        elif self._anim_paused:
            text = "已暂停 · 点击继续"
        elif self.gif_note == "sampled":
            text = "预览抽帧 · 点击暂停"
        else:
            text = "点击动图可暂停"
        lbl.configure(text=text)

    def _apply_result_preview(self) -> None:
        res = self.result
        if res is None:
            return
        if res.mode == "gif" and self.gif_photoimages:
            self._anim_index = 0
            self._anim_paused = False
            self._preview_photo = self.gif_photoimages[0]
            self.preview_label.configure(image=self._preview_photo, cursor="hand2")
            self._schedule_anim()
        else:
            self._anim_paused = False
            art = self.result_art or self.source_art or self.empty_art
            self._show_pil_image(art)
            self.preview_label.configure(cursor="")

    def _apply_source_preview(self) -> None:
        self._stop_animation()
        self._anim_paused = False
        self.preview_label.configure(cursor="")
        art = self.source_art
        if art is None and self.info is not None:
            art = self._make_source_placeholder(self.info)
        self._show_pil_image(art or self.empty_art)

    def _on_view_change(self, value: str) -> None:
        if self.running or self.info is None:
            self.view_seg.set_selected(self._view)
            return
        if value == "result" and self.result is None:
            self.view_seg.set_selected(self._view)
            return
        self._view = value
        if value == "source":
            self._apply_source_preview()
            self._show_source_info()
        else:
            self._apply_result_preview()
            self._show_result_info()

    # ------------------------------------------------------------------ external actions

    def _open_source(self) -> None:
        if self.info is not None:
            self._open_path(self.info.path)

    def _open_output(self) -> None:
        if self.result is not None:
            self._open_path(self.result.output_path)

    def _open_path(self, path: str) -> None:
        try:
            if os.path.isfile(path):
                if os.name == "nt":
                    os.startfile(path)  # type: ignore[attr-defined]
                else:
                    subprocess.Popen(["xdg-open", path])
            else:
                messagebox.showwarning("文件不存在", f"找不到文件：\n{path}", parent=self.root)
        except Exception as exc:
            messagebox.showwarning("无法打开文件", f"无法使用系统默认程序打开：\n{exc}", parent=self.root)

    def _reveal_source(self) -> None:
        if self.info is not None:
            self._reveal_path(self.info.path)

    def _reveal_output(self) -> None:
        if self.result is not None:
            self._reveal_path(self.result.output_path)

    def _reveal_path(self, path: str) -> None:
        try:
            if os.name == "nt":
                if os.path.exists(path):
                    subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
                else:
                    folder = os.path.dirname(os.path.abspath(path))
                    if os.path.isdir(folder):
                        os.startfile(folder)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", path])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(os.path.abspath(path))])
            self._set_status("已在文件管理器中打开")
        except Exception as exc:
            messagebox.showwarning("无法打开文件夹", f"无法打开所在文件夹：\n{exc}", parent=self.root)

    def _copy_output_path(self) -> None:
        if self.result is None:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.result.output_path)
            self.root.update_idletasks()
            self._set_status("输出路径已复制到剪贴板", "success")
            if self.copy_btn is not None and self.copy_btn.winfo_exists():
                self.copy_btn.set_text("已复制")
                btn = self.copy_btn
                self.root.after(1600, lambda: btn.winfo_exists() and btn.set_text("复制路径"))
        except Exception:
            pass

    # ------------------------------------------------------------------ FFmpeg status / log / close

    def _on_ffmpeg_pill_click(self, _event=None) -> None:
        if not self._ffmpeg_ok:
            self._ffmpeg_missing_dialog()

    def _ffmpeg_missing_dialog(self) -> None:
        messagebox.showinfo(
            "需要安装 FFmpeg",
            "本工具使用 FFmpeg 处理音视频，但当前没有找到 ffmpeg 与 ffprobe。\n\n"
            "解决方法（任选一种）：\n"
            "1. 在 PowerShell 中运行：winget install Gyan.FFmpeg\n"
            "   安装后重新打开本工具。\n"
            "2. 下载 FFmpeg，把 ffmpeg.exe 和 ffprobe.exe 放到本工具目录下的 bin 文件夹。\n"
            "3. 把 FFmpeg 的 bin 目录加入系统环境变量 PATH。",
            parent=self.root,
        )

    def _open_log_window(self) -> None:
        if self._log_win is not None:
            try:
                if self._log_win.winfo_exists():
                    self._refresh_log_window()
                    self._log_win.deiconify()
                    self._log_win.lift()
                    self._log_win.focus_force()
                    return
            except Exception:
                pass
            self._log_win = None
        win = tk.Toplevel(self.root)
        self._log_win = win
        win.title("转换日志 · 帧音 FrameFlow")
        win.configure(bg=BG)
        w, h = 900, 600
        x = self.root.winfo_x() + (self.root.winfo_width() - w) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - h) // 2
        win.geometry(f"{w}x{h}+{max(x, 0)}+{max(y, 0)}")
        win.minsize(640, 420)
        win.transient(self.root)
        try:
            win.iconphoto(False, self._icon_photo)
        except Exception:
            pass

        top = tk.Frame(win, bg=BG)
        top.pack(fill="x", padx=20, pady=(16, 10))
        tk.Label(top, text="转换日志", font=self.f_h2, fg=TEXT, bg=BG).pack(side="left")
        self._log_subtitle = tk.Label(
            top, text="最近一次转换的 FFmpeg 命令与输出", font=self.f_small, fg=MUTED, bg=BG
        )
        self._log_subtitle.pack(side="left", padx=(12, 0), pady=(4, 0))

        text_wrap = tk.Frame(win, bg=BG)
        text_wrap.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        self._log_text = tk.Text(
            text_wrap,
            bg=FIELD,
            fg=TEXT_SOFT,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BORDER,
            font=self.f_mono,
            wrap="word",
            padx=12,
            pady=10,
            selectbackground=ACCENT_DIM,
            selectforeground="#FFFFFF",
        )
        scroll = ttk.Scrollbar(
            text_wrap, orient="vertical", command=self._log_text.yview, style="Dark.Vertical.TScrollbar"
        )
        self._log_text.configure(yscrollcommand=scroll.set)
        self._log_text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y", padx=(6, 0))

        bottom = tk.Frame(win, bg=BG)
        bottom.pack(fill="x", padx=20, pady=(0, 16))
        self._log_copy_btn = RoundedButton(
            bottom, "复制日志", self._copy_log, width=108, height=36, style="primary",
            font=self.f_btn_sm, radius=9,
        )
        self._log_copy_btn.pack(side="left")
        close_btn = RoundedButton(
            bottom, "关闭", win.destroy, width=88, height=36, style="secondary",
            font=self.f_btn_sm, radius=9,
        )
        close_btn.pack(side="left", padx=(8, 0))
        tk.Label(
            bottom,
            text="提示：Ctrl+O 选择文件 · Ctrl+Enter 开始转换 · Esc 取消转换",
            font=self.f_tiny,
            fg=DIM,
            bg=BG,
        ).pack(side="right", pady=(8, 0))
        win.bind("<Escape>", lambda _e: win.destroy())
        self._refresh_log_window()

    def _refresh_log_window(self) -> None:
        if self._log_win is None or not hasattr(self, "_log_text"):
            return
        try:
            self._log_text.configure(state="normal")
            self._log_text.delete("1.0", "end")
            content = self._last_log.strip()
            if content:
                self._log_text.insert("1.0", content)
            else:
                self._log_text.insert(
                    "1.0",
                    "暂无日志。\n\n开始一次转换后，这里会显示完整的 FFmpeg 命令、进度输出以及错误详情，方便排查问题。",
                )
            self._log_text.configure(state="disabled")
            self._log_text.yview_moveto(1.0 if content else 0.0)
        except Exception:
            pass

    def _copy_log(self) -> None:
        content = self._last_log.strip() or "暂无日志。"
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(content)
            self.root.update_idletasks()
            if self._log_copy_btn.winfo_exists():
                self._log_copy_btn.set_text("已复制")
                btn = self._log_copy_btn
                self.root.after(1600, lambda: btn.winfo_exists() and btn.set_text("复制日志"))
        except Exception:
            pass

    def _clean_cache_async(self) -> None:
        def run() -> None:
            try:
                cache = Path(engine._cache_dir())
                cutoff = time.time() - 2 * 86400
                for item in cache.iterdir():
                    try:
                        if item.is_file() and item.stat().st_mtime < cutoff:
                            item.unlink()
                    except OSError:
                        pass
            except Exception:
                pass

        threading.Thread(target=run, daemon=True, name="cache-clean").start()

    def _on_close(self) -> None:
        if self._closing:
            return
        if self.running and self.job is not None:
            if not messagebox.askyesno(
                "退出确认",
                "正在转换中，退出将取消当前任务。\n确定要退出吗？",
                parent=self.root,
            ):
                return
            self._closing = True
            self._cancelling = True
            try:
                self.job.cancel()
            except Exception:
                pass
            self._close_ticks = 0
            self._finish_close()
            return
        self._closing = True
        self._stop_animation()
        try:
            self.root.destroy()
        except Exception:
            pass

    def _finish_close(self) -> None:
        try:
            if not self.root.winfo_exists():
                return
        except Exception:
            return
        if self.running and self._close_ticks < 25:
            self._close_ticks += 1
            self.root.after(100, self._finish_close)
            return
        self._stop_animation()
        try:
            self.root.destroy()
        except Exception:
            pass


def main() -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FrameFlow.VideoToolkit")
        except Exception:
            pass
    root = _BaseTk()
    app = FrameFlowApp(root)
    if len(sys.argv) > 1:
        start_path = sys.argv[1]
        if os.path.isfile(start_path):
            root.after(250, lambda: app.load_file(start_path))
    root.mainloop()


if __name__ == "__main__":
    main()
