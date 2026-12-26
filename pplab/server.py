"""Local Pixelpings-compatible sandbox server with a live web canvas.

The HTTP API mirrors the real site closely enough for ``pplab.live`` and the
bundled web UI to work unchanged:

    GET  /api/config          canvas settings
    GET  /api/canvas.png      full canvas snapshot (PNG)
    GET  /api/events          SSE: snapshot, px (6-byte diffs), stats, reset
    GET  /api/stats           pixels/second and viewer count
    GET  /api/plans           list .pxpl plans with budget summaries
    POST /api/plan?name=x     upload raw PXPL bytes
    POST /api/play            play a plan: {"name", "loop", "rate"}
    POST /api/stop            stop playback
    POST /api/reset           clear the canvas to the background colour
    POST /api/ingest          raw 7-byte pixel records (x u16le, y u16le, r, g, b)

A UDP listener accepts datagrams of the same 7-byte records, which is what
the Blood sender uses for local high-speed tests.
"""

from __future__ import annotations

import base64
import io
import json
import os
import queue
import re
import socket
import threading
import time
import traceback
from collections import deque
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
from PIL import Image

from .config import Config, DEFAULT_PREFIX, hex_rgb
from .plan import Plan

WEB_DIR = Path(__file__).resolve().parent / "web"
RECORD_DTYPE = np.dtype(
    [("x", "<u2"), ("y", "<u2"), ("r", "u1"), ("g", "u1"), ("b", "u1"), ("pad", "u1")]
)
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.pxpl$")


def encode_png(array: np.ndarray, *, level: int = 1) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(array).save(buf, format="PNG", compress_level=level)
    return buf.getvalue()


class CanvasState:
    """Thread-safe canvas + pending-diff bookkeeping."""

    def __init__(self, width: int, height: int, background: tuple[int, int, int], rate: int, burst: int):
        self.width = width
        self.height = height
        self.background = tuple(background)
        self.rate = rate
        self.burst = burst
        self.canvas = np.empty((height, width, 3), dtype=np.uint8)
        self.canvas[:] = self.background
        self.lock = threading.Lock()
        self.pending: dict[int, tuple[int, int, int]] = {}
        self.subscribers: list[queue.Queue] = []
        self.total_pixels = 0
        self._recent: deque[tuple[float, int]] = deque()
        self.closed = False

    # -- writes ---------------------------------------------------------
    def apply_arrays(self, xs, ys, rgb) -> int:
        xs = np.asarray(xs)
        ys = np.asarray(ys)
        rgb = np.asarray(rgb, dtype=np.uint8).reshape(-1, 3)
        if xs.size == 0:
            return 0
        from_ = np.asarray(xs, dtype=np.int64)
        ok = (from_ >= 0) & (from_ < self.width) & (np.asarray(ys, dtype=np.int64) >= 0) & (np.asarray(ys, dtype=np.int64) < self.height)
        if not ok.all():
            xs, ys, rgb = xs[ok], ys[ok], rgb[ok]
            if xs.size == 0:
                return 0
        xi = xs.astype(np.int32)
        yi = ys.astype(np.int32)
        colors = rgb.tolist()
        idxs = (yi * self.width + xi).tolist()
        with self.lock:
            self.canvas[yi, xi] = rgb
            pend = self.pending
            for idx, col in zip(idxs, colors):
                pend[int(idx)] = (int(col[0]), int(col[1]), int(col[2]))
            n = len(idxs)
            self.total_pixels += n
            self._recent.append((time.monotonic(), n))
        return int(xs.size)

    def ingest_records(self, data: bytes) -> int:
        """Apply packed 7-byte local records: x u16le, y u16le, r, g, b."""
        n = len(data) // 7
        if n == 0:
            return 0
        rec = np.frombuffer(data[: n * 7], dtype=np.uint8).reshape(n, 7)
        xs = rec[:, 0].astype(np.uint16) | (rec[:, 1].astype(np.uint16) << 8)
        ys = rec[:, 2].astype(np.uint16) | (rec[:, 3].astype(np.uint16) << 8)
        return self.apply_arrays(xs, ys, rec[:, 4:7])

    def apply_frame(self, frame) -> int:
        rec = np.frombuffer(frame.data, dtype=RECORD_DTYPE)
        if rec.size == 0:
            return 0
        rgb = np.stack([rec["r"], rec["g"], rec["b"]], axis=1)
        return self.apply_arrays(rec["x"], rec["y"], rgb)

    def apply_pixels(self, pixels) -> int:
        if not pixels:
            return 0
        arr = np.asarray(list(pixels), dtype=np.int32)
        if arr.size == 0:
            return 0
        return self.apply_arrays(arr[:, 0], arr[:, 1], arr[:, 2:5].astype(np.uint8))

    # -- reads ----------------------------------------------------------
    def snapshot_png(self, *, box: tuple[int, int, int, int] | None = None, scale: int | None = None) -> bytes:
        with self.lock:
            snap = self.canvas.copy()
        if box is not None:
            x, y, w, h = box
            x0, y0 = max(0, x), max(0, y)
            x1, y1 = min(self.width, x + w), min(self.height, y + h)
            snap = snap[y0:y1, x0:x1]
        if scale and scale > 1:
            with Image.fromarray(snap) as im:
                snap = np.array(im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST))
        return encode_png(snap)

    def stats(self) -> dict:
        now = time.monotonic()
        with self.lock:
            while self._recent and self._recent[0][0] < now - 2.0:
                self._recent.popleft()
            pps = sum(n for t, n in self._recent if t >= now - 1.0)
            viewers = len(self.subscribers)
            total = self.total_pixels
        return {
            "time": datetime.now().astimezone().isoformat(),
            "date": date.today().isoformat(),
            "pixelsToday": total,
            "networksToday": 1,
            "pixelsPerSecond": round(pps, 1),
            "viewers": viewers,
        }

    # -- pub/sub --------------------------------------------------------
    def subscribe(self):
        q: queue.Queue = queue.Queue()
        with self.lock:
            snap = self.canvas.copy()
            self.subscribers.append(q)
        return q, encode_png(snap)

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.subscribers:
                self.subscribers.remove(q)

    def flush(self) -> int:
        with self.lock:
            if not self.pending:
                return 0
            pending = self.pending
            self.pending = {}
            subs = list(self.subscribers)
        buf = bytearray(len(pending) * 6)
        pos = 0
        for idx, (r, g, b) in pending.items():
            buf[pos] = (idx >> 16) & 0xFF
            buf[pos + 1] = (idx >> 8) & 0xFF
            buf[pos + 2] = idx & 0xFF
            buf[pos + 3] = r
            buf[pos + 4] = g
            buf[pos + 5] = b
            pos += 6
        data = bytes(buf)
        for q in subs:
            q.put(("px", data))
        return len(pending)

    def broadcast_stats(self) -> None:
        payload = json.dumps(self.stats()).encode("utf-8")
        with self.lock:
            subs = list(self.subscribers)
        for q in subs:
            q.put(("stats", payload))

    def reset(self) -> None:
        with self.lock:
            self.canvas[:] = self.background
            self.pending.clear()
            self.total_pixels = 0
            self._recent.clear()
            subs = list(self.subscribers)
        for q in subs:
            q.put(("reset", b""))

    def close(self) -> None:
        with self.lock:
            self.closed = True
            subs = list(self.subscribers)
            self.subscribers.clear()
        for q in subs:
            q.put(("reset", b""))


class Broadcaster(threading.Thread):
    def __init__(self, state: CanvasState, stop_event: threading.Event, tick: float = 0.1):
        super().__init__(daemon=True)
        self.state = state
        self.stop_event = stop_event
        self.tick = tick
        self.last_stats = 0.0

    def run(self) -> None:
        while not self.stop_event.wait(self.tick):
            self.state.flush()
            now = time.monotonic()
            if now - self.last_stats >= 1.0:
                self.last_stats = now
                self.state.broadcast_stats()


class TokenBucket:
    """Same idea as the Blood sender: pixels/sec with a burst allowance."""

    def __init__(self, rate: int, burst: int):
        self.rate = float(rate)
        self.burst = float(burst)
        self.tokens = float(burst)
        self.last = time.monotonic()

    def take(self, want: int, stop_event: threading.Event | None = None) -> int:
        if want <= 0:
            return 0
        if self.rate <= 0:
            return want
        while True:
            now = time.monotonic()
            self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
            self.last = now
            if self.tokens >= 1.0:
                n = min(want, int(self.tokens))
                self.tokens -= n
                return n
            need = (1.0 - self.tokens) / self.rate
            if stop_event is not None:
                if stop_event.wait(need):
                    return 0
            else:
                time.sleep(need)


class PlanPlayer(threading.Thread):
    """Play a PXPL plan into a CanvasState at a simulated per-/64 rate."""

    def __init__(self, state: CanvasState, plan: Plan, name: str, *, rate: int, burst: int, loop: bool):
        super().__init__(daemon=True)
        self.state = state
        self.plan = plan
        self.name = name
        self.rate = int(rate)
        self.burst = int(burst)
        self.loop = bool(loop)
        duration = sum(f.delay_ms for f in plan.frames)
        if self.loop and duration <= 0:
            self.loop = False
        self.stop_event = threading.Event()
        self.bucket = TokenBucket(self.rate, self.burst)
        self.frame_index = -1
        self.passes = 0
        self.finished = False

    def run(self) -> None:
        due = time.monotonic()
        try:
            while not self.stop_event.is_set():
                for index, frame in enumerate(self.plan.frames):
                    self.frame_index = index
                    wait = due - time.monotonic()
                    if wait > 0 and self.stop_event.wait(wait):
                        return
                    self._send_frame(frame)
                    if self.stop_event.is_set():
                        return
                    due += frame.delay_ms / 1000.0
                self.passes += 1
                if not self.loop:
                    break
        finally:
            self.finished = True

    def _send_frame(self, frame) -> None:
        xs, ys, rgbs = frame.rgb_arrays()
        n = int(xs.size)
        pos = 0
        if self.rate <= 0:
            self.state.apply_arrays(xs, ys, rgbs)
            return
        while pos < n and not self.stop_event.is_set():
            got = self.bucket.take(n - pos, self.stop_event)
            if got <= 0:
                return
            self.state.apply_arrays(xs[pos : pos + got], ys[pos : pos + got], rgbs[pos : pos + got])
            pos += got

    def status(self) -> dict:
        return {
            "playing": (not self.finished) and (not self.stop_event.is_set()),
            "name": self.name,
            "frame": max(0, self.frame_index + 1),
            "frames": len(self.plan.frames),
            "passes": self.passes,
            "loop": self.loop,
            "rate": self.rate,
        }


class UdpIngest(threading.Thread):
    def __init__(self, state: CanvasState, host: str = "127.0.0.1", port: int = 9999):
        super().__init__(daemon=True)
        self.state = state
        self.stop_event = threading.Event()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.sock.settimeout(0.5)
        self.address = self.sock.getsockname()

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                data, _peer = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                self.state.ingest_records(data)
            except Exception:
                traceback.print_exc()
        try:
            self.sock.close()
        except OSError:
            pass

    def stop(self) -> None:
        self.stop_event.set()
        try:
            self.sock.close()
        except OSError:
            pass


class LabHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class LabHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PixelpingsLab/0.1"

    def log_message(self, fmt, *args):  # noqa: N802
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)

    # -- helpers --------------------------------------------------------
    @property
    def state(self) -> CanvasState:
        return self.server.state

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, obj, status: int = 200) -> None:
        self._send_bytes(json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8", status=status)

    def _read_body(self, limit: int = 64 * 1024 * 1024) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > limit:
            raise ValueError("invalid Content-Length")
        return self.rfile.read(length) if length else b""

    def _serve_static(self, name: str) -> None:
        target = (WEB_DIR / name).resolve()
        if not target.is_file() or WEB_DIR.resolve() not in target.parents:
            self._send_json({"error": "not found"}, 404)
            return
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
        }.get(target.suffix, "application/octet-stream")
        self._send_bytes(target.read_bytes(), ctype)

    def _stop_player(self) -> None:
        with self.server.player_lock:
            player = self.server.player
            self.server.player = None
        if player is not None:
            player.stop_event.set()

    # -- GET ------------------------------------------------------------
    def do_GET(self):  # noqa: N802
        parts = urlsplit(self.path)
        path = parts.path
        query = parse_qs(parts.query)
        if path in ("/", "/index.html"):
            return self._serve_static("index.html")
        if path in ("/app.js", "/style.css"):
            return self._serve_static(path.lstrip("/"))
        if path == "/api/config":
            from .config import Config as _C

            cfg = self.server.config.to_dict(demo=True)
            cfg["udpIngest"] = self.server.udp_ingest
            return self._send_json(cfg)
        if path == "/api/canvas.png":
            box = None
            scale = None
            if "box" in query:
                try:
                    box = tuple(int(v) for v in query["box"][0].split(","))  # type: ignore[assignment]
                    if len(box) != 4:
                        raise ValueError
                except Exception:
                    return self._send_json({"error": "bad box"}, 400)
            if "scale" in query:
                try:
                    scale = max(1, int(query["scale"][0]))
                except ValueError:
                    return self._send_json({"error": "bad scale"}, 400)
            return self._send_bytes(self.state.snapshot_png(box=box, scale=scale), "image/png")
        if path == "/api/stats":
            return self._send_json(self.state.stats())
        if path == "/api/plans":
            plans = []
            for file in sorted(self.server.plans_dir.glob("*.pxpl")):
                try:
                    plan = Plan.from_bytes(file.read_bytes())
                    info = plan.summary(rate=self.state.rate, burst=self.state.burst)
                    info["name"] = file.name
                    plans.append(info)
                except Exception as exc:  # noqa: BLE001
                    plans.append({"name": file.name, "error": str(exc)})
            return self._send_json({"plans": plans})
        if path == "/api/status":
            with self.server.player_lock:
                player = self.server.player
            if player is None:
                return self._send_json({"playing": False})
            return self._send_json(player.status())
        if path == "/api/events":
            return self._sse()
        return self._send_json({"error": "not found"}, 404)

    def _sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True
        q, png = self.state.subscribe()
        try:
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.flush()
            self._sse_send("snapshot", base64.b64encode(png).decode("ascii"))
            while True:
                try:
                    kind, payload = q.get(timeout=1.0)
                except queue.Empty:
                    continue
                if kind == "reset":
                    self._sse_send("reset", "{}")
                    break
                if kind == "px":
                    self._sse_send("px", base64.b64encode(payload).decode("ascii"))
                elif kind == "stats":
                    self._sse_send("stats", payload.decode("utf-8") if isinstance(payload, bytes) else str(payload))
        except (BrokenPipeError, ConnectionResetError, ValueError):
            pass
        finally:
            self.state.unsubscribe(q)

    def _sse_send(self, event: str, data: str) -> None:
        self.wfile.write(f"event: {event}\ndata: {data}\n\n".encode("utf-8"))
        self.wfile.flush()

    # -- POST -----------------------------------------------------------
    def do_POST(self):  # noqa: N802
        parts = urlsplit(self.path)
        path = parts.path
        query = parse_qs(parts.query)
        try:
            body = self._read_body()
        except ValueError as exc:
            return self._send_json({"error": str(exc)}, 400)
        if path == "/api/ingest":
            n = self.state.ingest_records(body)
            return self._send_json({"applied": n})
        if path == "/api/plan":
            name = (query.get("name") or [""])[0]
            if not SAFE_NAME.fullmatch(name):
                return self._send_json({"error": "plan name must match [A-Za-z0-9._-]+.pxpl"}, 400)
            try:
                plan = Plan.from_bytes(body)
            except ValueError as exc:
                return self._send_json({"error": f"invalid plan: {exc}"}, 400)
            self.server.plans_dir.mkdir(parents=True, exist_ok=True)
            (self.server.plans_dir / name).write_bytes(body)
            info = plan.summary(rate=self.state.rate, burst=self.state.burst)
            info["name"] = name
            return self._send_json(info)
        if path == "/api/play":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                return self._send_json({"error": "invalid JSON"}, 400)
            name = str(payload.get("name", ""))
            if not SAFE_NAME.fullmatch(name):
                return self._send_json({"error": "bad plan name"}, 400)
            file = self.server.plans_dir / name
            if not file.is_file():
                return self._send_json({"error": "plan not found"}, 404)
            try:
                plan = Plan.from_bytes(file.read_bytes())
            except ValueError as exc:
                return self._send_json({"error": f"invalid plan: {exc}"}, 400)
            rate = int(payload.get("rate", self.state.rate))
            if rate < 0:
                return self._send_json({"error": "rate must be >= 0"}, 400)
            loop = bool(payload.get("loop", plan.loop))
            self._stop_player()
            player = PlanPlayer(self.state, plan, name, rate=rate, burst=self.state.burst, loop=loop)
            with self.server.player_lock:
                self.server.player = player
            player.start()
            return self._send_json({"ok": True, "name": name, "loop": loop, "rate": rate})
        if path == "/api/stop":
            self._stop_player()
            return self._send_json({"ok": True})
        if path == "/api/reset":
            self.state.reset()
            return self._send_json({"ok": True})
        return self._send_json({"error": "not found"}, 404)


class LabServer:
    """Convenience wrapper that runs HTTP + broadcaster + UDP ingest."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8000,
        *,
        udp_host: str = "127.0.0.1",
        udp_port: int | None = 9999,
        plans_dir: str | Path = "plans",
        config: Config | None = None,
        verbose: bool = False,
    ):
        self.config = config or Config()
        self.host = host
        self.plans_dir = Path(plans_dir)
        self.plans_dir.mkdir(parents=True, exist_ok=True)
        self.state = CanvasState(
            self.config.width,
            self.config.height,
            self.config.background,
            self.config.rate,
            self.config.burst,
        )
        self.stop_event = threading.Event()
        self.httpd = LabHttpServer((host, port), LabHandler)
        self.httpd.state = self.state
        self.httpd.config = self.config
        self.httpd.plans_dir = self.plans_dir
        self.httpd.player_lock = threading.Lock()
        self.httpd.player = None
        self.httpd.verbose = verbose
        self.port = self.httpd.server_address[1]
        self.udp: UdpIngest | None = None
        self.udp_host = udp_host
        self.udp_port: int | None = None
        if udp_port is not None:
            self.udp = UdpIngest(self.state, udp_host, udp_port)
            self.udp_port = self.udp.address[1]
        self.httpd.udp_ingest = f"{udp_host}:{self.udp_port}" if self.udp_port is not None else None
        self.broadcaster = Broadcaster(self.state, self.stop_event)
        self._http_thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    def start(self) -> "LabServer":
        self._http_thread = threading.Thread(
            target=self.httpd.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True
        )
        self._http_thread.start()
        self.broadcaster.start()
        if self.udp is not None:
            self.udp.start()
        return self

    def stop(self) -> None:
        self.stop_event.set()
        if self.udp is not None:
            self.udp.stop()
        with self.httpd.player_lock:
            player = self.httpd.player
            self.httpd.player = None
        if player is not None:
            player.stop_event.set()
        self.state.close()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.broadcaster.join(timeout=3.0)
        if self._http_thread is not None:
            self._http_thread.join(timeout=3.0)
