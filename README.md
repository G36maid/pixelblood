# pixelpings-lab

本地 **Pixelpings 沙盒** + **圖片 / GIF / 影片 → PXPL 計畫**管線 + 用 **Blood** 寫的高速 ping 發送器。

Pixelpings（<https://pixelpings.ffmuc.net/>）是一張 2560×1440 的共用畫布：**一個 IPv6 ping = 一顆像素**。這個 repo 讓你在真的去打畫布之前，可以先在 localhost 把 GIF、圖片、影片轉成計畫、用網站看動畫、量測每幀更新量與速率預算，再用同一份計畫送到真畫布。

## 目錄

```
pplab/            Python：位址編碼、PXPL、媒體轉檔、SSE client、本地模擬 server + 網頁畫布
  web/            本地網頁 UI（index.html / app.js / style.css）
sender/           Blood 套件：ICMPv6 / UDP 高速發送器（ppsend）
tests/            Python unittest
examples/         範例圖片與 GIF（make_samples.py 可重新產生）
docs/protocol.md  Pixelpings wire protocol、SSE、本地 UDP、PXPL 規格
plans/            產生的 .pxpl 計畫（gitignored）
bin/              建置出的 ppsend（gitignored）
```

## 快速開始

需求：`python3` + `Pillow` + `numpy`；影片需要 `ffmpeg` / `ffprobe`；Blood（`~/.blood/bin/blood`）；真的要送畫布需要 IPv6。

### 1. 建置 Blood 發送器

```sh
make build          # 產生 bin/ppsend
make test           # Python 測試 + Blood 測試
```

### 2. 起本地沙盒（網站 + 模擬 server）

```sh
python3 -m pplab serve
# Pixelpings Lab: http://127.0.0.1:8000/
# UDP ingest: 127.0.0.1:9999
```

打開 <http://127.0.0.1:8000/>：滾輪縮放、拖曳平移、雙擊 fit。右側是計畫清單、播放速率、loop、上傳 `.pxpl`、Reset。畫布透過 SSE 即時更新，API 形狀和真 server 一致。

### 3. 把媒體轉成計畫

```sh
# GIF
python3 -m pplab plan examples/sample.gif --x 1000 --y 600 --width 32 --height 32 -o plans/sample.pxpl

# 靜態圖（透明像素預設跳過；加 --backdrop 000000 可填滿矩形）
python3 -m pplab plan examples/sample.png --x 1100 --y 600 --width 32 --height 32 -o plans/still.pxpl

# 影片（ffmpeg 抽幀；--mono 128 做黑白剪影；--budget 3800 限制每幀最多變更像素）
python3 -m pplab plan clip.mp4 --x 1000 --y 600 --width 320 --height 240 \
    --fps 10 --mono 128 --budget 3800 -o plans/clip.pxpl

# 看摘要與速率預算
python3 -m pplab info plans/clip.pxpl
```

常用選項：`--fps`（影片取樣率，預設 10）、`--mono [THRESHOLD]`（黑白化）、`--palette ffcc00,000000`（映射到色盤）、`--backdrop rrggbb`、`--start` / `--duration` / `--max-frames`、`--loop / --no-loop`、`--budget N`。

### 4. 本地測試

- **網站播放**：在 UI 按計畫的 `Play`。server 的播放器用 token bucket 模擬每 /64 的速率限制（預設 48000 px/s），若計畫超過預算會像真的一樣變慢。
- **Blood 經 UDP（高速，走和真畫布相同的播放/限速邏輯）**：

```sh
./bin/ppsend send plans/sample.pxpl --udp 127.0.0.1:9999 --rate 45000 --loop
```

網頁會即時看到 Blood 送來的像素。

### 5. 送到真畫布

```sh
# 先確認 config（目前實測：2560x1440、rate 48000 px/s、burst 48000、globalRate 700000）
python3 -m pplab config

# 單顆測試
./bin/ppsend pixel 1280 720 dc0067 --icmp6

# 播動畫 / 圖
./bin/ppsend send plans/sample.pxpl --icmp6 --rate 45000 --loop
```

`ppsend` 預設 `--rate 45000 --burst 48000`（略低於 server 上限 48000 / 48000 的安全邊際）。`--rate 0` 表示不限速。`--once` / `--passes N` 可控制播放次數。

## 速率與預算怎麼看

- 真 server：每來源 `/64` **48,000 px/s、burst 48,000**；全域 700,000 px/s；觀看端約每 100ms 收到一批 diff（所以 10 fps 是自然的動畫節奏）。
- `pplab plan` 的 summary 會算 `avg_px_per_s`、`peak_frame_px_per_s`，預設用 `rate × 0.9` 當安全門檻並標 `budget.ok` / `notes`。
- Frame 0 是完整塗滿（或 mask 內全部像素），之後每幀只送有變化的像素；`--budget` 會保留變化最顯著的像素、丟掉較不明顯的，確保每幀平均不超過速率。
- 對方的畫布 99.3% 已經被畫滿，很多區塊有人在維護；送了之後被蓋回去是常態。請先挑好區塊（可用 `pplab snapshot` 抓現況）再決定要不要蓋。

## 本地 server API

和真 server 相同形狀：

| Method | Path | 說明 |
|---|---|---|
| GET | `/api/config` | width / height / rate / burst / globalRate / background / prefix / udpIngest |
| GET | `/api/canvas.png` | 整張 PNG（可加 `?box=x,y,w,h&scale=N` 取局部） |
| GET | `/api/events` | SSE：`snapshot`（base64 PNG）、`px`（base64，6-byte diff）、`stats`、`reset` |
| GET | `/api/stats` | pixelsPerSecond / pixelsToday / viewers |
| GET | `/api/plans` | 計畫清單 + 摘要 + 預算 |
| POST | `/api/plan?name=x.pxpl` | 上傳 raw PXPL |
| POST | `/api/play` | `{"name": "...", "loop": true, "rate": 48000}` 播放計畫 |
| POST | `/api/stop` | 停止播放 |
| POST | `/api/reset` | 畫布清空回背景色 |
| POST | `/api/ingest` | raw 7-byte 像素記錄（x u16le, y u16le, r, g, b） |

UDP ingest（預設 `127.0.0.1:9999`）收同樣的 7-byte 記錄，一個 datagram 可塞多筆（`ppsend` 以 512 筆為一批）。細節見 [docs/protocol.md](docs/protocol.md)。

## 測試

```sh
make test     # Python unittest + Blood tests
make lint     # Blood lint
```

## 現況觀察（2026-12-26）

- 畫布 2560×1440，`/api/config`：`rate=48000, burst=48000, globalRate=700000, background=0b1026, prefix=2001:678:ed0:1225::/64`。
- 整張畫布 99.3% 已被彩繪；實測全域約 17 萬–40 萬 px/s。
- 有人已經在右上中間播 Bad Apple：約 `x=1640–1899, y=272–479`（約 260×208），平均約 2,000 px/s、連續播放中。不要不小心覆蓋到它。
