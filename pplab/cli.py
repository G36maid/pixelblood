"""Command line entry point for the Pixelpings lab."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .config import (
    Config,
    DEFAULT_BURST,
    DEFAULT_RATE,
    DEFAULT_SERVER,
    fetch_config,
    parse_hex_rgb,
)
from .live import fetch_snapshot
from .packer import plan_from_source
from .plan import Plan
from .server import LabServer


def _cmd_plan(args: argparse.Namespace) -> int:
    out = Path(args.out) if args.out else Path("plans") / (Path(args.input).stem + ".pxpl")
    out.parent.mkdir(parents=True, exist_ok=True)
    backdrop = parse_hex_rgb(args.backdrop) if args.backdrop else None
    threshold = args.mono if args.mono is not None else 128
    plan = plan_from_source(
        args.input,
        args.x,
        args.y,
        kind=args.kind,
        width=args.width,
        height=args.height,
        fps=args.fps,
        backdrop=backdrop,
        palette_text=args.palette,
        mono=args.mono is not None,
        threshold=threshold,
        start=args.start,
        duration=args.duration,
        max_frames=args.max_frames,
        loop=args.loop,
        max_pixels_per_frame=args.budget,
    )
    out.write_bytes(plan.to_bytes())
    info = plan.summary(rate=args.rate, burst=args.burst, margin=args.margin)
    info["output"] = str(out)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    plan = Plan.from_bytes(Path(args.plan).read_bytes())
    print(json.dumps(plan.summary(rate=args.rate, burst=args.burst, margin=args.margin), ensure_ascii=False, indent=2))
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    background = parse_hex_rgb(args.background) if args.background else Config().background
    cfg = Config(
        width=args.width,
        height=args.height,
        rate=args.rate,
        burst=args.burst,
        background=background,
    )
    server = LabServer(
        host=args.host,
        port=args.port,
        udp_host=args.udp_host,
        udp_port=None if args.no_udp else args.udp_port,
        plans_dir=args.plans,
        config=cfg,
        verbose=args.verbose,
    )
    server.start()
    print(f"Pixelpings Lab: {server.url}", flush=True)
    print(f"  canvas {cfg.width}x{cfg.height}, rate {cfg.rate} px/s, burst {cfg.burst}", flush=True)
    if server.udp_port is not None:
        print(f"  UDP ingest: {args.udp_host}:{server.udp_port}", flush=True)
    print(f"  plans dir: {server.plans_dir.resolve()}", flush=True)
    print("Ctrl-C to stop.", flush=True)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nstopping…", flush=True)
    finally:
        server.stop()
    return 0


def _cmd_snapshot(args: argparse.Namespace) -> int:
    cfg = fetch_config(args.server, timeout=args.timeout)
    snapshot = fetch_snapshot(args.server, timeout=args.timeout)
    from PIL import Image

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(snapshot).save(out)
    print(json.dumps({
        "server": args.server,
        "size": [cfg.width, cfg.height],
        "rate": cfg.rate,
        "burst": cfg.burst,
        "snapshot": str(out),
        "shape": list(snapshot.shape),
    }, ensure_ascii=False, indent=2))
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    cfg = fetch_config(args.server, timeout=args.timeout)
    print(json.dumps(cfg.to_dict(demo=False), ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pplab", description="Pixelpings local lab + plan tools")
    sub = parser.add_subparsers(dest="command", required=True)

    p_plan = sub.add_parser("plan", help="convert an image, GIF or video into a PXPL plan")
    p_plan.add_argument("input")
    p_plan.add_argument("--x", type=int, required=True, help="canvas x of the top-left corner")
    p_plan.add_argument("--y", type=int, required=True, help="canvas y of the top-left corner")
    p_plan.add_argument("-o", "--out", help="output .pxpl (default: plans/<stem>.pxpl)")
    p_plan.add_argument("--kind", choices=["image", "gif", "video"], help="override media kind detection")
    p_plan.add_argument("--width", type=int)
    p_plan.add_argument("--height", type=int)
    p_plan.add_argument("--fps", type=float, default=10.0, help="video sampling fps (default 10)")
    p_plan.add_argument("--mono", nargs="?", const=128, type=int, metavar="THRESHOLD", help="greyscale threshold (black/white)")
    p_plan.add_argument("--palette", help="comma-separated rrggbb list; map to nearest colour")
    p_plan.add_argument("--backdrop", help="rrggbb backdrop; composite alpha instead of skipping transparent pixels")
    p_plan.add_argument("--start", type=float, default=0.0, help="video start time in seconds")
    p_plan.add_argument("--duration", type=float, help="video duration in seconds")
    p_plan.add_argument("--max-frames", type=int, help="stop after this many frames")
    p_plan.add_argument("--loop", action=argparse.BooleanOptionalAction, default=None, help="override default loop flag")
    p_plan.add_argument("--budget", type=int, metavar="PIXELS", help="max changed pixels per delta frame (keeps the most significant)")
    p_plan.add_argument("--rate", type=int, default=DEFAULT_RATE, help="reference rate for the budget summary")
    p_plan.add_argument("--burst", type=int, default=DEFAULT_BURST, help="reference burst for the budget summary")
    p_plan.add_argument("--margin", type=float, default=0.9)
    p_plan.set_defaults(func=_cmd_plan)

    p_info = sub.add_parser("info", help="print a PXPL plan's summary and budget check")
    p_info.add_argument("plan")
    p_info.add_argument("--rate", type=int, default=DEFAULT_RATE)
    p_info.add_argument("--burst", type=int, default=DEFAULT_BURST)
    p_info.add_argument("--margin", type=float, default=0.9)
    p_info.set_defaults(func=_cmd_info)

    p_serve = sub.add_parser("serve", help="run the local sandbox server + web canvas")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--udp-host", default="127.0.0.1")
    p_serve.add_argument("--udp-port", type=int, default=9999)
    p_serve.add_argument("--no-udp", action="store_true", help="disable UDP ingest")
    p_serve.add_argument("--plans", default="plans")
    p_serve.add_argument("--width", type=int, default=Config().width)
    p_serve.add_argument("--height", type=int, default=Config().height)
    p_serve.add_argument("--rate", type=int, default=DEFAULT_RATE)
    p_serve.add_argument("--burst", type=int, default=DEFAULT_BURST)
    p_serve.add_argument("--background", help="rrggbb background (default 0b1026)")
    p_serve.add_argument("--verbose", action="store_true", help="log HTTP requests")
    p_serve.set_defaults(func=_cmd_serve)

    for name, func, help_text in [
        ("snapshot", _cmd_snapshot, "download /api/canvas.png from a Pixelpings server"),
        ("config", _cmd_config, "fetch /api/config from a Pixelpings server"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--server", default=DEFAULT_SERVER)
        p.add_argument("--timeout", type=float, default=30.0)
        if name == "snapshot":
            p.add_argument("-o", "--out", default="canvas.png")
        p.set_defaults(func=func)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"pplab: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
