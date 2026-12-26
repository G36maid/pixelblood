import unittest

from pplab.plan import Frame
from pplab.plan import Plan as PXPlan


class PlanTests(unittest.TestCase):
    def test_roundtrip_and_summary(self):
        frames = [
            Frame.from_pixels(0, [(1, 2, 3, 4, 5), (10, 20, 30, 40, 50)]),
            Frame.from_pixels(100, [(11, 21, 0, 0, 0)]),
        ]
        plan = PXPlan(frames=frames, loop=True)
        blob = plan.to_bytes()
        self.assertEqual(len(blob), 16 + 2 * 8 + 3 * 8)
        parsed = PXPlan.from_bytes(blob)
        self.assertTrue(parsed.loop)
        self.assertEqual([f.delay_ms for f in parsed.frames], [0, 100])
        self.assertEqual([f.count for f in parsed.frames], [2, 1])
        self.assertEqual(list(parsed.frames[0].records()), [(1, 2, 3, 4, 5), (10, 20, 30, 40, 50)])
        self.assertEqual(list(parsed.frames[1].pixels()), [(11, 21, (0, 0, 0))])
        info = parsed.summary(rate=48_000, burst=48_000)
        self.assertEqual(info["frames"], 2)
        self.assertEqual(info["duration_ms"], 100)
        self.assertEqual(info["total_pixels"], 3)
        self.assertAlmostEqual(info["avg_px_per_s"], 30.0)
        self.assertAlmostEqual(info["peak_frame_px_per_s"], 10.0)
        self.assertTrue(info["budget"]["ok"])

    def test_budget_flags_over_budget(self):
        frames = [
            Frame.from_pixels(0, [(0, 0, 1, 2, 3)]),
            Frame.from_pixels(100, [(0, 0, 1, 2, 3)] * 50),
        ]
        plan = PXPlan(frames=frames, loop=True)
        info = plan.summary(rate=100, burst=100, margin=0.9)
        self.assertFalse(info["budget"]["ok"])

    def test_rejects_corrupt(self):
        with self.assertRaises(ValueError):
            PXPlan.from_bytes(b"nope")
        blob = PXPlan(frames=[Frame.from_pixels(0, [(1, 2, 3, 4, 5)])]).to_bytes()
        with self.assertRaises(ValueError):
            PXPlan.from_bytes(blob[:-1])
        with self.assertRaises(ValueError):
            PXPlan.from_bytes(blob + b"\x00")


if __name__ == "__main__":
    unittest.main()
