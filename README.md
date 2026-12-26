# pixelpings-lab

最精簡的 Pixelpings 沙盒 + 計畫管線 + Blood 發送器：**整個專案就是一個 Blood 檔 + 一個 HTML 檔**。
沒有 Python、沒有 curl wrapper、沒有分檔模組。

```
blood/package.blood      package pplab（entry pplab.main, toolchain 0.0.23, ffi, deps image+http）
blood/package.lock       鎖定 image / http / html / schedule / tls / tls.io
blood/pplab.blood        全部實作：protocol / pacer / plan builder / media / server / sender / keep / CLI
                         （本地 server 用 Blood 內建 pkg/http 的 http.App + http.serve_with，不是手寫 HTTP parser）
blood/pplab_tests.blood  21 個測試
web/index.html           本地網頁畫布（CSS + JS 內嵌在單一 HTML）
examples/                sample.png / sample.gif
Makefile                 test / lint / build / serve / clean
```

## 需求

- **Blood 0.0.23**：`blood/toolchain: "0.0.23"` 會自動切換/下載（`blood toolchain install 0.0.23`）。
- Clang 16+。
- 第一次 `blood test` / `blood check` 需要網路抓鎖定的套件（`image`、`http` 等）。
- 影片才需要 `ffmpeg` / `ffprobe`；圖片與 GIF 由 Blood `image` 套件原生解碼。
- 透明圖片：靜態圖的 alpha=0 像素會略過（保留底下的畫布），半透明像素（1–254）先與畫布底色 `0b1026` 做 alpha blending 再送出，不透明像素送原色；GIF／影片整塊疊在 `0b1026` 上。
- `snapshot` / `config` 是原生 HTTPS（`http.Client` + `pkg/tls`，沒有外部 `curl`）。
- 真畫布需要 IPv6 + ICMPv6 datagram socket（Linux `ping_group_range` 允許即可，免 root）。

```sh
make test       # blood test（21 個測試）
make lint       # blood lint（0 findings）
make build      # bin/pplab
```

## 指令

```sh
# 圖片 / GIF / 影片 → PXPL 計畫（alpha=0 略過、半透明與底色 0b1026 混合；GIF/影片疊在背景色上）
./bin/pplab plan examples/sample.gif --x 1000 --y 600 --width 32 --height 32 -o plans/sample.pxpl

# 影片：--fps N（預設 10，每幀 delay=1000/fps ms）、--mono [THRESH]、--budget N
./bin/pplab plan clip.mp4 --x 1000 --y 600 --width 320 --height 240 --fps 10 --mono 128 --budget 3800 -o plans/clip.pxpl

./bin/pplab info plans/sample.pxpl            # 摘要 + 速率預算（JSON）

./bin/pplab serve                             # 本地沙盒：http://127.0.0.1:8000/（UDP 127.0.0.1:9999）
#   可選：--port 8000 --udp-port 9999；plans/ 與 web/index.html 固定在目前目錄
./bin/pplab send plans/sample.pxpl --udp 127.0.0.1:9999 --rate 45000 --loop
./bin/pplab send plans/sample.pxpl --icmp6 --rate 45000 --loop
./bin/pplab pixel 1280 720 dc0067 --icmp6
./bin/pplab snapshot -o canvas.png            # 原生 HTTPS GET /api/canvas.png
./bin/pplab config                            # 原生 HTTPS GET /api/config
```

`plan` 選項：`--x --y`（必填）、`--width/--height`（只給一邊保持比例）、`--fps`、`--mono [THRESH]`、
`--budget N`（每幀最多變更像素，保留 luminance 變化最大者）、`--loop/--no-loop`、`-o/--out`。
`send` 預設 `--rate 45000 --burst 48000`（真 server 上限 48000/48000，留安全邊際）；`--rate 0` 不限速；
`--once` 一次、`--passes N` N 次、`--loop` 無限。

## 維護版面／區塊：`pplab keep`（省 HTTP(S) 用量）

```sh
# 維護 frame 0 的全部像素，每 30 秒盲刷一次（完全不使用 HTTP）
./bin/pplab keep plans/sample.pxpl --icmp6 --interval 30

# 只維護一個區塊（x,y,w,h），每 15 秒一次
./bin/pplab keep plans/sample.pxpl --icmp6 --interval 15 --region 1000,600,320,240

# 本地沙盒用 UDP 測試
./bin/pplab keep plans/sample.pxpl --udp 127.0.0.1:9999 --interval 2 --once
```

- `keep` 以 frame 0 為 desired state：不帶 `--region` 時自動用 frame 0 的邊界框；有 `--region x,y,w,h` 時只送區塊內的
  frame-0 像素（區塊外的像素不維護）。
- 每個 pass 把區塊內所有 frame-0 像素用 ping 重送一次，然後睡到 `--interval` 秒後再來一次；被蓋掉的像素最慢在下個
  pass 被修回。純 ping、**零 HTTP(S)**，所以不會消耗 HTTP 流量或連線數。
- 用量試算：區塊 N px、間隔 T 秒 → 平均 `N/T` px/s。例如 320×240 約 76,800 px、T=30s → 約 2,560 px/s，
  遠低於每 /64 的 48,000 px/s 上限；想更快修復就縮小 T（更多 ping）或縮小 `--region`（更少 ping）。
- 為什麼比 HTTP 省：真 server 的 `/api/canvas.png` 每次都回整張 2560×1440 PNG（約 5 MB，query 不能裁切），
  而 `/api/events` SSE 一開頭就有約 5.8 MB base64 snapshot，之後每個 px batch 也是整張畫布的 diff
  （實測約 1 MB/s 以上）。`keep` 完全不碰這些端點；只需要一開始用 `plan` 產生的計畫檔。
- 想要兼顧即時性又不想吃大量 HTTP：把 `--interval` 調小（例如 5–10 秒）並用 `--region` 鎖定小區塊即可。

## 本地 server API（`pplab serve`）

http://127.0.0.1:8000/ 提供單檔 `web/index.html`；由 Blood 內建 `pkg/http` server（`http.App` 路由 +
`http.serve_with`，每 4ms 的 tick 同時 drain UDP 並推進播放器）提供，沒有手寫 HTTP parser。API：

| Method | Path | 說明 |
|---|---|---|
| GET | `/api/config` | `{"width":2560,"height":1440,"rate":48000}` |
| GET | `/api/canvas.rgb` | `seq`（u64 LE, 8B）+ `width*height*3` raw RGB |
| GET | `/api/diffs?since=N` | 1B status（0 ok / 1 reset needed）+ `seq`（u64 LE）+ 6-byte diff records |
| GET | `/api/plans` | `{"plans":[{name,frames,duration_ms,total_pixels,avg_px_per_s,peak_frame_px_per_s,loop_play,budget_ok}]}` |
| POST | `/api/plan?name=x.pxpl` | raw PXPL body；驗證後寫入 `plans/` |
| POST | `/api/play?name=...&loop=0\|1&rate=N` | 播放計畫（token bucket pacing，預設 rate 48000） |
| POST | `/api/stop`、`/api/reset` | 停止播放／清空畫布（舊 `since` 會得到 status 1，client 重抓 snapshot） |
| POST | `/api/ingest` | raw 7-byte 像素記錄（x u16le, y u16le, r, g, b） |

- UDP ingest（`--udp-port`，預設 9999）收同樣的 7-byte 記錄；`send`/`keep`/`pixel --udp` 會把
  frame 像素轉成 7-byte 記錄（每 512 筆一個 datagram）。
- 6-byte diff record = 3-byte big-endian `idx = y*width+x` + R,G,B（與真 server 的 SSE `px` 批次格式相同）。
- diff 歷史是 256 批的環形緩衝（40ms flush → 約 10 秒），太舊的 `since` 會回 status 1。
- 靜態檔只 serve `/`（單檔 UI，內嵌 CSS/JS）；`plans/` 與 `web/` 固定相對於執行目錄。

## PXPL v1 計畫格式

Little-endian。Header 16 bytes：

```
magic "PXPL" (4) | version=1 (1) | flags (1; bit0=loop) | reserved (2)
frame_count (4) | reserved (4)
```

每幀：`delay_ms u32 | pixel_count u32 | pixel_count × 8-byte record (x u16, y u16, r u8, g u8, b u8, pad u8)`。

- Frame 0 是完整塗滿（圖片：alpha>0 的像素，半透明先和 `0b1026` 混合；GIF/video：整塊矩形疊在背景上）。
- 之後每幀只放相對前一幀有變色的像素（`--budget` 依 luminance 變化取最顯著者）。
- 播放：frame 0 立刻送出；`delay_ms` 是這幀停留到下一幀的時間；`loop` 時最後一幀的 delay 繞回 frame 0。
- 靜態圖：1 幀、delay 0、不 loop。GIF：delay 用 GIF 原延遲（≤10ms→100ms、<20ms→20ms），預設 loop。
- 影片：ffmpeg `fps=FPS,scale=W:H:flags=lanczos` → raw RGB24（暫存檔，之後刪除）；delay=`max(1,1000/fps)` ms，預設 loop。
- 摘要：`avg_px_per_s = total_pixels*1000/duration_ms`；`peak_frame_px_per_s = max(count*1000/delay_ms)`；
  門檻 `RATE*90% = 43200 px/s`；超過就 `peak_over`/`avg_over` → `budget_ok=false`。

## Pixelpings 真實 protocol 摘要

- 位址：`2001:678:ed0:1225:<x>:<y>:<RRGG>:<BB>00`；`x`,`y` 是十進位數字寫進 hex group
  （1280 → group `1280`，不是 `0x4ff`）；`RRGG` = R,G 兩 byte hex，`BB00` = B byte + 保留 `00`。
  例：`(1280,720,#dc0067)` → `2001:678:ed0:1225:1280:720:dc00:6700`。
- 真 config（2026-12-26）：canvas 2560×1440、`rate=48000` / `burst=48000`（每來源 /64 token bucket，超過靜默丟棄）、
  `globalRate=700000`、`background=0b1026`。
- 真 `/api/events` SSE：`snapshot`（base64 PNG，~5.8MB）、`px`（base64，6-byte diff records，約每 100ms 一批）、
  `stats`（~1/s）。`/api/canvas.png` 是整張 ~5MB PNG，query 不會裁切。
- 實測畫布 99.3% 已彩繪；全域約 17 萬–40 萬 px/s。右上中間 `x≈1640–1899, y≈272–479` 有人在播 Bad Apple!!（約 260×208，
  平均 ~2,000 px/s），選區塊時避開。

## 測試

```sh
make test   # 21 個測試：protocol / pacer / plan builder / media fixtures / server state / player / remote stub
make lint   # 0 findings
```
