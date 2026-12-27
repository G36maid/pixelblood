# pixelblood

最精簡的 Pixelpings 沙盒 + 計畫管線 + Blood 發送器：**一個 Blood 檔 + 一個 RWD HTML 檔**。
沒有 Python、沒有 curl wrapper、沒有分檔模組；本地 server 直接用 Blood 內建 `pkg/http` 的 `http.App`。

```
blood/package.blood      package pplab（entry pplab.main, toolchain 0.0.23, ffi, deps image+http）
blood/package.lock       鎖定 image / http / html / schedule / tls / tls.io
blood/pplab.blood        全部實作：protocol / pacer / media / blue-noise + dither / plan builder / mirror / task+maintenance / server / sender / live keep / CLI
blood/pplab_tests.blood  原有單元測試
blood/formal_tests.blood 形式化驗證：verify.property（PBT）+ verify.Model model checking
blood/e2e_tests.blood    @tag("e2e")：啟動真的 bin/pplab serve，走 TCP HTTP 全流程
web/index.html           單檔 RWD 控制面板（CSS + JS 內嵌；Blood 血紅暗黑 terminal + 像素風格）
examples/                sample.png / sample.gif
Makefile                 test / lint / build / serve / clean
```

## 需求

- **Blood 0.0.23**：manifest 用 `toolchain: "0.0.23"` 自動切換/下載（`blood toolchain install 0.0.23`）。
- Clang 16+；第一次 `blood test`/`check` 需要網路抓鎖定的套件（`image`、`http` 等）。
- 影片需要 `ffmpeg` / `ffprobe`；圖片／GIF 由 Blood `image` 套件原生解碼。
- `snapshot` / `config`、`POST /api/upload` 的 HTTP 都是原生 Blood `pkg/http`（TLS pre-alpha/未審計，只當畫布工具）。
- 真畫布需要 IPv6 + ICMPv6 datagram socket（免 root，Linux `ping_group_range` 允許即可）。

```sh
make build        # bin/pplab（test 會先 build）
make test         # 46 個測試：單元 + 形式化驗證 + E2E
make test-formal  # 只跑 @tag("formal")：verify.property / verify.Model
make test-e2e     # 只跑 @tag("e2e")：真的 server + TCP HTTP
make lint         # blood lint（0 findings）
```

## 當成網路伺服器／背景常駐

```sh
# 只綁 loopback（預設，安全）
./bin/pplab serve                       # http://127.0.0.1:8000/，UDP ingest 127.0.0.1:9999

# 綁所有介面（從手機／平板／外面連進來）
./bin/pplab serve --all --port 8000     # http://0.0.0.0:8000/
# 可選：--udp-port 9999

# 背景執行
nohup ./bin/pplab serve --all --port 8000 > pplab.log 2>&1 &

# systemd user service（~/.config/systemd/user/pplab.service，路徑自行調整）
# [Unit]
# Description=Pixelpings Lab
# [Service]
# WorkingDirectory=/home/g36maid/Code/40C3/pixelblood
# ExecStart=/home/g36maid/Code/40C3/pixelblood/bin/pplab serve --all --port 8000
# Restart=always
# [Install]
# WantedBy=default.target
# systemctl --user daemon-reload && systemctl --user enable --now pplab
```

- `serve` 沒有登入驗證；要從公網連請放在 VPN（Tailscale/WireGuard）或反代後面，要不就只開在區網。
- `--all` 只影響 HTTP；UDP ingest 固定綁 `127.0.0.1:9999`（給本機 `send`/`keep --udp` 測試）。
- 上傳 body 上限 64 MiB、連線讀取 5 分鐘、寫回 2 分鐘（給手機慢速連線用）。

## 網頁控制面板（`web/index.html`）

RWD 版面：電腦（左大畫布 + 右側面板）、平板（畫布在上、面板雙欄）、手機（單欄堆疊），支援觸控雙指縮放、拖曳平移、縮放按鈕、safe-area。

- **Live Canvas**：`/api/canvas.rgb` 初始 raw RGB +每 80ms `/api/diffs` 差分；滾輪／雙指縮放、拖曳、雙擊 fit。
- **Task Monitor**：
  - 模式徽章：`TASK RUNNING` / `MAINTENANCE` / `QUEUED` / `IDLE`。
  - 任務進度：frame/pass 進度條、任務名稱、佇列（FIFO，綠色第一個）。
  - 目標監控：目標名稱、`matched / total / missing` 進度條與百分比。
  - **Target Preview**：`/api/preview?name=...` 產生目標 frame 0 的裁切縮圖（PNG）。
  - 統計：今日像素數。
- **Create / Edit Plan**：上傳 `PNG/JPG/WebP/GIF/MP4/WebM/MOV/MKV/AVI/M4V` 或 `.pxpl`，填 X、Y、Width、Height、FPS、Budget、Loop、Mono（threshold）、Dither（blue noise / bayer 8x8 / Floyd–Steinberg / Atkinson / hard）與選填 BG hex，由 server 轉成 PXPL 存入 `plans/`。
- **Plans**：每個計畫有縮圖、統計、budget badge；按鈕：`▶ RUN`（跑 1 pass）、`∞ LOOP`（無限）、`MAINTAIN`（設為維護目標）、`×` 刪除；可調 rate（預設 48000 px/s）。
- **STOP / RESET CANVAS**：STOP 停目前任務並清空佇列；RESET 清畫布、任務與維護目標。

## CLI

```sh
# 圖片 / GIF / 影片 → PXPL 計畫（alpha=0 略過；半透明與背景色混合（預設 #120404，可用 --bg 覆蓋）；GIF/影片疊在底色上）
./bin/pplab plan examples/sample.gif --x 1000 --y 600 --width 32 --height 32 -o plans/sample.pxpl
./bin/pplab plan clip.mp4 --x 1000 --y 600 --width 320 --height 240 --fps 10 --budget 3800 -o plans/clip.pxpl
./bin/pplab plan art.png --x 100 --y 100 --width 100 --height 60 --mono 128 --dither blue --bg 0b1026 -o plans/art.pxpl
./bin/pplab info plans/sample.pxpl             # 摘要 + 速率預算（JSON）

# 本地沙盒 / 真畫布
./bin/pplab serve [--port 8000] [--udp-port 9999] [--all]
./bin/pplab send plans/sample.pxpl --udp 127.0.0.1:9999 --loop
./bin/pplab send plans/sample.pxpl --icmp6 --loop
./bin/pplab pixel 1280 720 dc0067 --icmp6

# 原生 HTTPS（http.Client + pkg/tls，沒有 curl）
./bin/pplab snapshot -o canvas.png
./bin/pplab config
```

`plan` 選項：`--x --y`（必填）、`--width/--height`（只給一邊保持比例）、`--fps`、`--mono [THRESH]`、
`--dither blue|bayer|fs|atkinson|off`（預設 blue；只在 mono 時作用）、`--bg rrggbb`（半透明合成底色；目標站是 `0b1026`，本地預設 `#120404`）、`--budget N`、`--loop/--no-loop`、`-o/--out`。
`send` 預設 `--rate 43200 --burst 4320`（= 目標 48,000 的 90%，每 100 ms 一個 slot）；`--rate 0` 不限速；`--once` / `--passes N` / `--loop`。

### 交錯渲染 / 公平排程演算法（CBIE）

- **交錯 frame 0**：超過 `SLOT_BUDGET=4320` 像素的 frame 0 會依 64×64 void-and-cluster 藍雜訊排序切成多個 `delay=100ms` 的 progressive subframe（PXPL header `flags` bit1 + reserved u16 記錄 subframe 數）。任何時刻畫面都是「整張圖均勻浮現」而不是由上而下刷。
- **Budget 差分**：frame 之後的變更以**上次真正送出（sent）的顏色**比較，不是上一幀目標；被 budget 切掉的變更會留在 pending，下一幀優先補上。
- **感知誤差**：以 redmean 加權 RGB 平方差排序（`2/3*ΔR² + 4ΔG² + ...`），取誤差最大者；不是只看亮度。
- **公平交錯**：每個候選像素 age 遞增；`P = ceil(D / budget)` 後 age ≥ P 的像素進入 due 佇列優先處理，其餘依誤差 × age 排序；同分以旋轉藍雜訊 rank 決勝，輸出也依藍雜訊 rank 排，令每個 frame 的更新在空間上均勻。
- **抖色**：mono 模式預設藍雜訊（`lum + noise - 128 >= THRESH`），另有 Bayer 8×8、Floyd–Steinberg、Atkinson（serpentine 掃描）；不做 temporal dithering（目標站觀眾是 ~10 Hz 批次，會閃）。
- **時間對齊**：`delay_ms < 100` 會被夾到 100 ms（目標站觀眾 ~10 Hz 一批），所以有效動畫 fps ≤ 10；每幀變更上限 = `SAFE_RATE * delay_ms / 1000`（100 ms → 4,320 px），靜態 frame 0 超量則自動 progressive 分片。
- **Pacer**：`SAFE_RATE=43200`，`slot_burst=rate/100`（預設 432 px），每 tick 平滑送；`Pacer.take` 改為等到目標 token 再整批送，對齊 100 ms slot。
- **本地維護**：`repair_maintenance` 改成 dirty-first，每 100 ms slot 觸發一次：只掃出真正被蓋掉的目標像素，依誤差 × age（EDF）排序（每 slot 最多 `SLOT_BUDGET=4320`），以藍雜訊 rank 輪替決勝；沒有被蓋就零成本。

## 維護版面／區塊：`pplab keep`（省 HTTP(S)）

```sh
./bin/pplab keep plans/sample.pxpl --icmp6 --interval 30
./bin/pplab keep plans/sample.pxpl --icmp6 --interval 15 --region 1000,600,320,240
./bin/pplab keep plans/sample.pxpl --udp 127.0.0.1:9999 --interval 2 --once
./bin/pplab keep plans/sample.pxpl --icmp6 --live --server https://pixelpings.ffmuc.net
```

- 以 frame 0（多個 progressive subframe 的 union）為 desired state；不帶 `--region` 用 frame 0 邊界框，給了只維護區塊內像素。
- **不帶 `--live`**：每個 pass 重送區塊內所有 frame-0 像素（純 ping、**零 HTTP**），最慢 `--interval` 秒修回。
- **`--live`**：跟隨目標 server 的 `/api/stream?display=1`（PPX1：`FRAME_SNAPSHOT` PNG + `FRAME_PX`/`FRAME_DISPLAY` compact diff；deflate-raw 會用 `std.compress.deflate.inflate_raw` 解），維護完整 `Mirror`（2560×1440 RGB，約 11 MB）。
  - 每個 feed 更新後跑 slot 排程：dirty-first，redmean 誤差 × age（EDF）+ 藍雜訊交錯，每 slot 最多 `rate*0.1` px（預設 4,320）。
  - 送出後 2 秒 `inflight` 等待 feed 確認；確認後清 inflight，否則重新排隊。
  - 同一像素 1 分鐘內被修 ≥5 次 → repair-war 警告；連續 20 秒送出 ≥300 px 但 feed 完全冇自己嘅 pixel 而其他人有變化 → 判定 `/64` 被封，指數休息 2h→4h→…→24h，期間繼續跟 feed。
- 用量：區塊 N px、間隔 T 秒 → 平均 `N/T` px/s；例如 320×240、30s → 約 2,560 px/s（上限 48,000）。
- 真 server 的 `/api/canvas.png` 每次約 5 MB（query 不裁切），`/api/events` SSE 開頭 5.8 MB snapshot +
  即時全畫布 diff（實測 >1 MB/s）；`keep`（無 `--live`）不碰這些端點，最省 HTTP 流量。

## 任務佇列與維護模式（本地 server）

- **任務**：`POST /api/play?name=<plan>&passes=N&rate=R`（或 `?loop=1` 代表無限，`passes=0` 也代表無限）。
  server 以 FIFO 佇列處理：目前任務播完自動接下一個；`passes` 用完（或非 loop 的靜態計畫跑完）就結束。
  `POST /api/stop` 會停目前任務並清空佇列。
- **維護模式**：`POST /api/maintain?name=<plan>` 把 frame 0（progressive subframe union）像素設為維護目標；`POST /api/maintain?clear=1` 清除。
  只有在「目前無任務且佇列為空」時才跑維護：dirty-first 掃出被蓋掉的像素，依 redmean 誤差 × age + 藍雜訊 rank 排序，每 100 ms slot 最多修 4,320 px（本地 `apply_pixel`，會產生 diff）。
  有任務時維護暫停，任務結束後自動恢復 → 「沒任務就是維護，有任務就繼續」。
- **狀態**：`GET /api/status` 回傳扁平 JSON：

```json
{"mode":"task","task_name":"anim.pxpl","task_frame":5,"task_frames":8,"task_pass":1,"task_passes":1,
 "queue_len":1,"queue_names":"clip.pxpl","target_name":"anim.pxpl",
 "target_total":1024,"target_matched":856,"target_missing":168,"pixels_today":1240}
```

`mode` = `task` | `queued` | `maintenance` | `idle`。`target_*` 是目標 frame 0 像素與目前畫布的比對結果；
維護模式時 `target_*` 改比對維護目標。

## 本地 server API（`pplab serve`）

| Method | Path | 說明 |
|---|---|---|
| GET | `/` | 單檔 RWD UI（`web/index.html`） |
| GET | `/api/config` | `{"width":2560,"height":1440,"rate":48000}` |
| GET | `/api/canvas.rgb` | `seq`（u64 LE, 8B）+ `width*height*3` raw RGB |
| GET | `/api/diffs?since=N` | 1B status（0 ok / 1 reset needed）+ `seq`（u64 LE）+ 6-byte diff records |
| GET | `/api/plans` | 計畫清單＋摘要（frames/duration/total_pixels/avg/peak/loop_play/budget_ok） |
| GET | `/api/status` | 任務／維護／目標比對狀態（見上） |
| GET | `/api/preview?name=x.pxpl` | 目標 frame 0 裁切縮圖 PNG（≤480×360） |
| POST | `/api/plan?name=x.pxpl` | raw PXPL body；驗證後寫入 `plans/` |
| POST | `/api/upload?name=x.png&x=..&y=..&width=..&height=..&fps=..&budget=..&mono=..&loop=0\|1` | raw 圖片/GIF/影片 body → server 轉成 `plans/<stem>.pxpl`；`loop` 省略=auto、`1`=loop、`0`=once；`mono` 為 1–255 threshold（省略=off） |
| POST | `/api/play?name=..&passes=N&rate=R` | 佇列化播放（`passes=0` 或 `loop=1` = 無限；省略 `passes` 時用計畫的 loop flag） |
| POST | `/api/maintain?name=..`、`/api/maintain?clear=1` | 設定／清除維護目標 |
| POST | `/api/stop`、`/api/reset` | 停止任務＋清佇列；清畫布＋任務＋維護 |
| POST | `/api/delete?name=x.pxpl` | 刪除計畫檔 |
| POST | `/api/ingest` | raw 7-byte 像素記錄（x u16le, y u16le, r, g, b） |

- UDP ingest（預設 `127.0.0.1:9999`）收同樣的 7-byte 記錄；`send`/`keep`/`pixel --udp` 每 512 筆裝成一個 datagram。
- 6-byte diff record = 3-byte big-endian `idx = y*width+x` + R,G,B（與真 server 的 SSE `px` 批次相同）。
- diff 歷史是 256 批的環形緩衝（40ms flush → 約 10 秒），太舊的 `since` 會回 status 1。
- 靜態檔只 serve `/`；`plans/` 與 `web/` 固定相對於執行目錄。HTTP 由 Blood `pkg/http` 的
  `http.App`（路由）＋ `http.serve_with`（tick 每 4ms drain UDP／推進播放器／維護）提供，沒有手寫 HTTP parser。

## PXPL v1 計畫格式

Little-endian。Header 16 bytes：`magic "PXPL"(4) | version=1(1) | flags(1; bit0=loop) | reserved(2) | frame_count(4) | reserved(4)`。
每幀：`delay_ms u32 | pixel_count u32 | pixel_count × 8-byte record (x u16, y u16, r u8, g u8, b u8, pad u8)`。

- Frame 0 是完整塗滿（圖片：alpha>0 像素，半透明先和 `--bg`（預設 `#120404`）混合；GIF/影片：整塊疊背景）；
  若 frame 0 超過 4,320 px，會切成多個 progressive blue-noise subframe（header flags bit1，reserved u16=subframe 數，最後一個 delay ≥100ms）。
- 之後每幀只放變色像素，跟「上次送出顏色」比較並累積 pending；依 redmean 誤差 × age 挑選（`--budget` 上限，沒有給預設 43,200 px/s 對應之 slot 預算），age ≥ ceil(D/budget) 的像素優先，輸出以旋轉藍雜訊 rank 排序。
- `delay_ms` 是這幀停留到下一幀的時間；frame 0 立刻送出；loop 時最後一幀 delay 繞回 frame 0。
- 靜態圖：1 幀、delay 0、不 loop。GIF：delay 用 GIF 原延遲（≤10ms→100ms、<20ms→20ms），預設 loop。
- 影片：ffmpeg `fps=FPS,scale=W:H:flags=lanczos` → raw RGB24（暫存檔，之後刪除）；delay=`max(1,1000/fps)` ms，預設 loop。
- 摘要：`avg_px_per_s = total_pixels*1000/duration_ms`；`peak_frame_px_per_s = max(count*1000/delay_ms)`；
  門檻 `RATE*90% = 43200 px/s`，超過就 `peak_over`/`avg_over` → `budget_ok=false`。

## Pixelpings 真實 protocol 摘要

- 位址：`2001:678:ed0:1225:<x>:<y>:<RRGG>:<BB>00`；`x`,`y` 是十進位數字寫進 hex group
  （1280 → group `1280`，不是 `0x4ff`）；`RRGG` = R,G hex，`BB00` = B hex + 保留 `00`。
  例：`(1280,720,#dc0067)` → `2001:678:ed0:1225:1280:720:dc00:6700`。
- 真 config（2026-12-26）：canvas 2560×1440、`rate=48000` / `burst=48000`（每來源 /64 token bucket，超過靜默丟棄）、
  `globalRate=700000`、`background=0b1026`。
- 真 `/api/events` SSE：`snapshot`（base64 PNG ~5.8MB）、`px`（base64，6-byte diff records，約每 100ms 一批）、
  `stats`（~1/s）。`/api/canvas.png` 是整張 ~5MB PNG，query 不裁切。
- 實測畫布 99.3% 已彩繪；全域約 17 萬–40 萬 px/s。右上中間 `x≈1640–1899, y≈272–479` 有人在播 Bad Apple!!（約 260×208，
  平均 ~2,000 px/s），選區塊時避開。

## 測試

```sh
make test       # 46 個測試：protocol / pacer / plan builder（sent-state、progressive frame 0）/ media / dithering / alpha / mirror + compact diff + PPX1 / live keep scheduler / server state / task queue / dirty-first maintenance / preview / upload / remote stub + verify.property / verify.Model + E2E
make test-formal  # verify.property（Tape PBT，含 shrink/replay）與 verify.Model（explore 全狀態、Proved／Violated 反例）
make test-e2e     # 啟動真的 bin/pplab serve，經 TCP HTTP 測 upload/preview/play/maintain/repair/diff/reset/delete
make lint   # 0 findings
```
