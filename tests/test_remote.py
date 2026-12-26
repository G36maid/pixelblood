import unittest

import numpy as np

from pplab.live import apply_px_diff, decode_px_diff, parse_sse


class LiveProtocolTests(unittest.TestCase):
    def test_parse_sse(self):
        lines = [
            b"retry: 3000\n",
            b"\n",
            b"id: e-1\n",
            b"event: snapshot\n",
            b"data: aGVsbG8=\n",
            b"\n",
            b"event: px\n",
            b"data: AAE=\n",
            b"data: AgM=\n",
            b"\n",
        ]
        events = list(parse_sse(lines))
        self.assertEqual(events, [("snapshot", "aGVsbG8="), ("px", "AAE=\nAgM=")])

    def test_px_diff_roundtrip_and_apply(self):
        width = 10
        idx = 3 * width + 4
        raw = bytes([(idx >> 16) & 0xFF, (idx >> 8) & 0xFF, idx & 0xFF, 9, 8, 7])
        idxs, rgb = decode_px_diff(raw, width)
        self.assertEqual(idxs.tolist(), [34])
        self.assertEqual(rgb.tolist(), [[9, 8, 7]])
        canvas = np.zeros((5, width, 3), dtype=np.uint8)
        apply_px_diff(canvas, raw)
        self.assertEqual(canvas[3, 4].tolist(), [9, 8, 7])
        self.assertEqual(apply_px_diff(canvas, b""), 0)
        with self.assertRaises(ValueError):
            decode_px_diff(b"\x00\x01", width)


if __name__ == "__main__":
    unittest.main()
