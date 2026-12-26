"""Configuration fetch and defaults for Pixelpings and the local lab."""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass

DEFAULT_SERVER = "https://pixelpings.ffmuc.net"
DEFAULT_WIDTH = 2560
DEFAULT_HEIGHT = 1440
DEFAULT_RATE = 48_000
DEFAULT_BURST = 48_000
DEFAULT_GLOBAL_RATE = 700_000
DEFAULT_BACKGROUND = (0x0B, 0x10, 0x26)
DEFAULT_PREFIX = "2001:678:ed0:1225::/64"


def parse_hex_rgb(value: str) -> tuple[int, int, int]:
    """Parse ``#rrggbb`` or ``rrggbb`` into an RGB tuple."""
    text = str(value).strip().lstrip("#")
    if len(text) != 6:
        raise ValueError(f"expected a 6-digit hex colour, got {value!r}")
    return tuple(int(text[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def hex_rgb(rgb: tuple[int, int, int]) -> str:
    """Format an RGB tuple as ``rrggbb`` (no leading ``#``)."""
    return "".join(f"{int(c):02x}" for c in rgb)


@dataclass(frozen=True)
class Config:
    """The subset of ``/api/config`` the lab cares about."""

    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    rate: int = DEFAULT_RATE
    burst: int = DEFAULT_BURST
    global_rate: int = DEFAULT_GLOBAL_RATE
    background: tuple[int, int, int] = DEFAULT_BACKGROUND
    prefix: str = DEFAULT_PREFIX
    fade_seconds: float = 0.0
    frozen: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        background = data.get("background", hex_rgb(DEFAULT_BACKGROUND))
        rate = int(data.get("rate", DEFAULT_RATE))
        return cls(
            width=int(data.get("width", DEFAULT_WIDTH)),
            height=int(data.get("height", DEFAULT_HEIGHT)),
            rate=rate,
            burst=int(data.get("burst", rate)),
            global_rate=int(data.get("globalRate", DEFAULT_GLOBAL_RATE)),
            background=parse_hex_rgb(background),
            prefix=str(data.get("prefix", DEFAULT_PREFIX)),
            fade_seconds=float(data.get("fadeSeconds", 0.0)),
            frozen=bool(data.get("frozen", False)),
        )

    def to_dict(self, *, demo: bool = False) -> dict:
        return {
            "background": hex_rgb(self.background),
            "burst": self.burst,
            "demo": demo,
            "fadeSeconds": self.fade_seconds,
            "frozen": self.frozen,
            "globalRate": self.global_rate,
            "height": self.height,
            "httpPing": False,
            "prefix": self.prefix,
            "rate": self.rate,
            "width": self.width,
        }


def fetch_config(server: str = DEFAULT_SERVER, timeout: float = 10.0) -> Config:
    """Read ``/api/config`` from a Pixelpings-compatible server."""
    url = server.rstrip("/") + "/api/config"
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return Config.from_dict(json.loads(response.read().decode("utf-8")))
