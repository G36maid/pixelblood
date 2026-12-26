"""PXPL v1: compact binary plan of timed pixel frames.

Layout (little-endian)::

    header:  magic "PXPL" (4) | version u8 | flags u8 | reserved u16 |
             frame_count u32 | reserved u32
    frame:   delay_ms u32 | pixel_count u32 | pixel_count * 8-byte record
    record:  x u16 | y u16 | r u8 | g u8 | b u8 | pad u8

``delay_ms`` is how long the frame stays on screen before the next frame is
sent (frame 0 is sent immediately; for looping plans the last delay wraps to
frame 0).  Frame 0 normally paints the full region; later frames contain
only changed pixels.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Iterable, Iterator

MAGIC = b"PXPL"
VERSION = 1
FLAG_LOOP = 0x01
MAX_FRAMES = 1_000_000

HEADER = struct.Struct("<4sBBHII")
FRAME = struct.Struct("<II")
PIXEL = struct.Struct("<HHBBBx")
PIXEL_SIZE = PIXEL.size  # 8 bytes
RECORD = tuple[int, int, tuple[int, int, int]]


def _pixel_bytes(pixels: Iterable[tuple[int, int, int, int, int]]) -> bytes:
    out = bytearray()
    for x, y, r, g, b in pixels:
        if not (0 <= x <= 0xFFFF and 0 <= y <= 0xFFFF):
            raise ValueError(f"pixel coordinate out of range: ({x}, {y})")
        if not (0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255):
            raise ValueError("colour component out of range")
        out += PIXEL.pack(x, y, r, g, b)
    return bytes(out)


@dataclass
class Frame:
    """One timed frame; ``data`` is packed 8-byte pixel records."""

    delay_ms: int
    data: bytes = b""

    def __post_init__(self) -> None:
        if self.delay_ms < 0:
            raise ValueError("delay_ms must be >= 0")
        if len(self.data) % PIXEL_SIZE:
            raise ValueError("frame data is not a multiple of the pixel record size")

    @property
    def count(self) -> int:
        return len(self.data) // PIXEL_SIZE

    @classmethod
    def from_pixels(cls, delay_ms: int, pixels: Iterable[tuple[int, int, int, int, int]]) -> "Frame":
        return cls(delay_ms, _pixel_bytes(pixels))

    def records(self) -> Iterator[tuple[int, int, int, int, int]]:
        for x, y, r, g, b in PIXEL.iter_unpack(self.data):
            yield x, y, r, g, b

    def pixels(self) -> Iterator[RECORD]:
        for x, y, r, g, b in PIXEL.iter_unpack(self.data):
            yield x, y, (r, g, b)

    def rgb_arrays(self):
        import numpy as np

        rec = np.frombuffer(self.data, dtype=np.dtype([("x", "<u2"), ("y", "<u2"), ("r", "u1"), ("g", "u1"), ("b", "u1"), ("pad", "u1")]))
        return rec["x"], rec["y"], np.stack([rec["r"], rec["g"], rec["b"]], axis=1)


@dataclass
class Plan:
    frames: list[Frame]
    loop: bool = False

    def to_bytes(self) -> bytes:
        out = bytearray(HEADER.pack(MAGIC, VERSION, FLAG_LOOP if self.loop else 0, 0, len(self.frames), 0))
        for frame in self.frames:
            out += FRAME.pack(frame.delay_ms, frame.count)
            out += frame.data
        return bytes(out)

    @classmethod
    def from_bytes(cls, data: bytes) -> "Plan":
        if len(data) < HEADER.size:
            raise ValueError("truncated PXPL header")
        magic, version, flags, _reserved, count, _reserved2 = HEADER.unpack_from(data, 0)
        if magic != MAGIC:
            raise ValueError("bad PXPL magic")
        if version != VERSION:
            raise ValueError(f"unsupported PXPL version {version}")
        if count > MAX_FRAMES:
            raise ValueError(f"too many frames: {count}")
        pos = HEADER.size
        frames: list[Frame] = []
        for _ in range(count):
            if pos + FRAME.size > len(data):
                raise ValueError("truncated frame header")
            delay_ms, pixels = FRAME.unpack_from(data, pos)
            pos += FRAME.size
            size = pixels * PIXEL_SIZE
            if pos + size > len(data):
                raise ValueError("truncated frame pixels")
            frames.append(Frame(delay_ms, data[pos : pos + size]))
            pos += size
        if pos != len(data):
            raise ValueError("trailing bytes after last frame")
        return cls(frames=frames, loop=bool(flags & FLAG_LOOP))

    def summary(self, rate: int | None = None, burst: int | None = None, margin: float = 0.9) -> dict:
        """Return metrics used by the CLI and the local UI to judge feasibility."""
        counts = [f.count for f in self.frames]
        total = sum(counts)
        duration_ms = sum(f.delay_ms for f in self.frames)
        avg_pps = (total / (duration_ms / 1000.0)) if duration_ms > 0 else None
        per_frame_pps = [f.count * 1000.0 / f.delay_ms for f in self.frames if f.delay_ms > 0]
        peak_pps = max(per_frame_pps) if per_frame_pps else None
        info: dict = {
            "frames": len(self.frames),
            "duration_ms": duration_ms,
            "total_pixels": total,
            "first_frame_pixels": counts[0] if counts else 0,
            "max_frame_pixels": max(counts) if counts else 0,
            "avg_px_per_s": round(avg_pps, 1) if avg_pps is not None else None,
            "peak_frame_px_per_s": round(peak_pps, 1) if peak_pps is not None else None,
            "loop": self.loop,
            "bytes": len(self.to_bytes()) if self.frames else HEADER.size,
        }
        if rate is not None:
            limit = rate * margin
            notes: list[str] = []
            ok = True
            if peak_pps is not None and peak_pps > limit:
                ok = False
                notes.append(f"peak frame rate {peak_pps:.0f} px/s exceeds {limit:.0f} px/s (rate {rate} x {margin:.0%})")
            if avg_pps is not None and avg_pps > limit:
                ok = False
                notes.append(f"average rate {avg_pps:.0f} px/s exceeds {limit:.0f} px/s")
            if burst is not None and counts and counts[0] > burst:
                notes.append(f"first frame {counts[0]} px exceeds burst {burst}; initial paint will be paced")
            info["budget"] = {"rate": rate, "burst": burst, "margin": margin, "ok": ok, "notes": notes}
        return info
