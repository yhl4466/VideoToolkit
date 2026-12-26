"""PIL-rendered illustrations used by the FrameFlow interface."""

from __future__ import annotations

import math
import os
from functools import lru_cache
from typing import Optional

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from theme import ACCENT, ACCENT_INK, ACCENT_SOFT, AMBER, AMBER_INK, BLUE, DIM, TEXT, TEXT_SOFT


PREVIEW_SIZE = (652, 366)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    return rgb(color) + (alpha,)


def lerp_color(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


@lru_cache(maxsize=64)
def pil_font(size: int, kind: str = "ui", bold: bool = False) -> ImageFont.FreeTypeFont:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    fonts_dir = os.path.join(windir, "Fonts")
    files: list[str] = []
    if kind == "symbol":
        files = ["seguisym.ttf", "segoeui.ttf", "DejaVuSans.ttf", "arial.ttf"]
    elif kind == "latin":
        files = ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"]
    elif kind == "mono":
        files = ["consolab.ttf", "consola.ttf", "DejaVuSansMono.ttf"] if bold else ["consola.ttf", "DejaVuSansMono.ttf"]
    else:
        files = ["msyhbd.ttc", "msyhbd.ttf", "simhei.ttf"] if bold else ["msyh.ttc", "msyh.ttf", "simsun.ttc"]
        files += ["seguisb.ttf", "segoeuib.ttf"] if bold else ["segoeui.ttf"]
        files += ["DejaVuSans-Bold.ttf"] if bold else ["DejaVuSans.ttf"]
        files += ["arialbd.ttf"] if bold else ["arial.ttf"]
    for name in files:
        path = os.path.join(fonts_dir, name)
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def vertical_gradient(size: tuple[int, int], top: str, bottom: str) -> Image.Image:
    w, h = size
    img = Image.new("RGB", (w, h), top)
    draw = ImageDraw.Draw(img)
    a, b = rgb(top), rgb(bottom)
    for y in range(h):
        t = y / max(1, h - 1)
        draw.line([(0, y), (w, y)], fill=lerp_color(a, b, t))
    return img


def diagonal_gradient(size: tuple[int, int], c1: str, c2: str) -> Image.Image:
    w, h = size
    img = Image.new("RGB", (w, h), c1)
    px = img.load()
    a, b = rgb(c1), rgb(c2)
    for y in range(h):
        ty = y / max(1, h - 1) * 0.55
        for x in range(w):
            t = ty + x / max(1, w - 1) * 0.45
            px[x, y] = lerp_color(a, b, t)
    return img


def add_glow(img: Image.Image, center: tuple[float, float], radius: float, color: str, alpha: int = 60) -> Image.Image:
    w, h = img.size
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    cx, cy = center
    ImageDraw.Draw(layer).ellipse(
        [cx - radius, cy - radius, cx + radius, cy + radius], fill=rgba(color, alpha)
    )
    layer = layer.filter(ImageFilter.GaussianBlur(max(1.0, radius * 0.42)))
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def rounded_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=radius, fill=255)
    return mask


def _paste_rotated(base: Image.Image, layer: Image.Image, center: tuple[float, float], angle: float, shadow: bool = True) -> Image.Image:
    w, h = base.size
    rotated = layer.rotate(angle, expand=True, resample=Image.BICUBIC)
    x = round(center[0] - rotated.width / 2)
    y = round(center[1] - rotated.height / 2)
    if shadow:
        alpha = rotated.getchannel("A").point(lambda v: int(v * 0.55))
        black = Image.new("RGBA", rotated.size, (0, 0, 0, 255))
        black.putalpha(alpha)
        shadow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        shadow_layer.paste(black, (x, y + 10), black)
        base = Image.alpha_composite(base, shadow_layer.filter(ImageFilter.GaussianBlur(14)))
    layer_full = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    layer_full.paste(rotated, (x, y), rotated)
    return Image.alpha_composite(base, layer_full)


# ---------------------------------------------------------------------------
# Brand mark
# ---------------------------------------------------------------------------


def make_logo(size: int = 42) -> Image.Image:
    scale = 4
    s = size * scale
    grad = diagonal_gradient((s, s), "#66F0D5", "#1B9C8C")
    tile = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    radius = int(s * 0.29)
    tile.paste(grad, (0, 0), rounded_mask((s, s), radius))
    d = ImageDraw.Draw(tile)
    cx, cy = s * 0.5, s * 0.5
    tri = [(cx - s * 0.14, cy - s * 0.21), (cx - s * 0.14, cy + s * 0.21), (cx + s * 0.23, cy)]
    d.polygon(tri, fill=rgba(ACCENT_INK))
    r = s * 0.07
    d.ellipse([s * 0.71 - r, s * 0.25 - r, s * 0.71 + r, s * 0.25 + r], fill=rgba(AMBER))
    d.rounded_rectangle([2, 2, s - 3, s - 3], radius=radius, outline=(255, 255, 255, 52), width=max(2, scale - 1))
    return tile.resize((size, size), Image.LANCZOS)


# ---------------------------------------------------------------------------
# Empty preview banner
# ---------------------------------------------------------------------------


def make_empty_banner(size: tuple[int, int] = PREVIEW_SIZE) -> Image.Image:
    w, h = size
    img = vertical_gradient(size, "#0D1824", "#070C13")
    img = add_glow(img, (w * 0.49, 134), 175, "#2CC9AC", 50)
    img = add_glow(img, (w * 0.74, 104), 116, "#2D74B8", 32)
    img = add_glow(img, (w * 0.22, 232), 100, "#2D74B8", 18)

    # Faint dot matrix.
    dots = Image.new("RGBA", size, (0, 0, 0, 0))
    dd = ImageDraw.Draw(dots)
    for yy in range(22, h, 28):
        for xx in range(22, w, 28):
            dd.ellipse([xx, yy, xx + 2, yy + 2], fill=(255, 255, 255, 13))
    base = Image.alpha_composite(img.convert("RGBA"), dots)

    cx, cy = w // 2, 136

    # Main gradient tile with a play glyph.
    ts = 114
    tile = Image.new("RGBA", (ts, ts), (0, 0, 0, 0))
    tile.paste(diagonal_gradient((ts, ts), "#67F0D5", "#1A9C8A"), (0, 0), rounded_mask((ts, ts), 30))
    td = ImageDraw.Draw(tile)
    td.polygon(
        [(ts * 0.39, ts * 0.28), (ts * 0.39, ts * 0.72), (ts * 0.74, ts * 0.50)],
        fill=rgba(ACCENT_INK),
    )
    td.rounded_rectangle([1, 1, ts - 2, ts - 2], radius=30, outline=(255, 255, 255, 64), width=2)
    base = _paste_rotated(base, tile, (cx - 22, cy - 2), 8, shadow=True)

    # Floating "GIF" pill.
    gif_layer = Image.new("RGBA", (94, 40), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gif_layer)
    gd.rounded_rectangle([0, 0, 93, 39], radius=20, fill=rgba(AMBER))
    gd.text((47, 20), "GIF", font=pil_font(20, "latin", True), fill=rgba(AMBER_INK), anchor="mm")
    base = _paste_rotated(base, gif_layer, (cx + 96, cy - 60), -7, shadow=True)

    # Floating "audio" pill.
    aw, ah = 158, 42
    audio_layer = Image.new("RGBA", (aw, ah), (0, 0, 0, 0))
    ad = ImageDraw.Draw(audio_layer)
    ad.rounded_rectangle([0, 0, aw - 1, ah - 1], radius=21, fill=(18, 33, 47, 250), outline=rgba("#335679"))
    ad.text((27, ah // 2 - 1), "♪", font=pil_font(23, "symbol"), fill=rgba(BLUE), anchor="mm")
    ad.text((27 + 22, ah // 2 - 1), "提取音频", font=pil_font(14, "ui", True), fill=rgba(TEXT_SOFT), anchor="lm")
    base = _paste_rotated(base, audio_layer, (cx - 96, cy + 70), 5, shadow=True)

    # Tiny sparkles.
    d = ImageDraw.Draw(base)

    def sparkle(x: float, y: float, s: float, alpha: int, color: str = "#B8F5E9") -> None:
        d.line([(x - s, y), (x + s, y)], fill=rgba(color, alpha), width=2)
        d.line([(x, y - s), (x, y + s)], fill=rgba(color, alpha), width=2)
        r = s * 0.28
        d.ellipse([x - r, y - r, x + r, y + r], fill=rgba("#FFFFFF", alpha))

    sparkle(cx + 182, cy + 12, 6, 170)
    sparkle(cx - 182, cy - 102, 5, 130, "#BFD9FF")
    sparkle(cx - 150, cy - 118, 3, 100)
    d.ellipse([cx + 160, cy - 116, cx + 167, cy - 109], fill=rgba(AMBER, 170))
    d.ellipse([cx - 188, cy + 98, cx - 183, cy + 103], fill=rgba(ACCENT, 140))

    # Copy.
    d.text((w // 2, 256), "把视频或音频拖到这里", font=pil_font(23, "ui", True), fill=rgba(TEXT), anchor="mm")
    d.text(
        (w // 2, 292),
        "任意格式 · 不限大小 · 全程本地处理，不上传",
        font=pil_font(13, "ui"),
        fill=rgba("#93A7BA"),
        anchor="mm",
    )
    d.text(
        (w // 2, 320),
        "MP4 · MOV · MKV · AVI · WebM · TS · FLV · MP3 · WAV · FLAC …",
        font=pil_font(11, "latin"),
        fill=rgba(DIM),
        anchor="mm",
    )
    return base.convert("RGB")


# ---------------------------------------------------------------------------
# Audio / placeholder artwork
# ---------------------------------------------------------------------------


def make_audio_art(
    badge: str,
    subtitle: str,
    caption: str = "转换结果",
    size: tuple[int, int] = PREVIEW_SIZE,
    accent: str = ACCENT,
) -> Image.Image:
    w, h = size
    sx, sy = w / PREVIEW_SIZE[0], h / PREVIEW_SIZE[1]
    img = vertical_gradient(size, "#0D1A26", "#070C13")
    img = add_glow(img, (w * 0.50, 162 * sy), 206 * sx, "#2CC9AC", 32)
    img = add_glow(img, (w * 0.20, 72 * sy), 118 * sx, "#2D74B8", 24)
    base = img.convert("RGBA")
    d = ImageDraw.Draw(base)

    # Caption pill.
    cap_font = pil_font(max(9, round(12 * sy)), "ui", True)
    cap_w = int(cap_font.getlength(caption)) + 44
    ch = int(30 * sy)
    x0, y0 = int(34 * sx), int(28 * sy)
    d.rounded_rectangle([x0, y0, x0 + cap_w, y0 + ch], radius=ch // 2, fill="#12222E", outline="#28465A", width=1)
    cy_dot = y0 + ch / 2
    d.ellipse([x0 + 14, cy_dot - 3.5, x0 + 21, cy_dot + 3.5], fill=rgba(accent))
    d.text((x0 + 29, cy_dot - 1), caption, font=cap_font, fill=rgba(TEXT_SOFT), anchor="lm")

    # Waveform.
    bars = 46
    bw = max(3, int(round(5 * sx)))
    gap = max(4, int(round(7 * sx)))
    total = bars * bw + (bars - 1) * gap
    bx = (w - total) // 2
    wave_cy = int(160 * sy)
    max_h = int(78 * sy)
    heights: list[float] = []
    for i in range(bars):
        t = i / (bars - 1)
        envelope = 0.35 + 0.65 * math.sin(math.pi * t) ** 1.4
        v = (
            0.46
            + 0.28 * math.sin(i * 0.83 + 0.4)
            + 0.20 * math.sin(i * 1.9 + 1.3)
            + 0.11 * math.sin(i * 0.31)
        )
        heights.append(max(0.10, min(1.0, v * envelope)))

    c_start, c_end = rgb(accent), rgb("#6BB8FF")
    glow = Image.new("RGBA", size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for i, hh in enumerate(heights):
        x = bx + i * (bw + gap)
        half = max(6, int(max_h * hh))
        col = lerp_color(c_start, c_end, i / (bars - 1))
        gd.rounded_rectangle([x, wave_cy - half, x + bw, wave_cy + half], radius=bw // 2, fill=col + (160,))
    base = Image.alpha_composite(base, glow.filter(ImageFilter.GaussianBlur(max(2, round(9 * sx)))))

    bars_layer = Image.new("RGBA", size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(bars_layer)
    for i, hh in enumerate(heights):
        x = bx + i * (bw + gap)
        half = max(6, int(max_h * hh))
        col = lerp_color(c_start, c_end, i / (bars - 1))
        bd.rounded_rectangle([x, wave_cy - half, x + bw, wave_cy + half], radius=bw // 2, fill=col + (255,))
        cap = min(max(4, half // 3), 10)
        bd.rounded_rectangle([x, wave_cy - half, x + bw, wave_cy - half + cap], radius=bw // 2, fill=(255, 255, 255, 64))
    base = Image.alpha_composite(base, bars_layer)
    d = ImageDraw.Draw(base)

    # Central play disc.
    r = int(29 * sy)
    cx = w // 2
    d.ellipse([cx - r, wave_cy - r, cx + r, wave_cy + r], fill="#0B1822", outline="#2F5C5C", width=2)
    tri_w, tri_h = int(19 * sx), int(23 * sy)
    d.polygon(
        [(cx - tri_w * 0.38, wave_cy - tri_h * 0.5), (cx - tri_w * 0.38, wave_cy + tri_h * 0.5), (cx + tri_w * 0.62, wave_cy)],
        fill=rgba(accent),
    )

    # Format badge.
    badge_font = pil_font(max(16, round(30 * sy)), "latin", True)
    text_w = int(badge_font.getlength(badge))
    bw2 = max(int(108 * sx), text_w + int(58 * sx))
    bh = int(48 * sy)
    bx2 = (w - bw2) // 2
    by2 = int(246 * sy)
    d.rounded_rectangle([bx2, by2, bx2 + bw2, by2 + bh], radius=int(16 * sy), fill="#10272B", outline="#2C5E5B", width=2)
    d.text((w / 2, by2 + bh / 2 - 2), badge, font=badge_font, fill=rgba(ACCENT_SOFT), anchor="mm")

    # Subtitle.
    sub_y = by2 + bh + int(25 * sy)
    d.text((w / 2, sub_y), subtitle, font=pil_font(max(9, round(13 * sy)), "ui"), fill=rgba("#93A7BA"), anchor="mm")
    return base.convert("RGB")


# ---------------------------------------------------------------------------
# Video / GIF preview composition
# ---------------------------------------------------------------------------


def make_blur_backdrop(img: Image.Image, size: tuple[int, int] = PREVIEW_SIZE) -> Image.Image:
    src = img.convert("RGB")
    bg = ImageOps.fit(src, size, method=Image.LANCZOS)
    bg = bg.filter(ImageFilter.GaussianBlur(26))
    bg = ImageEnhance.Brightness(bg).enhance(0.42)
    # Subtle vignette to keep the foreground frame crisp.
    vignette = Image.new("L", size, 0)
    vd = ImageDraw.Draw(vignette)
    vd.ellipse([-size[0] * 0.2, -size[1] * 0.3, size[0] * 1.2, size[1] * 1.3], fill=255)
    vignette = vignette.filter(ImageFilter.GaussianBlur(60)).point(lambda v: int(v * 0.55 + 110))
    dark = Image.new("RGB", size, (0, 0, 0))
    bg = Image.composite(bg, dark, vignette)
    return bg


def compose_media(
    img: Image.Image,
    size: tuple[int, int] = PREVIEW_SIZE,
    backdrop: Optional[Image.Image] = None,
    radius: int = 11,
) -> Image.Image:
    """Place a video frame / GIF frame onto a blurred backdrop, contained and rounded."""
    w, h = size
    src = img.convert("RGBA") if img.mode != "RGBA" else img
    if backdrop is None:
        flat = Image.new("RGB", src.size, (10, 14, 20))
        if src.mode == "RGBA":
            flat.paste(src, (0, 0), src)
        else:
            flat = src.convert("RGB")
        backdrop = make_blur_backdrop(flat, size)
    canvas = backdrop.copy()
    iw, ih = src.size
    if iw <= 0 or ih <= 0:
        return canvas
    scale = min(w / iw, h / ih)
    nw, nh = max(1, round(iw * scale)), max(1, round(ih * scale))
    fg = src.resize((nw, nh), Image.LANCZOS)
    mask = rounded_mask((nw, nh), min(radius, nw // 2, nh // 2))
    alpha = ImageChops.multiply(fg.getchannel("A"), mask)
    x, y = (w - nw) // 2, (h - nh) // 2
    canvas.paste(fg.convert("RGB"), (x, y), alpha)
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(overlay).rounded_rectangle(
        [x, y, x + nw - 1, y + nh - 1],
        radius=min(radius, nw // 2, nh // 2),
        outline=(255, 255, 255, 24),
        width=1,
    )
    return Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
