# 架構細節

> 從 CLAUDE.md 搬過來的模組細節，**原文不改**。CLAUDE.md 只留「不能犯的規則」（每次對話都會載入，所以要短）；
> 動到某個模組之前，先讀這裡對應的那一條。日常操作與排錯看 [OPERATION.md](OPERATION.md)，需求進度看 [update.md](update.md)。
> 這份文件改動時請維持「一個模組一條」，數字與結論要附 update.md 的發現編號。

## 索引（依出現順序）

- main.py
- main_sim.py
- core/broker.py
- 委託回報解析
- core/quote_hub.py
- strategies/base.py
- core/backtest.py
- 策略構想的檢驗
- strategies/scalp.py
- core/hurst_analyzer.py
- core/iv_monitor.py
- core/daily_summary.py
- core/market_store.py
- api/routes_market.py
- scalp `market_bias
- core/live_state.py
- core/intraday_context.py
- core/trade_log.py
- 進場市場狀態紀錄
- 手動下單的當沖
- 選擇權買方試算
- 選擇權的歷史資料與離線檢驗
- 盤前跨市場資訊紀錄
- 持倉保護
- 依波動的建議停損停利
- 指標類通知
- 換月
- 手動停損確認
- scalp `flow_source
- 部位快取
- 破產機率驗證
- 指標歷史
- 市場指標回放與驗證
- 硬門檻盤點與震盪量測
- 報價進入點的盤前試算隔離
- 逐 tick 策略只吃 TMF
- 備份
- tick 落地

---

## 啟動方式的原文（含 Windows PowerShell 細節）

## 啟動方式（用 watchdog，不要直接 `python main.py`）

shioaji 原生層在永豐 Solace session 不穩時會卡在 I/O 又不釋放 GIL，
凍結整個 Python（含 asyncio event loop），`/health` 變 000、dashboard 全當。
**這是 SDK 層問題，純 Python 改不掉**，所以用外部 watchdog 監看、偵測凍結就自動重啟。
重啟是安全的：啟動流程會自動對帳既有部位、清掉殘留委託。

**Linux / macOS（家機部署）**
```bash
# 模擬盤（port 8003，main_sim.py 強制 SIMULATION=true，綁 0.0.0.0）  ← 2026-10-15 起改成綁 SIM_BIND_HOST／BIND_HOST／127.0.0.1（發現 41）
nohup ./run_sim.sh  >> /tmp/lh_sim_watchdog.log 2>&1 &

# 正式盤（port 8002，main.py 依 .env，綁 BIND_HOST）— 真錢，啟動前確認 .env
nohup ./run_live.sh >> /tmp/lh_live_watchdog.log 2>&1 &

# 前端（port 3002）
cd frontend && npm run dev      # 開發
# 或 npm run build && npm run start   # 正式
```

**Windows（PowerShell，開發機）** — `.sh` 用了 `lsof`/`/tmp`/`trap` 不能在 Windows 跑，
改用對應的 `.ps1`（行為一致：`Get-NetTCPConnection` 取代 `lsof`、`Invoke-WebRequest` 取代 `curl`、
`Stop-Process` 取代 `kill -9`、`try/finally` 取代 `trap`）：
```powershell
# 模擬盤（port 8003，永遠不碰真錢）
powershell -ExecutionPolicy Bypass -File .\run_sim.ps1

# 正式盤（port 8002，真錢，確認 .env 的 SIMULATION=false）
powershell -ExecutionPolicy Bypass -File .\run_live.ps1

# 前端（另開一個 PowerShell 視窗）
cd frontend; npm run dev
```
- log 在 `%TEMP%\lh_sim.out.log`／`lh_sim.err.log`（正式盤為 `lh_live.*`）；
  PowerShell 的 `Start-Process` 不能把 stdout/stderr 導到同一檔，故拆兩個，且**每次重啟覆寫**。
- 停止：在該視窗按 **Ctrl+C**，`finally` 會把 python 子進程一起關掉。
- 想長期掛機正式交易，建議仍用 Linux 家機跑 `.sh`；`.ps1` 主要供 Windows 本地開發/測試。

---

## watchdog 的完整行為、log 位置、停止方式

watchdog 行為（wall-clock 計時；`run_live.sh` 有位址檢查，`.ps1` 還沒有）：每 15s 檢查 `/health`，判斷四態——
`healthy`(200+`broker_connected:True`)／`nobroker`(200 但沒連券商＝登入失敗或斷線)／
`down`(逾時或非 200＝凍結，連 health 都拿不到 threadpool 執行緒)／**`rollover`／`relogin`(健康、但後端在 health 帶 `restart_wanted=rollover`：近月合約已結算，要重新登入換月，update.md 發現 38；或 `restart_wanted=relogin`：每天空手的空檔換證，發現 80——兩者走同一段：有計畫的正常關閉後重啟，不算短命、不退避)**／**`noiface`(`BIND_HOST` 這個位址不在本機＝Tailscale 斷線：不是後端的問題，不計失敗、不殺後端；
起不來就等位址回來再啟動，並推播一次；update.md 發現 36)**／**`stale`(200，但後端在 health 帶 `session=stale`：券商連線假死——行程活著、查詢一直回連線錯誤或報價停了；update.md 發現 65。和 `nobroker` 一樣連續 2 次就重啟，但先 `kill` 請它正常關閉（worker 登出、不留孤兒連線）、10 秒後才 -9；正式盤背景推播（不看持倉，冷卻 30 分鐘），有持倉另外送緊急警示；算短命重啟、會退避)**。`main.py` 啟動最前面也先試綁 `BIND_HOST`（`core/bind_check.py`），位址不在就結束碼 3，不先開 worker 登入券商。
watchdog 的 log 要用 `>>` 附加：第二個 watchdog 被單例鎖擋下來時，`>` 會先把正在跑那個的 log 清空。bash 的變數後面緊接全形標點要寫 `${var}`（`tests/test_watchdog_scripts.py` 有掃）。等待（退避、檢查間隔）一律用 `isleep`（背景 sleep + wait）：bash 要等前景指令跑完才執行 trap，直接 `sleep 600` 會讓 `pkill -f run_live.sh` 被拖最長 10 分鐘、單例鎖一直在（2026-10-14 實際發生，同上測試有掃）。
(重)啟動後有 `GRACE_PERIOD`(200s)寬限給永豐登入（可達 ~135s）；**一旦成功連上過，
寬限即失效**，之後 `nobroker`/`down` 連續 2 次（≈30s）就 kill + 重啟＝**broker 斷線自動重連**。

**連線假死偵測**（`core/session_watch.py`，update.md 發現 65）：10/19 週一 08:45～10:04、10/21 結算日 10:55～14:46 永豐的 Solace session 斷了（查詢一直回 `SessionNotEstablished`、報價停止），但 worker 行程還在、`broker.is_connected` 仍是 True，舊的 health 說正常，watchdog 不重啟。現在 broker 的 reader 執行緒把「連上／收到報價／每個回覆（成功或錯誤）」、`_acall` 把「送出查詢」記到 `session_watch`，背景每 15 秒判斷：
A1 連續 ≥ 3 次連線錯誤（`Session error`／`SessionNotEstablished`／`NotReady`）、≥ 60 秒沒有成功；A2 送出 ≥ 3 個查詢、90 秒沒有任何回覆（worker 卡住）；B 日盤 08:46～13:44 訂了期貨卻 ≥ 180 秒沒報價、夜盤今晚收過報價後 ≥ 300 秒沒有（從連上與 08:45 中較晚的時刻起算）。
**只在交易日 08:00～13:50、交易日晚上 14:50～隔天 05:00 判斷**（週末、休市日、每天 05:00～08:00 券商維護時重啟也沒用）；休市日讀 `TwCalendar`（執行緒裡、每天一次，查不到當平日）。成立就讓 `/api/health` 回 `broker_connected=False, session=stale, stale_reason=…`；`GET /api/health/session` 看內部計數。用 10/15～22 的 log 回放：只會在兩次事故觸發（10/19 08:01、10/21 10:57），平常零星的錯誤不會。`SESSION_WATCH=false` 關閉。畫面的連線燈多一個橘色「券商連線假死・重啟中」（滑過去看原因）。
**颱風假／臨時休市日**（update.md 發現 76）：證交所休市日曆不會事先列出颱風假，2026-10-23 整天沒開盤，B 規則卻把「沒報價」當假死，08:48 起重啟 24 次。現在日盤因為沒報價判了假死並重啟之後，**新連線 180 秒內仍一筆報價都沒有**＝不是連線問題，當天日盤不再回報 stale（`closed_guess`，推播一次，系統健康面板寫「今天日盤好像沒開盤」）；收到報價就恢復正常判斷。第一次判定一律照舊（兩次真實事故都是重啟就好），所以最多多重啟一次。「之前判過」記在 `data/session_watch_state.json`（跨重啟；行程內部重連同樣算）。A 規則（連線錯誤、worker 不回話）與夜盤不受影響。
**錯誤 log 節流**（`core/log_throttle.py`）：worker 的「Worker 執行 X 失敗」與手動停損監控每秒的查詢警告，同一種錯誤只記第一次完整內容、之後每 5 分鐘一行「又發生 n 次」、恢復時記一行（以前週末每幾秒一段 traceback，log 長到 80 MB）。**週末（週六 05:30～週一 07:30）放慢帳務查詢**：部位與委託 120 秒、保證金 600 秒（`session_watch.weekend_quiet`；手動停損監控的節奏不動）。
**存取紀錄**（`log_throttle.QuietAccessFilter`，update.md 發現 66）：uvicorn 的 access log 裡成功的 GET／HEAD／OPTIONS 不記（以前占 app log 96%），4xx／5xx 與 POST／DELETE 照記；`ACCESS_LOG=all` 全記。lifespan 開頭裝（uvicorn 設定完 logging 之後）。
**系統健康**（`core/system_health.py`、`GET /api/system/health`、〈分析〉頁的〈系統健康〉，update.md 發現 66）：券商連線、近 7 天 watchdog 自動重啟（讀 `/tmp/lh_{live,sim}_watchdog.log` 的尾巴）、備份與雲端副本（`mirror_state.json`）、期交所資料更新（`data/taifex/update_state.json`）、lh-intel（`intel_reader.collector_status`）、磁碟與 app log；只讀檔案與記憶體、在執行緒裡讀。
**走勢圖缺口回補**（`core/bar_gapfill.py`，update.md 發現 66）：平日 13:50～14:50、08:00～08:40 檢查最近 3 個平日已結束的日盤（300 分鐘）與夜盤（840 分鐘），flow_1m＋`bars_fill_1m` 不滿就用 `broker.kbars("TMF", …)` 查一次、只補缺的分鐘（券商 K 棒時間＝台灣時間當 UTC、標結束；起點＝結束−60 秒）。`bars_fill_1m` 只給 `GET /api/market/bars` 用（f＝1、灰色；回補時間 `fills_at` 變了前端整段重抓），flow_1m 與研究不讀（`tests/test_bar_gapfill.py` 靜態檢查）。只有正式盤跑，`GAPFILL=false` 關閉。
**券商 SDK**（發現 68）：正式盤與模擬盤由 watchdog 用專案的 `.venv/bin/python` 啟動（`--system-site-packages` 建的，沿用 anaconda 的套件，只多裝 shioaji 1.5.8；沒有 `.venv` 就退回 anaconda 的 1.5.3）。1.5.x 的委託快取不會被回報更新（1.7.6 才有）：`trades_refresh_loop` 在快取裡還有沒結束的委託時改用 `list_trades_with_status`（先 update_status）。
**推播重試**（`core/notify._deliver`，發現 68）：網路類錯誤（`retryable()`：URLError、逾時、連線錯誤、5xx）的通道隔 `RETRY_DELAYS`（15／60／180 秒）重送，`send_sync(only=…)` 只送失敗的那幾個；晚 30 秒以上才送到的加註原本時間。測試裡 `_sleep` 被換掉（conftest）。
**預測紀錄**（`core/forecast_log.py`，發現 68）：`forecast_log`（append-only，觸發器擋 UPDATE／DELETE）與 `forecast_outcome` 在 market_state.db；背景每 10 分鐘：平日 08:00～13:45 記今天的日盤預測（intraday_context 的 day_iv）、16:00～05:00 記今晚的夜盤預測（precheck.evening）、補上收盤了的實際值（日盤 bars_1m、夜盤期交所盤後列）。`summary()` 給下單前檢查卡與傍晚摘要。
**傍晚摘要**（`core/evening_brief.py`，發現 68）：16:20（`EVENING_BRIEF_TIME`）起，夜盤預測好了就發，最晚 17:30 照發；休市日曆由 main.py 傳入。
**背景工作監看**（`core/task_watch.py`，發現 69）：main.py 建的背景工作（含 `manual_monitor._task`）在 lifespan 裡一次登記；done callback 分三種：取消（關機）、正常結束（開機的一次性工作，或設定關閉、模擬盤不跑而直接 return）、丟例外（意外停止：記 ERROR＋推播一次、冷卻 1 小時）。〈系統健康〉的「背景工作」一行讀 `task_watch.status()`。**新增背景工作要加進那個登記清單**（`tests/test_system_health.py` 會比對 `*_task = loop.create_task` 與清單）。
**選擇權的到期序列**（`core/option_series.py`、`GET /api/order/option/series`，發現 70）：臺指選擇權在 SDK 裡分類別——月選 `TXO`、週三週選 `TX1/TX2/TX4/TX5`、週五週選 `TXU`～`TXZ`；序列＝（類別, 到期月），到期日看合約的 `delivery_date`。worker 的 `option_series_rows` 只讀 `api.Contracts.Options.<類別>`。前端用「類別｜到期月」當選單的值（`lib/optionSeries.ts`），所有選擇權請求都帶 `category`；預設最近、至少剩 7 天的月選。
**部位面板的過期判斷**（發現 69）：`/api/position/meta` 帶 `positions_every`／`margin_every`（`routes_position.cadence`：平日 5／60 秒、週末 120／600 秒），前端 `lib/staleness.ts` 用「部位 3 倍、保證金 2.5 倍間隔」判斷，不是固定 30 秒。

**log 位置**
- watchdog：`/tmp/lh_sim_watchdog.log`、`/tmp/lh_live_watchdog.log`
- 應用程式：`/tmp/lh_sim.log`、`/tmp/lh_live.log`

**凍結時抓堆疊**（main_sim.py 已掛 faulthandler，免 root）：
```bash
kill -USR1 <pid>   # 所有 thread 的 Python 堆疊會印到 app log
```

**停止**：對 watchdog 進程下 `kill <watchdog_pid>`（會一併關掉子進程）。
若只 kill 子進程，watchdog 會自動把它拉回來。

---

## 架構重點

- **`main.py`** — 正式盤入口，FastAPI app 定義處；依 `.env` 綁 `BIND_HOST:PORT`。
- **`main_sim.py`** — 模擬盤入口，強制 `SIMULATION=true`/`DEV=false`，掛 faulthandler；**綁 `SIM_BIND_HOST`→`BIND_HOST`→`127.0.0.1` 的 8003（2026-10-15 起，原本是 `0.0.0.0:8003`，發現 41）**。
- **`core/broker.py`** — shioaji 連線封裝。`call`（同步）/`acall`（丟 executor，非阻塞 event loop）為重連安全包裝。
  登入有硬性逾時（`LOGIN_TIMEOUT`，預設 25s）避免 Solace 卡死時 startup 無限懸住。
- **委託回報解析**（`core/shioaji_worker.py` 的 `extract_order_event`／`to_mapping`）：shioaji 1.5.x 的回報是 `OrderEventDict`，**不是 dict 子類**，不要用 `isinstance(msg, dict)` 判斷；
  解析壞了 scalp 會認不出自己的成交而重複進場（update.md 發現 21）。重啟後 log 前 3 筆回報會印出解析結果，萃取不到 trade_id 會警告。
- **`core/quote_hub.py`** — 報價訂閱與派發；每個 tick 用 `run_coroutine_threadsafe` 派給策略。
- **`strategies/base.py`** — 策略基底。`_go()` 進場、`_check_sl_tp()` 停損停利，
  皆有**重入防護**（先改 state 再 await，避免報價重入時重複下單 / OcType.Auto 反向疊單）。
  `start()` 會 `_sync_position_from_broker()` 與券商對帳既有部位。
  **平倉單一律明講 `reduce_only=True`**（停損停利、ATR 移動停損、回歸平倉、反手的平倉腿、scalp 停損）：這些呼叫都是先把 `state.position` 歸零再下單，
  不能靠部位方向推算「是不是平倉」，否則會被風控當成進場單擋掉（update.md 發現 24）；`tests/test_exit_not_blocked.py` 用 AST 檢查。反手時新進場被擋 → 回到空手，不還原成舊部位。
  風控的「當日」＝交易日（`RISK_DAY_START`，預設 15:00 換日）：當日損益 = 累計 − 換日基準（`_day_base`），**已實現損益一律走 `_add_realized()`**
  （它會先換日再記帳；策略裡不要直接 `realized_pnl +=`，`tests/test_risk_day.py` 會檢查）。損益只在記憶體，後端重啟歸零。
- **`core/backtest.py`** — 回測工具（`python -m core.backtest`，見 OPERATION.md〈回測〉）：驅動**真實的策略類別**（含真的 `place_order` 風控，只把送單換成空操作），
  樣本內／外、滾動式驗證、打亂資料對照、偵測力。參數網格內建在 `preset_grid()`；`validate_combo()` 擋參數名稱打錯（`_apply_params` 會靜默忽略未知的鍵）。
  修策略邏輯後可以重跑，看樣本外有沒有變。測試 `tests/test_backtest.py`（手算得出答案的合成資料）。
  **前端〈分析〉分頁的〈策略回測〉面板**（`frontend/components/BacktestPanel.tsx`、`frontend/lib/backtest.ts`）走 `api/routes_backtest.py`（`/api/backtest/{info,run,jobs,jobs/{id},jobs/{id}/cancel}`）：
  把 `python -m core.backtest` 放在**獨立子行程**跑（`nice -n 10`、自己的行程群組、同時只跑一個、預設 2 個平行行程、逾時 30 分鐘），**不要改成在交易行程裡跑**（CPU 密集會跟下單、報價搶 GIL）。
  工作狀態只在記憶體；`BACKTEST_API=false`／`BACKTEST_WORKERS`／`BACKTEST_TIMEOUT_SEC`。測試 `tests/test_routes_backtest.py`、`tests/test_frontend_backtest.py`（node 腳本 `tests/frontend/backtest_check.js`）。
- **策略構想的檢驗**（`core/structure_study.py`、`core/oi_study.py`、`core.backtest --scaled`，update.md 發現 27）：離線分析，不碰交易路徑。**判定標準（檢定數量、Bonferroni 門檻）在跑之前寫進 update.md，每項只跑一次**，
  不依結果回頭改設計——這是這套檢驗可信的前提。參考振幅 R＝前 20 個時段（高－低）的平均，只用當天以前的資料（`ref_ranges`）；`--scaled` 把點數型參數改成 R 的倍數，固定版與標準化版都要用同樣的 `--warmup`。
  `core/oi_study.py`、`core/trend_study.py`（TX 日行情 2003 起，連續報酬用「兩天都有成交的最近月合約」避免展期假報酬；**第 k 期的部位只能用第 k−1 日收盤的訊號**）、`core/vrp_study.py`（選擇權歷史 ATM IV，定義重用 `core/iv_monitor`；
  標準誤以到期月為群組）的資料都是期交所公開下載（`data/taifex/`，只當資料讀、拒絕錯誤頁、請求間隔 1 秒）。`structure_study confirm` 是獨立驗證（單一單尾檢定）。**`bars_1m` 現在是 2020-03-02 起（1,611 天）**：回測與 `structure_study` 預設用全部，要重現舊報告加 `--start 2025-09-03`。
  測試用「植入已知現象＋隨機漫步上的假陽性率＋與逐筆暴力算法一致＋偷看的金絲雀」，不要只測能跑；合成資料的價格水準與雜訊結構要接近真實（否則成本占比與標準誤會失真）。
- **`strategies/scalp.py`** — 限價掃單，有自己的 `_phase` 狀態機；
  覆寫 `_on_position_synced()` 在帶倉啟動時把既有部位接管進狀態機（否則會卡在 idle）。
  `max_qty` 是**持倉上限**：進場前 `_entry_gate()` 向券商查 TMF 部位與未成交委託，已有就不進場（查不到也不進；`ENTRY_POSITION_CHECK=false` 關閉）。
  狀態機的鐵則同 base：**先改 state 再 await**（`_do_enter`、入場單逾時處理都踩過：await 期間每個 tick 都會進 `on_quote`），await 之後要重新確認狀態才能改；測試在 `tests/test_scalp_state.py`。
- 同帳戶同合約**一次只能跑一個策略**（`api/routes_strategy.py` 有 409 守衛）。
  停止策略時，策略自己記有部位、或券商帳上有 TMF 部位（策略不知道的也算；查不到券商也先不停），一律回 409，`?force=true` 才強制停止；
  `STOP_POSITION_CHECK=false` 關掉券商那一層。`stop_all()`（關機）不經過這個檢查。

- **前端的幾個慣例（2026-11-12，儀表板直覺性修正；靜態檢查在 `tests/test_frontend_layout.py`、渲染在 `tests/frontend/ui_check.js` 等）**：
  ① 說明文字（方法、免責、資料來源）一律 `className="help"`，`app/globals.css` 用 `html:not([data-help="on"]) .help { display: none }` 收起，頁首 `HelpToggle.tsx` 切換並記在 `localStorage["help:on"]`，`app/layout.tsx` 的行內腳本在第一次繪製前讀回來；收進去的只能是說明，數字、警告、「更新失敗」要留在外面。
  ② 下單面板：`action` 預設 `null`（沒選方向送出鈕 disabled、送單函式再擋一次）；順序＝方向 → 欄位 → `SizeHint` → `TodayHint` → 送出 → `PrecheckCard` → `StopSuggestCard`，參考卡預設收成一行摘要；**不用 sticky**（會蓋住標題與欄位）。
  ③ 可橫捲的表格用 `className="scroll-x"`（純 CSS 的邊緣淡光；背景色寫死 `#141420`，只用在卡片裡）；窄螢幕塞不下的欄位用 `hidden sm:table-cell` 藏起來、資訊另外放（市場狀態的日表點列展開、全球市場表的日期放名稱下面）。
  ④ 頁首行情條固定順序（`QuoteBar.codeRank`：TMF、TXF、MXF），不依報價先到的順序。空手時部位卡縮成一行（只有「部位資料是新的、確定沒有持倉」才縮；過期或還沒取得就維持完整版＋警告）。有部位時順序是：未保護橫幅 → 持倉列 → 五格數字 → 情境表 → 已實現損益明細（持倉最先看到；`tests/test_frontend_layout.py`、`protection_check.js`）。
  ⑤（2026-12-23）桌面 ≥1280px（`DashboardTabs.WIDE_QUERY`）走勢圖與下單面板並排，窄螢幕下單面板在部位／委託後面；空手時停損監控與委託合成一行；盤中即時精簡版各寬度都收成一行（`intraday.compactParts`）。
  ⑥ 頁首 `MarketStrip` 與下單面板的 `TodayHint` 是「今天的背景」（中長期趨勢、翻轉價、夜盤順風單、下單前檢查摘要，`lib/backdrop.ts`），**不再顯示市場狀態的策略建議**（scalp／vwap_revert 沒過檢驗）；只顯示、不是進場訊號。
  ⑦ 高低點一覽的價位可點 → `lib/fillPrice.ts` 的 `lh:fill-price` 事件 → 下單面板切成期貨限價 ROD 並填價，**不選方向、不動口數與停損停利、不送單**（`tests/test_frontend_levels.py` 靜態檢查）。
  ⑧ 走勢圖的線要在換盤處斷開：lightweight-charts 會跳過空白點照樣連線、一段線的顏色取起點，所以把舊場次最後一點畫透明（`chart.gapBefore`）。偏好設定有版本號（`PREFS_VERSION`），改預設值時加版本，舊儲存值才會重設那一項。

### 市場狀態判斷（盤前 Hurst + IV → 策略對應 → 日誌）

依《市場狀態判斷系統.md》：開倉前先判斷市場狀態。**預設只顯示＋警告，不擋下單**（`MARKET_STATE_GATE=off` 關警告）。
流程：盤前 08:30 算一次今日狀態（盤中不改，手動重算除外）→ 盤後 13:50 更新日 K／IV／當日振幅 → 每 30s 取樣策略損益進日誌。
參數見 `.env.example` 末段。

- **`core/hurst_analyzer.py`** — 第一層。純 numpy：DFA-1 + 蒙地卡羅校準（隨機漫步＝0.5）並輸出 z 值；1 分 K 合成日盤日 K。
  ⚠️ 原 `~/Downloads/hurst_analyzer.py` 的估計器有系統性偏誤（R/S 套在對數價格，隨機漫步得 ~0.97）、
  且 shioaji 1.5.x 沒有 `constant.Timeframe`（只有 1 分 K，ts 為奈秒），已重寫，**不要搬回舊版**。
  ⚠️ 60 根窗口的 H 雜訊約 ±0.13，文件的 0.45/0.55 門檻落在雜訊內（純隨機漫步也有 ~70% 窗口被標成趨勢/回歸）。
  看 z 值；想更準加大 `HURST_WINDOW`（250 根約 ±0.06），想更保守設 `HURST_MIN_Z`。
  真實歷史驗證（`python -m core.hurst_study study`，詳見 update.md 發現 6）：日 K 60 根的日間變動是純噪音的 2.4 倍、幾乎每天換標籤；
  `HURST_FREQ=5m`（5 分 K 近 `HURST_DAYS` 日，去季節性＋波動標準化＋置換檢定校準）和噪音一樣穩，但 93~100% 的日子判隨機漫步。
  **預設仍是 `D`**（換了會改變策略對應表與 `market_bias=2`）。1 分 K 存在 `bars_1m`；`hurst_study fetch` 另開**模擬盤**登入抓歷史（唯讀）。
- **`core/iv_monitor.py`** — 第二層。ATM IV（Black-76 反推）→ 歷史百分位 → LOW/NORMAL/HIGH。
  資料來源優先序：手動輸入 > Shioaji 自動抓（最近月、距到期 ≥7 天、ATM Call/Put 平價取遠期）> CSV 回填
  （`python -m core.iv_monitor import file.csv`）。百分位需 `IV_MIN_HISTORY` 天歷史，不夠時只依 Hurst。
- **`core/daily_summary.py`** — 整合、策略對應表、排程、策略日績效取樣；`market_state` 單例。
  CLI：`python -m core.daily_summary`（只讀 db，不連券商）。
- **`core/market_store.py`** — SQLite `data/market_state.db`（日 K 快取、IV 歷史、日誌、策略日績效）。
  **IV 歷史與手動備註無法重建**（有自動備份，見下）。sim/live 共用同一檔，日誌以 `(date, mode)` 區分。
- **`api/routes_market.py`** — `/api/market/{state,refresh,iv,journal,stats}`；前端 `MarketStatePanel`。
- **scalp `market_bias`** — 0 不限（預設，行為不變）／1 順勢／-1 逆勢／2 依今日狀態自動
  （趨勢→順勢、均值回歸→逆勢、不明確→不進場）。方向＝日 K 收盤 vs 20 日均線。
- **`core/live_state.py`** — 盤中即時狀態（純記憶體、僅顯示）：TMF 最近 20/100/300 筆**真實成交**的外/內盤比例、日盤振幅
  （vs 近 20 日均）、與盤前判斷是否同向。`QuoteHub._inject_quote` 餵入（包 try/except，絕不影響報價派發）；
  `GET /api/market/live`；前端〈盤中即時〉。判定真實成交：`volume>0` 且 `total_volume` 增加——實測 TMF 行情事件只有 ~27% 是成交，其餘是報價更新。
  買賣方向（`flow_direction`）帶遲滯：外盤占比要超過門檻 2.5 個百分點才轉向、回到門檻內才解除，避免在 60%/40% 上下閃爍（`FLOW_MARGIN`）。
  **報價事件本來就帶、worker 以前丟掉的欄位**（2026-10-12 實測，update.md 發現 28）：五檔價量、交易所時段累計內外盤（`bid_side_total_vol`＝內盤）、`avg_price`（交易所 VWAP）、`underlying_price`（現貨指數，夜盤凍結）、
  交易所的時段 `high/low`；`_extract_quote` 現在轉發（五檔放在 `book`，全部附加、任何一個欄位壞掉都不能讓行情掉）。**漲跌的欄位叫 `price_chg`，沒有 `change_price`**（以前讀 `change_price` 永遠是 0，畫面漲跌永遠「—」）。
  `live_state.feed(..., quote=)` 吃這些：五檔價差／失衡（近 30 秒平均）、VWAP、基差（只在 09:00~13:30 有效）、交易所累計內外盤、開盤後 30／60 分的早盤與之後振幅（`cp`）；
  日盤高低在「後端開盤後才啟動」時改用交易所的值（自己從開盤就在跑則自己的優先，兩邊不一致會寫 warning）。WebSocket 推播**不含 `book`**（只走 `/api/market/live`）。
  另外追蹤小台、大台的真實成交方向（各合約最近 30 分鐘的 `TimedFlow`，同一套「真實成交」判定、各合約代碼各自去重）：`snapshot()["xc"]` 給近 5／15／30 分鐘的外盤**口數**占比與微台−大台的差（成交少於 10 筆不顯示）。
  用時間視窗不用「最近 N 筆」，因為各合約的成交頻率差很多；小台與大台**只**進這個比較，不碰微台的最新價、日高低、五檔與逐筆視窗。只顯示、沒驗證過差有沒有意義。
- **`core/intraday_context.py`** — 盤中時段脈絡（只顯示）：各 15 分鐘時段的典型波動倍數、開盤後 30／60 分振幅 → 之後振幅的預期範圍（迴歸，用 TXF 1 分 K 估計）、距收盤倒數、結算日提醒。
  在背景執行緒每天算一次（`IntradayContext.get` 只回快取，第一次回 None），**R20 只用當天以前**；`python -m core.intraday_context screen|show`。相對成交量與結算日效應的檢驗沒過，不做。
- **`core/trade_log.py`** — 成交紀錄（`data/trade_log.db`，**無法回補，請備份**）：每筆委託（策略、原因 entry/tp/sl/trail、
  訊號價、停損停利設定價、當時的市場狀態標記）+ 券商成交回報，讀取時以 trade_id join 出實際成交價與滑價。
  掛在 `broker.place_order/place_option_order`（唯一出口）與 `_dispatch`（成交回報）；策略/手動單用 `trade_log.context(...)` 補脈絡
  （參數叫 `kind`，不要叫 `reason`——`BaseStrategy.place_order` 內有同名區域變數）。純加法：所有 record 吞例外、走獨立 writer thread、
  佇列滿就丟棄；`TRADE_LOG=false` 整個關掉。`GET /api/tradelog/{orders,summary}`、`python -m core.trade_log [天數]`。
- **進場市場狀態紀錄**（`core/entry_log.py`，需求文件《進場市場狀態紀錄》v1，update.md 發現 25）：**只多記欄位，不改任何交易行為**，為日後驗證 Hurst／IV 有沒有用累積資料。
  委託送出時 `TradeLog.record_order` 把「當下已有的最新市場狀態」（`daily_summary._set_summary` 掛進 `set_market_tag` 的 `snapshot`）＋停損價＋策略參數存成 `orders.state_json`
  （取不到記 null＋`missing_reason`，不補 0）；成交回報進來後 `EntrySync`（只在 trade_log 的 writer thread 裡跑）以 **FIFO 淨額**把每筆成交判成進場（寫 `entry_snapshots`）
  或出場（寫 `exit_fills`，帶損益與出場原因）。冪等：全部 `INSERT OR IGNORE`，重啟時從 `start_event_id:<mode>` 重放；重複送達的同一筆成交用券商的 `deal_ts`／`exchange_seq` 辨識。
  sim／live 是兩個行程共用 `trade_log.db`，**各自只處理自己模式的成交**。`reconcile` 在啟動時依券商持倉補「功能啟用前就存在的部位」（存在 `entry_log_meta` 的 `legacy:*`，重放時放回同一個位置）。
  失敗不擋下單：`ENTRYLOG ALERT` ERROR log＋`entry_log.alerts` 計數＋`entry_log_errors`＋`GET /api/tradelog/entries/status`。
  策略類型 `STRATEGY_TYPES` 是人工定義的表，新增策略要記得補。**沒有任何策略或風控模組可以讀這些欄位**（`tests/test_entry_log.py` 靜態檢查）。
  `GET /api/tradelog/entries`、`entries.csv`（UTF-8 含 BOM）、`entries/status`。
  **v2（需求文件 2026-10-16 版，update.md 發現 47）**：委託送出時 `capture()` 多抓一份內外盤——`entry_log.flow_provider`（`main.py` 指到 `live_state.snapshot`，**同一份、不重算**）經 `flow_view()` 轉成 `entry_snapshots.flow_*` 十欄（外盤占比＝面板同一個數、`外盤−內盤`、累計起點、短窗口 `flow_recent`；讀不到＝null＋`flow_missing_reason`，不補 0；provider 出錯包在 try/except，不擋下單）。
  手動單的趨勢判斷標籤存 `entry_labels`（只新增；`add_label`、`POST /api/tradelog/entries/{trade_id}/label`；不阻擋下單，記 `label_entered_at`，`label_after_exit` 在讀出時比第一次出場時間；策略單不能標）。`fetch_entries` 的 `order_source`：手動單（`MANUAL_STRATEGIES`＝`manual`／`manual_monitor`／空）讀出時策略名稱與類型是 null、資料庫仍存原始值。
  前端〈交易〉分頁的〈進場判斷標記〉卡（`EntryLabelCard.tsx`）。**新欄位只被寫入與顯示，沒有任何策略／風控／下單／券商模組可以讀**（`tests/test_entry_flow_label.py` 靜態檢查 `NEW_WORDS`）；新增欄位時記得同步 `CSV_FIELDS`、`FLOW_COLS`（舊資料庫的 ALTER 補欄位）。
- **手動下單的當沖**（`core/daytrade.py`、`api/routes_order.py`、`OrderPanel`，update.md 發現 26）：期交所保證金減半只給 TX／TE／TF／MTX 的日盤，**微台 TMF 不在內**；所以只有手動下單的小台 MXF、大台 TXF 能勾當沖（倉別 `DayTrade`），
  後端擋 TMF 勾當沖與日盤（週一～五 08:45~13:45）以外勾當沖；`manual_monitor` 的平倉單沿用當沖（日盤以外退回 `Auto`）。**策略一律 `Auto`**（`tests/test_daytrade_order.py` 掃 `strategies/` 不得出現 `DayTrade`）。
  永豐沒寫當沖單的開平倉怎麼標，「兩邊都標」是常見做法、未實測，第一次先用 1 口小台確認。
- **選擇權買方試算**（`core/options_calc.py`、`api/routes_options.py`、worker `option_chain`、前端〈分析〉分頁〈選擇權試算〉，update.md 發現 29）：**純函式、唯讀、不碰下單與策略**。只做買方（最大虧損＝權利金）：買跨式／買勒式／買單向 Call、Put，履約價用 Delta 或「預期波動點數」選。
  Black-76 與 `iv_monitor` 同一套（T＝日曆天／365、`IV_RATE` 1.5%）；遠期價與 ATM IV 由鏈上買賣平價反推。`analyze` 算成本（照賣價）、損益兩平（分段線性逐段找零點）、Greeks、價格×時間／IV 的損益表、模型與歷史機率；
  `close_analysis`（平倉試算）對「全部持有／只平掉某一腳／全部平掉」各算已實現損益、**淨成本＝全部買進成本 − 已收回的錢**（＝留下的腳到期要值多少才回本＝最大總虧損）與情境表。
  資料：worker `option_chain` 一次 `api.snapshots` 查整個到期月（**只在使用者按下試算時查、5 秒快取，不要輪詢**）；手動模式用 `model_quotes` 造模擬鏈，休市也能用。口數明講 0 要擋（不能默默變 1）。
- **選擇權的歷史資料與離線檢驗**（update.md 發現 30，全部離線、不碰交易路徑）：`core/option_history.py` 每月下載一次期交所〈選擇權每日交易行情〉、整理成近價鏈存 `data/taifex/opt/chain_YYYY_MM.csv.gz`（2010-01 起，約 13 MB；
  月選擇權最近 2 個到期月 ±12%、週選擇權距到期 ≤14 天 ±6%，一般＋盤後；`python -m core.option_history fetch|status`，請求間隔 1 秒、錯誤頁不存、失敗的月重跑補抓）。**到期日當天結算價整欄是 0**（TX 也是）：F 改用價內選擇權最後成交價反推最終結算價（散得太開就算不出）；
  舊檔沒有『契約到期日』欄位，到期日用第三個週三推算，**春節、端午、颱風順延的月份會錯**——`core/option_backtest.py` 用 TX 日行情（`data/taifex/tx/`）該契約最後有成交的日子更正（`expiry_fixes`），到期日算不出最終結算價的週期用 TX 當天收盤補（`rescue`）。
  `core/option_backtest.py`（`python -m core.option_backtest sanity|run`）驅動 7 個事先登記的檢定：每個月選擇權到期月一個週期、到期後第一個交易日買 ATM 跨式；出場 X0~X3、進場訊號 S1~S3；**訊號只用進場日前一個交易日以前的資料**（`tests` 有金絲雀）、要賣就在下一個交易日收盤照買價賣。
  `core/option_spread_study.py` 列歷史收盤價差（描述）；`core/hedge_sim.py` 用 TXF 1 分 K 當微台對沖跨式的 Delta（`bars_1m` 是連續月，**到期日最後一根要用 13:30 那根，不是 13:45**）；`core/option_spread_log.py` 盤中每 10 分鐘取樣整條鏈的價差（`OPTION_SPREAD_LOG`，需重啟後端才開始記，存 `data/option_spread.db`，無法回補）。
  **判定標準在跑之前寫進 update.md、每項只跑一次**；收盤的最後最佳買賣價近年（2024~）價差很寬，多半是失真，不要當真實進出成本。`vrp_study` 曾因沒解析 `20260223` 這種日期格式讓春節順延的月份 T 算錯（已修）。
- **盤前跨市場資訊紀錄**（`core/premarket_log.py`、`api/routes_premarket.py`、`core/premarket_study.py`，需求文件《盤前跨市場資訊紀錄與驗證》，update.md 發現 31）：每個台股交易日 T（`PREMARKET_TIME`，預設 08:30）一筆快照——台指期夜盤報酬（基準，本機 `ticks.db`）、費半、台積電 ADR、VIX。
  **只記錄，不影響任何交易決策**：沒有任何策略或風控模組讀這些欄位（`tests/test_premarket_log.py` 靜態檢查＋啟用前後重播訂單完全相同）；寫入失敗只警示（ERROR log、計數、`premarket_errors`、備援檔 `data/premarket/premarket_errors.jsonl`），不擋任何事。存在 `trade_log.db`（`premarket_snapshots`，資料庫觸發器擋 UPDATE／DELETE：更正＝新增 correction、作廢＝新增 void）。
  規則：資料時間戳晚於 T 的一律拒絕；美股收盤用 `zoneinfo` 算（夏令 04:00／冬令 05:00 台北，提早收盤日 13:00 ET，VIX 晚 15 分鐘）；**美股休市日該欄位 null＋原因、不沿用前一天**（週一用上週五）；缺值與來源失敗一律 null＋原因、沒有預設值；異常值只標記（`PREMARKET_RANGE_*`，費半、TSM 預設 ±25%）；每個交易日恰好一筆（冪等，部分唯一索引）。
  **來源**：Yahoo 對這台機器回 429，預設用 Nasdaq 公開 API（TSM、SOX）＋Cboe 官方 CSV（VIX）（`PREMARKET_SOURCES`；Yahoo 轉接器沒對真實 Yahoo 驗證過；失敗轉移、429 後暫停 6 小時）。**Cboe 的 VIX 歷史在美股休市日也有值（環球交易時段），只用開市日的列**。台股休市用證交所公開日曆（快取；查不到退回『平日』並標 `fallback_weekday`），颱風假事後 `python -m core.premarket_log void 日期 --reason …`。
  **面板與預覽**：前端〈市場〉分頁〈盤前跨市場快照〉（`PremarketPanel.tsx`、`lib/premarket.ts`；`tests/test_frontend_premarket.py` 用後端現算的資料渲染）。`GET /api/premarket/preview` 是『如果現在記』的試算：不寫入、60 秒快取、**會去抓外部來源，不要輪詢**（面板只在載入、按鈕、後端從失敗恢復時各呼叫一次）。
  `run_once` 的檢查順序固定：已記過 → **台股日曆（休市就 skipped）** → T 之前 → 13:45 之後；**日曆一定先於時間窗**，否則週末／假日重啟會誤報錯過。錯過只記 WARNING＋`premarket_errors`（`missed`），不算失敗警示；證交所日曆抓不到時 10 分鐘內不重試。
  **事後補值**（update.md 發現 35）：免費來源（Nasdaq、Cboe）在 T＝08:30 還沒有前一天的美股資料（實測 12:16 才有），所以美股欄位常先是 `stale_or_missing` 空值；`premarket_log_loop` 每 10 分鐘掃最近 5 天，來源有了就補一筆 correction（`backfill_once`，更正說明「自動補值（來源較晚更新）」，`detail.backfilled_at`）。
  **`add_correction` 以「目前的有效內容」（最新一筆更正，沒有就是原始）為底再套 patch**，連續更正才會累積；補值只補 `US_KEYS` 的可重試空值。測試的預設資料庫在 `tests/conftest.py` 換成暫存的（沒傳 `store` 的呼叫不能碰真的 `trade_log.db`）。
  **歷史預檢**（`python -m core.premarket_study fetch|sanity|run`，不連券商）：TX 日行情的**盤後列的交易日期＝它之後那個日盤的交易日**；對齊與特徵直接用 `premarket_log` 的函式（同一套定義）；判定標準事先寫在 update.md、只跑一次。結論：VIX（相對近 20 日平均）對日盤波動有增量，費半沒有；只決定要不要繼續記錄，不決定上線。
- **持倉保護**（update.md 發現 18、32；`core/protection.py`、`core/notify.py`、`core/startup_protection.py`、`core/manual_monitor.py` 的落地與 `reconcile`）：停損停利以前只活在進程記憶體，凍結／重啟（watchdog 常態）就消失。
  ① **手動停損監控落地**（`data/manual_watches_<mode>.json`，原子寫入，登記／修改／移除都存；測試預設關閉＝`state_path=None`，只有 `setup()` 才指定）；② **重啟後對帳恢復**：`main.py` 啟動時建一個 `protect_after_start()` 背景工作（自己等券商連上，最多 10 分鐘），用 `reconcile()` 把落地的監看和**券商現在的部位**對帳——
  口數依建立先後分配、不超過部位、方向與代碼要對得上、**部位不在的舊監看一律丟掉（絕不能把舊停損掛到新部位）**，限價開倉單還掛著才留；連不上就保留檔案不動；③ **策略不自動恢復**（會下真單，刻意不做）；④ 〈部位〉橫幅＝`protection.unprotected()`（只有停損點數 > 0 且 `seen` 的監看、或策略在跑的微台算保護）；
  ⑤ **推播**（`core/notify.py`，Telegram／ntfy／webhook，只用 urllib、背景執行緒、永不丟例外、秘密不進 log、冷卻跨進程記在 `data/notify_cooldown.json`、全部失敗會還冷卻）：啟動報告（有持倉才送）、連不上券商、watchdog 判定凍結／進程消失且**最後已知有持倉**
  （後端每 5 秒寫 `data/position_state_<mode>.json`，watchdog 讀它；`python -m core.notify watchdog` 由 `run_live.sh`／`.ps1` 在 kill 之前背景呼叫，不能拖慢重啟）。**這些全部不下單**。新增會動 `ManualWatch` 的欄位時，記得決定要不要加進 `_SAVED_FIELDS`（暫時狀態不要存）。
  **通知的種類與規則**（update.md 發現 34；全部只通知、不動委託）：除了上面的啟動報告／凍結，還有手動停損停利事件（`manual_monitor._note`：觸發／完成／第 3 次起重送／放棄）、保證金風險（`core/margin_watch.py`，掛在 `cache_refresh_loop`）、
  手動單成交（`core/fill_notify.py`，掛在 `TradeLog.deal_listeners`；成交回報只有 trade_id，合約與買賣方向靠 `TradeLog._recent` 記的委託脈絡）、當沖倉位 13:15／13:25 提醒（`core/reminders.py`＋`daytrade.note_open`）。`core/notify.notify()` 在 `SIMULATION=true` 時不推播（`NOTIFY_SIM=true` 例外）。
  新增通知一律走 `notify()`（背景執行緒、永不丟例外、有冷卻 key）；在交易路徑上呼叫要再包 try/except，**通知壞了不能影響平倉**。
  **測試絕不能碰真實通道**：`.env` 有真的 Telegram token 之後，任何會載入 `.env`、或呼叫真的 `_http_post`／`_http_get` 的測試都會把假警示送到使用者手機（發現 34 的事故）——`tests/conftest.py` 已設 `NOTIFY_SKIP_DOTENV=1`、把兩個 HTTP 函式換成會直接失敗的替身；`tests/test_notify.py` 有測試守住它。
  測試的暫存目錄在 macOS 要 `fs.realpathSync`（`/var` 是 `/private/var` 的連結，否則 node 會把同一個模組載入兩份）。
- **〈資訊〉分頁**（update.md 發現 49；`core/intel_reader.py`、`api/routes_intel.py`、`GET /api/intel/summary`、前端 `IntelPanel.tsx`／`lib/intel.ts`）：**唯讀**顯示另一個 repo（`lh-intel`，獨立常駐服務）收集的資料庫 `intel.db`——近期事件倒數、全球市場收盤、籌碼（三大法人期貨／選擇權／Put-Call／現貨／融資融券）、新聞標題、收集器狀態。
  **純顯示、不碰下單**：沒有任何策略、風控、下單、券商模組可以讀它（`tests/test_intel_reader.py` 靜態檢查）；`file:…?mode=ro` 開啟、永遠不丟例外（找不到、打不開、版本比 `SUPPORTED_SCHEMA` 新、讀到一半出錯＝`available: false`＋原因）、同步 SQLite 讀取走 `asyncio.to_thread`、10 秒快取。路徑 `INTEL_DB`（預設 `../lh-intel/data/intel.db`）。
  **備援序列**（2026-12-23）：`intel_reader.FALLBACK` 把 Nasdaq 的費半／台積電 ADR 對到 lh-intel 的 Yahoo 備援（`yahoo_us`）；`best_points` 只在備援的最新日期**比主來源新**才改用，〈資訊〉的全球市場與盤前快照的 intel 來源都走它。
  ⚠ **「顯示現在」與「研究用的 as_of」是兩回事**：面板用 `fetched_at ≤ 現在`（含事後回補的列），lh-intel 的 as_of 規則（回補列預設不可見）是防偷看用的；**任何研究、回測、進決策的程式都必須照 lh-intel/intel/read.py，不能用 `intel_reader.py`**。
  新增要顯示的序列時，同步 `MARKETS`／chips 區塊與前端；lh-intel 的 schema 改了，`tests/intel_fixture.py` 的複本要跟著改（有對照測試會抓到）。
- **事件日分析**（update.md 發現 50；`core/event_day_study.py`、`python -m core.event_day_study run`，離線研究、結果存 `data/event_day_result.json`、只跑一次）：FOMC／CPI／非農的「反應日」（開盤晚於事件時間的第一個日盤）日盤振幅與開盤跳空，是否系統性比平常大。事件日期讀 lh-intel 的 `intel.db`（`fed` 的 FOMC 聲明時間；`fred_hist` 的 CPI／非農歷史發布日，`python -m intel backfill fred_releases` 回補），**研究讀取不套 as_of**（日期是事實），也**不能**用 `intel_reader`（那是顯示用）。
  結論：**振幅三種事件都沒有系統性放大 → 範圍帶不調**；**CPI 反應日的開盤跳空約 1.6 倍（兩關都過）**；FOMC 跳空探索期 2.05 倍、保留期 1.13 倍不算成立（最近兩年接近 1）。`tests/test_event_day_study.py` 靜態檢查沒有交易模組引用它。要把任何倍數用在範圍帶，要另外登記再跑。
- **ATM IV 預測日盤振幅**（update.md 發現 54；`core/iv_range_study.py`、`python -m core.iv_range_study run`，離線研究、結果存 `data/iv_range_result.json`、只跑一次）：前一個有 IV 的日子（嚴格早於當天、≤ 4 個日曆天）的 ln(IV×F)，在 ln R20 之外能不能多預測隔天日盤高低差（過關：探索期 DM ≥ 1.96、保留期 DM ≥ 1.645、兩段 MSE 降幅 ≥ 2%、係數 > 0）。結論：**高低差過關（降 15～18%，但各年很不平均、2022～2023 近乎零）、收開差沒過**。IV 來源是發現 27 的每日 ATM IV（`data/taifex/vrp`，2016 起）；官方臺指選擇權波動率指數與它對數相關 0.99、水準比約 0.93，可作往後的替身。**沒接進範圍帶或任何模型**——要接先另外登記。
- **停利版：跌／漲 1% 之後 120 日內走到停利點**（update.md 發現 58；`core/dip_tp_study.py`，借用 `dip_study` 的載入與統計函式）：命中＝120 日內最高收盤 ≥ 進場 ×(1＋m)（Put 邏輯＝最低收盤 ≤ ×(1－m)），m＝5%、10%（約對應選擇權 +30%、+65%）。**四個都沒過關 → 停**：最接近的是跌 1% → 漲到 +10%（探索期 t＝2.25、保留期 1.26）；命中率本來就高（+5% 有 72%），沒命中時視窗結束報酬中位數 −6.6%～−11%。
- **跌／漲 1% 之後的前瞻報酬**（update.md 發現 57；`core/dip_study.py`、`python -m core.dip_study run`，離線研究、結果存 `data/dip_result.json`、只跑一次）：「跌 1% 買長天期 Call、漲 1% 買 Put」的必要條件——加權指數（lh-intel 的 `taiex.close`，1999 起）跌／漲 1% 之後 60、120 個交易日的報酬是否異於平常（OLS＋Newey-West，探索期／保留期各一，幅度門檻 3／5 個百分點）。**四個都沒過關 → 停**：探索期沒有訊號、跌日之後正報酬比例反而較低（61% vs 67%）且進場後回檔更深；拿掉危機年才轉正但仍不到門檻。台灣 TXO 最遠只有約 8 個月，沒有 1 年的。
- **零樣本基礎模型預測波動（實驗 1）**（update.md 發現 56；`core/foundation_vol_study.py`、`scripts/chronos_forecast.py`，離線研究）：Chronos（`amazon/chronos-bolt-base`，零樣本）預測台指期之後 30 分鐘的已實現波動與成交量，對照 last30、EWMA、HAR。**結論：沒有優勢（連 last30 都贏不了；加進 HAR 只多降 2～3%）→ 照《影片語言模型的啟發》文件的規則停，不做實驗 2、3**。torch 與 chronos-forecasting 只裝在隔離環境（腳本在那裡跑，不依賴交易系統）；檢定在一般環境。要重跑要先把 `data/foundation_vol_result.json` 的登記重新寫過。
- **開盤前預期日盤振幅**（update.md 發現 55；`core/iv_day_range.py`，掛在 `intraday_context.compute` 的 `ContextData.day_iv`，畫在〈時段脈絡〉卡）：**純顯示**，範圍帶、建議停損停利、策略、風控都不用它。模型＝發現 54 通過的那個（ln 日盤高低差 ~ ln R20 ＋ ln(IV×F)，全部歷史擬合，區間用殘差 16／84% 分位數）；即時 IV＝lh-intel 的官方臺指選擇權波動率指數（前一個交易日、嚴格早於今天、≤ 4 天）× 0.93（`RATIO`）、F＝前一個日盤收盤；讀不到就回 `{"note": 原因}`、畫面寫原因，不用別的數字湊。這是 `intel_reader` 之外**第二個只顯示的 intel 讀取者**（`tests/test_iv_day_range.py` 靜態檢查只有〈時段脈絡〉引用它）。歷史擬合用 `data/taifex/vrp` 的 ATM IV（2016 起；發現 65 起每 7 天自動更新，所以係數會隨新資料小幅變動——`tests/test_iv_day_range.py` 對照登記研究時只用 IV 到 2026-10-12 的資料）。
- **夜盤預期振幅**（update.md 發現 67；`core/night_range.py`，研究 `core/night_range_study.py` 兩項都過關）：**純顯示**。模型＝ln(夜盤高低差) ~ 1 ＋ ln(前 20 個夜盤平均) ＋ x_iv(前一個交易日收盤的 IV) ＋ ln(前一個日盤高低差)，全期擬合、68% 區間用殘差 16／84% 分位數；資料定義直接用研究的 `load_tx`／`build`（期交所 TX 日行情的盤後列，盤後列日期＝它之後那個日盤）。擬合在獨立子行程（`python -m core.night_range fit`，`core/taifex_update` 的 night 工作，排在 TX 之後），存 `data/night_model.json`；後端只讀這個檔＋即時輸入（臺指 VIX(前一個交易日)×0.93、前一個日盤的高低差與收盤，從 bars_1m）。`core/precheck.evening` 在 13:45～05:00 提供今晚夜盤與（13:45～24:00）下一個日盤的預期振幅（後者用發現 55 的模型），臺指 VIX 還沒有當天的就寫原因、不湊；日盤歷史讀到當天就整晚沿用。`tests/test_iv_day_range.py` 與 `tests/test_night_range_study.py` 的靜態檢查明列 `precheck.py`、`night_range.py` 是只顯示的例外。
- **依預期振幅定口數**（update.md 發現 61；`core/vol_sizing_study.py`，離線、只跑一次、`data/vol_sizing_result.json`）：口數 ∝ 1÷預測振幅，每天承受量的尾部比 vs 固定口數下降（過關），但 vs 只用 R20 沒有確認（沒過）——要做成提示用 R20 即可。
- **漲幅發生在什麼時候**（update.md 發現 72；`core/drift_timing_study.py`，離線、只跑一次、`data/drift_timing_result.json`）：TX 2003～2026，同合約的過夜 O＝今天開盤 ÷ 前一天收盤、日盤 D＝收盤 ÷ 開盤。**過夜 − 日盤（T1）、只留倉過夜做多扣 4 點（T2）過關**：過夜每天 +25.7 點、日盤 +1.6 點（換算 47,000 點），2017 年起漂移在夜盤本身（+25.4 點／晚）；月底月初（T3）沒過。純知識，沒有任何模組讀它。
- **價量分布**（update.md 發現 77；`core/volume_profile.py`、`GET /api/market/profile`、`frontend/lib/volumeProfile.ts`、`frontend/lib/profilePrimitive.ts`、走勢圖的〈價量分布〉開關）：**純顯示**。把 `ticks.db` 的逐筆成交依價格彙總（SQL `GROUP BY`，外盤／內盤／無法判定分開），算 POC（量最大那格的中心）與價值區（從 POC 起每次往量較大的一邊加兩格、直到 70%；VAH／VAL＝邊緣）。時段＝日盤 08:45～13:45、夜盤 15:00～隔天 05:00（左閉右開）；近月＝該時段成交量最大的那一檔；前一個日盤＝目前時段開始前最近一個已收完的日盤（夜盤時是同一天的日盤）。快取 10 秒、已收完的快取到下一個時段開始。回應的 `rows` 是每 1 點一列（`row_bin`）；`pbin`（預設 10 點）只用來算 POC 與價值區。前端是 lightweight-charts 的 series primitive（`attachPrimitive`，用圖自己的價格軸換算位置，所以縮放拖曳都對得齊），依價格軸每點幾像素把細列合併成至少 7 像素高的粗格；兩個圖層：`bottom`（價值區淡底、直條、價位線；畫在格線下面，所以直條用和圖背景混出來的實心色、格線用半透明——`PANE_BG` 是圖背景色的唯一來源）與 `top`（價位標籤：放在價量分布左邊、最新一根 K 棒右邊，放不下就縮成名稱、再不夠就不放）。開著時圖右邊多留 36% 顯示根數的空白（`PAD_FRAC`，`rightOffset` 與視野右緣一起設）。**截圖驗證用實時間**（headless 的 `--virtual-time-budget` 會讓 `scrollToRealTime` 動畫算出亂位置）。**策略／風控／下單不得引用**（`tests/test_volume_profile.py` 靜態檢查）；歷史檢驗（發現 78）沒有發現預測力，畫面已註明，不要當進場訊號。限制：只有成交，沒有每個價位的掛單深度歷史、沒有成交者身分；同一天小台與大台的 POC 可能差很多。
- **夜盤 1 分 K 歷史與兩個離線研究**（update.md 發現 81、82）：`core/night_history.py` 向券商抓 TXF 夜盤 1 分 K（模擬盤登入、只讀、登入前查連線數、25 天一段、一定 logout）存進 `data/night_bars.db`（`bars_night_1m`；date＝夜盤開始那天、seq 1～840＝15:01～05:00，K 棒標結束時間；可重抓所以不進備份；2020-03 起約 1,630 晚、137 萬根，2026-11-10 抓過；`python -m core.night_history status|fetch`）。
  `core/night_window_study.py`（夜盤漂移集中在哪個時段：5 個固定時段、探索期／保留期、扣 4 點成本；**沒有時段過第一關**，全樣本描述：W1 +8.5、W2 +8.9、W3 +2.0、W4 +12.4、W5 +1.1 點／晚）與 `core/daily_indicator_study.py`（PCR、結算日、期現基差 8 個檢定，雙尾 Bonferroni；**只有 T8 基差過關，且 2019 年起約 0、集中在 2007～2009**；PCR 與加權指數歷史是 lh-intel 的回補列、只供描述性研究，不用 `intel_reader`）：都只跑一次（`--rerun`）、結果在 `data/night_window_result.json`／`data/daily_indicator_result.json`；策略／風控／下單不得引用（靜態檢查）。
- **持倉情境表**（`frontend/lib/scenario.ts`、`components/ScenarioCard.tsx`，接在〈部位／損益〉下面）：純顯示。每點金額＝Σ 方向 × 口數 × `pointValue`（微台 10、小台 50、大台 200，選擇權不算）；情境權益＝現在的權益 ＋ 每點金額 × 漲跌點數（用差額算，不管權益有沒有含未實現損益）；狀態＝權益 ≤ 0 歸零、< 維持保證金追繳、< 1.25 倍接近追繳；離追繳／歸零的點數無條件捨去。測試 `tests/frontend/scenario_check.js`、`tests/test_frontend_scenario.py`。
- **前一日價量分布有沒有預測力**（update.md 發現 78；`core/volume_profile_study.py`，離線、只跑一次、`data/volume_profile_result.json`）：bars_1m 2020～2026 重建前一日的 POC／價值區，POC 磁吸（T1，−1.2 個百分點、t −0.59）與價值區邊緣反彈（T2，+0.5 個百分點、t +0.20）**都沒過**；對照組用「以開盤價為中心的鏡像價位」（同距離、反方向）並依上下分層；80% 規則實際頻率 34%。
- **日內動能**（update.md 發現 75；`core/intraday_momentum_study.py`，離線、只跑一次、`data/intraday_momentum_result.json`）：bars_1m 2020～2026，最後 30 分鐘對「前一天 13:45 到 09:15」的斜率 +0.035（t 3.68，**過關**），微台照方向做每筆淨 +2.7 點（t 1.02，沒過）；預測力全部來自夜盤與開盤跳空。月結算日與隔天略過（連續近月換合約）。
- **日盤收黑之後的過夜**（update.md 發現 73；`core/night_reversal_study.py`，離線、只跑一次、`data/night_reversal_result.json`）：收黑／收紅之後的過夜與夜盤**沒有差別（2 個都沒過）**，順風不挑日子。
- **到期前一天的價平買權 vs 賣權**（update.md 發現 74；`core/call_put_study.py`，離線、只跑一次、`data/call_put_result.json`）：買權 − 賣權 +17.7%（t 2.00，剛好過關）、單買買權 +6.4%（t 1.34，沒過）；差別幾乎全部是過夜漂移造成的（推算 +16.8%），選擇權價格沒有算進去。
- **週選跨式買方的時機**（update.md 發現 71；`core/weekly_straddle_study.py`，離線、只跑一次、`data/weekly_straddle_result.json`）：到期前一個交易日收盤買價平跨式、持有到結算，「最近 20 天平均每天走幾點 ÷ 跨式成本」**2 個檢定都沒過**；描述：整體平均 −2.1%（接近公平價）。資料：`python -m core.option_history fetch-short`——期交所〈最後結算價—指數選擇權〉官方表（`data/taifex/opt_fsp.csv`，每個到期代碼的最後結算日與價，含週選；2025-12 以前的日行情沒有契約到期日，週選只能靠這張表）＋距到期 ≤ 7 天的短天期鏈（`data/taifex/optw/`）。
- **夜盤振幅／成交值／漲跌家數 → 日盤振幅**（update.md 發現 64；`core/range_predictors_study.py`，離線、只跑一次、`data/range_predictors_result.json`）：在 [1, ln R20, x_iv] 之外各加一項，**3 個都沒過**；夜盤振幅兩段都顯著但探索期只降 1.2%（門檻 2%）。期交所 TX 日行情的讀法（月合約取日盤成交量最大、夜盤同合約、盤後列日期＝之後那個日盤）在 `load_tx`；鎖漲跌停日高低差＝0 不在樣本。
  誠實的限制：樣本外平方誤差降 15～18% 但各年不均；**2025 年起 68% 區間實際只涵蓋約 63%（偏窄）**；官方指數替身與真 ATM IV 預測差中位數 2.3%。
- **口數提示**（update.md 發現 51；`core/position_size.py`、`GET /api/risk/size`、前端 `SizeHint.tsx`／`lib/size.ts`，掛在下單面板的口數與停損欄位下方）：**純顯示、不擋單、不碰下單**（`tests/test_position_size.py` 靜態檢查下單與策略路徑沒有引用）。
  每口風險＝(停損＋`SIZE_SLIP_PTS`)×每點價值；口數上限＝min(單筆風險 `SUGGEST_RISK_PCT` 的預算、總風險 `SIZE_TOTAL_RISK_PCT` 扣掉已佔用風險的餘額、`SIZE_LOT_CAP`)，回傳每個上限各自算出幾口與哪個在管（同值取單筆風險）。
  已佔用風險＝手動停損監控（`manual_monitor.list_watches`，只算 `seen` 且停損 > 0、以 `remaining` 為口數）對應到券商部位的期貨口數；對不上的部位列為「未登記停損」、選擇權列為「不計入」，**不猜**。fail-closed：權益（`routes_position` 的保證金快取）缺、>5 分鐘沒刷新、停損缺或 ≤ 0、合約不認得 → `lots: null`＋`reason`；算出 < 1 口＝0 口並回傳 `max_stop_for_one`／`need_equity_single`。
  《部位大小控管》需求文件的 6 個待確認事項在這個顯示版的答案：①<1 口不補到 1 口；②多策略的分配——顯示版只看總餘額、先到先得，沒有各策略預算；③滑價與跳空：固定加緩衝點（預設 2），跳空沒有模型；④權益用保證金的 `equity`（權益數）；⑤單日最大虧損這版沒做；⑥假設停損會成交，畫面有明講。**獨立風控層（擋單、影子模式、設定修改紀錄）沒做**，會動到下單路徑。
- **美國事件提醒**（update.md 發現 52；`core/event_reminder.py`，掛在 `main.py` 的 lifespan，`EVENT_REMINDER=false` 關閉）：CPI、非農、FOMC 利率決策公布前推播一次，**有沒有持倉都提醒**（有會留到晚上的持倉、排除當沖登記的，就列出來、優先順序高）。窗口＝事件的美國當地日期當天台北 12:30 起到公布前（FOMC 在台北隔天凌晨，所以前一天 12:30 就開始）；冷卻 key＝事件 uid（2 天，跨重啟）；沒持倉版本推過、之後才開倉會再補一則（`:held` key，只限同一次後端執行期間）。訊息只講發現 50 的事實（CPI 跳空 1.59 倍成立；非農、FOMC 沒確認、日盤振幅都沒放大），不預測方向。事件時間讀 `intel_reader.upcoming_events`（只讀未來的行事曆列、永遠不丟例外），迴圈每分鐘看一次、資料庫 10 分鐘才讀一次；數字寫死在 `STAT`，`tests/test_event_reminder.py` 在本機有 `data/event_day_result.json` 時會逐項核對。
- **機率範圍帶**（update.md 發現 48；`core/range_calibration.py`、`core/range_calibration.json`、`core/range_suggest.py`、`GET /api/market/range`、前端〈建議停損停利〉卡內的〈機率範圍〉與走勢圖〈範圍帶〉）：**純顯示、不碰下單、不是進場訊號**。回答「T 分鐘後（或到收盤）價格有 50／80／95% 的機率落在現價 ± 多少點」。
  **不做模擬、不假設分配，直接量歷史**：σ 與發現 33 共用（`stop_calibration.trailing_sigma`／`stop_suggest.sigma_from_closes`，定義必須一致），進場點同發現 33；落點 z＝|收盤(t+T)−收盤(t)|÷σ√T、期間 z＝期間最遠離現價÷σ√T，取分位數 q，範圍＝現價 ± q·σ√T（落點用絕對值，對稱，不把樣本期間的漲勢當偏向）；
  到收盤依剩餘分鐘分四組（15~30、31~60、61~120、121~270）各一張表。**事先登記、跑一次**：2025-01-01 前算表、後量涵蓋率，48 格過 44 格；沒過的格子與前後半差 > 10% 的格子在 JSON 與畫面標 unstable，不拿掉。**`range_calibration.json` 不要為了數字好看重算，重算先重新登記**（`python -m core.range_calibration run --write`）。
  夜盤只有 43 晚（TMF 真實成交），只算表、標 few。接近收盤時外推偏窄（尾盤的涵蓋率只有 73~79%）。`tests/test_range_suggest.py` 靜態檢查策略／風控／下單／券商模組沒有引用範圍帶模組。
- **依波動的建議停損停利**（update.md 發現 33；`core/stop_calibration.py`、`core/stop_calibration.json`、`core/stop_suggest.py`、`GET /api/market/suggest`、前端〈委託〉面板的 `StopSuggestCard`）：**純顯示、不碰下單**。
  σ＝進場前最近 30 個 1 分鐘收盤價變動的樣本標準差（至少 25 個有效）——**`stop_calibration.trailing_sigma` 與 `stop_suggest.sigma_from_closes` 定義必須一致**（`tests/test_stop_suggest.py` 有一致性測試），距離一律用 k·σ√T。
  `core/stop_calibration.json` 是**事先登記、跑一次**的實測表（1,609 個日盤的 TXF 1 分 K、39 晚夜盤的 TMF `flow_1m`）：被雜訊掃到的機率（肥尾：3σ 實測 1.3%、常態公式 0.3%）、沒有技巧時 T 分鐘內停利先到／停損先到／都沒到；**不要為了數字好看重算，重算先重新登記**。
  **勝率不是優勢**：進場沒有資訊時每筆期望值＝−成本（停止定理），與停損停利怎麼放無關；基準勝率＝停損÷(停利＋停損)（持有到碰到一邊為止）；要靠時機多贏成本÷(停利＋停損)個百分點才打平。有時間限制時已結算勝率偏向近的那邊，**不要拿公式值當 T 分鐘內的勝率**。
  執行時 σ 來自 `flow_1m`（TMF 真實成交，與 TXF 的 σ 比值中位數 0.988）；端點只讀本機資料庫與記憶體、不查券商，成交太少就不給建議。新增持有時間或 k 倍數要同步 `stop_calibration` 的網格與 JSON。
- **指標類通知**（update.md 發現 37；全部只通知、不動委託、不放權益）：只接「風險尺度變了」與「系統看不到」，**不接進場訊號**（買賣力道、Hurst 標籤的檢驗沒過，接了只是雜訊）。
  ① **波動放大**（`core/vol_watch.py`，`VOL_WATCH`／`VOL_ALERT_RATIO`＝2.0）：連續交易時段內、最近 30 分鐘 σ ÷「同時段（距時段開始第幾分鐘）最近 20 個時段 σ 的中位數」≥ 門檻就通知，**沒有冷卻**（2026-12-16，使用者決定；每分鐘一則，夜盤可能一晚上百則；要冷卻設 `VOL_ALERT_COOLDOWN_MIN`）；**有沒有持倉都發**（update.md 發現 39，空手時講現在的雜訊範圍與平衡型停利停損點數）；有期貨持倉時訊息另帶離停損還有幾點、是雜訊範圍（σ√30）的幾倍、被掃到的機率（`stop_calibration.json` 內插）。基準只用當天以前的時段（日盤＝TXF `bars_1m`、夜盤＝TMF `flow_1m`，同一分鐘不到 10 個時段就不判斷）；σ 與建議停損停利卡是同一個函式。**`bars_1m` 的 hhmm 是 K 棒「結束」時間（08:46～13:45）、`flow_1m` 的 ts 是分鐘「起點」，序號要差 1**（`tests/test_vol_watch.py` 有對照）。
  ② **合約到期提醒**（`core/reminders.py` 的 `check_expiry`，掛在 `reminder_loop`）：持有的期貨／月選擇權在最後交易日（第三個週三，休市用證交所日曆順延）前 1～3 天、當天 08:50、當天 12:30（緊急）各一則；週選擇權等認不得的代碼不提醒。**結算後會自動重啟換月**（見下一條〈換月〉）。
  ③ **盤前摘要**（`core/daily_brief.py`，`DAILY_BRIEF`／`DAILY_BRIEF_TIME`＝0835）：夜盤報酬、盤前市場狀態、R20、典型 σ→平衡型停利停損點數、今天是不是最後交易日、預期日盤振幅（day_iv）、36 小時內的 CPI／非農／FOMC（`precheck.fetch_events`，發現 62）；不放 VIX／費半漲跌（看盤前紀錄）。一天一則（冷卻 key 跨重啟）、09:30 之後不補。
  ④ **週報**（`core/weekly_report.py`，`WEEKLY_REPORT`／`WEEKLY_REPORT_TIME`＝1000，update.md 發現 63）：週六 10:00 起到週日，整理上一個週一～週六的**券商已實現損益**（`broker.list_profit_loss(begin, end)`，一週查一次）：筆數、口數、損益、手續費＋稅另列、扣完、賺賠筆數與平均、最大虧損、各合約、各天；trade_log 只拿來數手動停損監控觸發次數。一週一則（冷卻 key＝週一）、失敗 10 分鐘後重試。預覽 `GET /api/position/weekly`（60 秒快取）。券商的 pnl 是**沒扣費用的價差損益**（2026-10-22 用預覽 API 實測：10/15 夜盤停損 −139 點×10＝−1,390，與 pnl 相同，費用 58 另列），夜盤的單記在下一個交易日。
  （備份的雲端副本：`BACKUP_MIRROR_DIR`，見 OPERATION.md〈備份的雲端副本〉；發現 66）
  ⑤ **結算隔天的夜盤報酬補值**（`daily_brief.night_fallback`，update.md 發現 65）：結算日白天訂閱的是舊合約，新合約在那個日盤沒有我們的 tick → 盤前紀錄的夜盤報酬是 null（`no_ticks`）。盤前摘要改用期交所 TX 日行情的官方收盤當分母（`taifex_month` 把 TXFK6 換成 202611），訊息標「換月後第一天：前一日收盤取自期交所日行情」。只給摘要顯示，**盤前紀錄（core/premarket_log）的定義與資料不變**。
- **期交所日資料自動更新**（`core/taifex_update.py`，update.md 發現 65）：只有正式盤後端跑；平日 15:10 以後在獨立子行程（`nice -n 10`）跑 `python -m core.oi_study fetch --only tx`（每天）與 `python -m core.vrp_study fetch`（每 7 天），成功日期記在 `data/taifex/update_state.json`，失敗 30 分鐘後再試、一天最多 3 次，`TAIFEX_UPDATE=false` 關閉。兩個下載工具的「已完整」改成看檔案是不是在那一期結束後才下載的（`oi_study.period_complete`）：以前月中抓的檔（例如 10/12 抓的 2026-10）月份結束後就永遠不補。
  三者都掛在 `main.py` 的 lifespan（`vol_watch_loop`、`reminder_loop`、`brief_loop`）。提醒之後怎麼做比較好**沒有驗證過**，訊息只列事實；頻率與判定在 update.md 發現 37。
- **換月**（`core/rollover.py`，update.md 發現 38）：worker 把近月（`TMFR1`）解析成實際合約後快取（`_contracts`）、後端只在啟動時訂閱、shioaji 1.5.3 的合約檔只在登入時下載，所以後端跨過結算日不重啟就會一直停在已到期的舊合約（沒報價、下單被拒）。做法：worker 在 `subscribe` 的回覆帶 `target_code`，`broker.resolved_codes` 記著（重連時清掉重填）；`rollover_loop` 每 30 秒檢查「訂閱的合約是否已過最後交易時間（結算日 13:30）」，是的話在 `/api/health` 帶 `restart_wanted=rollover`；watchdog（`run_live.sh`／`run_sim.sh` 的 `rollover` 態）看到就**正常關閉**（TERM，逾時才 -9，worker 才會登出）並重啟，是有計畫的重啟：不算短命、不退避，後端至少活 `ROLLOVER_MIN_UPTIME`（60 秒）、兩次之間隔 `ROLLOVER_MIN_GAP`（300 秒）。**什麼時候試**：R1 何時換月官方文件沒寫，只寫了合約檔更新時間（07:50、08:00、14:45、17:15），所以只在結算日 14:46、17:16、隔天 07:51、08:01 各試一次（試過的時間點與更早的作廢），四次後還是舊的就推播「換月失敗」、放棄；換成功推播一次。狀態存 `data/rollover_state_<mode>.json`。target_code 讀不到（拿到 `TMFR1`）就什麼都不做、只留一行警告。`ROLLOVER_RESTART=false` 關閉。**沒有實測過結算日當天的行為**，2026-10-21 要看 log 與通知確認。
- **每天換證重啟**（`core/relogin.py`，update.md 發現 80）：shioaji 登入 token 只有 24 小時（shioaji.log「Received 401, proactively disconnecting Solace session」恰好在登入後 24 小時 ± 35 秒），到期 SDK 斷線、不會自己重登，之後查詢回 Session error、報價停止，要等連線假死偵測在交易時段發現（每個交易日開盤後 4～6 分鐘沒報價、停損監控失效，而且到期時間一直黏在開盤附近）。`relogin_loop` 每 30 秒看一次：**下午 14:00～14:50** 只要 token 撐不到明天 13:50 就要求重啟（正常情況每天一次、含週末假日，token 永遠在 14:00 左右換新）；**早上 08:00～08:30** 只有會死在今天日盤裡（13:45 前到期）才重啟（補救：前一天下午有持倉被跳過、或手動重啟落在上午）。登入時間用 `session_watch.connected_at`（worker 連上＝剛登入）。空手＝`busy_reason`：部位快取不超過 15 分鐘且沒有部位、沒有未完成委託（`routes_order._trades_cache`）、沒有手動停損停利監控、沒有策略在跑；任何一項不成立或查不到就延後（log 一次），不向券商發查詢。要求用 `/api/health` 的 `restart_wanted=relogin`（換月優先），watchdog 與換月同一段處理，log「換證：後端要求重啟…」，系統健康面板分類成「換證」、不算異常。空檔過了還沒被重啟（沒用 watchdog 啟動）就收回要求，免得之後在盤中被重啟。不推播（有計畫的例行事）。`RELOGIN_RESTART=false` 關閉。測試 `tests/test_relogin.py`（含 10 天模擬：每天剛好一次、到期都在空檔）。
- **走勢圖**（`frontend/components/PriceChart.tsx`、`frontend/lib/chart.ts`、`GET /api/market/bars`，update.md 發現 42）：**只讀**。K 棒來自 `flow_1m`（TMF 真實成交的 1 分 K，後端沒開的分鐘是缺口）＋`FlowRecorder.current_row()`（進行中那一分鐘，還沒寫進資料庫）；端點 `async def`、DB 讀取丟 `asyncio.to_thread`，`since` 只回增量。前端用 `lightweight-charts` v5（動態 import，避免 SSR 碰 window）；時間軸一律 UTC，所以每個時間加 8 小時（`TZ_OFFSET`）才是台北時間；**不要用 `series.update()` 更新較舊的棒**（只能改最後一根，會丟 `Cannot update oldest data`）——整批 `setData`，並且只在使用者本來就看著最新那根時才 `scrollToRealTime()`。純邏輯（合併、換週期、均線、VWAP、場次水位、持倉停損線）在 `lib/chart.ts`，用 node 測（`tests/frontend/chart_check.js`）。價格色：漲紅跌綠（與報價列一致）。VWAP 是用 1 分 K 估的代表價加權，不是交易所的 `avg_price`。
- **順勢爆量訊號**（`core/signal_rules.py`、`core/signal_study.py`、`core/signal_shadow.py`、`api/routes_signals.py`，update.md 發現 43）：你的規則「成交量放大＋5 分鐘內漲跌 30～50 點 → 順勢」。**規則定義只有一份**（`signal_rules`：窗口合計、前 20 個時段同位置中位數當量基準、`detect` 只用到當下為止的資料、冷卻 30 分鐘、進場＝下一分鐘開盤、`outcome`），歷史檢定與影子模式共用，兩邊才不會各算各的。門檻與成本用「點數 ÷ 47,000」換成百分比（TXF 從 1 萬點漲到 4.7 萬點，固定點數在歷史上不可比）。**歷史檢定 0／9 過關**（日盤 1,611 天，毛報酬約 0、淨 ≈ −4 點），結果存 `data/signal_study_result.json`，**只跑一次**（再跑會印出已存的結果，要重跑必須 `--rerun` 並在 update.md 說明）。影子模式用 `flow_1m`（TMF，日盤＋夜盤）偵測，記到 `data/signals.db`（`UNIQUE(rule, ts)`，重啟重新偵測不會重複），每個訊號存之後 60 分鐘的 1 分 K（`path_json`），結果在讀取時才算（`outcomes_of`：資料沒涵蓋到的持有期不算、沒成交的分鐘沿用前一個收盤）；**通知與紀錄分開**（2026-12-16，使用者決定拿掉冷卻）：通知看「最近收完的那一分鐘」條件是否成立（還沒寫入就看前一根），成立就發、每分鐘一則，預設只看 50 點；紀錄仍照 30 分鐘冷卻，研究資料不受影響。**停損停利版**（發現 44，同一批事件、`signal_rules.bracket`、`signal_study bracket`，TP {30,50,80}×SL {20,30,50}×3 門檻＝27 個檢定，t ≥ 2.90，同樣只跑一次）：**0／27 過關**，勝率跟著停損停利比例走（TP30/SL50 62%、TP80/SL20 23%）而毛報酬都是 0——公平賭局裡停損停利只互換勝率與賺賠比、不改期望值（`tests/test_signal_rules.py` 有 4000 條路徑的性質測試）；保守假設：同一分鐘兩邊都碰到算停損先到、停損跳空用開盤價、停利不算跳空多賺的。量基準的陣列用 NaN 表示「那一分鐘沒有資料」，窗口內有 NaN 就不算（後端沒開著的時段不會被當成零成交）。純記錄、不下單，`tests/test_signal_shadow.py` 靜態檢查不 import 下單。 另見：（發現 88，`core/signal_clear_study.py`，`data/signal_clear_result.json`）：把訊號收緊到 5 分鐘 ≥ 100／150 點、量比 ≥ 3／5 並配小停利 {20,30}×停損 {30,50}，16 個檢定 **0 個過關、全部為負**（淨 −4.8 ～ −11.9 點）；高勝率只是停利／停損比例的結果；對照組（隨機方向）也賠 −4 ～ −14 點（極端波動的跳空越過停損，登記的保守假設），所以看「訊號 − 對照」才公平，差在雜訊內。只跑一次、離線專用。
- **手動停損確認**（`core/manual_monitor.py`）：觸發後送出平倉單**不立刻移除監看**，用委託狀態確認——全數成交才移除、沒成交才重送
  （冷卻 2s、選擇權限價逐次放寬、口數 = 監看剩餘口數與當下部位取小、結果不明先等 10s、最多 8 次）。
  動這段務必保留「先確認再重送」，否則會有重複平倉變成反向開倉的風險；測試在 `tests/test_manual_close.py`。
- **scalp `flow_source`**：0（預設）= 所有行情事件（舊算法）；1 = 只算 TMF 真實成交（`core/live_state.py` 的 `TradeDetector`）。
- **部位快取**（`api/routes_position.py`）：`_cache["positions"]`／`["pnl"]` 由 `positions_refresh_loop` 寫入（部位 5s、已實現損益 60s／策略執行中 300s，
  都走 worker；部位連續失敗會退避 5→10→20→40→60 秒）。**不要把 `list_profit_loss` 之類的帳務查詢調得更頻繁**——worker 單執行緒，查詢期間下單指令會排隊。
  `/api/position/meta` 的 `*_age_sec`（-1 = 從未取得）讓前端分辨「沒資料」與「沒持倉」。
- **破產機率驗證**（`core/ruin.py`、`api/routes_risk.py`；**前端〈風險〉面板 2026-11-24 已拿掉**，後端端點 `/api/risk/ruin` 與 CLI 還在、沒有人呼叫它；`/api/risk/size` 是口數提示在用的，不能動）：蒙地卡羅＋對稱公式＋Lundberg 上界＋bootstrap；不給勝率就用「無技巧基準勝率」＝停損÷(停利+停損)（20/60 → 75%）；
  `TradeLog.round_trips()` 把成交 FIFO 配對成來回，成交紀錄 ≥30 筆才允許用真實損益分布。純計算、不碰交易路徑。
  CLI：`python -m core.ruin --capital 51482 --tp 20 --sl 60 --win 0.65 --cost-pts 2`。
- **指標歷史**（市場指標視覺化的資料基礎）：`core/flow_store.py` 每分鐘彙總 TMF 真實成交（買／賣／不明 筆數與口數、成交價 OHLC）存 `flow_1m`，在報價進入點餵入（包 try/except、不影響派發），`RECORD_FLOW=false` 關閉；`core/indicator_history.py` 重建每日 Hurst／日 K 方向／IV 到 `indicator_daily`（date＝as-of，T 日盤前只能用 date<T 的列，回放別用到未來）、回補歷史（本機 ticks.db，或券商 `api.ticks()`——`date` 是**交易日**，夜盤＋日盤一次給；單日約 5～10 MB，流量計數有延遲所以上限用筆數估算）。CLI：`python -m core.indicator_history status|daily|flow-from-ticks|flow-fetch`。IV 歷史補不回來，只能每天累積。
- **市場指標回放與驗證**（`core/viz_replay.py`、`GET /api/market/replay`、前端〈市場指標回放〉）：Hurst 色相（連續漸變，中性帶內灰色）、IV 飽和度、外/內盤形狀；協調＝買賣力道方向與盤前預期方向（`want_direction`，與 scalp market_bias=2 同一套）一致。**買賣力道逐分鐘重現即時面板**（最近 100 筆＋60/40＋遲滯）、取各格結束時的狀態——不能拿整格的占比套 60/40（一格幾千筆，必貼近 50%）；預期報酬起點用訊號後第一筆成交價（避免買賣價差彈跳偏差）；每日指標只用 date<T 的最後一列。驗證＝同日內排列檢定＋CUSUM＋日級檢定，正向／負向對照與「不偷看未來」固定在 `tests/test_viz_replay.py`。**結論（37 天）：沒有顯著差異，不做即時版**（update.md 發現 14）。
- **硬門檻盤點與震盪量測**（`THRESHOLDS.md`、`core/threshold_study.py`）：只讀本機資料，量測各指標在硬門檻附近的切換／來回／遲滯可省多少；門檻與指標算式直接讀程式常數與策略自己的方法，不另抄。`python -m core.threshold_study`。
- **報價進入點的盤前試算隔離**（`core/quote_hub.py` 的 `PREOPEN_WINDOWS`）：08:30~08:45、14:50~15:00 的行情是試算價（三合約價差平均 189 點、最大 270 點），只讓畫面（WebSocket）看到，**不更新日高日低、不餵策略／K 棒／即時狀態／tick 落地**。靠**時段**隔離，不靠 `simtrade` 旗標——旗標若誤判，丟掉真實行情會讓策略變瞎子、停損失效；旗標（worker 已帶出）只用來記 log 核對。`FILTER_PREOPEN_QUOTES=false` 恢復舊行為。測試的報價時間常是 `time.time()`，所以 `tests/conftest.py` 預設關閉它，要測的測試自己打開。
- **逐 tick 策略只吃 TMF**（`strategies/base.py` 的 `quote_prefix`）：ma_cross／breakout／rsi／bollinger／momentum 設 `"TMF"`，價格序列、未實現損益、**停損停利檢查**都只看 TMF；scalp 與 K 棒策略維持 `None`（所有合約）。`TICK_STRATEGIES_TMF_ONLY=false` 恢復舊行為。新增逐 tick 策略時記得設 `quote_prefix`。
- **備份**（`core/backup.py`）：交易日 `BACKUP_TIME`（14:00）由 `daily_summary` 排程，用 SQLite 線上備份把 `market_state.db`／`trade_log.db` 存到
  `data/backup/日期/`（`BACKUP_DIR` 可改）；副本轉成單一獨立檔、驗證完整性、保留 `BACKUP_KEEP_DAYS` 天，只清日期命名的資料夾。手動：`python -m core.backup`。
- **tick 落地**（`core/tick_store.py`）：預設只存真實成交（約 23%）並帶 `total_volume`；`RECORD_QUOTE_UPDATES=true` 恢復全存。
  舊資料用 `python -m core.tick_store compact [--keep-days N] [--apply]` 瘦身（預設只預覽；VACUUM 要獨佔鎖，**先停服務**）。
  成交列另帶 12 個盤口欄位（`BOOK_COLS`：第一檔買賣價量、五檔總量、第一檔量變化、交易所累計內外盤、均價、現貨），是成交**之後**的盤口；`RECORD_BOOK=false` 關閉，舊資料庫自動補欄位、舊列為 NULL。
- 測試：`python -m pytest tests -q`（需 numpy、fastapi、httpx；用裝了 shioaji 的 Python 環境）。

> `broker.kbars()` 會佔住 worker（單執行緒）、下單指令排隊，所以只在盤前/盤後用；
> `POST /api/market/refresh` 有策略執行中時預設回 409（`?force=true` 才強制）。

### 中長期趨勢與參考進場訊號（發現 83、84）
- **趨勢 × 時段**（發現 89，`core/trend_session_study.py`、`data/trend_session_result.json`，離線、只跑一次）：先看三取二、再順勢做日盤，兩邊扣成本都是賠的（H1 −6.3 點 t −1.1、H2 −4.7 點）；過夜的順風在偏多時較大但沒過（+19.8 點 t 1.2）。描述：「偏多才留倉過夜」夏普 0.99、最大回落 −7,783 點（每晚留倉 0.80／−26,474），改善主要來自避開 2008；最差一晚 −3,527 點，1 口要約 35 萬權益。執行：13:40～13:45 進、隔天 08:45～09:00 出。趨勢日期用 s1＝前一日收盤（日盤）、s2＝前兩日收盤（過夜，收盤前就要決定）。
- **夜盤順風單**（發現 90，`core/night_carry.py`、`GET /api/market/night-carry`、`NightCarryCard.tsx`）：發現 89 的 S3 做成只記錄、不下單的前向紀錄。每個交易日 13:35 用「當天以前最後一個收盤日」的三取二決定今晚留不留倉（`trend_asof` 自己切日期，不用 trend_watch 的快取，避免晚建立時偷看當天收盤）；進場價＝`flow_1m` 13:30～13:45 最後一分鐘收盤（收盤後等 5 分鐘，最後一分鐘靠 `flush_stale` 補送）、出場價＝下一個日盤 08:45 那一分鐘的開盤（第一根日盤不是 08:45 就記缺價）；每晚都記價、決定只是標記；結算日不記。表 `carry_nights` 放在 `data/signals.db`（跟影子訊號一起備份）。只有正式盤寫入；留倉日 13:35 推播（`NIGHT_CARRY_NOTIFY=false` 關）；`NIGHT_CARRY=false` 全關。策略／風控／下單不得引用（`tests/test_night_carry.py`）。
- **高低點一覽**（發現 91，`core/key_levels.py`、`GET /api/market/levels`、`KeyLevelsTable.tsx`）：走勢圖下面的表格，目前時段／開盤 30 分鐘／前日／前夜／本週／上週／本月／上月／近 20、60、250 個交易日的高低，勾選的畫成圖上的長虛線（`lib/levels.ts` 的 `keyLevelLines`，同價合併）。已收完的交易日用期交所 TX 日行情（量最大的月份；**期交所把夜盤記在它之後的交易日，這裡改用夜盤開始那天分週分月**，近 N 日照交易日），其餘用微台 `flow_1m`＋進行中那一分鐘；期交所部分依最新檔 mtime 快取。只顯示；前日高低沒有方向預測力（發現 27 ②）；策略／風控／下單不得引用（`tests/test_key_levels.py`）。

- **後端恢復通知**（`core/outage_notice.py`，發現 86）：`data/heartbeat_<live|sim>.json`（時間戳＋`clean`）；啟動時 `check_recovery`、迴圈內 `GAP_NOTIFY_SEC`（10 分鐘）偵測睡眠／凍結；正常關閉 `mark_clean()`（main.py lifespan）。

- **中長期趨勢**（`core/trend_watch.py`、`GET /api/market/trend`、〈市場〉分頁 `TrendCard.tsx`）：TX 日盤收盤串接（`core/trend_study.build_series`），200 日線／120 日動能／55 日通道三取二，季線只顯示。期交所檔案變了才重算（背景執行緒）；翻轉才通知，狀態在 `data/trend_state.json`（只有正式盤寫）。`lh-crypto/lhcrypto/monitor/trend.py` 是同一套定義，改一邊要改另一邊。
  - **翻轉價** `flip_level`：三個指標各有「下一個收盤過了就投多」的門檻，三取二＝取中位數（不用試算價格）。**抱單風險試算**在前端（`frontend/lib/trend.ts` 的 `stopRisk`、權益取 `/api/position/margin` 快取），只算不擋單。
  - **中長期籌碼** `core/intel_reader.trend_chips`（`GET /api/intel/trend-chips`，10 分鐘快取）：外資淨部位＝大台＋小台/4＋微台/20（微台有資料後缺任一種的日子整天略過）；融資餘額 20／60 日變化並列加權指數。
  - **走勢圖與接近提醒**（發現 86）：`chart_series` 約 260 天（收盤、200 日線、季線，已換成實際點數）；`check_near` 5% 內通知、7% 外重新武裝、翻轉當天不另發；`near` 欄位與 `check_flip` 共用狀態檔（`_load_state`／`_save_state` 保留彼此的欄位）。**順勢改買選擇權**純前端（`OptionIdea`），走 `api.options.series／calc`、不經 `api.order`。
  - **檢驗**：`core/trend_combo_study.py`（發現 85，台指）、`lh-crypto` 研究 #3（加密），都只跑一次，結果檔在就拒絕重跑。
  - **價外限價進場＋停利 vs 市價進場**（發現 87，`core/limit_cycle_study.py`、`data/limit_cycle_result.json`，離線、策略／風控／下單不得引用）：TX 日線 OHLC＋三取二方向，每天掛價外限價（−d×σ）、成交後停利／停損（±σ）、翻向隔天開盤出，對照同樣停利停損的市價進場；日線看不出盤中先後所以成交與出場假設都偏保守（見 update.md）；**4 個檢定都沒有差異**（差 −3.5～−0.1 %/年、偵測力約 ±5～6）；描述上兩種做法都輸給「偏多期間直接持有」（+11.1%/年）。**合成價格的盤中步數要夠細**（20 步會讓限價單穿越時「跳過去」而系統性吃虧約 3%/年，是合成資料的假象）。
- **參考進場訊號**（`core/ref_rules.py` 規則、`ref_history.py` 歷史成績、`ref_signals.py` 引擎、`GET /api/signals/reference`）：開盤區間突破／VWAP 回歸／均線交叉，歷史上和隨機方向沒有差別。**`main.py` 沒有啟動引擎**；要啟用是 `loop.create_task(ref_signal_loop(market_state.store))` 並登記 `task_watch`，走勢圖標記還沒做。

---

## Shioaji 連線數上限的完整說明（孤兒 worker）

| **同一 person_id 連線數** | 最多 **5 條** | sim(8003)+live(8002) 同跑就佔 2 條；**重啟漏出孤兒 worker**：`run_live.sh` 的 cleanup() 只給 main.py 正常關閉 2 秒就 `kill -9`（凍結自動重啟也是 `kill -9`），強殺時 shioaji 子進程（worker）來不及登出，變成 PPID=1 的孤兒、**帶著券商連線一直活著、不會逾時**（2026-10-08 實測：最近 4 次停機漏 2 次，基準連線數因此是 3）；上限 5 條，滿了新 worker 就登不進去。`core/shioaji_worker.py` 的 `parent_alive()` 已修（worker 閒置時每秒檢查父進程，不在就先登出再結束；**需重啟後端才生效**，且這次重啟停掉的還是舊 worker，要檢查有沒有新孤兒）。檢查與清理見 OPERATION.md「孤兒 worker」。**唯讀歷史工具（`hurst_study fetch`、`indicator_history flow-fetch`）每次再佔 1 條**——它們登入前會先問後端（`core/broker_guard.py`），現有超過 3 條就不登入；後端顯示的連線數最多落後 2 分鐘（每 120 秒刷新）；自己另外開券商登入前，也先看 `/api/position/usage` 的 `connections`。 |
