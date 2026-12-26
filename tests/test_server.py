import json
import socket
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image
import io

from pplab.config import Config, DEFAULT_BACKGROUND
from pplab.live import fetch_snapshot, iter_events
from pplab.plan import Frame, PIXEL, Plan
from pplab.server import LabServer


def _get(url: str):
    with urllib.request.urlopen(url, timeout=10) as response:
        return response.read()


def _post(url: str, body: bytes, content_type: str = "application/octet-stream"):
    request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": content_type})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode())


def _pixel_record(x: int, y: int, r: int, g: int, b: int) -> bytes:
    return PIXEL.pack(x, y, r, g, b)[:7]


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = LabServer(port=0, udp_port=0, plans_dir=self.tmp.name, config=Config(width=64, height=48, rate=48000, burst=48000))
        self.server.start()
        self.base = self.server.url.rstrip("/")
        self.udp_addr = ("127.0.0.1", self.server.udp_port)

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def test_config_and_stats(self):
        cfg = json.loads(_get(self.base + "/api/config"))
        self.assertEqual((cfg["width"], cfg["height"]), (64, 48))
        self.assertTrue(cfg["demo"])
        self.assertIn("udpIngest", cfg)
        stats = json.loads(_get(self.base + "/api/stats"))
        self.assertEqual(stats["pixelsToday"], 0)
        self.assertEqual(stats["viewers"], 0)

    def test_http_ingest_and_snapshot(self):
        applied = _post(self.base + "/api/ingest", _pixel_record(3, 4, 10, 20, 30) + _pixel_record(5, 6, 40, 50, 60))
        self.assertEqual(applied, {"applied": 2})
        snapshot = fetch_snapshot(self.base)
        self.assertEqual(snapshot.shape, (48, 64, 3))
        self.assertEqual(snapshot[4, 3].tolist(), [10, 20, 30])
        self.assertEqual(snapshot[6, 5].tolist(), [40, 50, 60])
        png = _get(self.base + "/api/canvas.png?box=3,4,3,3&scale=2")
        cropped = np.array(Image.open(io.BytesIO(png)).convert("RGB"))
        self.assertEqual(cropped.shape[:2], (6, 6))
        self.assertEqual(cropped[0, 0].tolist(), [10, 20, 30])

    def test_udp_ingest(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.sendto(_pixel_record(7, 8, 200, 100, 50), self.udp_addr)
        finally:
            sock.close()
        deadline = time.time() + 3
        snapshot = None
        while time.time() < deadline:
            snapshot = fetch_snapshot(self.base)
            if snapshot[8, 7].tolist() == [200, 100, 50]:
                break
            time.sleep(0.05)
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot[8, 7].tolist(), [200, 100, 50])

    def test_sse_snapshot_then_px(self):
        events = iter_events(self.base, timeout=10)
        try:
            event, payload = next(events)
            self.assertEqual(event, "snapshot")
            self.assertIn(b"PNG", payload[:8])
            _post(self.base + "/api/ingest", _pixel_record(1, 2, 9, 8, 7))
            deadline = time.time() + 4
            seen_px = False
            while time.time() < deadline:
                event, payload = next(events)
                if event == "px":
                    self.assertEqual(len(payload) % 6, 0)
                    seen_px = True
                    break
            self.assertTrue(seen_px)
        finally:
            events.close()

    def test_plan_upload_list_play_and_reset(self):
        pixels0 = [(x, y, 255, 0, 0) for y in range(2) for x in range(2)]
        pixels1 = [(0, 0, 0, 0, 255)]
        plan = Plan(frames=[Frame.from_pixels(0, pixels0), Frame.from_pixels(100, pixels1)], loop=False)
        blob = plan.to_bytes()
        info = _post(self.base + "/api/plan?name=demo.pxpl", blob, "application/octet-stream")
        self.assertEqual(info["name"], "demo.pxpl")
        self.assertEqual(info["frames"], 2)

        listing = json.loads(_get(self.base + "/api/plans"))
        self.assertEqual([p["name"] for p in listing["plans"]], ["demo.pxpl"])

        result = _post(self.base + "/api/play", json.dumps({"name": "demo.pxpl", "loop": False, "rate": 0}).encode(), "application/json")
        self.assertTrue(result["ok"])
        deadline = time.time() + 3
        snapshot = None
        while time.time() < deadline:
            snapshot = fetch_snapshot(self.base)
            if snapshot[0, 0].tolist() == [0, 0, 255]:
                break
            time.sleep(0.05)
        self.assertEqual(snapshot[0, 0].tolist(), [0, 0, 255])
        self.assertEqual(snapshot[1, 1].tolist(), [255, 0, 0])

        _post(self.base + "/api/reset", b"", "application/json")
        snapshot = fetch_snapshot(self.base)
        self.assertEqual(snapshot[0, 0].tolist(), list(DEFAULT_BACKGROUND))

    def test_bad_requests(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            _post(self.base + "/api/play", json.dumps({"name": "../evil.pxpl"}).encode(), "application/json")
        self.assertEqual(ctx.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            _post(self.base + "/api/plan?name=bad.txt", b"x")
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
