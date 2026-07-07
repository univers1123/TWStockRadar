-- TWStockRadar schema
-- 由 postgres 容器初次啟動時自動執行（docker-entrypoint-initdb.d）

CREATE TABLE IF NOT EXISTS stocks (
    symbol      TEXT PRIMARY KEY,          -- 如 2330
    name        TEXT NOT NULL DEFAULT '',
    market      TEXT NOT NULL DEFAULT 'tse' -- tse=上市 / otc=上櫃
);

-- 每人專屬自選股（v1 以名稱字串識別使用者，不做帳號系統）
CREATE TABLE IF NOT EXISTS watchlists (
    user_name   TEXT NOT NULL,
    symbol      TEXT NOT NULL,
    market      TEXT NOT NULL DEFAULT 'tse',
    added_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_name, symbol)
);

CREATE TABLE IF NOT EXISTS ohlcv_minute (
    symbol      TEXT NOT NULL,
    ts          TIMESTAMPTZ NOT NULL,
    open        NUMERIC(12,2),
    high        NUMERIC(12,2),
    low         NUMERIC(12,2),
    close       NUMERIC(12,2),
    volume      BIGINT,
    PRIMARY KEY (symbol, ts)
);

CREATE TABLE IF NOT EXISTS ohlcv_daily (
    symbol      TEXT NOT NULL,
    date        DATE NOT NULL,
    open        NUMERIC(12,2),
    high        NUMERIC(12,2),
    low         NUMERIC(12,2),
    close       NUMERIC(12,2),
    volume      BIGINT,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX IF NOT EXISTS idx_ohlcv_daily_date ON ohlcv_daily (date);

-- 三大法人買賣超（股數，正=買超 負=賣超）
CREATE TABLE IF NOT EXISTS institutional_flows (
    symbol          TEXT NOT NULL,
    date            DATE NOT NULL,
    foreign_net     BIGINT NOT NULL DEFAULT 0,
    trust_net       BIGINT NOT NULL DEFAULT 0,
    dealer_net      BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX IF NOT EXISTS idx_inst_date ON institutional_flows (date);

-- 融資融券
CREATE TABLE IF NOT EXISTS margin_balances (
    symbol          TEXT NOT NULL,
    date            DATE NOT NULL,
    margin_balance  BIGINT,   -- 融資餘額（張）
    short_balance   BIGINT,   -- 融券餘額（張）
    PRIMARY KEY (symbol, date)
);

-- 財報基本面（月營收 / 季 EPS 混存，以 kind 區分）
CREATE TABLE IF NOT EXISTS financials (
    symbol      TEXT NOT NULL,
    date        DATE NOT NULL,
    kind        TEXT NOT NULL,      -- revenue_month / eps_quarter
    value       NUMERIC(20,4),
    PRIMARY KEY (symbol, date, kind)
);

-- 重大公告（MOPS）
CREATE TABLE IF NOT EXISTS announcements (
    id          BIGSERIAL PRIMARY KEY,
    symbol      TEXT NOT NULL DEFAULT '',
    company     TEXT NOT NULL DEFAULT '',
    ann_date    DATE NOT NULL,
    ann_time    TEXT NOT NULL DEFAULT '',
    subject     TEXT NOT NULL,
    fetched_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (symbol, ann_date, ann_time, subject)
);
CREATE INDEX IF NOT EXISTS idx_ann_date ON announcements (ann_date DESC);

-- 潛力訊號（收盤批次產生；reason 一律有值，不可為空）
CREATE TABLE IF NOT EXISTS signals (
    symbol       TEXT NOT NULL,
    date         DATE NOT NULL,
    score        INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
    tier         TEXT NOT NULL,     -- watch(關注) / gold(黃金)
    method       TEXT NOT NULL,     -- rule / llm_local / llm_api
    reason       TEXT NOT NULL CHECK (reason <> ''),
    generated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, date)
);
CREATE INDEX IF NOT EXISTS idx_signals_date_tier ON signals (date, tier);
