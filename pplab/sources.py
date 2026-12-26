"""Media sources -> styled RGB frames (image / GIF / video)."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Sequence

import numpy as np
from PIL import Image, ImageSequence

VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v", ".gifv"}


@dataclass
class SourceFrame:
    """One RGB frame, optionally masked (only masked pixels get painted)."""

    rgb: np.ndarray  # (h, w, 3) uint8
    delay_ms: int = 0
    mask: np.ndarray | None = None  # bool (h, w) or None => whole rectangle


def detect_kind(path: str | Path, kind: str | None = None) -> str:
    if kind:
        return kind
    suffix = Path(path).suffix.lower()
    if suffix in VIDEO_SUFFIXES:
        return "video"
    if suffix == ".gif":
        return "gif"
    return "image"


def parse_palette(text: str | None) -> list[tuple[int, int, int]] | None:
    if not text:
        return None
    out: list[tuple[int, int, int]] = []
    for item in text.split(","):
        value = item.strip().lstrip("#")
        if len(value) != 6:
            raise ValueError(f"bad palette colour: {item!r}")
        out.append(tuple(int(value[i : i + 2], 16) for i in (0, 2, 4)))  # type: ignore[arg-type]
    return out


def style_rgb(rgb: np.ndarray, *, palette: Sequence[tuple[int, int, int]] | None = None, mono: bool = False, threshold: int = 128) -> np.ndarray:
    """Apply optional greyscale threshold or nearest-palette mapping."""
    arr = rgb.astype(np.int32, copy=False)
    if mono:
        lum = (arr[:, :, 0] * 299 + arr[:, :, 1] * 587 + arr[:, :, 2] * 114) // 1000
        white = (lum >= threshold)[:, :, None]
        rgb_mono = np.where(white, 255, 0).astype(np.uint8)
        arr = np.repeat(rgb_mono, 3, axis=2)
    if palette:
        pal = np.array(palette, dtype=np.int32)
        flat = arr.reshape(-1, 3)
        # chunk to keep memory bounded on large frames
        out = np.empty_like(flat, dtype=np.uint8)
        for start in range(0, flat.shape[0], 65536):
            part = flat[start : start + 65536]
            d2 = ((part[:, None, :] - pal[None, :, :]) ** 2).sum(axis=2)
            out[start : start + 65536] = pal[d2.argmin(axis=1)]
        arr = out.reshape(arr.shape)
    return arr.astype(np.uint8)


def _composite(rgba: np.ndarray, backdrop: tuple[int, int, int]) -> np.ndarray:
    rgb = rgba[:, :, :3].astype(np.float32)
    alpha = rgba[:, :, 3:4].astype(np.float32) / 255.0
    bg = np.array(backdrop, dtype=np.float32).reshape(1, 1, 3)
    return np.rint(rgb * alpha + bg * (1.0 - alpha)).astype(np.uint8)


def _prepare_rgba(image: Image.Image, width: int | None, height: int | None) -> tuple[np.ndarray, int, int]:
    src_w, src_h = image.size
    out_w, out_h = resolve_size(src_w, src_h, width, height)
    resized = image.convert("RGBA").resize((out_w, out_h), Image.Resampling.LANCZOS)
    return np.array(resized, dtype=np.uint8), out_w, out_h


def resolve_size(src_w: int, src_h: int, width: int | None, height: int | None) -> tuple[int, int]:
    if width is None and height is None:
        return src_w, src_h
    if width is None:
        assert height is not None
        return max(1, round(src_w * height / src_h)), height
    if height is None:
        return width, max(1, round(src_h * width / src_w))
    return width, height


def load_image_frames(
    path: str | Path,
    *,
    width: int | None = None,
    height: int | None = None,
    backdrop: tuple[int, int, int] | None = None,
    palette: Sequence[tuple[int, int, int]] | None = None,
    mono: bool = False,
    threshold: int = 128,
) -> list[SourceFrame]:
    with Image.open(path) as image:
        rgba, out_w, out_h = _prepare_rgba(image, width, height)
    if backdrop is None:
        mask = rgba[:, :, 3] > 0
        rgb = style_rgb(rgba[:, :, :3], palette=palette, mono=mono, threshold=threshold)
        return [SourceFrame(rgb=rgb, delay_ms=0, mask=mask)]
    rgb = style_rgb(_composite(rgba, backdrop), palette=palette, mono=mono, threshold=threshold)
    return [SourceFrame(rgb=rgb, delay_ms=0, mask=None)]


def load_gif_frames(
    path: str | Path,
    *,
    width: int | None = None,
    height: int | None = None,
    backdrop: tuple[int, int, int] = (0x0B, 0x10, 0x26),
    palette: Sequence[tuple[int, int, int]] | None = None,
    mono: bool = False,
    threshold: int = 128,
    max_frames: int | None = None,
) -> list[SourceFrame]:
    frames: list[SourceFrame] = []
    with Image.open(path) as image:
        for index, frame in enumerate(ImageSequence.Iterator(image)):
            if max_frames is not None and index >= max_frames:
                break
            duration = int(image.info.get("duration", 100) or 100)
            delay = 100 if duration <= 10 else max(20, duration)
            rgba, _w, _h = _prepare_rgba(frame, width, height)
            rgb = style_rgb(_composite(rgba, backdrop), palette=palette, mono=mono, threshold=threshold)
            frames.append(SourceFrame(rgb=rgb, delay_ms=delay, mask=None))
    if not frames:
        raise ValueError(f"no frames in GIF: {path}")
    return frames


def _probe_video(path: str | Path) -> tuple[int, int]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe not found (install ffmpeg)")
    out = subprocess.check_output(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
        text=True,
    )
    first = out.strip().splitlines()[0]
    w, h = (int(v) for v in first.split(",")[:2])
    return w, h


def load_video_frames(
    path: str | Path,
    *,
    width: int | None = None,
    height: int | None = None,
    fps: float = 10.0,
    backdrop: tuple[int, int, int] | None = None,
    palette: Sequence[tuple[int, int, int]] | None = None,
    mono: bool = False,
    threshold: int = 128,
    start: float = 0.0,
    duration: float | None = None,
    max_frames: int | None = None,
) -> list[SourceFrame]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found (install ffmpeg)")
    src_w, src_h = _probe_video(path)
    out_w, out_h = resolve_size(src_w, src_h, width, height)
    cmd = [ffmpeg, "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start}"]
    cmd += ["-i", str(path)]
    if duration is not None:
        cmd += ["-t", f"{duration}"]
    cmd += [
        "-an",
        "-vf",
        f"fps={fps},scale={out_w}:{out_h}:flags=lanczos",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    frame_bytes = out_w * out_h * 3
    delay = max(1, round(1000.0 / fps))
    frames: list[SourceFrame] = []
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None
    try:
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            rgb = np.frombuffer(buf, dtype=np.uint8).reshape(out_h, out_w, 3)
            rgb = style_rgb(np.array(rgb, dtype=np.uint8, copy=True), palette=palette, mono=mono, threshold=threshold)
            frames.append(SourceFrame(rgb=rgb, delay_ms=delay, mask=None))
            if max_frames is not None and len(frames) >= max_frames:
                break
    finally:
        if proc.poll() is None:
            proc.kill()
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        proc.wait()
    if not frames:
        raise RuntimeError(f"ffmpeg produced no frames: {stderr.strip() or 'no video stream?'}")
    return frames
