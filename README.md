# TWStockRadar

台股即時戰情室 Dashboard — 小團隊自用（2-10 人）的台股即時戰情室，整合大盤指數、個股即時報價、三大法人籌碼、財報基本面與重大公告，並提供自選股監控、技術指標圖表與歷史回測。全面採用免費資料源，自架部署（Docker Compose），延遲可接受數秒到十餘秒。

## 功能特色

- 大盤指數與個股即時報價（輪詢，5-15 秒延遲）
- 每人專屬自選股監控清單
- 三大法人籌碼（外資 / 投信 / 自營商買賣）
- 重大公告（公開資訊觀測站 MOPS）
- 財報基本面（營收、EPS 等）
- 技術指標圖表（均線、KD、MACD 等）
- 歷史資料回測
- 潛力訊號雷達（尋寶用：規則引擎 + 選配 LLM 說明，金色訊號標示，僅供參考）

不在 v1 範圍：到價警報通知、毫秒級 tick 串流、對外多租戶服務。

## 架構

```
[MIS 輪詢器] --5-10s--> [Redis 最新報價快照] --WebSocket--> [前端 Dashboard]
[MIS 輪詢器] --1min bar--> [Postgres ohlcv_minute/daily]

[每日收盤批次工作 (APScheduler)]
  ├─ FinMind: 三大法人 / 融資融券 / 財報 --> Postgres
  └─ MOPS 爬蟲: 重大公告                --> Postgres

[FastAPI 後端] 讀 Redis(即時) + Postgres(歷史) --> REST/WebSocket
[前端] Streamlit/Dash（v1）或 React + lightweight-charts（後續視需求）
```

全部服務以 Docker Compose 打包（postgres + redis + fastapi + poller + frontend），部署在單一自架主機或 VPS 上。

## 技術棧

| 分類 | 選用 |
|---|---|
| 後端 | Python, FastAPI |
| 即時快取 | Redis |
| 資料庫 | PostgreSQL |
| 排程 | APScheduler |
| 前端 | Streamlit / Dash（v1） |
| 回測 | backtrader / vectorbt |
| 部署 | Docker Compose |

## 潛力訊號（尋寶雷達，僅供參考）

在既有的漲跌/成交量雷達上，額外疊加一層「系統認為值得關注」的訊號，用金色標示。**目的是提供參考線索，不是投資建議，準確度未經驗證，v1 階段先求有、不求準。**

### 分析方式（三選一或混合，建議走 C）

| 方式 | 做法 | 優點 | 缺點 |
|---|---|---|---|
| A. 純規則引擎 | 用技術指標/籌碼條件組合出加權分數（見下） | 免費、確定性高、容易解釋、無延遲 | 規則需要自己調，不會有「文字說明」 |
| B. 雲端 LLM API | 把個股價量/籌碼/新聞摘要丟給 Claude 或其他 API，請它給分數與理由 | 不用自己想規則，理由文字品質好 | 有 API 費用、有資料外流疑慮、分數穩定性較差（LLM 給的數字不一定可靠） |
| C. 本地 LLM（推薦） | 規則引擎先算分數做初篩，再用本地 LLM（如 Ollama 跑 Llama 3 / Qwen2.5 等中文友善小模型）對前 N 名候選產生一句話理由 | 分數穩定（規則算）+ 有解釋文字、零邊際成本、資料不出本機，符合自架精神 | 本地 LLM 品質不如雲端 API，需要主機有足夠記憶體跑模型 |

v1 建議：**規則引擎算分數，本地 LLM 只負責產生「為什麼」的一句話說明**，避免讓 LLM 直接決定分數（不可靠），但保留自然語言解釋的價值。之後若想要更準的判斷，才考慮換成雲端 API 或加強規則。

### 未串接 LLM 時的預設輸出（必須實作，不可留空）

LLM（本地或雲端）都是**選配**，不是必要條件。`.env` 中用 `LLM_PROVIDER=none|local|api` 控制，預設值為 `none`。無論哪種設定，`reason` 欄位都一定要有文字可顯示，不能因為沒接 LLM 就開天窗：

- `LLM_PROVIDER=none`（預設）：不呼叫任何 LLM，`reason` 改用規則引擎命中的條件自動組字，模板固定為「命中條件：{條件1}、{條件2}…」。例如規則引擎命中「法人連續 3 日買超」與「KD 黃金交叉」，`reason` 就輸出「命中條件：法人連續 3 日買超、KD 黃金交叉」
- `LLM_PROVIDER=local` 或 `api`：呼叫成功時用 LLM 產生的一句話說明覆蓋預設模板；呼叫失敗、逾時或回傳空值時，**自動退回上述預設模板**，不可讓前端顯示錯誤或空白
- `method` 欄位一併記錄實際產生方式（`rule` / `llm_local` / `llm_api`），方便日後檢視這則訊號的理由是模板產生還是 LLM 產生

### 規則引擎（初版評分項目，可再調整權重）

- 均線多頭排列 / 站上季線
- 三大法人連續 N 日買超
- 成交量放大（相對近 20 日均量）+ 價格突破近期區間
- KD / MACD 出現黃金交叉
- 綜合以上加權，輸出 0-100 分；分數 ≥ 門檻（如 75）標記為「金色訊號」

### 資料模型與 API

- 新增資料表 `signals`：`symbol, date, score, tier(關注/黃金), method(rule/llm_local/llm_api), reason(text, 一律有值，見下方預設輸出規則), generated_at`
- `GET /symbols/{code}/signal`：查單一個股的分數與理由
- `GET /signals?tier=gold`：取得當前所有金色訊號的股票清單，供雷達疊加使用
- 產生時機：跟三大法人籌碼一樣，收盤後批次跑一次即可，不需要盤中即時運算

### 雷達視覺規則

- 有金色訊號的個股，在原本的紅/綠圓點外**再加一圈金色外框**（不取代原本漲跌顏色，紅綠圓點 + 金色外框同時存在）
- 金色使用 amber 200 `#EF9F27`（深色模式用 amber 400 `#BA7517`），外框 `stroke-width: 2px`，可加緩慢的 `opacity` 脈動（0.6↔1，2s ease-in-out infinite）做提示，但不可用發光/模糊效果
- 圖例新增一行：「◎ 金色外框 = 系統判斷具潛力（僅供參考，非投資建議）」
- 表格與詳情頁需附上 `reason` 文字（若為規則引擎產生則列出命中條件；若為 LLM 產生則列出該句話說明），避免使用者誤以為是保證獲利的訊號

## UI 設計規格

主題：雷達戰情室（radar war room）。前端實作時請依下列規格產出，避免自行發明配色或版面。

> 2026-07 起視覺主題改為「戰車射控儀座艙」（fire-control console，偏真實）：
> 近黑橄欖底 + 磷光綠強調、方角面板加標題條與大寫雙語標籤、雷達加方位刻度環、
> 版面為三欄（中欄 K 線圖 + 重大公告）。紅漲綠跌色彩語意、等寬字體規範與
> 「無漸層/陰影/光暈」原則不變，實際色票以 `frontend/public/styles.css` 為準。

### 色彩語意（重要：紅漲綠跌，符合台股慣例，與歐美紅跌綠漲相反）

| 語意 | 用途 | 淺色模式 | 深色模式 |
|---|---|---|---|
| 上漲 / 買超 | 漲跌幅文字、徽章、雷達光點、籌碼長條 | 背景 `#FCEBEB` 文字 `#791F1F` 邊框 `#E24B4A` | 背景 `#791F1F` 文字 `#F7C1C1` 邊框 `#F09595` |
| 下跌 / 賣超 | 同上 | 背景 `#EAF3DE` 文字 `#27500A` 邊框 `#639922` | 背景 `#27500A` 文字 `#C0DD97` 邊框 `#97C459` |
| 雷達掃描色 | 掃描扇形、環圈、系統強調色 | 實心 `#1D9E75`，透明度 0.18（純色 + opacity，禁止漸層） | 同色，深色模式沿用 |
| 中性文字 / 卡片背景 | 標籤、卡片底色 | 走 CSS 變數 `var(--text-secondary)` / `var(--surface-1)`，不要寫死色碼 | 同左，變數自動切換 |

切換依據：`@media (prefers-color-scheme: dark)`，不要用 JS 判斷 body class。

### 版面結構（由上到下）

1. **Header**：左側 wordmark「TWStockRadar」（等寬字體）+ 圖示；右側盤中狀態燈（7px 圓點，脈動動畫 1.6s）+「盤中／收盤」文字 + 時間戳
2. **指標卡列**：`grid-template-columns: repeat(auto-fit, minmax(140px, 1fr))`，4 張卡：加權指數、成交量、外資買賣超、監控中檔數。卡片背景 `var(--surface-1)`、`border-radius: var(--radius)`、padding `1rem`；標籤 13px `var(--text-secondary)`；數值 24px / weight 500，一律用等寬字體（`var(--font-mono)`）
3. **雷達監控圖（視覺核心）**：260×260 SVG，圓心 (130,130)
   - 3 個同心圓，半徑 41 / 78 / 115，`stroke: var(--border)`
   - 十字座標軸線，同樣用 `var(--border)`
   - 掃描扇形：30 度扇形區塊，`fill:#1D9E75; fill-opacity:0.18`，用 CSS `@keyframes` 繞圓心 `transform-origin` 旋轉，週期 5 秒、`linear infinite`（純色旋轉，不可用 conic-gradient）
   - 光點（blip）：每檔自選股一個圓點
     - 角度：依股票在清單中的順序平均分布一圈
     - 圓心距離（半徑）：對應成交量，公式 `半徑 = 20 + (成交量/最大成交量) × (108-20)`
     - 顏色：依漲跌方向套用上表紅/綠
     - 大小：對應漲跌幅絕對值，公式 `半徑 = 4 + min(|漲跌幅|,4) × 2`
     - 需附 `<title>` 顯示代號/名稱/漲跌幅（無障礙 + hover 提示）
     - 若該股為「潛力訊號」：在同一圓點外加一圈金色描邊（`stroke:#EF9F27`，深色模式 `#BA7517`；`stroke-width:2`；不填色、不影響原本紅綠圓點），可選加 `opacity` 脈動 0.6↔1、2 秒循環
   - 圖下方圖例文字：「● 紅=上漲　● 綠=下跌　圓心距離=成交量　◎ 金框=潛力訊號（僅供參考）」
4. **自選股清單表格**：緊湊表格，`table-layout: fixed`；代號用等寬字體＋`var(--text-muted)`、名稱正常字重；股價/成交量等寬字體靠右對齊；漲跌幅文字顏色套用色彩語意表（不加背景色，純文字）
5. **下方雙欄（`grid-template-columns: minmax(0,1fr) minmax(0,1fr)`）**：
   - 左欄：法人籌碼流向，Chart.js 水平長條圖，正值（買超）紅色、負值（賣超）綠色，`indexAxis:'y'`、`barThickness:16`、`borderRadius:4`，不顯示預設 legend
   - 右欄：重大公告即時列表，每則用左側 2px 實色邊框（`border-left`, `border-radius:0`）標示，時間戳等寬字體 11px `var(--text-muted)`；欄位標題旁加一顆脈動紅點表示「即時更新中」

### 字體與其他規範

- 等寬字體（ticker 代號、價格、時間戳、百分比）一律使用 `var(--font-mono)`，非數字內容用預設無襯線字體
- 禁止漸層、陰影、光暈、模糊效果；掃描動畫只能靠純色 + 透明度 + CSS transform 旋轉達成
- 卡片、表格、長條圖顏色一律走上方色彩語意表，不要另外發明色碼
- 深色/淺色模式都必須測試：卡片背景與邊框走 CSS 變數，色彩語意表則走 `prefers-color-scheme` 對照組

## 資料來源

| 資料 | 來源 | 備註 |
|---|---|---|
| 個股即時報價（~5s） | `mis.twse.com.tw/stock/api/getStockInfo.jsp` | 非官方，限制約 3 req/5s，可用 `\|` 一次查多檔 |
| 大盤 / 上市櫃日資料 | openapi.twse.com.tw、tpex.org.tw/openapi | 官方 OpenAPI，僅前一日/當月資料 |
| 三大法人籌碼、融資融券、財報 | FinMind (finmindtrade.com) | 免費 300 req/hr，註冊 token 可到 600 req/hr |
| 重大公告 | TWSE/TPEx OpenAPI（t187ap04 當日重大訊息） | 官方 JSON，僅當日資料，需每日擷取累積；MOPS 舊 ajax 端點已於 2025 改版失效 |

> 免費資料源多為非官方端點，格式或限制可能無預警改變。資料收集層設計為可替換模組，未來可換接付費行情商（如富果 Fugle、永豐 Shioaji）。

## 快速開始

```bash
git clone <repo-url>
cd taiwan-stock-dashboard
cp .env.example .env   # 填入 FINMIND_TOKEN 等變數
docker compose up -d
```

需事先準備：

- 向 [FinMind](https://finmindtrade.com/) 註冊帳號取得 API token
- 一台自架主機或 VPS（建議至少 2 vCPU / 4GB 記憶體）並安裝 Docker
- 確認團隊自選股清單規模，用於評估輪詢頻率與負載

## 專案結構（建議）

```
twstockradar/
├── collector/       # MIS 輪詢器、FinMind/MOPS 批次工作
├── backend/         # FastAPI 服務（REST + WebSocket）
├── analysis/        # 潛力訊號規則引擎 + 選配本地/雲端 LLM 說明產生器
├── frontend/        # Streamlit/Dash dashboard
├── db/              # migration / schema
├── docker-compose.yml
└── .env.example
```

## 開發時程（約 8 週，可依人力調整）

| 階段 | 內容 | 時程 |
|---|---|---|
| Phase 0 | 環境建置、資料源驗證、FinMind token 申請 | 第 1 週 |
| Phase 1 | 資料收集層（MIS 輪詢、FinMind 批次、MOPS 擷取） | 第 2 週 |
| Phase 2 | 後端與資料庫（Postgres schema、Redis、FastAPI） | 第 3 週 |
| Phase 3 | 前端 Dashboard（自選股、即時報價、籌碼、公告） | 第 4-5 週 |
| Phase 4 | 技術指標圖表、歷史回測模組 | 第 6 週 |
| Phase 4.5 | 潛力訊號分析（規則引擎 + 選配本地 LLM 說明），雷達金色訊號疊加 | 第 7 週 |
| Phase 5 | 測試、上線、文件 | 第 8 週 |

## 里程碑

- **M1** 資料收集層連續運作 3 個交易日無中斷
- **M2** API 可查即時報價、歷史 K 線、籌碼與財報
- **M3** Dashboard 可管理自選股並顯示即時資料
- **M4** 圖表可疊加指標、回測模組可輸出績效曲線
- **M4.5** 潛力訊號可產生分數與理由，雷達上正確顯示金色外框
- **M5** 正式上線滿一週無需人工介入

## 已知風險

- 免費非官方 API 隨時可能改版或限流加嚴
- 資料延遲/正確性需在前端明確標示（如除權息調整）
- 開發人力有限時，優先完成 Phase 1-3 的 MVP，Phase 4 可彈性延後
- 潛力訊號準確度未經驗證，僅供參考；避免讓使用者誤解為投資建議或保證獲利，UI 上需明確標示

## 後續規劃

- 到價 / 量能警報通知
- 串接付費行情商 API 提升即時性
- 擴充回測策略庫，支援多策略比較
- 資料量成長後導入 TimescaleDB 或 DuckDB/Parquet
