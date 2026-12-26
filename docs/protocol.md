# Pixelpings / pplab protocol notes

Everything in this repo is Blood (plus vanilla HTML/CSS/JS in `web/` and `ffmpeg` for video). No Python.

## 1. Pixel address

Each pixel on the 2560×1440 canvas is painted by sending an ICMPv6 echo request to:

```
2001:678:ed0:1225:<x>:<y>:<RRGG>:<BB>00
```

- Prefix: `2001:678:ed0:1225::/64`
- `x` and `y` are decimal coordinates (0..2559, 0..1439) written as **decimal digits in a hex group**:
  `1280` becomes the group `1280` (`0x1280`), `5` becomes `0005` (canonical text `5`).
  Only digits `0-9` are valid in these two groups.
- `RRGG` = red byte + green byte as hex; `BB00` = blue byte followed by a reserved `00` byte.
- Example: `(1280, 720, #dc0067)` → `2001:678:ed0:1225:1280:720:dc00:6700`.
- `pplab pixel_octets` builds the 16 raw destination bytes directly (prefix bytes, decimal-digit groups, RR GG BB 00);
  `pixel_octets` and the sender's ICMPv6 path are covered by tests against the site examples.

Implementation: `blood/protocol.blood` (`decimal_group`, `pixel_octets`), `blood/sender.blood`.

## 2. Real canvas HTTP / SSE (observed 2026-12-26)

`/api/config` on the real server:

```json
{"background":"0b1026","burst":48000,"demo":false,"fadeSeconds":0,"frozen":false,
 "globalRate":700000,"height":1440,"httpPing":false,"prefix":"2001:678:ed0:1225::/64",
 "rate":48000,"width":2560}
```

- `rate` / `burst`: token bucket per sending `/64` (48,000 px/s, burst 48,000). Excess is silently dropped.
- `globalRate`: whole-canvas limit (700,000 px/s).
- `GET /api/canvas.png`: full canvas PNG (~4.3 MB).
- `GET /api/events` (SSE):
  - `event: snapshot` → base64 PNG of the whole canvas (sent on connect; ~5.8 MB base64; transfer took ~5 s from our network).
  - `event: px` → base64 of raw diff records: **6 bytes per changed pixel**:
    `idx[23:16], idx[15:8], idx[7:0], R, G, B` where `idx = y * width + x`. Batches arrive roughly every 100 ms
    (observed ~10–15 batches/s; ~10k–18k pixels per batch at 2026-12-26 load).
  - `event: stats` → JSON `{time,date,pixelsToday,networksToday,pixelsPerSecond,viewers}` (~1/s).
  - `event: reset`, `display`, `fade` exist as well.
- Remote helpers in `pplab` are native Blood HTTPS GETs (`blood/remote.blood`): `http.ClientRequest.get(...)`
  with timeouts + `with_max_response_bytes`, `http.Client.execute(req)?`, then `filter_status_ok()?`.
  TLS comes from `pkg/tls` via `http.Client.Host`; there is **no curl subprocess**.
  (`pkg/http` TLS/crypto is flagged pre-alpha/unaudited upstream; this is only used for the canvas helpers.)
- `pplab snapshot` / `pplab config` accept `--server URL` (default `https://pixelpings.ffmuc.net`);
  responses are capped (16 MiB for PNG, 64 KiB for config) and non-2xx fails with `http.ClientError`.

## 3. Local lab server (`blood/server.blood`)

The local server is intentionally dependency-light (single-threaded event loop, non-blocking accept + UDP drain,
2 ms tick, 40 ms diff flush). It uses a raw RGB snapshot + polling instead of PNG + SSE, so we do not need a PNG
encoder or SSE streaming in the server; the 6-byte diff record format is identical to the real `px` batch.

- `GET /api/config` → snake_case fields:
  `{"width":2560,"height":1440,"rate":48000,"burst":48000,"global_rate":700000,"background":"0b1026",`
  `"prefix":"2001:678:ed0:1225::/64","fade_seconds":0,"frozen":false,"demo":true,"http_ping":false,"udp_ingest":"127.0.0.1:9999"}`
- `GET /api/canvas.rgb` → 8-byte little-endian `seq` followed by `width*height*3` raw RGB bytes.
- `GET /api/diffs?since=N` → binary:
  - byte 0: status — `0` = diffs follow, `1` = reset required (client must re-fetch `/api/canvas.rgb`)
  - bytes 1..9: little-endian `seq`
  - rest: 6-byte records for every flushed batch with `seq > since` (`idx` 3-byte BE + R,G,B)
  - Status 1 is returned when `since` is older than the 256-batch ring (≈10 s at a 40 ms flush) or older than the
    last reset.
- `GET /api/stats` → `{"pixels_today":N,"networks_today":1,"pixels_per_second":P,"viewers":1}`.
- `GET /api/plans` → `{"plans":[{name,frames,duration_ms,total_pixels,first_frame_pixels,max_frame_pixels,`
  `avg_px_per_s,peak_frame_px_per_s,bytes,loop_play,budget_ok,peak_over,avg_over,first_over_burst,peak_limit}]}`.
- `GET /api/status` → `{"playing":true,"name":"...","frame":i,"frames":n,"passes":k,"loop_play":true,"rate":N}`
  or `{"playing":false,...}`.
- `POST /api/plan?name=<safe>.pxpl` → raw PXPL body; validated, written to `plans/`, responds with the plan summary.
  Safe names match `[A-Za-z0-9._-]+` and end in `.pxpl`.
- `POST /api/play?name=<safe>.pxpl&loop=0|1&rate=N` → starts the in-process player (stops any previous one).
  Defaults: `loop` = plan flag, `rate` = server `rate`. A plan with zero total delay cannot loop (avoids spinning).
- `POST /api/stop`, `POST /api/reset` → stop playback; reset clears canvas to background, bumps `seq`, and marks old
  `since` cursors as needing a reset.
- `POST /api/ingest` → raw 7-byte records, returns `{"applied":N}`.
- **UDP ingest** (default `127.0.0.1:9999`): each datagram is a concatenation of 7-byte records:

```
x      u16 little-endian
y      u16 little-endian
r      u8
g      u8
b      u8
```

The Blood sender packs up to 512 records per datagram (and flushes the remainder at frame end), paced by the same
token bucket as ICMPv6 mode. A 7-byte record is the first 7 bytes of a PXPL 8-byte pixel record (the 8th is padding).

Static files (`/`, `/app.js`, `/style.css`) are read from `--web` (default `web/`). `--plans` (default `plans/`)
is created on demand.

## 4. PXPL v1 plan format

Little-endian. Header (16 bytes):

```
offset size field
0      4    magic "PXPL"
4      1    version = 1
5      1    flags (bit 0 = loop)
6      2    reserved (0)
8      4    frame_count
12     4    reserved (0)
```

Each frame:

```
delay_ms    u32   how long this frame stays before the next frame is sent
pixel_count u32
pixel_count × 8-byte record:
    x     u16
    y     u16
    r     u8
    g     u8
    b     u8
    pad   u8 (0)
```

Semantics:

- Frame 0 paints the full region/mask (complete rectangle for GIF/video, opaque pixels for a static RGBA image
  without `--backdrop`).
- Later frames contain only pixels whose colour changed relative to the previous frame (two-pass diff; optional
  `--budget` keeps the most significant changes by luminance difference: keys are `(score << 32) | idx`, sorted,
  tail kept).
- Playback: frame 0 is sent immediately, then `delay_ms` is how long frame *i* stays on screen before frame *i+1*;
  for looping plans the last frame's delay wraps back to frame 0. Total loop duration = `sum(delay_ms)`.
- Static image plans: one frame, `delay_ms = 0`, `loop = false`.
- GIF: each frame delay = GIF duration (0 or ≤10 ms → 100 ms; <20 ms → 20 ms); default loop = true.
- Video: ffmpeg `-vf "fps=FPS,scale=W:H:flags=lanczos"` to raw RGB24 in a temp file; delay = `max(1, 1000/fps)` ms;
  default loop = true. `--start`/`--duration` are whole seconds and pass `-ss`/`-t`.
- Image decoding/resizing uses Blood's `image` package (`image.decode`, `image.gif_open`/`gif_next`/`reader.frame()`,
  `image.resample(..., .Lanczos)`). Alpha handling: static image without backdrop paints only alpha>0 pixels
  (mask), otherwise composited over the backdrop (GIF/video default backdrop `0b1026`). Optional `--mono THRESH`
  (luminance `(299r+587g+114b)/1000`) and `--palette` (nearest Euclidean RGB) are applied before delta packing.

Summary (`summarize` in `blood/protocol.blood`), integer arithmetic only:

- `avg_px_per_s = total_pixels * 1000 / duration_ms` when `duration_ms > 0`.
- `peak_frame_px_per_s = max(count * 1000 / delay_ms)` over frames with `delay_ms > 0`.
- `peak_limit = rate * margin_pct / 100` (CLI default `rate=48000, burst=48000, margin=90`).
- `budget_ok = !(peak_over || avg_over)`; `first_over_burst` is a note only (sender's token bucket paces the rest).

## 5. Blood sender (`blood/sender.blood`, `blood/main.blood`)

One binary: `blood build pplab.main -o ../bin/pplab` (from `blood/`), or `make build`.

```
./bin/pplab send <plan.pxpl> (--icmp6 | --udp host:port) [--rate N] [--burst N] [--loop|--once] [--passes N]
./bin/pplab pixel <x> <y> <rrggbb> (--icmp6 | --udp host:port)
```

- **ICMPv6**: `socket(AF_INET6, SOCK_DGRAM | SOCK_CLOEXEC, IPPROTO_ICMPV6=58)` via `std.os.Libc.socket`; destination is
  a 16-byte IPv6 address; payload is an 8-byte echo request `type=128, code=0, checksum=0 (kernel fills),
  id=0x5050, seq=1`, sent with `std.os.send_to`. Verified against the real canvas: one ICMPv6 ping produced the
  expected `px` SSE event, and restoring the original colour was observed too.
- **UDP (local lab)**: IPv4 datagram socket to the `--udp` address; records are packed with `Bytes.push_u16_le` etc.;
  datagrams flush at 512 records or end of frame.
- Pacing: token bucket (`blood/pacer.blood`). Sender uses blocking `Pacer.take(want)`, which sleeps until at least one
  token is available; server's player uses non-blocking `Pacer.try_take(want, now_ns)` inside its 2 ms tick.
  At frame start the sender waits until `due` (`due += delay_ms` after each completed frame); if a frame takes longer
  than its delay the next frame starts late, matching real rate-limit behaviour.
- Progress is printed to stderr about once per second; a final summary prints sent/skipped pixels, average px/s and ms.
- `pixel <x> <y> <rrggbb>` sends one pixel (same transport flags) for smoke tests.

## 6. Observed canvas state (2026-12-26)

- 99.3 % of the 3,686,400 pixels were non-background; the canvas is effectively full.
- Activity in the sampled window: ~174k px/s (18 s capture), stats endpoint reported ~400k px/s.
- An existing Bad Apple!! player occupies the upper-right-middle: roughly `x = 1640–1899`, `y = 272–479`
  (about 260×208), updating ~1,000–3,500 px/s (average ≈2,100 px/s, 52,678 updates in a 26 s sample).
  Its silhouette frames were reconstructed from SSE snapshots + diffs.

## 7. Blood project layout

```
blood/package.blood        package pplab, entry pplab.main, toolchain 0.0.23, ffi: Ffi {}, deps image + http
                           grants: schedule (Clock), tls (Fs), tls.io (Fs, Net)
blood/package.lock         pinned packages (image, http, html, schedule, tls, tls.io)
blood/protocol.blood       address codec, PXPL parse/writer, PlanSummary, hex/json helpers
blood/remote.blood         native HTTPS GET helpers (http.Client + pkg/tls)
blood/pacer.blood          token bucket
blood/media.blood          image/GIF/video → RGB frames + style/mono/palette/backdrop
blood/planbuild.blood      PlanBuilder (frame deltas, budget selection, PXPL bytes)
blood/server.blood         local HTTP server + UDP ingest + player state machine + JSON types
blood/sender.blood         ICMPv6/UDP pixel sender (blocking pacer)
blood/main.blood           CLI dispatch, plan/info/serve/send/pixel/snapshot/config
blood/*_tests.blood        28 tests run by `blood test`
web/                       local web canvas (raw RGB + diff polling)
```
