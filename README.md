# pixelblood

Pixelpings tooling written in [Blood](https://blood-lang.org/): convert media into PXPL plans, paint them on a local canvas server with a responsive web panel, and keep them maintained on the real Pixelpings canvas.

## How it works

A plan is an ordered list of pixel frames. Frame 0 is the whole picture; every later frame lists only the pixels that changed.

- **Large first frames are split.** A frame 0 bigger than one slot (4,320 px) is cut into equal slices ordered by a blue-noise pattern, so the image appears all at once instead of filling in from the top.
- **Only real changes are sent.** Later frames compare against what was last actually painted, not the previous frame. Pixels that did not fit the batch stay queued and go out first next time.
- **Who goes first.** A pixel waiting longer than `ceil(pending / batch)` slots is treated as overdue and taken first; the rest are ranked by perceptual colour difference times waiting time. Ties are broken by a rotating blue-noise order, and the output is ordered the same way, so updates spread evenly across the picture.
- **One batch per slot.** The canvas updates in 100 ms batches, so animations top out at 10 fps, 4,320 px per batch (43,200 px/s, 90% of the 48,000 px/s limit). Plans, the local server's maintenance pass and live keep all share this rule.
- **Mono and dithering.** `--mono` thresholds brightness to black or white; blue noise (default), Bayer 8×8, Floyd–Steinberg and Atkinson spread the edges to avoid banding.
- **Keeping a plan alive.** `keep` resends frame 0 on a timer with no HTTP traffic. `keep --live` follows the server's display feed and repairs only pixels other people painted over. Its rate adapts: below 75% confirmed pixels it drops (down to 1 px/s), at 90% or more it rises, capped at 90% of the requested rate. Pixels repainted 5 times in a minute get a cooldown (30 s, doubling to 5 min); a blocked source backs off for 2 h, doubling to 24 h.
- **Local server.** Setting a plan as the target runs its first draw as the first maintenance pass; once every target pixel matches, any pixel overwritten by others is repaired in the next slot.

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
