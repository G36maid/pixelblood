# pixelblood

Pixelpings tooling written in [Blood](https://blood-lang.org/): convert media into PXPL plans, paint them on a local canvas server with a responsive web panel, and keep them maintained on the real Pixelpings canvas.

## Requirements

- Blood 0.0.23 (`toolchain` is pinned; packages `image` and `http` are fetched on first build)
- Clang 16+
- `ffmpeg` / `ffprobe` for video input (images and GIFs decode natively)
- IPv6 with ICMPv6 datagram sockets for real-canvas traffic (no root; `ping_group_range` must permit it)

## Build

```sh
make build   # bin/pplab
make test    # unit, formal and E2E tests
make lint
```

## Usage

### Convert media to a plan

```sh
./bin/pplab plan examples/sample.gif --x 1000 --y 600 --width 32 --height 32 -o plans/sample.pxpl
./bin/pplab plan clip.mp4 --x 1000 --y 600 --width 320 --height 240 --fps 10 --budget 3800 -o plans/clip.pxpl
./bin/pplab plan art.png --x 100 --y 100 --width 100 --height 60 --mono 128 --dither blue --bg 0b1026 -o plans/art.pxpl
./bin/pplab info plans/sample.pxpl
```

`plan` accepts `--x --y` (required), `--width/--height` (give one to preserve aspect),
`--fps`, `--mono [THRESH]`, `--dither blue|bayer|fs|atkinson|off`, `--bg rrggbb`,
`--budget N`, `--loop/--no-loop` and `-o/--out`.

### Run the local canvas server

```sh
./bin/pplab serve                      # http://127.0.0.1:8000/, UDP ingest 127.0.0.1:9999
./bin/pplab serve --all --port 8000    # expose HTTP on all interfaces
```

The server has no authentication; bind it to loopback, a VPN or a reverse proxy.
The web panel at `/` shows the live canvas, plan list, upload form and maintenance
status. An active plan is treated as a target: unmatched pixels are drawn first, then
any pixel overwritten by others is repaired in the next 100 ms slot.

### Send and keep plans alive

```sh
./bin/pplab send plans/sample.pxpl --udp 127.0.0.1:9999 --loop
./bin/pplab send plans/sample.pxpl --icmp6 --loop
./bin/pplab pixel 1280 720 dc0067 --icmp6

./bin/pplab keep plans/sample.pxpl --icmp6 --interval 30
./bin/pplab keep plans/sample.pxpl --icmp6 --interval 15 --region 1000,600,320,240
./bin/pplab keep plans/sample.pxpl --icmp6 --live --server https://pixelpings.ffmuc.net
```

`send` defaults to 43,200 px/s with 10 ms bursts (90% of the target rate); `--rate 0` is uncapped.
`keep` resends frame 0 over ICMPv6 at a fixed interval without any HTTP traffic; with
`--live` it follows the server's display feed and repairs only pixels that others overwrite.

### Remote helpers

```sh
./bin/pplab snapshot -o canvas.png   # native HTTPS, no curl
./bin/pplab config
```
