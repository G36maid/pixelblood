"""Generate the tiny sample PNG and animated GIF referenced by the README."""

from pathlib import Path

from PIL import Image, ImageDraw


def main() -> None:
    out = Path(__file__).resolve().parent

    img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((2, 2, 29, 29), fill=(117, 181, 75, 255))
    draw.rectangle((12, 12, 19, 19), fill=(220, 0, 103, 255))
    img.save(out / "sample.png")

    frames = []
    for i in range(8):
        frame = Image.new("RGB", (32, 32), (11, 16, 38))
        draw = ImageDraw.Draw(frame)
        x = 2 + i * 3
        draw.rectangle((x, 10, x + 6, 21), fill=(255, 255, 255))
        frames.append(frame)
    frames[0].save(out / "sample.gif", save_all=True, append_images=frames[1:], duration=120, loop=0)
    print(f"wrote {out / 'sample.png'} and {out / 'sample.gif'}")


if __name__ == "__main__":
    main()
