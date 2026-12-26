"""Custom tkinter widgets for FrameFlow (no external images needed)."""

from __future__ import annotations

import math
import time
import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, Iterable, Optional, Sequence

from theme import (
    ACCENT,
    ACCENT_HOVER,
    ACCENT_INK,
    ACCENT_PRESS,
    BORDER,
    BORDER_HI,
    BORDER_SOFT,
    CARD,
    DIM,
    FIELD,
    FONT_FAMILY,
    MUTED,
    TEXT,
    TEXT_SOFT,
)


def bg_of(widget: tk.Misc, default: str = CARD) -> str:
    try:
        value = widget.cget("bg")
        return str(value) if value else default
    except Exception:
        return default


def round_rect_points(x1: float, y1: float, x2: float, y2: float, radius: float, steps: int = 9) -> list[float]:
    r = max(0.0, min(radius, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    if r <= 0.5:
        return [x1, y1, x2, y1, x2, y2, x1, y2]
    pts: list[float] = []
    corners = [
        (x2 - r, y1 + r, -90.0),
        (x2 - r, y2 - r, 0.0),
        (x1 + r, y2 - r, 90.0),
        (x1 + r, y1 + r, 180.0),
    ]
    for cx, cy, start in corners:
        for i in range(steps + 1):
            angle = math.radians(start + 90.0 * i / steps)
            pts.extend([cx + r * math.cos(angle), cy + r * math.sin(angle)])
    return pts


def draw_round_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    fill: str,
    outline: Optional[str] = None,
    width: int = 1,
    tags: Optional[str] = None,
) -> int:
    if x2 <= x1 or y2 <= y1:
        return 0
    outline = outline or fill
    pts = round_rect_points(x1, y1, x2, y2, radius)
    return canvas.create_polygon(pts, fill=fill, outline=outline, width=width, tags=tags or ())


# ---------------------------------------------------------------------------
# Tooltip
# ---------------------------------------------------------------------------


class Tooltip:
    def __init__(self, widget: tk.Misc, text: str = "", delay: int = 420, wraplength: int = 600):
        self.widget = widget
        self.text = text
        self.delay = delay
        self.wraplength = wraplength
        self._after: Optional[str] = None
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._on_destroy, add="+")

    def set_text(self, text: str) -> None:
        self.text = text

    def _cancel(self) -> None:
        if self._after is not None:
            try:
                self.widget.after_cancel(self._after)
            except Exception:
                pass
            self._after = None

    def _schedule(self, _event=None) -> None:
        self._cancel()
        if self.text:
            self._after = self.widget.after(self.delay, self._show)

    def _show(self) -> None:
        self._after = None
        if not self.text or not self.widget.winfo_exists():
            return
        self._hide()
        try:
            x = self.widget.winfo_pointerx() + 12
            y = self.widget.winfo_pointery() + 18
            tip = tk.Toplevel(self.widget)
            tip.wm_overrideredirect(True)
            tip.attributes("-topmost", True)
            frame = tk.Frame(tip, bg="#354A61", padx=1, pady=1)
            frame.pack()
            tk.Label(
                frame,
                text=self.text,
                bg="#182634",
                fg=TEXT,
                font=(FONT_FAMILY, 9),
                padx=9,
                pady=5,
                justify="left",
                wraplength=self.wraplength,
            ).pack()
            tip.update_idletasks()
            sw = tip.winfo_screenwidth()
            sh = tip.winfo_screenheight()
            tw = tip.winfo_reqwidth()
            th = tip.winfo_reqheight()
            x = max(6, min(x, sw - tw - 8))
            y = max(6, min(y, sh - th - 8))
            tip.geometry(f"+{x}+{y}")
            self._tip = tip
        except Exception:
            self._tip = None

    def _hide(self, _event=None) -> None:
        self._cancel()
        if self._tip is not None:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None

    def _on_destroy(self, event) -> None:
        if event.widget is self.widget:
            self._hide()


# ---------------------------------------------------------------------------
# Rounded button
# ---------------------------------------------------------------------------


_BUTTON_STYLES: dict[str, dict] = {
    "primary": {
        "fill": ACCENT,
        "hover": ACCENT_HOVER,
        "press": ACCENT_PRESS,
        "fg": ACCENT_INK,
        "border": "",
        "dis_fill": "#193A39",
        "dis_fg": "#5F8481",
        "dis_border": "",
    },
    "secondary": {
        "fill": "#1A2A3B",
        "hover": "#23394F",
        "press": "#152433",
        "fg": TEXT,
        "border": BORDER_HI,
        "dis_fill": "#121E2A",
        "dis_fg": "#4D6074",
        "dis_border": "#1C2C3C",
    },
    "ghost": {
        "fill": "",
        "hover": "#192838",
        "press": "#14212F",
        "fg": TEXT_SOFT,
        "border": "",
        "dis_fill": "",
        "dis_fg": "#4D6074",
        "dis_border": "",
    },
    "danger": {
        "fill": "#3C1F29",
        "hover": "#522A36",
        "press": "#321821",
        "fg": "#FF9292",
        "border": "#7C3646",
        "dis_fill": "#24171D",
        "dis_fg": "#6D4A52",
        "dis_border": "#35232A",
    },
}


class RoundedButton(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Optional[Callable[[], None]] = None,
        *,
        width: int = 120,
        height: int = 36,
        style: str = "secondary",
        icon: Optional[str] = None,
        font: Optional[tkfont.Font] = None,
        font_size: int = 10,
        radius: Optional[int] = None,
    ):
        super().__init__(
            parent,
            width=width,
            height=height,
            bd=0,
            highlightthickness=0,
            bg=bg_of(parent),
            cursor="hand2",
            takefocus=1,
        )
        self._command = command
        self._text = text
        self._style = style
        self._icon = icon
        self._radius = radius if radius is not None else 10
        self._font = font or tkfont.Font(family=FONT_FAMILY, size=font_size, weight="bold")
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._cw = width
        self._ch = height
        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Return>", self._on_key)
        self.bind("<space>", self._on_key)
        self._redraw()

    def _on_configure(self, event) -> None:
        self._cw = max(event.width, 1)
        self._ch = max(event.height, 1)
        self._redraw()

    def set_text(self, text: str) -> None:
        if text == self._text:
            return
        self._text = text
        self._redraw()

    def set_style(self, style: str) -> None:
        if style == self._style:
            return
        self._style = style
        self._redraw()

    def set_icon(self, icon: Optional[str]) -> None:
        if icon == self._icon:
            return
        self._icon = icon
        self._redraw()

    def set_enabled(self, enabled: bool) -> None:
        if enabled == self._enabled:
            self.configure(cursor="hand2" if self._enabled else "arrow")
            return
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if self._enabled else "arrow")
        if not self._enabled:
            self._hover = False
            self._pressed = False
        self._redraw()

    def _on_enter(self, _event=None) -> None:
        if not self._enabled:
            return
        self._hover = True
        self._redraw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_press(self, event) -> None:
        if not self._enabled:
            return
        if 0 <= event.x <= self._cw and 0 <= event.y <= self._ch:
            self._pressed = True
            self._redraw()
            try:
                self.focus_set()
            except Exception:
                pass

    def _on_release(self, event) -> None:
        if not self._enabled:
            return
        was_pressed = self._pressed
        self._pressed = False
        self._redraw()
        if was_pressed and 0 <= event.x <= self._cw and 0 <= event.y <= self._ch:
            if self._command is not None:
                self._command()

    def _on_key(self, _event=None):
        if self._enabled and self._command is not None:
            self._command()
        return "break"

    def _redraw(self) -> None:
        self.delete("all")
        spec = _BUTTON_STYLES.get(self._style, _BUTTON_STYLES["secondary"])
        base = bg_of(self, CARD)
        if self._enabled:
            if self._pressed:
                fill = spec["press"]
            elif self._hover:
                fill = spec["hover"]
            else:
                fill = spec["fill"]
            fg = spec["fg"]
            border = spec["border"]
            if not fill:
                fill = base
            if not border:
                border = fill
        else:
            fill = spec["dis_fill"] or base
            fg = spec["dis_fg"]
            border = spec["dis_border"] or fill
        w, h = self._cw, self._ch
        draw_round_rect(self, 0, 0, w - 1, h - 1, self._radius, fill, border, 1)
        font = self._font
        try:
            text_w = font.measure(self._text)
        except Exception:
            text_w = len(self._text) * 12
        icon_w = 9 if self._icon else 0
        gap = 8 if self._icon else 0
        start = (w - (text_w + icon_w + gap)) / 2.0
        if self._icon == "play":
            cy = h / 2.0
            x = start
            self.create_polygon(
                [x, cy - 5.5, x, cy + 5.5, x + 8.5, cy], fill=fg, outline=fg, width=1
            )
        elif self._icon == "stop":
            cy = h / 2.0
            x = start
            draw_round_rect(self, x, cy - 4.5, x + 8.5, cy + 4.5, 2, fg, fg, 1)
        self.create_text(
            w / 2.0 + (icon_w + gap) / 2.0,
            h / 2.0 - 0.5,
            text=self._text,
            font=font,
            fill=fg,
            anchor="center",
        )


# ---------------------------------------------------------------------------
# Segmented control
# ---------------------------------------------------------------------------


class Segmented(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        options: Sequence[tuple[str, str]],
        selected: Optional[str] = None,
        command: Optional[Callable[[str], None]] = None,
        *,
        height: int = 38,
        variant: str = "accent",
        font_size: int = 10,
    ):
        super().__init__(
            parent,
            width=120,
            height=height,
            bd=0,
            highlightthickness=0,
            bg=bg_of(parent),
            cursor="hand2",
        )
        self.options = list(options)
        self.selected = selected if selected is not None else self.options[0][0]
        self.command = command
        self.variant = variant
        self.disabled: set[str] = set()
        self._all_disabled = False
        self._hover: Optional[int] = None
        self._cw = 120
        self._ch = height
        self._font = tkfont.Font(family=FONT_FAMILY, size=font_size, weight="normal")
        self._font_bold = tkfont.Font(family=FONT_FAMILY, size=font_size, weight="bold")
        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self._redraw()

    def _on_configure(self, event) -> None:
        self._cw = max(event.width, 1)
        self._ch = max(event.height, 1)
        self._redraw()

    def _usable(self) -> tuple[float, float]:
        pad = 3.0
        return pad, (self._cw - 2 * pad) / max(1, len(self.options))

    def _hit(self, x: float) -> Optional[int]:
        pad, seg_w = self._usable()
        if x < pad or x > self._cw - pad:
            return None
        idx = int((x - pad) // seg_w)
        if 0 <= idx < len(self.options):
            return idx
        return None

    def _option_enabled(self, value: str) -> bool:
        return not self._all_disabled and value not in self.disabled

    def set_selected(self, value: str) -> None:
        if any(v == value for v, _ in self.options):
            self.selected = value
            self._redraw()

    def get_selected(self) -> str:
        return self.selected

    def set_disabled(self, values: Iterable[str]) -> None:
        self.disabled = set(values)
        self._redraw()

    def set_enabled(self, enabled: bool) -> None:
        self._all_disabled = not enabled
        if not enabled:
            self._hover = None
        self.configure(cursor="hand2" if enabled else "arrow")
        self._redraw()

    def _on_motion(self, event) -> None:
        idx = self._hit(event.x)
        if idx is not None and not self._option_enabled(self.options[idx][0]):
            idx = None
        if idx != self._hover:
            self._hover = idx
            self._redraw()

    def _on_leave(self, _event=None) -> None:
        if self._hover is not None:
            self._hover = None
            self._redraw()

    def _on_click(self, event) -> None:
        idx = self._hit(event.x)
        if idx is None:
            return
        value = self.options[idx][0]
        if not self._option_enabled(value):
            return
        if value == self.selected:
            return
        self.selected = value
        self._redraw()
        if self.command is not None:
            self.command(value)

    def _redraw(self) -> None:
        self.delete("all")
        w, h = self._cw, self._ch
        if w < 8 or h < 8:
            return
        subtle = self.variant == "subtle"
        track_fill = "#0B141D" if subtle else FIELD
        track_outline = BORDER_SOFT if subtle else BORDER
        radius = min(10, (h - 2) / 2.0)
        draw_round_rect(self, 0, 0, w - 1, h - 1, radius, track_fill, track_outline, 1)
        pad, seg_w = self._usable()
        pill_radius = max(4.0, min(9.0, (h - 8) / 2.0))
        n = len(self.options)
        for idx, (value, label) in enumerate(self.options):
            x1 = pad + idx * seg_w + 2
            x2 = pad + (idx + 1) * seg_w - 2
            enabled = self._option_enabled(value)
            is_selected = value == self.selected
            if is_selected:
                if subtle:
                    fill, outline, fg = "#22364B", "#3A5874", TEXT
                else:
                    if not enabled:
                        fill, outline, fg = "#1D3B3B", "#1D3B3B", "#799693"
                    else:
                        fill, outline, fg = ACCENT, ACCENT, ACCENT_INK
                draw_round_rect(self, x1, 3, x2, h - 4, pill_radius, fill, outline, 1)
                font = self._font_bold
            else:
                if not enabled:
                    fg = "#44566A"
                elif self._hover == idx:
                    fg = TEXT_SOFT
                    hover_fill = "#172635" if subtle else "#13212E"
                    draw_round_rect(self, x1, 3, x2, h - 4, pill_radius, hover_fill, hover_fill, 1)
                else:
                    fg = MUTED
                font = self._font
            self.create_text(
                (x1 + x2) / 2.0 + 1,
                h / 2.0 - 0.5,
                text=label,
                font=font,
                fill=fg,
                anchor="center",
            )


# ---------------------------------------------------------------------------
# Progress bar
# ---------------------------------------------------------------------------


class ProgressBar(tk.Canvas):
    def __init__(self, parent: tk.Misc, height: int = 12):
        super().__init__(
            parent, width=120, height=height, bd=0, highlightthickness=0, bg=bg_of(parent)
        )
        self._cw = 120
        self._ch = height
        self._overall: Optional[float] = 0.0
        self._indeterminate = False
        self._pulse_after: Optional[str] = None
        self._anim_start = time.monotonic()
        self.bind("<Configure>", self._on_configure)
        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _on_configure(self, event) -> None:
        self._cw = max(event.width, 1)
        self._redraw()

    def _on_destroy(self, event) -> None:
        if event.widget is self:
            self._stop_pulse()

    def set_progress(self, overall: Optional[float]) -> None:
        if overall is None:
            self._overall = None
            if not self._indeterminate:
                self._indeterminate = True
                self._anim_start = time.monotonic()
                self._start_pulse()
        else:
            self._overall = max(0.0, min(100.0, float(overall)))
            if self._indeterminate:
                self._indeterminate = False
                self._stop_pulse()
        self._redraw()

    def _start_pulse(self) -> None:
        self._stop_pulse()

        def tick() -> None:
            if not self._indeterminate or not self.winfo_exists():
                self._pulse_after = None
                return
            self._redraw()
            self._pulse_after = self.after(30, tick)

        self._pulse_after = self.after(30, tick)

    def _stop_pulse(self) -> None:
        if self._pulse_after is not None:
            try:
                self.after_cancel(self._pulse_after)
            except Exception:
                pass
            self._pulse_after = None

    def _redraw(self) -> None:
        self.delete("all")
        w, h = self._cw, self._ch
        if w < 4 or h < 2:
            return
        r = h / 2.0
        draw_round_rect(self, 0, 0, w - 1, h - 1, r, "#0A141D", "#1B2D3E", 1)
        inner_w = w - 2
        if self._indeterminate:
            seg = max(36.0, inner_w * 0.28)
            period = 1.25
            phase = ((time.monotonic() - self._anim_start) % period) / period
            x = 1 + phase * (inner_w + seg) - seg
            x1 = max(1.0, x)
            x2 = min(w - 1.0, x + seg)
            if x2 - x1 >= 4:
                draw_round_rect(self, x1, 1, x2, h - 1, (h - 2) / 2.0, ACCENT, ACCENT, 1)
        elif self._overall is not None and self._overall > 0:
            frac = self._overall / 100.0
            fill_w = max(float(h), inner_w * frac)
            fill_w = min(fill_w, float(inner_w))
            draw_round_rect(self, 1, 1, 1 + fill_w, h - 1, (h - 2) / 2.0, ACCENT, ACCENT, 1)
            if fill_w > 14:
                hi_w = fill_w - 10
                draw_round_rect(self, 4, 2.5, 4 + hi_w, 2.5 + max(1.5, (h - 2) * 0.28), 1.5, "#95F4E2", "#95F4E2", 1)


# ---------------------------------------------------------------------------
# Drop zone
# ---------------------------------------------------------------------------


class DropZone(tk.Canvas):
    def __init__(self, parent: tk.Misc, command: Callable[[], None], height: int = 104):
        super().__init__(
            parent,
            width=380,
            height=height,
            bd=0,
            highlightthickness=0,
            bg=bg_of(parent),
            cursor="hand2",
        )
        self._command = command
        self._cw = 380
        self._ch = height
        self._drag = False
        self._hover = False
        self._title_font = tkfont.Font(family=FONT_FAMILY, size=11, weight="bold")
        self._sub_font = tkfont.Font(family=FONT_FAMILY, size=9)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self._redraw()

    def _on_configure(self, event) -> None:
        self._cw = max(event.width, 1)
        self._ch = max(event.height, 1)
        self._redraw()

    def set_drag_active(self, active: bool) -> None:
        if self._drag != active:
            self._drag = active
            self._redraw()

    def _on_click(self, _event=None) -> None:
        self._command()

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w, h = self._cw, self._ch
        if w < 20 or h < 20:
            return
        if self._drag:
            fill, outline, width = "#10292A", ACCENT, 2
        elif self._hover:
            fill, outline, width = "#0F1D29", BORDER_HI, 1
        else:
            fill, outline, width = "#0D1620", BORDER, 1
        draw_round_rect(self, 1, 1, w - 2, h - 2, 12, fill, outline, width)
        cx = w / 2.0
        icon_cy = max(26.0, h * 0.24)
        r = 16.0
        self.create_oval(
            cx - r, icon_cy - r, cx + r, icon_cy + r,
            fill="#1A4642" if (self._drag or self._hover) else "#153633",
            outline="#2D6D66", width=1,
        )
        arrow_color = ACCENT
        self.create_line(cx, icon_cy - 8, cx, icon_cy + 5, fill=arrow_color, width=2, capstyle="round")
        self.create_polygon(
            cx - 5.5, icon_cy + 2, cx + 5.5, icon_cy + 2, cx, icon_cy + 8.5,
            fill=arrow_color, outline=arrow_color,
        )
        title = "松开鼠标载入文件" if self._drag else "把视频或音频拖到这里"
        self.create_text(cx, h * 0.53, text=title, font=self._title_font, fill=TEXT, anchor="center")
        self.create_text(
            cx, h * 0.76, text="或点击选择文件 · 支持任意格式与大小",
            font=self._sub_font, fill=MUTED, anchor="center",
        )
