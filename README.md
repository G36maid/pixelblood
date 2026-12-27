# pixelblood

**Pixelpings lab in Blood** — turn media into PXPL plans, paint them on a local canvas server or the real Pixelpings canvas, and keep them alive.

One Blood source tree and one responsive HTML page. No Python, no shell wrappers, no module sprawl.

```sh
make build   # bin/pplab
make test    # unit + formal + E2E
make lint    # blood lint
```

## Layout

| Path | What it is |
|---|---|
| `blood/package.blood` | Package `pplab` (entry `pplab.main`, toolchain 0.0.23, deps `image` + `http`) |
| `blood/pplab.blood` | Everything: protocol, pacer, media, blue-noise/dither, plan builder, mirror, task + maintenance, server, sender, live keep, CLI |
| `blood/pplab_tests.blood` | Unit tests |
| `blood/formal_tests.blood` | `verify.property` (PBT) + `verify.Model` model checking |
| `blood/e2e_tests.blood` | `@tag("e2e")` — boots a real `bin/pplab serve` and drives it over TCP HTTP |
| `web/index.html` | Single-file RWD control panel (inline CSS + JS) |
| `examples/` | `sample.png`, `sample.gif` |
| `Makefile` | `test` / `test-formal` / `test-e2e` / `lint` / `build` / `serve` / `clean` |

## Requirements

- **Blood 0.0.23** — `toolchain: "0.0.23"` pins it (`blood toolchain install 0.0.23`)
- Clang 16+; the first `blood test`/`check` fetches the locked packages (`image`, `http`, …)
- `ffmpeg` / `ffprobe` for video; images and GIFs decode natively
- A real canvas needs IPv6 + ICMPv6 datagram sockets (no root, just `ping_group_range`)

## Quick start

```sh
# 1. Build a plan from media
./bin/pplab plan examples/sample.gif --x 1000 --y 600 --width 32 --height 32 -o plans/sample.pxpl
./bin/pplab info plans/sample.pxpl

# 2. Serve a local canvas + panel (loopback only by default)
./bin/pplab serve                      # http://127.0.0.1:8000/
./bin/pplab serve --all --port 8000    # reachable from phone / LAN

# 3. Feed it
./bin/pplab send plans/sample.pxpl --udp 127.0.0.1:9999 --loop
./bin/pplab send plans/sample.pxpl --icmp6 --loop     # real Pixelpings canvas
```

## CLI

```sh
# Media → PXPL plan
./bin/pplab plan clip.mp4 --x 1000 --y 600 --width 320 --height 240 --fps 10 --budget 3800 -o plans/clip.pxpl
./bin/pplab plan art.png --x 100 --y 100 --width 100 --height 60 --mono 128 --dither blue --bg 0b1026 -o plans/art.pxpl
./bin/pplab info plans/sample.pxpl                    # JSON summary + rate budget

# Server / sender
./bin/pplab serve [--port 8000] [--udp-port 9999] [--all]
./bin/pplab send plans/sample.pxpl --udp 127.0.0.1:9999 --loop
./bin/pplab send plans/sample.pxpl --icmp6 --loop
./bin/pplab pixel 1280 720 dc0067 --icmp6

# Native HTTPS (no curl)
./bin/pplab snapshot -o canvas.png
./bin/pplab config
```

`plan` options: `--x --y` (required), `--width/--height` (give one to keep aspect), `--fps`,
`--mono [THRESH]`, `--dither blue|bayer|fs|atkinson|off` (default `blue`, mono only),
`--bg rrggbb` (alpha compositing background, default `#120404`), `--budget N`,
`--loop/--no-loop`, `-o/--out`.

`send` defaults to `--rate 43200 --burst 4320` (90% of the target's 48,000 px/s, one slot per 100 ms);
`--rate 0` is uncapped; `--once` / `--passes N` / `--loop`.

## Keep a plan alive

```sh
./bin/pplab keep plans/sample.pxpl --icmp6 --interval 30
./bin/pplab keep plans/sample.pxpl --icmp6 --interval 15 --region 1000,600,320,240
./bin/pplab keep plans/sample.pxpl --udp 127.0.0.1:9999 --interval 2 --once
./bin/pplab keep plans/sample.pxpl --icmp6 --live --server https://pixelpings.ffmuc.net
```

- Desired state is frame 0 (the union of progressive subframes); without `--region` the whole bounding box is kept.
- **Without `--live`**: every pass resends all frame-0 pixels — pure pings, **zero HTTP**, repaired within `--interval` seconds.
- **With `--live`**: follows the target server's `/api/stream?display=1` (PPX1: `FRAME_SNAPSHOT` PNG plus `FRAME_PX` / `FRAME_DISPLAY` compact diffs) and maintains a full 2560×1440 `Mirror` (~11 MB).
  Each feed update runs a slot scheduler: dirty-first, redmean error × age (EDF) with blue-noise rank tie-breaks, at most `rate * 0.1` px per slot (4,320 default). Sent pixels wait 2 s for feed confirmation or requeue.
  Repair-wars (a pixel repaired ≥5× per minute) and `/64` blocks (≥300 px/sent for 20 s with no effect) are detected; the block case backs off exponentially 2h → 24h while still following the feed.
- Cost: `N/T` px/s for a region of `N` pixels at interval `T` — e.g. 320×240 at 30 s ≈ 2,560 px/s.

## Scheduling (CBIE)

- **Interleaved frame 0** — a frame larger than `SLOT_BUDGET=4320` px is split into progressive `delay=100ms` subframes ordered by 64×64 void-and-cluster blue noise (header `flags` bit 1, `reserved` u16 = subframe count), so the image fades in evenly instead of top-down.
- **Budget deltas** — later frames diff against the *last sent* colour, not the previous target; budget-dropped pixels stay pending and win next frame.
- **Perceptual error** — redmean-weighted squared RGB (`2/3·ΔR² + 4ΔG² + …`), not luminance alone.
- **Fair interleaving** — pixel age grows every frame; with `P = ceil(D / budget)` pixels at `age ≥ P` jump into a due queue, the rest sort by error × age, ties broken by a rotating blue-noise rank, and output is ordered by rank too.
- **Dithering** — mono defaults to blue noise (`lum + noise - 128 >= THRESH`), plus Bayer 8×8, Floyd–Steinberg and Atkinson (serpentine). No temporal dithering: the target canvas batches at ~10 Hz and it flickers.
- **Time alignment** — `delay_ms < 100` is clamped to 100 ms, so effective animation fps ≤ 10; per-frame change cap is `SAFE_RATE * delay_ms / 1000` (100 ms → 4,320 px).
- **Pacer** — `SAFE_RATE=43200`, `slot_burst=rate/100`, tokens accumulated per slot and released as one batch to line up with the 100 ms slot.

## Web panel (`web/index.html`)

Responsive by construction: desktop (canvas + side panel), tablet (canvas above, two-column panel), phone (single column), with pinch-zoom, drag-pan, zoom buttons and safe-area insets.

- **Live Canvas** — `/api/canvas.rgb` once, then `/api/diffs` every 80 ms; wheel/pinch zoom, drag, double-click to fit.
- **Task Monitor** — mode badge (`TASK RUNNING` / `MAINTENANCE` / `QUEUED` / `IDLE`), frame/pass progress, FIFO queue, target `matched / total / missing` bar, target preview thumbnail, pixels today.
- **Create / Edit Plan** — upload `PNG/JPG/WebP/GIF/MP4/WebM/MOV/MKV/AVI/M4V` or `.pxpl` with X, Y, Width, Height, FPS, Budget, Loop, Mono threshold, Dither and optional BG hex; the server converts to PXPL under `plans/`.
- **Plans** — list with thumbnails, stats and budget badge; `▶ RUN` (one pass), `∞ LOOP`, `MAINTAIN`, `×` delete, adjustable rate (default 48,000 px/s).
- **STOP / RESET CANVAS** — stop the current task and flush the queue; reset clears canvas, tasks and maintenance target.

## Local server

```sh
./bin/pplab serve                       # http://127.0.0.1:8000/, UDP ingest 127.0.0.1:9999
./bin/pplab serve --all --port 8000     # http://0.0.0.0:8000/
nohup ./bin/pplab serve --all --port 8000 > pplab.log 2>&1 &
```

`serve` has no authentication — put it behind a VPN (Tailscale/WireGuard) or a reverse proxy, or keep it on the LAN.
`--all` only widens HTTP; UDP ingest stays on `127.0.0.1:9999`. Upload bodies cap at 64 MiB, with 5 min read and 2 min write timeouts for slow mobile links.

### Maintenance model

The server keeps a single desired state — the "initial draw" task *is* the first maintenance pass.

- `POST /api/maintain?name=<plan>&rate=R` sets frame 0 as the target (`rate` defaults to 43,200 px/s, `0` is uncapped).
  - **initial** — dirty-first scan of unmatched target pixels, ordered by redmean error × age (EDF) with rotating blue-noise rank, drawing at most `slot_budget_for(rate)` px per 100 ms slot (4,320 default).
  - **maintenance** — once `target_missing == 0`, any pixel overwritten by others is repaired in the next slot.
- `POST /api/maintain?clear=1` or `POST /api/stop` clears the target; `POST /api/reset` clears canvas and target; deleting the plan file clears it too.

```json
{"mode":"maintenance","target_name":"art.pxpl","target_total":1024,"target_matched":1024,"target_missing":0,"maint_rate":43200,"pixels_today":1240}
```

`mode` is `idle` | `initial` | `maintenance`.

### HTTP API

| Method | Path | Notes |
|---|---|---|
| GET | `/` | Single-file RWD UI (`web/index.html`) |
| GET | `/api/config` | `{"width":2560,"height":1440,"rate":48000}` |
| GET | `/api/canvas.rgb` | `seq` (u64 LE) + `width*height*3` raw RGB |
| GET | `/api/diffs?since=N` | 1 B status (0 ok / 1 reset needed) + `seq` (u64 LE) + 6-byte diff records |
| GET | `/api/plans` | Plan list with frames / duration / total_pixels / avg / peak / loop_play / budget_ok |
| GET | `/api/status` | Maintenance phase and target comparison state |
| GET | `/api/preview?name=x.pxpl` | Frame 0 cropped thumbnail PNG (≤480×360) |
| POST | `/api/plan?name=x.pxpl` | Raw PXPL body, validated then written to `plans/` |
| POST | `/api/upload?name=…` | Raw image/GIF/video body → `plans/<stem>.pxpl`; params `x y width height fps budget mono dither bg loop` |
| POST | `/api/maintain?name=..&rate=R`, `?clear=1` | Set target and start the initial pass / clear target |
| POST | `/api/stop`, `/api/reset` | Clear target; clear canvas + target |
| POST | `/api/delete?name=x.pxpl` | Delete plan file (and clear target if it was active) |
| POST | `/api/ingest` | Raw 7-byte pixel records (x u16le, y u16le, r, g, b) |

- UDP ingest (`127.0.0.1:9999`) takes the same 7-byte records; `send`/`keep`/`pixel --udp` pack 512 records per datagram.
- A 6-byte diff record is a 3-byte big-endian `idx = y*width + x` plus R, G, B — identical to the real server's SSE `px` batches.
- Diff history is a 256-batch ring (~10 s at 40 ms flush); an older `since` returns status 1.
- Only `/` is served statically; `plans/` and `web/` resolve relative to the working directory. HTTP is Blood's `pkg/http` `http.App` + `http.serve_with` (tick drains UDP every 4 ms, maintenance slot every 100 ms) — no hand-written parser.

## PXPL v1 format

Little-endian. 16-byte header: `magic "PXPL" (4) | version=1 (1) | flags (1; bit0=loop) | reserved (2) | frame_count (4) | reserved (4)`.
Per frame: `delay_ms u32 | pixel_count u32 | pixel_count × 8-byte records (x u16, y u16, r u8, g u8, b u8, pad u8)`.

- Frame 0 paints everything: image pixels with alpha > 0 composited over `--bg` (default `#120404`); GIF/video frames are laid over the background. Above 4,320 px it becomes progressive blue-noise subframes (flags bit 1, reserved u16 = count, last delay ≥ 100 ms).
- Later frames hold only changed pixels, diffed against the last *sent* colour with pending carry-over; selection is redmean error × age with age ≥ `ceil(D/budget)` prioritized, emitted in rotating blue-noise rank order.
- `delay_ms` is how long a frame stays before the next; frame 0 is sent immediately; looping wraps the last delay back to frame 0.
- Stills: one frame, delay 0, no loop. GIF: original delays (≤10 ms → 100 ms, <20 ms → 20 ms), loop on. Video: `ffmpeg fps=FPS,scale=W:H:flags=lanczos` → raw RGB24 temp file, delay `max(1, 1000/fps)` ms, loop on.
- Budget summary: `avg_px_per_s = total_pixels*1000/duration_ms`, `peak_frame_px_per_s = max(count*1000/delay_ms)`, threshold `RATE*90% = 43200 px/s`; exceeding it sets `avg_over`/`peak_over` → `budget_ok=false`.

## Pixelpings protocol cheat sheet

- Address: `2001:678:ed0:1225:<x>:<y>:<RRGG>:<BB>00`, where `x` and `y` are decimal digits placed in a hex group (1280 → `1280`, not `0x4ff`), `RRGG` is R,G in hex and `BB00` is B plus a reserved `00`.
  Example: `(1280, 720, #dc0067)` → `2001:678:ed0:1225:1280:720:dc00:6700`.
- Real config (2026-12-26): canvas 2560×1440, `rate=48000` / `burst=48000` per-source `/64` token bucket (excess silently dropped), `globalRate=700000`, `background=0b1026`.
- `/api/events` SSE: `snapshot` (base64 PNG ~5.8 MB), `px` (base64, 6-byte diff records, ~100 ms batches), `stats` (~1/s). `/api/canvas.png` is the full ~5 MB PNG with no query cropping.
- Observed: 99.3% of the canvas painted, 170k–400k px/s globally. Somebody plays Bad Apple!! around `x≈1640–1899, y≈272–479` (~260×208) — avoid that box when picking a region.

## Tests

```sh
make test         # 46 tests: unit + formal + E2E
make test-formal  # @tag("formal"): verify.property (PBT with shrink/replay) + verify.Model (full state exploration)
make test-e2e     # @tag("e2e"): real bin/pplab serve over TCP HTTP — upload/preview/maintain/diff/stop/reset/delete
make lint         # 0 findings
```

---

Built with [Blood](https://blood-lang.org/) · [anomalyco/blood](https://github.com/anomalyco/blood) · [docs](https://github.com/anomalyco/blood/tree/dev/docs)
