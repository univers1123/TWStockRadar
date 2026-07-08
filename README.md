# TWStockRadar

**台股即時戰情室** — 小團隊自用（2-10 人）的台股監控 Dashboard，整合大盤指數、個股即時報價、K 線圖、三大法人籌碼、重大公告與潛力訊號雷達。全面採用免費資料源，Docker Compose 一鍵自架。

視覺主題為「戰車射控儀座艙」（fire-control console）：軍規機殼外框、磷光儀表配色、開機自檢動畫，偏真實、無光暈的平面質感。

![Dashboard](docs/screenshots/dashboard.png)

## 功能特色

- **即時報價**：大盤指數與自選股即時行情（TWSE MIS 輪詢 + WebSocket 推播，約 5-15 秒延遲），盤中/收盤狀態燈
- **K 線圖**：日 K / 週 K / 月 K 切換（面板按鈕或機殼 DAY/WK/MON 實體鍵），MA5/20/60 均線 + 成交量，紅漲綠跌台股慣例
- **自選股管理**：每人專屬清單（`?user=` 參數區隔），全市場 2,400+ 檔上市櫃股票查詢加入、一鍵移除
- **監控雷達**：自選股一眼掃視 — 顏色=漲跌、大小=漲跌幅、距圓心=成交量、金色外框=潛力訊號
- **熱門股**：上市成交量前 20（點擊即看 K 線，非自選股自動回補歷史資料）
- **三大法人籌碼**：外資/投信/自營商買賣超，水平長條圖
- **重大公告**：上市櫃當日重大訊息，盤中每 10 分鐘更新
- **潛力訊號**：收盤後規則引擎評分（均線多頭排列、法人連買、帶量突破、KD/MACD 金叉），≥75 分標金色訊號，選配本地/雲端 LLM 產生一句話理由
- **歷史回測**：MA 交叉策略回測 API，輸出績效曲線與最大回撤

### 開機自檢動畫

進入頁面播放約 2.5 秒的 POST 自檢畫面（點擊跳過，PWR 鍵重播）：

![Boot POST](docs/screenshots/boot.png)

### 日間模式

深淺色跟隨系統 `prefers-color-scheme`，淺色為「日間瞄具」淡橄欖紙面：

![Day sight](docs/screenshots/dashboard_light.png)

## 架構

```
[MIS 輪詢器] --5-10s--> [Redis 最新報價快照] --WebSocket--> [前端 Dashboard]
[MIS 輪詢器] --1min bar--> [Postgres ohlcv_minute]

[每日收盤批次 (APScheduler)]
  ├─ FinMind：日K / 三大法人 / 融資融券 / 財報 --> Postgres
  ├─ TWSE/TPEx OpenAPI：重大公告（盤中每 10 分鐘）--> Postgres
  └─ 潛力訊號規則引擎（+ 選配 LLM 理由）--> Postgres

[FastAPI 後端] 讀 Redis(即時) + Postgres(歷史) --> REST / WebSocket
[前端] nginx 靜態站（原生 JS + lightweight-charts + Chart.js）
```

五個服務以 Docker Compose 打包：`postgres` + `redis` + `backend` + `collector` + `frontend`。

## 技術棧

| 分類 | 選用 |
|---|---|
| 後端 | Python 3.12, FastAPI |
| 即時快取 / 推播 | Redis (pub/sub) |
| 資料庫 | PostgreSQL 16 |
| 排程 | APScheduler |
| 前端 | 原生 HTML/CSS/JS + lightweight-charts 4.x + Chart.js 4 |
| 指標 / 回測 | pandas |
| 部署 | Docker Compose |

## 快速開始

```bash
git clone https://github.com/univers1123/TWStockRadar.git
cd TWStockRadar
cp .env.example .env   # 可填入 FINMIND_TOKEN（選填，不填也能跑）
docker compose up -d
```

開啟 <http://localhost:8788>（port 可在 `.env` 的 `FRONTEND_PORT` 調整）。

首次啟動 collector 會自動回補自選股 120 天歷史日 K 與 30 天籌碼資料，約需 1-2 分鐘。

需事先準備：

- Docker + Docker Compose
- （選填）[FinMind](https://finmindtrade.com/) 免費帳號 token — 未填額度 300 req/hr，填了 600 req/hr
- （選填）本地 [Ollama](https://ollama.com/) 或 Anthropic API key，讓潛力訊號附 LLM 產生的理由（`.env` 的 `LLM_PROVIDER`）

## 專案結構

```
TWStockRadar/
├── collector/       # MIS 輪詢器、FinMind/公告批次、排程
├── backend/         # FastAPI 服務（REST + WebSocket）
├── analysis/        # 技術指標、潛力訊號規則引擎、LLM 理由、回測
├── common/          # 共用設定 / DB / FinMind 客戶端
├── frontend/        # nginx + 靜態 dashboard
├── db/              # schema（容器初次啟動自動建表）
├── docker-compose.yml
└── .env.example
```

## 主要 API

| 端點 | 說明 |
|---|---|
| `GET /api/market` | 大盤指數、盤中狀態、最近交易日成交值 |
| `GET /api/quotes?user=` | 自選股即時報價（含潛力訊號） |
| `WS /ws/quotes` | 即時報價推播 |
| `GET /api/symbols/{code}/indicators?freq=daily\|weekly\|monthly` | K 線 + 均線/KD/MACD |
| `GET /api/hot` | 上市成交量前 20 |
| `GET /api/stocks/search?q=` | 全市場股票查詢 |
| `POST/DELETE /api/watchlist/{user}/{symbol}` | 自選股增刪 |
| `GET /api/signals?tier=gold` | 金色潛力訊號清單 |
| `GET /api/backtest?symbol=&short=&long=` | MA 交叉回測 |

## 潛力訊號（僅供參考）

收盤後批次對自選股跑規則引擎，加權評分 0-100：

- 均線多頭排列（+20）/ 站上季線（+10）
- 三大法人連續 3 日買超（+25）
- 帶量突破近期區間（+25）/ 成交量放大（+10）
- KD 黃金交叉（+10）/ MACD 黃金交叉（+10）

分數 ≥75 標記**金色訊號**（雷達光點加金框）。`reason` 欄位一律有值：預設用命中條件組字（「命中條件：法人連續 3 日買超、KD 黃金交叉」），`LLM_PROVIDER=local/api` 時改由 LLM 產生一句話說明，失敗自動退回模板。

> **免責聲明**：潛力訊號為規則引擎自動產生，準確度未經驗證，僅供參考線索，不構成投資建議，不保證獲利。

## 資料來源

| 資料 | 來源 | 備註 |
|---|---|---|
| 個股即時報價（~5s） | `mis.twse.com.tw` | 非官方，限制約 3 req/5s，單一請求可查多檔 |
| 大盤成交值、熱門股 | openapi.twse.com.tw（FMTQIK / MI_INDEX20） | 官方 OpenAPI |
| 日 K、三大法人、融資融券、財報 | [FinMind](https://finmindtrade.com/) | 免費 300 req/hr，token 600 req/hr |
| 重大公告 | TWSE/TPEx OpenAPI（t187ap04） | 官方 JSON；MOPS 舊 ajax 端點 2025 改版後已失效 |

> 免費資料源格式或限制可能無預警改變。資料收集層為可替換模組，未來可換接付費行情商（富果 Fugle、永豐 Shioaji）。

## 已知限制

- 即時報價延遲數秒到十餘秒，非毫秒級 tick
- 熱門股與法人籌碼為最近交易日資料（收盤後更新）
- 潛力訊號準確度未驗證；除權息未調整
- v1 不含：到價警報通知、對外多租戶服務

## 後續規劃

- 回測 UI（API 已就緒）
- 到價 / 量能警報通知
- 雷達判斷基準強化（角度固定方位、距離改異常程度）
- 資料量成長後導入 TimescaleDB
