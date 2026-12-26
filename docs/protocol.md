# Pixelpings / pplab protocol notes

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
- Leading zeros and `::` are accepted by the server. `pplab.address` mirrors `pixel-core.js`'s
  `addrParts` / `decodeAddr` and emits `00ff` / `0000` groups for small colour bytes; both spellings are the same IPv6 address.

Implementation: `pplab/address.py` (Python), `sender/protocol.blood` (Blood).

## 2. Real canvas HTTP / SSE

Observed on 2026-12-26 from `/api/config`:

```json
{"background":"0b1026","burst":48000,"demo":false,"fadeSeconds":0,"frozen":false,
 "globalRate":700000,"height":1440,"httpPing":false,"prefix":"2001:678:ed0:1225::/64",
 "rate":48000,"width":2560}
```

- `rate` / `burst`: token bucket per sending `/64` (48,000 px/s, burst 48,000). Excess is silently dropped.
- `globalRate`: whole-canvas limit (700,000 px/s).
- `GET /api/canvas.png`: full canvas PNG.
- `GET /api/events` (SSE):
  - `event: snapshot` → base64 PNG of the whole canvas (sent on connect; ~4.3 MB binary / 5.8 MB base64).
  - `event: px` → base64 of raw diff records: **6 bytes per changed pixel**:
    `idx[23:16], idx[15:8], idx[7:0], R, G, B` where `idx = y * width + x`. Batches arrive roughly every 100 ms
    (observed ~10–15 batches/s; ~10k–18k pixels per batch at 2026-12-26 load).
  - `event: stats` → JSON `{time,date,pixelsToday,networksToday,pixelsPerSecond,viewers}` (~1/s).
  - `event: reset`, `display`, `fade` exist as well; our lab client ignores them.
- Viewer snapshot transfer takes ~5 s from this network, so the first `px` batch arrives ~5 s after connect.

`pplab/live.py` implements a read-only client (`fetch_snapshot`, `iter_events`, `decode_px_diff`, `apply_px_diff`).

## 3. Local lab server

`pplab/server.py` reproduces the same shapes so the client and web UI work unchanged:

- `GET /api/config` → same fields plus `"demo": true` and `"udpIngest": "127.0.0.1:9999"`.
- `GET /api/canvas.png` → PNG; optional `?box=x,y,w,h&scale=N` for quick crops.
- `GET /api/events` → `snapshot` (base64 PNG), `px` (base64 6-byte diffs), `stats` (~1/s), `reset` (closes the SSE
  stream; EventSource reconnects and gets a fresh snapshot).
- `GET /api/stats`, `GET /api/plans`, `GET /api/status`.
- `POST /api/plan?name=<safe>.pxpl` raw PXPL body; `POST /api/play` `{name, loop, rate}`;
  `POST /api/stop`; `POST /api/reset`; `POST /api/ingest` raw records.
- **UDP ingest** (default `127.0.0.1:9999`): each datagram is a concatenation of 7-byte records:

```
x      u16 little-endian
y      u16 little-endian
r      u8
g      u8
b      u8
```

Blood's `--udp host:port` mode packs pixels into 7-byte records, up to 512 per datagram, paced by the same
token bucket as the ICMPv6 mode (default 45,000 px/s, burst 48,000). A 7-byte record is exactly the first 7 bytes
of a PXPL pixel record (the 8th byte is padding).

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
delay_ms   u32   time to hold this frame before the next frame is sent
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

- Frame 0 paints the full region/mask (complete rectangle for GIF/video, opaque pixels for a static RGBA image).
- Later frames contain only pixels whose colour changed relative to the previous frame
  (two-pass delta; optional `--budget` keeps the most significant changes by luminance difference).
- At playback: frame 0 is sent immediately, then `delay_ms` is how long frame *i* stays on screen
  before frame *i+1*; for looping plans the last frame's delay wraps back to frame 0.
  Total loop duration = `sum(delay_ms)`.
- Static image plans: one frame, `delay_ms = 0`, `loop = false`.
- GIF: each frame's delay = GIF duration (zero/≤10 ms is normalised to 100 ms).
- Video: ffmpeg extracts frames at `--fps` (default 10); each delay = `round(1000 / fps)` ms.
- Viewer update cadence is ~100 ms, so 10 fps animations line up naturally.

Summary metrics (`Plan.summary(rate, burst, margin)`):

- `avg_px_per_s = total_pixels / (duration_ms / 1000)` when there is timing data.
- `peak_frame_px_per_s = max(frame.count / (frame.delay_ms / 1000))` for frames with `delay_ms > 0`.
- `budget.ok` is false when peak or average exceeds `rate × margin` (default `margin = 0.9`).
- The first frame may exceed `burst`; the sender's token bucket paces the remainder (noted in `budget.notes`).

## 5. Blood sender (`sender/`)

- `package.blood`: package `ppsend`, entry `ppsend.main`, `ffi: Ffi {}` (uses `std.os.Libc`).
- `protocol.blood`: decimal-digit IPv6 group encoding, `pixel_octets`, PXPL parser, `pixel_of`.
- `pacer.blood`: token bucket (`Pacer.new/refill/take`); `rate = 0` means unlimited.
- `main.blood`: CLI `send <plan> (--icmp6 | --udp host:port) [--rate N] [--burst N] [--loop|--once] [--passes N]`
  and `pixel <x> <y> <rrggbb> (...)`.

Transport details:

- **ICMPv6**: `socket(AF_INET6, SOCK_DGRAM | SOCK_CLOEXEC, IPPROTO_ICMPV6=58)` via `std.os.Libc.socket`; destination is
  a 16-byte IPv6 address built from the decimal-digit groups; payload is an 8-byte echo request
  `type=128, code=0, checksum=0 (kernel fills), id=0x5050, seq=1`; sent with `std.os.send_to`.
  Verified against the real canvas: one ICMPv6 ping produced the expected `px` SSE event for pixel (0,0).
- **UDP (local lab)**: IPv4 datagram socket (`std.os.socket_of(SOCK_DGRAM)`) to the `--udp` address; records are
  packed with `std.bytes.Bytes.push_u16_le` etc.

Pacing: at frame start the sender waits until the scheduled due time (`due += delay_ms`), then sends pixels through
the token bucket in chunks. If a frame takes longer than its delay (plan over budget), the next frame starts late,
matching the real rate-limit behaviour. Progress is printed to stderr about once per second; a final summary prints
sent/skipped pixels, average px/s and elapsed ms.

## 6. Observed canvas state (2026-12-26)

- 99.3 % of the 3,686,400 pixels were non-background; the canvas is effectively full.
- Activity in the sampled window: ~174k px/s (18 s capture), stats endpoint reported ~400k px/s.
- An existing Bad Apple!! player occupies the upper-right-middle: roughly `x = 1640–1899`, `y = 272–479`
  (about 260×208), updating ~1,000–3,500 px/s (average ≈2,100 px/s, 52,678 updates in a 26 s sample).
  Its silhouette frames were reconstructed from SSE snapshots + diffs.
