# pixelpings-lab

本地 **Pixelpings 沙盒** + **圖片 / GIF / 影片 → PXPL 計畫**管線 + **ICMPv6 / UDP 高速發送器**。
整個專案都是 **Blood**（前端是純 HTML/CSS/JS）；**沒有 Python**。

Pixelpings（<https://pixelpings.ffmuc.net/>）是一張 2560×1440 的共用畫布：**一個 IPv6 ping = 一顆像素**。
這個 repo 讓你在真的去打畫布之前，先在 localhost 把 GIF、圖片、影片轉成計畫、用網站看動畫、量測每幀更新量與速率預算，再用同一份計畫送到真畫布。

## 目錄

```
blood/                 Blood 套件 pplab（唯一實作）
  package.blood        package manifest（toolchain 0.0.23, ffi, dep: image）
  package.lock         鎖定的 image 套件版本
  protocol.blood       位址編碼、PXPL 讀寫/解析、PlanSummary、十六進位輔助
  remote.blood         原生 HTTPS GET（http.Client + pkg/tls；config / snapshot 用）
  pacer.blood          token bucket（blocking take / non-blocking try_take）
  media.blood          圖片/GIF（Blood image 套件）、影片（ffmpeg）→ RGB frames + 樣式
  planbuild.blood      PlanBuilder：首幀全畫、差分包、--budget 取顯著變化、PXPL writer
  server.blood         本地 server：raw RGB snapshot、diff polling、UDP ingest、播放 state machine
  sender.blood         ICMPv6 / UDP sender（send / pixel）
  main.blood           CLI：plan / info / serve / send / pixel / snapshot / config
  *_tests.blood        Blood 測試（28 個）
web/                   本地網頁畫布（index.html / app.js / style.css）
examples/              範例 PNG / GIF fixtures
docs/protocol.md       所有 wire protocol、本地 API、PXPL 規格與觀察筆記
Makefile               test / lint / build / serve / clean
```

## 需求

- **Blood 0.0.23**：manifest 會用 `toolchain: "0.0.23"` 自動切換/下載（`blood toolchain install 0.0.23`）。第一次 `blood pkg lock/test` 需要網路抓 `image` / `http` 等套件（已鎖在 `package.lock`）。
- Clang 16+（Blood 原生後端需要；本機是 clang 23）。
- 影片需要 `ffmpeg` / `ffprobe`（圖片與 GIF 由 Blood 的 `image` 套件原生處理）。
- `snapshot` / `config` 直接使用 Blood 的 `pkg/http` client（`http.Client` + `pkg/tls`；**不需要 curl**）。`pkg/http` 的 TLS/crypto 在上游仍是 pre-alpha/未審計，只用在這個畫布輔助命令。
- 真的送畫布需要 IPv6，以及可用的 ICMPv6 datagram socket（Linux `ping_group_range` 允許即可，不需要 root）。

## 快速開始

```sh
make test          # cd blood && blood test（28 個測試）
make build         # 產生 bin/pplab
```

### 1. 起本地沙盒（網站 + 模擬 server）

```sh
./bin/pplab serve
# Pixelpings Lab: http://127.0.0.1:8000/
#   canvas 2560x1440, rate 48000 px/s, burst 48000
#   UDP ingest: 127.0.0.1:9999
#   plans dir: .../plans
```

打開 <http://127.0.0.1:8000/>：滾輪縮放、拖曳平移、雙擊 fit。右側是計畫清單、播放速率、loop、上傳 `.pxpl`、Reset。
畫布初始用 `/api/canvas.rgb` 取 raw RGB，之後每 ~80ms 輪詢 `/api/diffs?since=<seq>` 套用差分；stats / status 也用小 JSON API。

### 2. 把媒體轉成計畫

```sh
# GIF（用 image 套件原生解碼，保留每幀延遲）
./bin/pplab plan examples/sample.gif --x 1000 --y 600 --width 32 --height 32 -o plans/sample.pxpl

# 靜態圖（透明像素預設跳過；加 --backdrop 000000 可填滿矩形）
./bin/pplab plan examples/sample.png --x 1100 --y 600 --width 32 --height 32 -o plans/still.pxpl

# 影片（ffmpeg 抽幀：fps=10 → 每幀 delay 100ms；--mono 128 做黑白剪影）
./bin/pplab plan clip.mp4 --x 1000 --y 600 --width 320 --height 240 \
    --fps 10 --mono 128 --budget 3800 -o plans/clip.pxpl

# 看摘要與速率預算（JSON）
./bin/pplab info plans/clip.pxpl
```

常用選項：`--width/--height`（只給一邊會保持比例；都不給用原始尺寸）、`--fps`（影片，預設 10）、
`--mono [THRESHOLD]`、`--palette rrggbb,rrggbb`（nearest colour）、`--backdrop rrggbb`、
`--start` / `--duration`（影片，整數秒）、`--max-frames`、`--loop / --no-loop`、`--budget N`（每幀最多變更像素；
保留 luminance 變化最大者）、`--rate/--burst/--margin`（只影響摘要的預算判斷）。

`pplab plan` 輸出例如：

```json
{"summary":{"frames":8,"duration_ms":960,"total_pixels":1528,"first_frame_pixels":1024,
"avg_px_per_s":1591,"peak_frame_px_per_s":8533,"bytes":12304,"loop_play":true,
"has_timing":true,"peak_limit":43200,"budget_ok":true,"peak_over":false,
"avg_over":false,"first_over_burst":false},"output":"plans/sample.pxpl"}
```

### 3. 本地測試

- **網站播放**：在 UI 按計畫的 `Play`。server 的播放器用 token bucket 模擬每 /64 的速率限制
  （預設 48000 px/s，burst 48000）；超過預算時會像真的一樣被 pacing / 變慢。
- **Blood 經 UDP（高速，走和真畫布相同的發送器與限速邏輯）**：

```sh
./bin/pplab send plans/sample.pxpl --udp 127.0.0.1:9999 --rate 45000 --loop
```

網頁會即時看到 `pplab send` 送來的像素。

### 4. 送到真畫布

```sh
# 先確認 config（目前實測：2560x1440、rate 48000 px/s、burst 48000、globalRate 700000）
./bin/pplab config

# 抓目前畫布快照（原生 HTTPS client，直接寫入 PNG）
./bin/pplab snapshot -o canvas.png

# 單顆測試
./bin/pplab pixel 1280 720 dc0067 --icmp6

# 播動畫 / 圖
./bin/pplab send plans/sample.pxpl --icmp6 --rate 45000 --loop
```

`send` / `pixel` 預設 `--rate 45000 --burst 48000`（略低於 server 上限 48000 / 48000 的安全邊際）。
`--rate 0` 表示不限速。`--once` / `--passes N` 可控制播放次數；`--loop` 無限循環。

## 速率與預算怎麼看

- 真 server：每來源 `/64` **48,000 px/s、burst 48,000**；全域 700,000 px/s；觀看端約每 100ms 收到一批 diff。
- `summarize()` 用整數運算算 `avg_px_per_s`、`peak_frame_px_per_s`（`count * 1000 / delay_ms`），
  預設安全門檻 `rate × 90%`，標出 `budget_ok / peak_over / avg_over / first_over_burst`。
- Frame 0 是完整塗滿（或 mask 內全部像素），之後每幀只送有變化的像素；`--budget` 會保留變化最顯著的像素，
  確保每幀平均不超過速率。
- 畫布已經 99.3% 被畫滿，很多區塊有人在維護；送了之後被蓋回去是常態。請先挑好區塊再決定要不要蓋。

## 本地 server API

| Method | Path | 說明 |
|---|---|---|
| GET | `/api/config` | snake_case：`width,height,rate,burst,global_rate,background,prefix,fade_seconds,frozen,demo,http_ping,udp_ingest` |
| GET | `/api/canvas.rgb` | `seq`（u64 LE，8 bytes）+ `width*height*3` raw RGB |
| GET | `/api/diffs?since=N` | 1-byte status（0 ok / 1 reset needed）+ `seq`（u64 LE）+ 6-byte diff records |
| GET | `/api/stats` | `pixels_today,networks_today,pixels_per_second,viewers` |
| GET | `/api/plans` | `{"plans":[{name,frames,duration_ms,...,budget_ok,...}]}` |
| GET | `/api/status` | `{"playing":true,"name":...,"frame":N,"frames":M,"passes":N,"loop_play":bool,"rate":N}` |
| POST | `/api/plan?name=x.pxpl` | raw PXPL body，驗證後寫入 `plans/` |
| POST | `/api/play?name=...&loop=0|1&rate=N` | 播放計畫 |
| POST | `/api/stop`、`/api/reset` | 停止播放 / 清空畫布（並讓 client 重新抓 snapshot） |
| POST | `/api/ingest` | raw 7-byte 像素記錄（x u16le, y u16le, r, g, b） |

UDP ingest（預設 `127.0.0.1:9999`）收同樣的 7-byte 記錄，一個 datagram 可塞多筆（sender 以 512 筆為一批）。
6-byte diff record = 3-byte big-endian `idx = y*width+x` + R,G,B（與真 server 的 `px` event 相同格式）。
細節見 [docs/protocol.md](docs/protocol.md)。

## 測試與 lint

```sh
make test     # 28 個 Blood 測試：protocol / pacer / plan builder / media fixtures / server state / player / remote HTTP stub
make lint     # blood lint
```

## 現況觀察（2026-12-26）

- 畫布 2560×1440，`/api/config`：`rate=48000, burst=48000, globalRate=700000, background=0b1026, prefix=2001:678:ed0:1225::/64`。
- 整張畫布 99.3% 已被彩繪；實測全域約 17 萬–40 萬 px/s。
- 有人已經在右上中間播 Bad Apple!!：約 `x=1640–1899, y=272–479`（約 260×208），平均約 2,000 px/s、連續播放中。不要不小心覆蓋到它。
