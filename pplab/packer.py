"""Turn timed RGB frames into PXPL plans (frame 0 full, later frames delta)."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import numpy as np

from .config import DEFAULT_HEIGHT, DEFAULT_WIDTH
from .plan import Frame, Plan
from .sources import (
    SourceFrame,
    detect_kind,
    load_gif_frames,
    load_image_frames,
    load_video_frames,
    parse_palette,
)


def _luma(rgb: np.ndarray) -> np.ndarray:
    a = rgb.astype(np.int32)
    return (a[:, :, 0] * 299 + a[:, :, 1] * 587 + a[:, :, 2] * 114) // 1000


def build_plan(
    frames: Sequence[SourceFrame],
    x: int,
    y: int,
    *,
    loop: bool = False,
    canvas_width: int = DEFAULT_WIDTH,
    canvas_height: int = DEFAULT_HEIGHT,
    max_pixels_per_frame: int | None = None,
) -> Plan:
    """Pack source frames at ``(x, y)`` into a delta plan.

    Frame 0 contains every painted pixel.  Each later frame contains only
    pixels whose colour changed; when ``max_pixels_per_frame`` is set the most
    visually significant changes are kept.
    """
    if not frames:
        raise ValueError("no frames")
    plan_frames: list[Frame] = []
    prev_rgb: np.ndarray | None = None
    prev_mask: np.ndarray | None = None
    for index, frame in enumerate(frames):
        rgb = np.asarray(frame.rgb, dtype=np.uint8)
        if rgb.ndim != 3 or rgb.shape[2] != 3:
            raise ValueError("frame must be HxWx3 RGB")
        h, w, _ = rgb.shape
        if x < 0 or y < 0 or x + w > canvas_width or y + h > canvas_height:
            raise ValueError(f"frame ({w}x{h}) at ({x},{y}) does not fit {canvas_width}x{canvas_height}")
        mask = np.ones((h, w), dtype=bool) if frame.mask is None else np.asarray(frame.mask, dtype=bool)
        if mask.shape != (h, w):
            raise ValueError("frame mask shape does not match RGB frame")
        score: np.ndarray | None = None
        if index == 0:
            ys, xs = np.nonzero(mask)
        else:
            assert prev_rgb is not None and prev_mask is not None
            if rgb.shape != prev_rgb.shape:
                raise ValueError("all frames must have the same size")
            changed = np.any(rgb != prev_rgb, axis=2) & mask
            if prev_mask is not None:
                changed |= mask & ~prev_mask
            ys, xs = np.nonzero(changed)
            if max_pixels_per_frame is not None and ys.size > max_pixels_per_frame:
                cur_l = _luma(rgb[ys, xs])
                old = prev_rgb[ys, xs]
                old_l = _luma(old)
                score = np.abs(cur_l - old_l)
                pick = np.argpartition(score, -max_pixels_per_frame)[-max_pixels_per_frame:]
                pick.sort()
                ys, xs, score = ys[pick], xs[pick], score[pick]
        colors = rgb[ys, xs]
        pixels = (
            (int(x + xs[i]), int(y + ys[i]), int(colors[i, 0]), int(colors[i, 1]), int(colors[i, 2]))
            for i in range(ys.size)
        )
        plan_frames.append(Frame.from_pixels(int(frame.delay_ms), pixels))
        prev_rgb = rgb
        prev_mask = mask
    return Plan(frames=plan_frames, loop=loop)


def plan_from_source(
    path: str | Path,
    x: int,
    y: int,
    *,
    kind: str | None = None,
    width: int | None = None,
    height: int | None = None,
    fps: float = 10.0,
    backdrop: tuple[int, int, int] | None = None,
    palette: list[tuple[int, int, int]] | None = None,
    palette_text: str | None = None,
    mono: bool = False,
    threshold: int = 128,
    start: float = 0.0,
    duration: float | None = None,
    max_frames: int | None = None,
    loop: bool | None = None,
    max_pixels_per_frame: int | None = None,
    canvas_width: int = DEFAULT_WIDTH,
    canvas_height: int = DEFAULT_HEIGHT,
) -> Plan:
    """Load any supported media file and return its PXPL plan."""
    kind = detect_kind(path, kind)
    if palette is None:
        palette = parse_palette(palette_text)
    if kind == "image":
        frames = load_image_frames(path, width=width, height=height, backdrop=backdrop, palette=palette, mono=mono, threshold=threshold)
        default_loop = False
    elif kind == "gif":
        frames = load_gif_frames(
            path,
            width=width,
            height=height,
            backdrop=backdrop if backdrop is not None else (0x0B, 0x10, 0x26),
            palette=palette,
            mono=mono,
            threshold=threshold,
            max_frames=max_frames,
        )
        default_loop = True
    elif kind == "video":
        frames = load_video_frames(
            path,
            width=width,
            height=height,
            fps=fps,
            palette=palette,
            mono=mono,
            threshold=threshold,
            start=start,
            duration=duration,
            max_frames=max_frames,
        )
        default_loop = True
    else:
        raise ValueError(f"unknown source kind: {kind!r}")
    return build_plan(
        frames,
        x,
        y,
        loop=default_loop if loop is None else loop,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
        max_pixels_per_frame=max_pixels_per_frame,
    )
