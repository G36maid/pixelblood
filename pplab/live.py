"""Read-only client for Pixelpings' snapshot + SSE diff protocol."""

from __future__ import annotations

import base64
import io
import json
import urllib.request
from typing import Iterable, Iterator

import numpy as np
from PIL import Image

from .config import DEFAULT_SERVER


def parse_sse(lines: Iterable[bytes | str]) -> Iterator[tuple[str, str]]:
    """Parse Server-Sent Events lines into ``(event, data)`` pairs."""
    event: str | None = None
    data: list[str] = []
    for raw in lines:
        line = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw
        line = line.rstrip("\r\n")
        if line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data.append(line[len("data:") :].lstrip())
        elif line == "":
            if event is not None and data:
                yield event, "\n".join(data)
            event = None
            data = []
    if event is not None and data:
        yield event, "\n".join(data)


def decode_px_diff(data: bytes, width: int) -> tuple[np.ndarray, np.ndarray]:
    """Decode one raw ``px`` batch (6 bytes per pixel) into idx and RGB."""
    arr = np.frombuffer(data, dtype=np.uint8)
    if arr.size == 0:
        return np.empty(0, dtype=np.uint32), np.empty((0, 3), dtype=np.uint8)
    if arr.size % 6:
        raise ValueError("px diff is not a multiple of 6 bytes")
    rec = arr.reshape(-1, 6)
    idx = (rec[:, 0].astype(np.uint32) << 16) | (rec[:, 1].astype(np.uint32) << 8) | rec[:, 2]
    return idx, rec[:, 3:6].copy()


def apply_px_diff(canvas: np.ndarray, data: bytes) -> int:
    """Apply a raw ``px`` batch to an HxWx3 numpy canvas; returns changed count."""
    height, width = canvas.shape[:2]
    idx, rgb = decode_px_diff(data, width)
    if idx.size == 0:
        return 0
    y, x = np.divmod(idx, width)
    ok = (y < height) & (x < width)
    canvas[y[ok], x[ok]] = rgb[ok]
    return int(ok.sum())


def snapshot_to_array(png: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(png)) as image:
        return np.array(image.convert("RGB"))


def fetch_snapshot(server: str = DEFAULT_SERVER, timeout: float = 30.0) -> np.ndarray:
    """Download ``/api/canvas.png`` and return an HxWx3 RGB array."""
    url = server.rstrip("/") + "/api/canvas.png"
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return snapshot_to_array(response.read())


def _decode(event: str, payload: str):
    if event == "snapshot":
        return "snapshot", base64.b64decode(payload)
    if event in ("px", "display"):
        return "px", base64.b64decode(payload)
    if event == "stats":
        return "stats", json.loads(payload)
    return event, payload


def iter_events(server: str = DEFAULT_SERVER, timeout: float = 60.0) -> Iterator[tuple[str, object]]:
    """Yield decoded events from ``/api/events``.

    Events: ``("snapshot", png_bytes)``, ``("px", raw_diff_bytes)``,
    ``("stats", dict)``; other events are passed through as strings.
    """
    url = server.rstrip("/") + "/api/events"
    request = urllib.request.Request(url, headers={"Accept": "text/event-stream", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        for event, payload in parse_sse(response):
            yield _decode(event, payload)
