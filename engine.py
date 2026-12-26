"""FrameFlow conversion engine.

This module contains everything that talks to FFmpeg.  It has no UI imports so
it can be tested (and reused from a CLI) completely headlessly.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional


IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0
APP_DIR = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ConversionError(Exception):
    """A conversion problem with a message safe to show to the user."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.friendly = message
        self.detail = detail


class CancelledError(ConversionError):
    def __init__(self):
        super().__init__("已取消转换")


class FFmpegNotFoundError(ConversionError):
    pass


# ---------------------------------------------------------------------------
# Locating FFmpeg
# ---------------------------------------------------------------------------


def _candidate_dirs() -> list[Path]:
    dirs: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        dirs += [exe_dir, exe_dir / "bin", Path(getattr(sys, "_MEIPASS", str(exe_dir)))]
    dirs += [APP_DIR, APP_DIR / "bin", APP_DIR.parent, Path.cwd()]
    return dirs


def find_tool(name: str) -> Optional[str]:
    """Find ffmpeg / ffprobe: bundled, on PATH, or in common install spots."""
    env_key = name.upper() + "_PATH"
    env_val = os.environ.get(env_key)
    if env_val and Path(env_val).is_file():
        return env_val

    exe = name + (".exe" if IS_WINDOWS else "")
    for folder in _candidate_dirs():
        try:
            candidate = folder / exe
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue

    found = shutil.which(name)
    if found:
        return found

    if IS_WINDOWS:
        local = os.environ.get("LOCALAPPDATA", "")
        home = Path.home()
        extras = [
            Path(local) / "Microsoft" / "WinGet" / "Links" / exe,
            home / "scoop" / "shims" / exe,
            Path("C:/ffmpeg/bin") / exe,
            Path("C:/Program Files/ffmpeg/bin") / exe,
            Path(os.environ.get("ProgramData", "C:/ProgramData")) / "chocolatey" / "bin" / exe,
        ]
        for candidate in extras:
            try:
                if candidate.is_file():
                    return str(candidate)
            except OSError:
                continue
    return None


_version_cache: Optional[str] = None


def ffmpeg_available() -> bool:
    return bool(find_tool("ffmpeg") and find_tool("ffprobe"))


def ffmpeg_version() -> str:
    global _version_cache
    if _version_cache is not None:
        return _version_cache
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        _version_cache = ""
        return ""
    try:
        proc = subprocess.run(
            [ffmpeg, "-version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
            timeout=8,
        )
        first = (proc.stdout or "").splitlines()[0] if proc.stdout else ""
        match = re.search(r"ffmpeg version\s+(\S+)", first)
        version = match.group(1) if match else first.strip()
        # "9.0.1-essentials_build-www.gyan.dev" -> "9.0.1"
        if re.match(r"^\d", version):
            version = version.split("-", 1)[0]
        _version_cache = version
    except Exception:
        _version_cache = ""
    return _version_cache


def _require_tools() -> tuple[str, str]:
    ffmpeg = find_tool("ffmpeg")
    ffprobe = find_tool("ffprobe")
    if not ffmpeg or not ffprobe:
        missing = " / ".join(n for n, p in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)) if not p)
        raise FFmpegNotFoundError(
            f"未找到 {missing}。请先安装 FFmpeg 并加入 PATH，或把 ffmpeg.exe / ffprobe.exe 放到程序目录的 bin 文件夹中。"
        )
    return ffmpeg, ffprobe


# ---------------------------------------------------------------------------
# Media probing
# ---------------------------------------------------------------------------


@dataclass
class VideoStream:
    index: int
    codec: str = ""
    codec_long: str = ""
    width: int = 0
    height: int = 0
    fps: Optional[float] = None
    fps_expr: Optional[str] = None
    pix_fmt: str = ""
    bit_rate: int = 0
    rotation: int = 0
    sample_aspect_ratio: float = 1.0


@dataclass
class AudioStream:
    index: int
    codec: str = ""
    codec_long: str = ""
    channels: int = 0
    channel_layout: str = ""
    sample_rate: int = 0
    bit_rate: int = 0
    language: str = ""


@dataclass
class MediaInfo:
    path: str
    size: int = 0
    duration: float = 0.0
    format_name: str = ""
    format_long_name: str = ""
    bit_rate: int = 0
    video: Optional[VideoStream] = None
    audios: list[AudioStream] = field(default_factory=list)
    title: str = ""

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def ext(self) -> str:
        return os.path.splitext(self.path)[1].lower().lstrip(".")

    @property
    def has_video(self) -> bool:
        return self.video is not None

    @property
    def has_audio(self) -> bool:
        return bool(self.audios)

    @property
    def width(self) -> int:
        return self.video.width if self.video else 0

    @property
    def height(self) -> int:
        return self.video.height if self.video else 0

    @property
    def fps(self) -> Optional[float]:
        return self.video.fps if self.video else None

    @property
    def duration_known(self) -> bool:
        return self.duration > 0.001

    @property
    def audio(self) -> Optional[AudioStream]:
        return self.audios[0] if self.audios else None


def _to_float(value, default: float = 0.0) -> float:
    try:
        f = float(value)
        return f if f == f and abs(f) != float("inf") else default
    except (TypeError, ValueError):
        return default


def _parse_fps(value) -> Optional[float]:
    if not value or not isinstance(value, str):
        return None
    try:
        if "/" in value:
            num, den = value.split("/", 1)
            den_f = float(den)
            if den_f == 0:
                return None
            fps = float(num) / den_f
        else:
            fps = float(value)
    except (ValueError, ZeroDivisionError):
        return None
    if fps <= 0 or fps > 480 or fps != fps:
        return None
    return fps


def _parse_hms_duration(value) -> float:
    """Parse tags like '00:01:23.456000000'."""
    if not isinstance(value, str):
        return 0.0
    parts = value.strip().split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except ValueError:
        pass
    return 0.0


def _rational(value) -> tuple[Optional[float], Optional[str]]:
    if not value or not isinstance(value, str):
        return None, None
    raw = value.strip()
    if not re.fullmatch(r"\d+(?:\.\d+)?(?:/\d+)?", raw):
        return None, None
    fps = _parse_fps(raw)
    if fps is None:
        return None, None
    if "/" in raw:
        num, den = raw.split("/", 1)
        if float(den) == 0:
            return None, None
    return fps, raw


def _human_ffmpeg_error(stderr: str, rc: int = 1) -> str:
    text = stderr or ""
    low = text.lower()
    checks = [
        ("no space left on device", "磁盘空间不足，无法写入输出文件。"),
        ("permission denied", "没有访问权限（文件可能被占用、只读，或输出文件夹不可写）。"),
        ("access is denied", "没有访问权限（文件可能被占用、只读，或输出文件夹不可写）。"),
        ("invalid data found when processing input", "文件无法解析：它可能已损坏，或不是受支持的媒体文件。"),
        ("moov atom not found", "视频文件不完整或已损坏（找不到索引信息）。"),
        ("no such file or directory", "找不到文件，它可能已被移动或删除。"),
        ("unknown encoder", "当前 FFmpeg 缺少所需的编码器，请更换 FFmpeg 版本。"),
        ("error opening output", "无法创建输出文件，请检查输出路径和写入权限。"),
        ("does not contain any stream", "文件里没有可用的媒体流。"),
        ("matches no streams", "文件里没有所需的音轨或视频轨道。"),
        ("error while opening decoder", "无法解码该文件的媒体流（编码格式可能不受支持）。"),
        ("error initializing complex filters", "处理滤镜初始化失败，请尝试更换参数。"),
    ]
    for needle, message in checks:
        if needle in low:
            return message
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    tail = lines[-1] if lines else f"FFmpeg 退出码 {rc}"
    if len(tail) > 220:
        tail = tail[:217] + "…"
    return f"FFmpeg 处理失败：{tail}"


_PROBE_CACHE: dict[tuple, MediaInfo] = {}


def probe(path: str, use_cache: bool = True) -> MediaInfo:
    """Read media metadata with ffprobe. Raises ConversionError for bad input."""
    _, ffprobe = _require_tools()
    if not path or not os.path.exists(path):
        raise ConversionError("文件不存在，可能已被移动或删除。")
    if not os.path.isfile(path):
        raise ConversionError("请选择一个媒体文件（不支持文件夹）。")

    try:
        stat = os.stat(path)
        cache_key = (os.path.normcase(os.path.abspath(path)), stat.st_size, stat.st_mtime_ns)
        if use_cache and cache_key in _PROBE_CACHE:
            return _PROBE_CACHE[cache_key]
    except OSError:
        cache_key = None

    cmd = [
        ffprobe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        path,
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        raise ConversionError("读取文件信息超时，文件可能位于响应很慢的磁盘或网络位置。")
    except OSError as exc:
        raise ConversionError(f"无法运行 ffprobe：{exc}")

    if proc.returncode != 0:
        raise ConversionError(_human_ffmpeg_error(proc.stderr, proc.returncode), detail=proc.stderr)
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        raise ConversionError("读取媒体信息失败：ffprobe 返回了无法解析的内容。", detail=proc.stdout[:2000])

    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    if not fmt and not streams:
        raise ConversionError("文件里没有找到任何媒体信息，可能不是音视频文件。")

    info = MediaInfo(path=path)
    info.size = int(_to_float(fmt.get("size"), 0) or 0)
    if info.size <= 0:
        try:
            info.size = os.path.getsize(path)
        except OSError:
            info.size = 0
    info.format_name = str(fmt.get("format_name") or "")
    info.format_long_name = str(fmt.get("format_long_name") or "")
    info.bit_rate = int(_to_float(fmt.get("bit_rate"), 0) or 0)
    tags = fmt.get("tags") or {}
    info.title = str(tags.get("title") or tags.get("TITLE") or "")

    duration = _to_float(fmt.get("duration"), 0.0)

    video_candidates: list[dict] = []
    for stream in streams:
        ctype = stream.get("codec_type")
        disposition = stream.get("disposition") or {}
        if ctype == "video":
            if int(disposition.get("attached_pic") or 0) == 1:
                continue
            video_candidates.append(stream)
            sdur = _to_float(stream.get("duration"), 0.0)
            if sdur > duration:
                duration = sdur
        elif ctype == "audio":
            stags = stream.get("tags") or {}
            audio = AudioStream(
                index=int(stream.get("index", 0)),
                codec=str(stream.get("codec_name") or ""),
                codec_long=str(stream.get("codec_long_name") or ""),
                channels=int(_to_float(stream.get("channels"), 0) or 0),
                channel_layout=str(stream.get("channel_layout") or ""),
                sample_rate=int(_to_float(stream.get("sample_rate"), 0) or 0),
                bit_rate=int(_to_float(stream.get("bit_rate"), 0) or 0),
                language=str(stags.get("language") or ""),
            )
            info.audios.append(audio)
            sdur = _to_float(stream.get("duration"), 0.0)
            if sdur > duration:
                duration = sdur

    if video_candidates:
        stream = video_candidates[0]
        width = int(_to_float(stream.get("width"), 0) or 0)
        height = int(_to_float(stream.get("height"), 0) or 0)
        rotation = 0
        for side in stream.get("side_data_list") or []:
            if "rotation" in side:
                rotation = int(round(_to_float(side.get("rotation"), 0.0)))
                break
        if rotation == 0:
            stags = stream.get("tags") or {}
            rotation = int(round(_to_float(stags.get("rotate"), 0.0)))
        if abs(rotation) % 180 == 90:
            width, height = height, width
        fps = None
        fps_expr = None
        for key in ("avg_frame_rate", "r_frame_rate"):
            fps, fps_expr = _rational(stream.get(key))
            if fps is not None:
                break
        sar = 1.0
        sar_raw = stream.get("sample_aspect_ratio")
        if isinstance(sar_raw, str) and ":" in sar_raw:
            try:
                n, d = sar_raw.split(":", 1)
                if float(n) > 0 and float(d) > 0:
                    sar = float(n) / float(d)
            except (ValueError, ZeroDivisionError):
                sar = 1.0
        info.video = VideoStream(
            index=int(stream.get("index", 0)),
            codec=str(stream.get("codec_name") or ""),
            codec_long=str(stream.get("codec_long_name") or ""),
            width=width,
            height=height,
            fps=fps,
            fps_expr=fps_expr,
            pix_fmt=str(stream.get("pix_fmt") or ""),
            bit_rate=int(_to_float(stream.get("bit_rate"), 0) or 0),
            rotation=rotation,
            sample_aspect_ratio=sar,
        )
        if duration <= 0:
            duration = _parse_hms_duration((stream.get("tags") or {}).get("DURATION"))

    if duration <= 0:
        # Last resort for containers such as Matroska with tag-only durations.
        for key in ("DURATION", "duration"):
            duration = max(duration, _parse_hms_duration(tags.get(key)))

    info.duration = max(0.0, duration)

    if not info.video and not info.audios:
        raise ConversionError("文件里没有可用的视频或音频轨道，可能不是音视频文件。")

    if cache_key is not None:
        if len(_PROBE_CACHE) > 64:
            _PROBE_CACHE.clear()
        _PROBE_CACHE[cache_key] = info
    return info


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------


def parse_time(text) -> Optional[float]:
    """Parse '5', '1:23.5' or '1:02:03.25' into seconds. Empty -> None."""
    if text is None:
        return None
    raw = str(text).strip().replace("：", ":").replace(",", ".")
    if not raw:
        return None
    if raw.startswith("-"):
        raise ValueError("时间不能为负数")
    parts = raw.split(":")
    if len(parts) > 3 or any(p.strip() == "" for p in parts):
        raise ValueError("时间格式无法识别")
    try:
        values = [float(p) for p in parts]
    except ValueError:
        raise ValueError("时间格式无法识别")
    if any(v < 0 for v in values):
        raise ValueError("时间不能为负数")
    if len(parts) == 1:
        return values[0]
    if values[-1] >= 60 or (len(parts) == 3 and values[1] >= 60):
        raise ValueError("秒和分钟需要小于 60")
    if len(parts) == 2:
        return values[0] * 60 + values[1]
    return values[0] * 3600 + values[1] * 60 + values[2]


def format_time(seconds: Optional[float], fallback: str = "--:--") -> str:
    """Compact clock string: MM:SS, H:MM:SS, with one decimal only if needed."""
    if seconds is None or seconds != seconds or seconds < 0:
        return fallback
    tenths = int(round(float(seconds) * 10))
    tenths = max(0, tenths)
    hours, rem = divmod(tenths, 36000)
    minutes, rem = divmod(rem, 600)
    secs, frac = divmod(rem, 10)
    sec_text = f"{secs:02d}" if frac == 0 else f"{secs:02d}.{frac}"
    if hours > 0:
        return f"{hours}:{minutes:02d}:{sec_text}"
    return f"{minutes:02d}:{sec_text}"


def format_time_input(seconds: float) -> str:
    """Time suitable for the trim entry: MM:SS or MM:SS.s."""
    return format_time(seconds)


def _ffnum(value: float) -> str:
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return text if text else "0"


def format_bytes(num: Optional[float]) -> str:
    if num is None or num < 0:
        return "—"
    size = float(num)
    units = ["B", "KB", "MB", "GB", "TB"]
    idx = 0
    while size >= 1024 and idx < len(units) - 1:
        size /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(size)} B"
    if size >= 100:
        return f"{size:.0f} {units[idx]}"
    if size >= 10:
        return f"{size:.1f} {units[idx]}"
    return f"{size:.2f} {units[idx]}"


def normalize_clip(
    info: MediaInfo, start: Optional[float] = None, end: Optional[float] = None
) -> tuple[float, Optional[float], Optional[float]]:
    """Validate the trim range. Returns (start, end, clip_duration)."""
    start = 0.0 if start is None else float(start)
    if end is not None:
        end = float(end)
    if start < 0:
        raise ValueError("开始时间不能为负数")
    duration = info.duration if info.duration_known else None
    if duration is not None:
        if start >= duration - 0.005:
            raise ValueError(f"开始时间需早于媒体结尾（{format_time(duration)}）")
        if end is not None:
            if end <= start + 0.005:
                raise ValueError("结束时间必须晚于开始时间")
            if end > duration + 0.05:
                raise ValueError(f"结束时间超出媒体长度（{format_time(duration)}）")
            end = min(end, duration)
            clip: Optional[float] = end - start
        else:
            clip = duration - start
    else:
        if end is not None:
            if end <= start + 0.005:
                raise ValueError("结束时间必须晚于开始时间")
            clip = end - start
        else:
            clip = None
    if start < 0.0005:
        start = 0.0
    return start, end, clip


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------


GIF_QUALITIES: dict[str, dict] = {
    "high": {"label": "高画质 · 256 色", "colors": 256, "dither": "sierra2_4a"},
    "balanced": {"label": "均衡 · 128 色", "colors": 128, "dither": "sierra2_4a"},
    "small": {"label": "小体积 · 64 色", "colors": 64, "dither": "bayer:bayer_scale=5"},
}
GIF_QUALITY_ORDER = ["high", "balanced", "small"]


AUDIO_FORMATS: dict[str, dict] = {
    "MP3": {
        "label": "MP3",
        "long_label": "MP3（通用）",
        "ext": "mp3",
        "codec": "libmp3lame",
        "lossless": False,
        "bitrates": [320, 256, 192, 160, 128, 96, 64],
        "default_bitrate": 192,
    },
    "M4A": {
        "label": "M4A (AAC)",
        "long_label": "M4A（AAC · 高兼容）",
        "ext": "m4a",
        "codec": "aac",
        "lossless": False,
        "bitrates": [320, 256, 192, 160, 128, 96, 64],
        "default_bitrate": 192,
    },
    "WAV": {
        "label": "WAV（无损）",
        "long_label": "WAV（无损 · 适合剪辑）",
        "ext": "wav",
        "codec": "pcm_s16le",
        "lossless": True,
        "bitrates": [],
        "default_bitrate": None,
    },
    "FLAC": {
        "label": "FLAC（无损）",
        "long_label": "FLAC（无损 · 体积较小）",
        "ext": "flac",
        "codec": "flac",
        "lossless": True,
        "bitrates": [],
        "default_bitrate": None,
    },
    "OGG": {
        "label": "OGG (Vorbis)",
        "long_label": "OGG（Vorbis）",
        "ext": "ogg",
        "codec": "libvorbis",
        "lossless": False,
        "bitrates": [320, 256, 192, 160, 128, 96, 64],
        "default_bitrate": 192,
    },
    "OPUS": {
        "label": "Opus",
        "long_label": "Opus（高压缩）",
        "ext": "opus",
        "codec": "libopus",
        "lossless": False,
        "bitrates": [256, 192, 160, 128, 96, 64],
        "default_bitrate": 128,
    },
}
AUDIO_FORMAT_ORDER = ["MP3", "M4A", "WAV", "FLAC", "OGG", "OPUS"]


@dataclass
class ConvertOptions:
    mode: str = "gif"  # "gif" | "audio"
    gif_quality: str = "balanced"
    gif_width: Optional[int] = None  # None = original size
    gif_fps: Optional[float] = None  # None = original frame rate
    gif_colors: Optional[int] = None  # overrides the quality preset
    gif_dither: Optional[str] = None
    gif_loop: int = 0  # 0 = loop forever
    audio_format: str = "MP3"
    audio_bitrate: Optional[int] = None  # kbps, ignored for lossless
    start: Optional[float] = None
    end: Optional[float] = None


@dataclass
class Progress:
    overall: Optional[float]  # 0..100, None = indeterminate stage
    stage: str  # "palette" | "encode" | "audio" | "done"
    stage_fraction: Optional[float] = None
    speed: Optional[float] = None
    eta: Optional[float] = None
    elapsed: float = 0.0
    stage_index: int = 1
    stage_total: int = 1


@dataclass
class ConversionResult:
    output_path: str
    mode: str
    elapsed: float
    size: int
    duration: float = 0.0
    width: int = 0
    height: int = 0
    fps: Optional[float] = None
    frames: int = 0
    audio_format: str = ""
    audio_bitrate: Optional[int] = None
    log: str = ""


# ---------------------------------------------------------------------------
# Cancellable job
# ---------------------------------------------------------------------------


class ConversionJob:
    """Handle passed to the worker; call cancel() from any thread."""

    def __init__(self) -> None:
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self.log_lines: list[str] = []
        self.commands: list[list[str]] = []

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        self._cancel.set()
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _attach(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._proc = proc
        if self._cancel.is_set():
            try:
                proc.terminate()
            except Exception:
                pass

    def _detach(self, proc: subprocess.Popen) -> None:
        with self._lock:
            if self._proc is proc:
                self._proc = None

    def log(self, text: str) -> None:
        self.log_lines.append(text)


def _terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=1.5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=1.0)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Running FFmpeg with progress
# ---------------------------------------------------------------------------


def _run_ffmpeg(
    cmd: list[str],
    job: ConversionJob,
    duration: Optional[float],
    on_progress: Optional[Callable[[Progress], None]],
    *,
    stage: str,
    base: float,
    span: float,
    stage_index: int = 1,
    stage_total: int = 1,
    indeterminate: bool = False,
    started: float,
) -> None:
    """Run one ffmpeg command, streaming -progress output into Progress events."""
    job.commands.append(cmd)
    job.log("$ " + subprocess.list2cmdline(cmd))
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=CREATE_NO_WINDOW,
    )
    job._attach(proc)
    out_queue: queue.Queue = queue.Queue()
    stderr_lines: list[str] = []

    def pump_stdout() -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                out_queue.put(line.rstrip("\r\n"))
        except Exception:
            pass
        finally:
            out_queue.put(None)

    def pump_stderr() -> None:
        try:
            assert proc.stderr is not None
            for line in proc.stderr:
                stderr_lines.append(line.rstrip("\r\n"))
        except Exception:
            pass

    t_out = threading.Thread(target=pump_stdout, daemon=True)
    t_err = threading.Thread(target=pump_stderr, daemon=True)
    t_out.start()
    t_err.start()

    out_time = 0.0
    speed: Optional[float] = None
    last_emit = 0.0
    finished = False
    cancelled = False

    def emit(force: bool = False) -> None:
        nonlocal last_emit
        if on_progress is None:
            return
        now = time.monotonic()
        if not force and now - last_emit < 0.08:
            return
        last_emit = now
        if indeterminate or not duration or duration <= 0:
            on_progress(
                Progress(
                    overall=None,
                    stage=stage,
                    stage_fraction=None,
                    speed=None,
                    eta=None,
                    elapsed=now - started,
                    stage_index=stage_index,
                    stage_total=stage_total,
                )
            )
            return
        frac = max(0.0, min(1.0, out_time / duration))
        overall = None if indeterminate else base + span * frac
        eta = None
        if speed and speed > 0:
            eta = max(0.0, (duration - out_time) / speed)
        on_progress(
            Progress(
                overall=overall,
                stage=stage,
                stage_fraction=frac,
                speed=speed,
                eta=eta,
                elapsed=now - started,
                stage_index=stage_index,
                stage_total=stage_total,
            )
        )

    try:
        while not finished:
            if job.cancelled:
                cancelled = True
                _terminate(proc)
                break
            try:
                line = out_queue.get(timeout=0.15)
            except queue.Empty:
                if indeterminate or not duration:
                    emit()
                continue
            if line is None:
                finished = True
                break
            if line.startswith("out_time_us="):
                try:
                    out_time = max(0.0, int(line.split("=", 1)[1]) / 1_000_000.0)
                except (ValueError, IndexError):
                    pass
            elif line.startswith("out_time="):
                try:
                    out_time = max(out_time, parse_time(line.split("=", 1)[1]) or 0.0)
                except ValueError:
                    pass
            elif line.startswith("speed="):
                raw_speed = line.split("=", 1)[1].strip().rstrip("x")
                try:
                    speed = float(raw_speed) if raw_speed not in ("", "N/A") else None
                except ValueError:
                    speed = None
            elif line.startswith("progress="):
                emit(force=True)

        if cancelled or job.cancelled:
            _terminate(proc)
            raise CancelledError()

        try:
            rc = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            _terminate(proc)
            raise ConversionError("FFmpeg 进程没有正常结束，已中止。", detail="\n".join(stderr_lines))
        t_err.join(timeout=2)
        t_out.join(timeout=2)
        stderr_text = "\n".join(stderr_lines)
        job.log(stderr_text)
    finally:
        job._detach(proc)
        if proc.poll() is None:
            _terminate(proc)

    if rc != 0:
        if job.cancelled:
            raise CancelledError()
        detail = "\n".join(job.log_lines)
        raise ConversionError(_human_ffmpeg_error(stderr_text, rc), detail=detail)


# ---------------------------------------------------------------------------
# Filter graph helpers
# ---------------------------------------------------------------------------


def _gif_video_filter(info: MediaInfo, width: Optional[int], fps: Optional[float]) -> tuple[str, Optional[float], Optional[str]]:
    parts: list[str] = []
    fps_expr: Optional[str] = None
    fps_value: Optional[float] = None
    if fps is not None:
        fps_expr = _ffnum(fps)
        fps_value = float(fps)
    elif info.video and info.video.fps is not None and info.video.fps_expr:
        fps_expr = info.video.fps_expr
        fps_value = info.video.fps
    if fps_expr:
        parts.append(f"fps={fps_expr}")
    if width is not None:
        parts.append(f"scale=w={int(width)}:h=round(ih*{int(width)}/(iw*sar)):flags=lanczos")
    else:
        parts.append("scale=w=round(iw*sar):h=ih:flags=lanczos")
    parts.append("setsar=1")
    return ",".join(parts), fps_value, fps_expr


def gif_output_dimensions(info: MediaInfo, width: Optional[int]) -> tuple[int, int]:
    """Best-effort output pixel dimensions for the summary line."""
    if not info.video or info.video.width <= 0 or info.video.height <= 0:
        return 0, 0
    sar = info.video.sample_aspect_ratio or 1.0
    src_w = info.video.width * sar
    src_h = float(info.video.height)
    if width is not None:
        out_w = int(width)
        out_h = max(1, int(round(src_h * out_w / src_w))) if src_w > 0 else 0
    else:
        out_w = max(1, int(round(src_w)))
        out_h = max(1, int(round(src_h)))
    return out_w, out_h


def estimate_gif(info: MediaInfo, options: ConvertOptions, clip: Optional[float]) -> dict:
    """Rough stats for the settings summary; never raises."""
    fps = options.gif_fps if options.gif_fps is not None else (info.fps or None)
    width, height = gif_output_dimensions(info, options.gif_width)
    frames = 0
    if clip is not None and fps:
        frames = max(1, int(round(clip * fps)))
    return {"width": width, "height": height, "fps": fps, "frames": frames, "pixels": width * height}


def _audio_codec_args(fmt: str, bitrate: Optional[int], audio: Optional[AudioStream] = None) -> list[str]:
    spec = AUDIO_FORMATS[fmt]
    channels = audio.channels if audio else 0
    sample_rate = audio.sample_rate if audio else 0
    adjust: list[str] = []
    if fmt == "MP3":
        # LAME is stereo/mono only and supports up to 48 kHz.
        if channels > 2:
            adjust += ["-ac", "2"]
        if sample_rate > 48000:
            adjust += ["-ar", "48000"]
        return adjust + ["-c:a", "libmp3lame", "-b:a", f"{int(bitrate or spec['default_bitrate'])}k", "-id3v2_version", "3"]
    if fmt == "M4A":
        return ["-c:a", "aac", "-b:a", f"{int(bitrate or spec['default_bitrate'])}k", "-movflags", "+faststart"]
    if fmt == "WAV":
        return ["-c:a", "pcm_s16le", "-rf64", "auto"]
    if fmt == "FLAC":
        return ["-c:a", "flac", "-compression_level", "5"]
    if fmt == "OGG":
        # libvorbis rejects sample rates above 48 kHz in some builds; resample.
        if sample_rate > 48000:
            adjust += ["-ar", "48000"]
        return adjust + ["-c:a", "libvorbis", "-b:a", f"{int(bitrate or spec['default_bitrate'])}k"]
    if fmt == "OPUS":
        return ["-c:a", "libopus", "-b:a", f"{int(bitrate or spec['default_bitrate'])}k", "-vbr", "on", "-ar", "48000"]
    raise ConversionError(f"不支持的音频格式：{fmt}")


def _base_cmd(ffmpeg: str) -> list[str]:
    return [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-nostats",
        "-progress",
        "pipe:1",
    ]


def _cache_dir() -> str:
    """A writable folder for thumbnails / preview helpers."""
    candidates = [APP_DIR / ".cache"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "FrameFlow" / "cache")
    candidates.append(Path(tempfile.gettempdir()) / "FrameFlow")
    for folder in candidates:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe_file = folder / f".write_test_{uuid.uuid4().hex[:6]}"
            probe_file.write_bytes(b"ok")
            probe_file.unlink()
            return str(folder)
        except OSError:
            continue
    return tempfile.gettempdir()


def _seek_args(start: float, clip: Optional[float], explicit_end: bool) -> list[str]:
    args: list[str] = []
    if start > 0.0005:
        args += ["-ss", _ffnum(start)]
    if clip is not None and (explicit_end or start > 0.0005):
        args += ["-t", _ffnum(max(clip, 0.001))]
    return args


def _safe_remove(path: str) -> None:
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Public conversion entry point
# ---------------------------------------------------------------------------


def convert(
    input_path: str,
    output_path: str,
    options: ConvertOptions,
    *,
    info: Optional[MediaInfo] = None,
    job: Optional[ConversionJob] = None,
    on_progress: Optional[Callable[[Progress], None]] = None,
) -> ConversionResult:
    """Convert a video to GIF or extract audio.

    Raises ConversionError (with .friendly / .detail) or CancelledError.
    The output file is written to a temporary name and atomically moved into
    place, so a failed or cancelled run never leaves a broken output behind.
    """
    started = time.monotonic()
    ffmpeg, _ = _require_tools()
    if not input_path or not os.path.isfile(input_path):
        raise ConversionError("输入文件不存在，可能已被移动或删除。")
    if not output_path:
        raise ConversionError("请先选择输出文件位置。")

    in_abs = os.path.normcase(os.path.abspath(input_path))
    out_abs = os.path.normcase(os.path.abspath(output_path))
    if in_abs == out_abs:
        raise ConversionError("输出文件不能和原文件是同一个文件，请更改保存位置。")

    if info is None:
        info = probe(input_path)
    if info.path != input_path and os.path.normcase(os.path.abspath(info.path)) != in_abs:
        info = probe(input_path)

    job = job or ConversionJob()

    mode = (options.mode or "").lower()
    if mode not in ("gif", "audio"):
        raise ConversionError("未知的转换模式。")
    if mode == "gif" and not info.has_video:
        raise ConversionError("这个文件里没有视频画面，无法转换为 GIF。")
    if mode == "audio" and not info.has_audio:
        raise ConversionError("这个文件里没有音轨，无法提取音频。")

    try:
        start, end, clip_duration = normalize_clip(info, options.start, options.end)
    except ValueError as exc:
        raise ConversionError(str(exc))
    explicit_end = end is not None

    out_dir = os.path.dirname(os.path.abspath(output_path)) or "."
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as exc:
        raise ConversionError(f"无法创建输出文件夹：{exc}")
    if not os.path.isdir(out_dir):
        raise ConversionError("输出文件夹不存在。")

    tmp_dir: Optional[str] = None
    ext: str
    if mode == "gif":
        quality = GIF_QUALITIES.get(options.gif_quality, GIF_QUALITIES["balanced"])
        colors = int(options.gif_colors if options.gif_colors is not None else quality["colors"])
        dither = str(options.gif_dither if options.gif_dither is not None else quality["dither"])
        if not (2 <= colors <= 256):
            raise ConversionError("GIF 颜色数需要在 2 到 256 之间。")
        if options.gif_width is not None and not (16 <= int(options.gif_width) <= 8192):
            raise ConversionError("GIF 宽度需要在 16 到 8192 像素之间。")
        if options.gif_fps is not None and not (1 <= float(options.gif_fps) <= 60):
            raise ConversionError("GIF 帧率需要在 1 到 60 之间。")
        ext = "gif"
    else:
        fmt = (options.audio_format or "MP3").upper()
        if fmt not in AUDIO_FORMATS:
            raise ConversionError(f"不支持的音频格式：{options.audio_format}")
        spec = AUDIO_FORMATS[fmt]
        ext = spec["ext"]
        if not spec["lossless"]:
            bitrate = options.audio_bitrate if options.audio_bitrate is not None else spec["default_bitrate"]
            if not (8 <= int(bitrate) <= 512):
                raise ConversionError("音频码率需要在 8 到 512 kbps 之间。")

    tmp_name = f".frameflow_{uuid.uuid4().hex[:12]}.{ext}"
    tmp_out = os.path.join(out_dir, tmp_name)

    def emit(progress: Progress) -> None:
        if on_progress is not None:
            on_progress(progress)

    try:
        if mode == "gif":
            assert info.video is not None
            # Keep the palette next to the output so FFmpeg only ever writes to
            # a folder the user has already chosen (and temp cleanup is easy).
            tmp_dir = tempfile.mkdtemp(prefix=".frameflow_", dir=out_dir)
            palette_path = os.path.join(tmp_dir, "palette.png")
            vf, fps_value, fps_expr = _gif_video_filter(info, options.gif_width, options.gif_fps)
            seek = _seek_args(start, clip_duration, explicit_end)
            stream_ref = f"0:{info.video.index}"
            palette_filter = f"{vf},palettegen=max_colors={colors}:stats_mode=diff:reserve_transparent=0"
            pass1 = _base_cmd(ffmpeg) + seek + [
                "-i", input_path,
                "-map", stream_ref,
                "-vf", palette_filter,
                "-frames:v", "1",
                "-update", "1",
                palette_path,
            ]
            emit(Progress(overall=None, stage="palette", elapsed=0.0, stage_index=1, stage_total=2))
            _run_ffmpeg(
                pass1, job, clip_duration, on_progress,
                stage="palette", base=0.0, span=30.0,
                stage_index=1, stage_total=2, indeterminate=True, started=started,
            )
            if not os.path.isfile(palette_path) or os.path.getsize(palette_path) == 0:
                raise ConversionError("生成 GIF 调色板失败：没有得到有效的调色板数据。", detail="\n".join(job.log_lines))

            emit(Progress(overall=30.0, stage="encode", stage_fraction=0.0, elapsed=time.monotonic() - started, stage_index=2, stage_total=2))
            filter_complex = (
                f"[{stream_ref}]{vf}[v];"
                f"[v][1:v]paletteuse=dither={dither}:diff_mode=rectangle[out]"
            )
            pass2 = _base_cmd(ffmpeg) + seek + [
                "-i", input_path,
                "-i", palette_path,
                "-filter_complex", filter_complex,
                "-map", "[out]",
                "-an", "-sn", "-dn",
                "-loop", str(int(options.gif_loop)),
                "-f", "gif",
                tmp_out,
            ]
            _run_ffmpeg(
                pass2, job, clip_duration, on_progress,
                stage="encode", base=30.0, span=70.0,
                stage_index=2, stage_total=2, indeterminate=False, started=started,
            )
            width, height = gif_output_dimensions(info, options.gif_width)
            fps_eff = fps_value if fps_value is not None else info.fps
            frames = max(1, int(round((clip_duration or 0.0) * fps_eff))) if (clip_duration and fps_eff) else 0
        else:
            fmt = (options.audio_format or "MP3").upper()
            spec = AUDIO_FORMATS[fmt]
            stream_ref = f"0:{info.audios[0].index}"
            seek = _seek_args(start, clip_duration, explicit_end)
            cmd = _base_cmd(ffmpeg) + seek + [
                "-i", input_path,
                "-vn", "-sn", "-dn",
                "-map", stream_ref,
            ]
            if fmt == "WAV":
                cmd += ["-map_metadata", "-1"]
            else:
                cmd += ["-map_metadata", "0"]
            cmd += _audio_codec_args(fmt, options.audio_bitrate, info.audio)
            cmd += ["-f", {"MP3": "mp3", "M4A": "ipod", "WAV": "wav", "FLAC": "flac", "OGG": "ogg", "OPUS": "opus"}[fmt]]
            cmd += [tmp_out]
            emit(Progress(overall=0.0, stage="audio", stage_fraction=0.0, elapsed=0.0, stage_index=1, stage_total=1))
            _run_ffmpeg(
                cmd, job, clip_duration, on_progress,
                stage="audio", base=0.0, span=100.0,
                stage_index=1, stage_total=1, indeterminate=clip_duration is None, started=started,
            )
            width = height = 0
            fps_eff = None
            frames = 0

        if job.cancelled:
            raise CancelledError()
        if not os.path.isfile(tmp_out) or os.path.getsize(tmp_out) == 0:
            raise ConversionError("转换没有产生有效的输出文件，请尝试调整参数或更换输入文件。", detail="\n".join(job.log_lines))

        try:
            os.replace(tmp_out, output_path)
        except OSError as exc:
            raise ConversionError(
                "无法写入输出文件，它可能正被其他程序占用，或所在位置没有写入权限。", detail=str(exc)
            )

        elapsed = time.monotonic() - started
        size = os.path.getsize(output_path)
        emit(Progress(overall=100.0, stage="done", stage_fraction=1.0, speed=None, eta=0.0, elapsed=elapsed,
                      stage_index=2 if mode == "gif" else 1, stage_total=2 if mode == "gif" else 1))
        result = ConversionResult(
            output_path=output_path,
            mode=mode,
            elapsed=elapsed,
            size=size,
            duration=clip_duration or 0.0,
            width=width,
            height=height,
            fps=fps_eff if mode == "gif" else None,
            frames=frames,
            audio_format=(options.audio_format or "MP3").upper() if mode == "audio" else "",
            audio_bitrate=(
                None
                if mode != "audio" or AUDIO_FORMATS[(options.audio_format or "MP3").upper()]["lossless"]
                else int(options.audio_bitrate or AUDIO_FORMATS[(options.audio_format or "MP3").upper()]["default_bitrate"])
            ),
            log="\n".join(job.log_lines),
        )
        return result
    except ConversionError:
        _safe_remove(tmp_out)
        raise
    except OSError as exc:
        _safe_remove(tmp_out)
        raise ConversionError(f"转换失败：{exc}", detail="\n".join(job.log_lines))
    except Exception as exc:  # keep the UI alive even on unexpected failures
        _safe_remove(tmp_out)
        raise ConversionError(f"转换时发生意外错误：{exc}", detail="\n".join(job.log_lines))
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        try:
            if os.path.exists(tmp_out):
                os.remove(tmp_out)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Convenience helpers used by the UI
# ---------------------------------------------------------------------------


def default_output_path(input_path: str, mode: str, audio_format: str = "MP3") -> str:
    folder = os.path.dirname(os.path.abspath(input_path))
    stem = Path(input_path).stem
    if mode == "gif":
        return os.path.join(folder, f"{stem}_gif.gif")
    fmt = (audio_format or "MP3").upper()
    ext = AUDIO_FORMATS.get(fmt, AUDIO_FORMATS["MP3"])["ext"]
    return os.path.join(folder, f"{stem}_audio.{ext}")


def extract_thumbnail(path: str, info: Optional[MediaInfo] = None, max_width: int = 1280) -> Optional[str]:
    """Extract one JPEG frame into a temp file and return its path (or None)."""
    try:
        ffmpeg, _ = _require_tools()
        info = info or probe(path)
        if not info.video:
            return None
        duration = info.duration
        seek = 0.0
        if duration > 0:
            seek = min(max(duration * 0.12, 0.0), max(duration - 0.15, 0.0), 1.5)
        # Compute explicit display dimensions so anamorphic sources (e.g. DVD
        # 720x576 with non-square pixels) keep the right aspect ratio.
        v = info.video
        sar = v.sample_aspect_ratio or 1.0
        display_w = max(1.0, v.width * sar)
        display_h = max(1.0, float(v.height))
        if display_w > max_width:
            out_w = int(max_width)
            out_h = max(1, int(round(display_h * max_width / display_w)))
        else:
            out_w = max(1, int(round(display_w)))
            out_h = max(1, int(round(display_h)))
        scale_filter = f"scale=w={out_w}:h={out_h}:flags=lanczos,setsar=1"
        tmp_dir = _cache_dir()
        target = os.path.join(tmp_dir, f"thumb_{uuid.uuid4().hex}.jpg")
        base = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error"]
        cmd = base + (["-ss", _ffnum(seek)] if seek > 0 else []) + [
            "-i", path,
            "-map", f"0:{info.video.index}",
            "-frames:v", "1",
            "-vf", scale_filter,
            "-q:v", "3",
            "-update", "1",
            target,
        ]
        proc = subprocess.run(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW, timeout=45,
        )
        if proc.returncode == 0 and os.path.isfile(target) and os.path.getsize(target) > 0:
            return target
        # Retry from the first frame (some streams cannot seek to 0.12 * duration).
        if seek > 0:
            cmd2 = base + ["-i", path, "-map", f"0:{info.video.index}", "-frames:v", "1",
                           "-vf", scale_filter,
                           "-q:v", "3", "-update", "1", target]
            proc = subprocess.run(
                cmd2, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW, timeout=45,
            )
            if proc.returncode == 0 and os.path.isfile(target) and os.path.getsize(target) > 0:
                return target
        _safe_remove(target)
        return None
    except Exception:
        return None


def extract_gif_poster(path: str) -> Optional[str]:
    """Extract the first frame of a GIF (used for static fallback previews)."""
    try:
        ffmpeg, _ = _require_tools()
        tmp_dir = _cache_dir()
        target = os.path.join(tmp_dir, f"gifposter_{uuid.uuid4().hex}.jpg")
        cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", path,
               "-frames:v", "1", "-q:v", "3", "-update", "1", target]
        proc = subprocess.run(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW, timeout=60,
        )
        if proc.returncode == 0 and os.path.isfile(target) and os.path.getsize(target) > 0:
            return target
        _safe_remove(target)
    except Exception:
        pass
    return None
