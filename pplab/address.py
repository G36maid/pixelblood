"""Pixelpings IPv6 address encoding.

Mirrors ``pixel-core.js`` from the Pixelpings site::

    2001:678:ed0:1225:<x>:<y>:<RRGG>:<BB>00

``x`` and ``y`` are written as decimal digits in an IPv6 hex group, so
``x = 1280`` becomes the group ``1280`` (value ``0x1280``), not ``0x4ff``.
The last byte of the address is reserved and must be zero.
"""

from __future__ import annotations

from typing import Iterable

DEFAULT_PREFIX_GROUPS = ("2001", "678", "ed0", "1225")
DEFAULT_WIDTH = 2560
DEFAULT_HEIGHT = 1440


def _expand(addr: str) -> list[str] | None:
    """Expand an IPv6 literal to eight 16-bit groups, or return ``None``."""
    text = addr.strip().lower()
    if not text or any(c not in "0123456789abcdef:" for c in text):
        return None
    if text.count("::") > 1:
        return None
    if "::" in text:
        head, tail = text.split("::", 1)
        head_parts = head.split(":") if head else []
        tail_parts = tail.split(":") if tail else []
        fill = 8 - len(head_parts) - len(tail_parts)
        if fill < 1:
            return None
        parts = head_parts + ["0"] * fill + tail_parts
    else:
        parts = text.split(":")
        if len(parts) != 8:
            return None
    if len(parts) != 8 or any(not p or len(p) > 4 for p in parts):
        return None
    return parts


def prefix_groups(prefix: str = "2001:678:ed0:1225::/64") -> tuple[str, str, str, str]:
    """Return the four IPv6 groups making up a Pixelpings /64 prefix."""
    groups = _expand(prefix.split("/", 1)[0])
    if groups is None:
        raise ValueError(f"invalid IPv6 prefix: {prefix!r}")
    return tuple(f"{int(g, 16):x}" for g in groups[:4])  # type: ignore[return-value]


def decimal_group(value: int) -> int:
    """Pack a decimal coordinate's digits into a 16-bit hex group value.

    ``1280`` -> ``0x1280``; ``59`` -> ``0x0059``.
    """
    if not 0 <= value <= 9999:
        raise ValueError(f"coordinate out of range: {value}")
    return (
        ((value // 1000) % 10) << 12
        | ((value // 100) % 10) << 8
        | ((value // 10) % 10) << 4
        | (value % 10)
    )


def group_octets(value: int) -> tuple[int, int]:
    """Return the two address bytes for a decimal-digit group."""
    packed = decimal_group(value)
    return (packed >> 8) & 0xFF, packed & 0xFF


def pixel_address(
    x: int,
    y: int,
    rgb: tuple[int, int, int],
    groups: Iterable[str] = DEFAULT_PREFIX_GROUPS,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
) -> str:
    """Build the IPv6 destination address that paints pixel ``(x, y)``."""
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError(f"pixel ({x}, {y}) outside {width}x{height}")
    r, g, b = (int(c) for c in rgb)
    if not all(0 <= c <= 255 for c in (r, g, b)):
        raise ValueError("RGB components must be in 0..255")
    p = ":".join(f"{int(g_, 16):x}" for g_ in groups)
    return f"{p}:{x}:{y}:{r:02x}{g:02x}:{b:02x}00"


def address_octets(
    x: int,
    y: int,
    rgb: tuple[int, int, int],
    groups: Iterable[str] = DEFAULT_PREFIX_GROUPS,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
) -> bytes:
    """Return the 16 raw IPv6 destination bytes (used for ICMPv6 sockets)."""
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError(f"pixel ({x}, {y}) outside {width}x{height}")
    r, g, b = (int(c) for c in rgb)
    if not all(0 <= c <= 255 for c in (r, g, b)):
        raise ValueError("RGB components must be in 0..255")
    prefix = b"".join(int(g_, 16).to_bytes(2, "big") for g_ in groups)
    x_hi, x_lo = group_octets(x)
    y_hi, y_lo = group_octets(y)
    return prefix + bytes((x_hi, x_lo, y_hi, y_lo, r, g, b, 0))


def decode_address(
    addr: str,
    groups: Iterable[str] = DEFAULT_PREFIX_GROUPS,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
) -> tuple[int, int, tuple[int, int, int]]:
    """Inverse of :func:`pixel_address`, matching the site's validation rules."""
    parts = _expand(addr)
    if parts is None:
        raise ValueError("syntax")
    prefix = [int(g, 16) for g in groups]
    if any(int(parts[i], 16) != prefix[i] for i in range(4)):
        raise ValueError("prefix")
    last = int(parts[7], 16)
    if last & 0xFF:
        raise ValueError("reserved")
    if not parts[4].isdigit() or not parts[5].isdigit():
        raise ValueError("decimal")
    x, y = int(parts[4], 10), int(parts[5], 10)
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError("range")
    rg = int(parts[6], 16)
    return x, y, ((rg >> 8) & 0xFF, rg & 0xFF, (last >> 8) & 0xFF)
