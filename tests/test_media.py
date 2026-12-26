import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from pplab.packer import plan_from_source
from pplab.plan import Plan


def _plan_pixels(plan_obj, frame_index: int):
    return plan_obj, plan_obj.frames[frame_index]


class ImagePlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_rgba_image_skips_transparent_pixels(self):
        img = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
        for x in range(2):
            img.putpixel((x, 0), (255, 0, 0, 255))
        path = self.dir / "tiny.png"
        img.save(path)
        plan = plan_from_source(path, 100, 200)
        plan, frame0 = _plan_pixels(plan, 0)
        self.assertEqual(plan.frames[0].count, 2)
        self.assertEqual(plan.frames[0].delay_ms, 0)
        self.assertFalse(plan.loop)
        self.assertEqual(list(frame0.pixels()), [(100, 200, (255, 0, 0)), (101, 200, (255, 0, 0))])

    def test_backdrop_fills_rectangle_and_mono_works(self):
        img = Image.new("RGB", (4, 4), (10, 10, 10))
        img.putpixel((1, 1), (250, 250, 250))
        path = self.dir / "mono.png"
        img.save(path)
        plan = plan_from_source(path, 0, 0, backdrop=(0x0B, 0x10, 0x26), mono=True, threshold=128)
        plan, frame0 = _plan_pixels(plan, 0)
        self.assertEqual(plan.frames[0].count, 16)
        pixels = dict(((x, y), rgb) for x, y, rgb in frame0.pixels())
        self.assertEqual(pixels[(1, 1)], (255, 255, 255))
        self.assertEqual(pixels[(0, 0)], (0, 0, 0))

    def test_gif_produces_delta_frames(self):
        frames = []
        for i in range(3):
            im = Image.new("RGB", (16, 16), (0, 0, 0))
            for y in range(4):
                for x in range(4):
                    im.putpixel(((x + i * 4) % 16, y), (255, 0, 0))
            frames.append(im)
        path = self.dir / "move.gif"
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, loop=0)
        plan = plan_from_source(path, 50, 60, backdrop=(0, 0, 0))
        self.assertEqual(Plan.from_bytes(plan.to_bytes()).frames[0].count, plan.frames[0].count)
        self.assertEqual(len(plan.frames), 3)
        self.assertTrue(plan.loop)
        self.assertEqual(plan.frames[0].count, 16 * 16)
        self.assertGreater(plan.frames[1].count, 0)
        self.assertLess(plan.frames[1].count, 16 * 16)
        self.assertEqual([f.delay_ms for f in plan.frames], [100, 100, 100])
        # frame 0 pixel coordinates are offset
        px = list(plan.frames[0].pixels())
        self.assertTrue(all(50 <= x < 66 and 60 <= y < 76 for x, y, _ in px))

    def test_video_via_ffmpeg(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg/ffprobe not available")
        path = self.dir / "clip.mp4"
        import subprocess

        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=32x24:rate=5:duration=0.6",
                "-pix_fmt", "yuv420p", "-y", str(path),
            ],
            check=True,
        )
        plan = plan_from_source(path, 200, 300, fps=5, width=32, height=24)
        self.assertGreaterEqual(len(plan.frames), 2)
        self.assertEqual(plan.frames[0].count, 32 * 24)
        self.assertEqual(plan.frames[0].delay_ms, 200)
        self.assertTrue(any(f.count > 0 for f in plan.frames[1:]))


if __name__ == "__main__":
    unittest.main()
