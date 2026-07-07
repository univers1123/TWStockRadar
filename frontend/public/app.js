/* TWStockRadar dashboard（射控儀座艙版）
   即時報價走 WebSocket 推播；K 線 / 熱門股 / 籌碼 / 公告走 REST。 */
(() => {
  const USER = new URLSearchParams(location.search).get("user") || "default";
  const state = {
    quotes: new Map(),   // symbol -> quote（含 signal）
    order: [],           // 雷達/表格顯示順序（依自選清單）
    names: new Map(),    // symbol -> 名稱（來自 quotes / hot / search）
    selected: null,      // 目前 K 線圖股票
    freq: "daily",       // K 線週期 daily / weekly / monthly
    marketOpen: false,
  };
  const FREQ_LABEL = { daily: "日K", weekly: "週K", monthly: "月K" };
  let instChart = null;
  let kChart = null;

  const $ = (id) => document.getElementById(id);
  const fmt = (n, digits = 2) =>
    n == null ? "—" : Number(n).toLocaleString("zh-Hant", {
      minimumFractionDigits: digits, maximumFractionDigits: digits,
    });
  const cssVar = (name) =>
    getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));

  async function getJSON(url) {
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(`${url} -> ${resp.status}`);
    return resp.json();
  }

  /* ---------- Header 狀態 ---------- */
  function renderStatus(open, lastUpdate) {
    state.marketOpen = open;
    // 盤中 = 紅色脈動 LED（資料流入中），收盤 = 熄滅
    $("status-dot").className = "led " + (open ? "hot" : "off");
    $("status-text").textContent = open ? "盤中" : "收盤";
    if (lastUpdate) {
      const d = new Date(lastUpdate);
      $("status-time").textContent =
        d.toLocaleTimeString("zh-Hant", { hour12: false }) + " UTC+8";
    }
  }

  function setLinkLed(connected) {
    $("led-link").className = "led " + (connected ? "on" : "off");
  }

  /* ---------- 指標卡 ---------- */
  function renderMarket(m) {
    if (m.tse_index) {
      $("metric-index").textContent = fmt(m.tse_index.price);
      const chg = m.tse_index.change ?? 0;
      const el = $("metric-index-chg");
      el.textContent = `${chg >= 0 ? "+" : ""}${fmt(chg)} (${fmt(m.tse_index.change_pct)}%)`;
      el.className = "card-sub mono " + (chg > 0 ? "up" : chg < 0 ? "down" : "");
    }
    // 盤中用 MIS 指數頻道累計成交金額；收盤後為 0，退用官方最近交易日成交值
    const misVol = m.tse_index ? m.tse_index.volume : 0;
    if (misVol) {
      $("metric-volume").textContent = fmt(misVol, 0);
      $("metric-volume-unit").textContent = "億元（盤中累計）";
    } else if (m.daily_summary) {
      $("metric-volume").textContent = fmt(m.daily_summary.trade_value_yi, 0);
      $("metric-volume-unit").textContent = `億元（${m.daily_summary.date}）`;
    }
    renderStatus(m.status === "open", m.last_update);
  }

  /* ---------- 雷達 ---------- */
  const SVG_NS = "http://www.w3.org/2000/svg";

  function buildReticle() {
    // 外環刻度：每 15 度一格，主刻度（每 90 度）較長 — 瞄準具方位環
    const ticks = $("radar-ticks");
    for (let deg = 0; deg < 360; deg += 15) {
      const rad = (deg * Math.PI) / 180;
      const major = deg % 90 === 0;
      const r1 = major ? 107 : 110;
      const line = document.createElementNS(SVG_NS, "line");
      line.setAttribute("x1", 130 + r1 * Math.cos(rad));
      line.setAttribute("y1", 130 + r1 * Math.sin(rad));
      line.setAttribute("x2", 130 + 115 * Math.cos(rad));
      line.setAttribute("y2", 130 + 115 * Math.sin(rad));
      ticks.appendChild(line);
    }
    // 十字軸 stadia 短刻度（內外環半徑處）
    const stadia = $("radar-stadia");
    for (const r of [41, 78]) {
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const line = document.createElementNS(SVG_NS, "line");
        const cx = 130 + r * dx, cy = 130 + r * dy;
        line.setAttribute("x1", cx - (dy !== 0 ? 4 : 0));
        line.setAttribute("y1", cy - (dx !== 0 ? 4 : 0));
        line.setAttribute("x2", cx + (dy !== 0 ? 4 : 0));
        line.setAttribute("y2", cy + (dx !== 0 ? 4 : 0));
        stadia.appendChild(line);
      }
    }
  }

  function renderRadar() {
    const g = $("radar-blips");
    g.replaceChildren();
    const list = state.order.map((s) => state.quotes.get(s)).filter(Boolean);
    if (!list.length) return;
    const maxVol = Math.max(...list.map((q) => q.volume || 0), 1);

    list.forEach((q, i) => {
      const angle = (2 * Math.PI * i) / list.length - Math.PI / 2;
      const dist = 20 + ((q.volume || 0) / maxVol) * (108 - 20);
      const cx = 130 + dist * Math.cos(angle);
      const cy = 130 + dist * Math.sin(angle);
      const r = 4 + Math.min(Math.abs(q.change_pct || 0), 4) * 2;
      const up = (q.change ?? 0) >= 0;

      const blip = document.createElementNS(SVG_NS, "circle");
      blip.setAttribute("cx", cx);
      blip.setAttribute("cy", cy);
      blip.setAttribute("r", r);
      blip.setAttribute("fill", up ? cssVar("--up-border") : cssVar("--down-border"));
      blip.addEventListener("click", () => selectStock(q.symbol, q.name));
      const title = document.createElementNS(SVG_NS, "title");
      title.textContent = `${q.symbol} ${q.name || ""} ${q.change_pct >= 0 ? "+" : ""}${fmt(q.change_pct)}%`;
      blip.appendChild(title);
      g.appendChild(blip);

      if (q.signal && q.signal.tier === "gold") {
        const ring = document.createElementNS(SVG_NS, "circle");
        ring.setAttribute("cx", cx);
        ring.setAttribute("cy", cy);
        ring.setAttribute("r", r + 3);
        ring.setAttribute("fill", "none");
        ring.setAttribute("stroke", cssVar("--gold"));
        ring.setAttribute("stroke-width", "2");
        ring.setAttribute("class", "blip-gold");
        g.appendChild(ring);
      }
    });
  }

  /* ---------- 自選股表格 ---------- */
  function renderTable() {
    const tbody = $("watchlist-body");
    tbody.replaceChildren();
    for (const sym of state.order) {
      const q = state.quotes.get(sym) || { symbol: sym, name: state.names.get(sym) || "" };
      const tr = document.createElement("tr");
      if (sym === state.selected) tr.className = "selected";
      const up = (q.change ?? 0) > 0;
      const down = (q.change ?? 0) < 0;
      const cls = up ? "up" : down ? "down" : "";
      const gold = q.signal && q.signal.tier === "gold"
        ? `<span class="signal-badge" title="${esc(q.signal.reason)}（score ${q.signal.score}，僅供參考）">◎</span>`
        : "";
      // 表格空間有限，股價不加千分位避免截斷
      const price = q.price == null ? "—" : Number(q.price).toFixed(2);
      tr.innerHTML =
        `<td class="ticker">${esc(q.symbol)}</td>` +
        `<td>${gold}${esc(q.name || "")}</td>` +
        `<td class="num">${price}</td>` +
        `<td class="num ${cls}">${q.change_pct != null ? (q.change_pct >= 0 ? "+" : "") + Number(q.change_pct).toFixed(2) : "—"}</td>` +
        `<td><button class="remove-btn" title="移除自選" data-sym="${esc(q.symbol)}">✕</button></td>`;
      tr.addEventListener("click", (ev) => {
        if (ev.target.closest(".remove-btn")) return;
        selectStock(q.symbol, q.name);
      });
      tbody.appendChild(tr);
    }
    tbody.querySelectorAll(".remove-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await fetch(`/api/watchlist/${encodeURIComponent(USER)}/${encodeURIComponent(btn.dataset.sym)}`,
                    { method: "DELETE" });
        await loadQuotes();
      });
    });
    $("metric-count").textContent = state.order.length;
  }

  /* ---------- 查詢加入 ---------- */
  function setupSearch() {
    const input = $("search-input");
    const box = $("search-results");
    let timer = null;

    input.addEventListener("input", () => {
      clearTimeout(timer);
      const q = input.value.trim();
      if (!q) { box.hidden = true; return; }
      timer = setTimeout(async () => {
        try {
          const data = await getJSON(`/api/stocks/search?q=${encodeURIComponent(q)}`);
          box.replaceChildren();
          if (!data.results.length) {
            box.innerHTML = '<li class="empty">查無符合的股票</li>';
          }
          for (const r of data.results) {
            const li = document.createElement("li");
            li.innerHTML =
              `<span class="code">${esc(r.symbol)}</span><span>${esc(r.name)}</span>` +
              `<span class="mkt">${r.market === "otc" ? "上櫃" : "上市"}</span>` +
              `<button class="add-btn">＋ 加入</button>`;
            li.querySelector(".add-btn").addEventListener("click", async (ev) => {
              ev.stopPropagation();
              await fetch(`/api/watchlist/${encodeURIComponent(USER)}/${encodeURIComponent(r.symbol)}?market=${r.market}`,
                          { method: "POST" });
              state.names.set(r.symbol, r.name);
              box.hidden = true;
              input.value = "";
              await loadQuotes();
              selectStock(r.symbol, r.name);
            });
            li.addEventListener("click", () => {
              box.hidden = true;
              selectStock(r.symbol, r.name);
            });
            box.appendChild(li);
          }
          box.hidden = false;
        } catch (e) { console.warn("查詢失敗", e); }
      }, 300);
    });
    document.addEventListener("click", (ev) => {
      if (!ev.target.closest(".search-box")) box.hidden = true;
    });
  }

  /* ---------- K 線圖 ---------- */
  function setFreq(freq) {
    if (!FREQ_LABEL[freq]) return;
    state.freq = freq;
    document.querySelectorAll("[data-freq]").forEach((btn) => {
      btn.classList.toggle("on", btn.dataset.freq === freq);
    });
    if (state.selected) selectStock(state.selected);
  }

  async function selectStock(symbol, name) {
    if (name) state.names.set(symbol, name);
    state.selected = symbol;
    renderTable();
    $("chart-title").textContent =
      `${symbol} ${state.names.get(symbol) || ""} ${FREQ_LABEL[state.freq]}`;
    $("chart-quote").textContent = "載入中…";
    $("chart-quote").className = "chart-quote mono";
    $("chart-signal").hidden = true;
    try {
      // 非自選股第一次載入、或首次切週/月 K 會觸發後端向 FinMind 回補，可能需要數秒
      const data = await getJSON(
        `/api/symbols/${encodeURIComponent(symbol)}/indicators?limit=120&freq=${state.freq}`);
      renderKChart(data.bars);
      const last = data.bars[data.bars.length - 1];
      const prev = data.bars[data.bars.length - 2];
      if (last && prev) {
        const chg = last.close - prev.close;
        const pct = prev.close ? (chg / prev.close) * 100 : 0;
        const el = $("chart-quote");
        el.textContent = `收 ${fmt(last.close)}　${chg >= 0 ? "+" : ""}${fmt(chg)} (${fmt(pct)}%)　${last.date}`;
        el.className = "chart-quote mono " + (chg > 0 ? "up" : chg < 0 ? "down" : "");
      }
      const q = state.quotes.get(symbol);
      if (q && q.signal) {
        $("chart-signal").textContent =
          `◎ 潛力訊號 score ${q.signal.score}｜${q.signal.reason}（僅供參考，非投資建議）`;
        $("chart-signal").hidden = false;
      }
    } catch (e) {
      $("chart-quote").textContent = "載入失敗（此股票可能無歷史資料）";
      console.warn("K線載入失敗", e);
    }
  }

  function renderKChart(bars) {
    const el = $("kchart");
    if (kChart) { kChart.remove(); kChart = null; }
    el.replaceChildren();

    kChart = LightweightCharts.createChart(el, {
      autoSize: true,
      layout: {
        background: { type: "solid", color: "transparent" },
        textColor: cssVar("--text-secondary"),
        fontFamily: cssVar("--font-mono"),
      },
      grid: {
        vertLines: { color: cssVar("--border") },
        horzLines: { color: cssVar("--border") },
      },
      rightPriceScale: { borderColor: cssVar("--border") },
      timeScale: { borderColor: cssVar("--border") },
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
    });

    const up = cssVar("--up-border");
    const down = cssVar("--down-border");
    // 紅漲綠跌（台股慣例）
    const candles = kChart.addCandlestickSeries({
      upColor: up, downColor: down,
      borderUpColor: up, borderDownColor: down,
      wickUpColor: up, wickDownColor: down,
    });
    candles.setData(bars.map((b) => ({
      time: b.date, open: b.open, high: b.high, low: b.low, close: b.close,
    })));

    const volume = kChart.addHistogramSeries({
      priceScaleId: "vol",
      priceFormat: { type: "volume" },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    kChart.priceScale("vol").applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
      visible: false,
    });
    volume.setData(bars.map((b, i) => ({
      time: b.date,
      value: b.volume,
      color: (i > 0 && b.close < bars[i - 1].close) ? down : up,
    })));

    const maDefs = [
      ["ma5", cssVar("--gold-line")],
      ["ma20", cssVar("--radar-scan")],
      ["ma60", cssVar("--text-muted")],
    ];
    for (const [key, color] of maDefs) {
      const line = kChart.addLineSeries({
        color, lineWidth: 1,
        lastValueVisible: false, priceLineVisible: false,
        crosshairMarkerVisible: false,
      });
      line.setData(bars.filter((b) => b[key] != null)
        .map((b) => ({ time: b.date, value: b[key] })));
    }
    kChart.timeScale().fitContent();
  }

  /* ---------- 熱門股 ---------- */
  async function loadHot() {
    try {
      const data = await getJSON("/api/hot");
      const ul = $("hot-list");
      ul.replaceChildren();
      if (!data.stocks.length) {
        ul.innerHTML = '<li class="empty-hint" style="border:none;cursor:default">暫無資料</li>';
        return;
      }
      for (const s of data.stocks) {
        state.names.set(s.symbol, s.name);
        const li = document.createElement("li");
        const cls = s.change > 0 ? "up" : s.change < 0 ? "down" : "";
        li.innerHTML =
          `<span class="rank">${s.rank}</span>` +
          `<span class="code">${esc(s.symbol)}</span>` +
          `<span class="name">${esc(s.name)}</span>` +
          `<span class="chg ${cls}">${s.change_pct >= 0 ? "+" : ""}${fmt(s.change_pct)}%</span>` +
          `<span class="vol">${fmt(s.volume, 0)}張</span>`;
        li.addEventListener("click", () => selectStock(s.symbol, s.name));
        ul.appendChild(li);
      }
    } catch (e) { console.warn("熱門股載入失敗", e); }
  }

  /* ---------- 法人籌碼長條圖 ---------- */
  function renderInstChart(flows) {
    const labels = flows.map((f) => `${f.symbol} ${f.name || ""}`.trim());
    // 買賣超以「張」顯示（來源為股數）
    const values = flows.map((f) =>
      Math.round((f.foreign_net + f.trust_net + f.dealer_net) / 1000));
    const colors = values.map((v) =>
      v >= 0 ? cssVar("--up-border") : cssVar("--down-border"));

    if (instChart) instChart.destroy();
    instChart = new Chart($("inst-chart"), {
      type: "bar",
      data: {
        labels,
        datasets: [{
          data: values,
          backgroundColor: colors,
          barThickness: 16,
          borderRadius: 4,
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { color: cssVar("--border") }, ticks: { color: cssVar("--text-secondary") } },
          y: { grid: { display: false }, ticks: { color: cssVar("--text-secondary") } },
        },
      },
    });

    // 外資買賣超指標卡（張）
    const foreignTotal = Math.round(
      flows.reduce((acc, f) => acc + f.foreign_net, 0) / 1000);
    const el = $("metric-foreign");
    el.textContent = (foreignTotal > 0 ? "+" : "") + fmt(foreignTotal, 0);
  }

  /* ---------- 重大公告 ---------- */
  function renderAnnouncements(items) {
    const ul = $("announcement-list");
    ul.replaceChildren();
    if (!items.length) {
      ul.innerHTML = '<li class="empty-hint" style="border:none">尚無公告資料（等收盤批次或盤中更新）</li>';
      return;
    }
    for (const a of items) {
      const li = document.createElement("li");
      li.innerHTML =
        `<span class="ann-time">${esc(a.ann_date)} ${esc(a.ann_time)}</span>` +
        `<span class="mono" style="color:var(--text-muted)">${esc(a.symbol)}</span> ${esc(a.company)}` +
        `<span class="ann-subject">${esc(a.subject)}</span>`;
      ul.appendChild(li);
    }
  }

  /* ---------- 資料載入 ---------- */
  async function loadQuotes() {
    const data = await getJSON(`/api/quotes?user=${encodeURIComponent(USER)}`);
    const listed = await getJSON(`/api/watchlist/${encodeURIComponent(USER)}`);
    // 順序以自選清單為準；剛加入還沒報價的也要出現在表格
    state.order = listed.symbols.map((w) => w.symbol);
    for (const q of data.quotes) {
      state.quotes.set(q.symbol, q);
      if (q.name) state.names.set(q.symbol, q.name);
    }
    renderRadar();
    renderTable();
    if (!state.selected && state.order.length) {
      selectStock(state.order[0]);
    }
  }

  async function loadSlow() {
    try {
      const [inst, ann] = await Promise.all([
        getJSON(`/api/institutional/latest?user=${encodeURIComponent(USER)}`),
        getJSON("/api/announcements?limit=30"),
      ]);
      renderInstChart(inst.flows);
      renderAnnouncements(ann.announcements);
    } catch (e) {
      console.warn("慢速資料載入失敗", e);
    }
  }

  async function loadMarket() {
    try {
      renderMarket(await getJSON("/api/market"));
    } catch (e) {
      console.warn("大盤資料載入失敗", e);
    }
  }

  /* ---------- WebSocket ---------- */
  function connectWS() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/quotes`);
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type !== "quotes") return;
        for (const q of msg.quotes) {
          const prev = state.quotes.get(q.symbol);
          // 推播不含訊號欄位，保留輪詢取得的 signal
          if (prev && prev.signal) q.signal = prev.signal;
          state.quotes.set(q.symbol, q);
          if (q.name) state.names.set(q.symbol, q.name);
        }
        renderStatus(msg.market_open, new Date().toISOString());
        renderRadar();
        renderTable();
      } catch { /* 忽略非 JSON 訊息 */ }
    };
    ws.onopen = () => {
      setLinkLed(true);
      // 心跳維持連線
      const timer = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send("ping");
        else clearInterval(timer);
      }, 30000);
    };
    ws.onclose = () => {
      setLinkLed(false);
      setTimeout(connectWS, 5000);
    };
  }

  /* ---------- 開機自檢動畫 ---------- */
  const BOOT_LINES = [
    "TWSR-2000 FIRE-CONTROL CONSOLE",
    "(C) TWSTOCKRADAR SYSTEMS   VER 3.0.1",
    "",
    "POWER-ON SELF TEST",
    "  CPU ..................... OK",
    "  MEM 64MB ................ OK",
    "  DISPLAY 1560x900 ........ OK",
    "  LINK: TWSE MIS .......... OK",
    "  LINK: TWSE/TPEX OPENAPI . OK",
    "  LINK: FINMIND ........... OK",
    "  FCS SIGNAL MODULE ....... OK",
    "",
    "ALL SYSTEMS NOMINAL",
    "LOADING TACTICAL DISPLAY...",
  ];
  let bootTimer = null;

  function runBoot() {
    const screenEl = $("boot-screen");
    const textEl = $("boot-text");
    clearTimeout(bootTimer);
    screenEl.classList.remove("hide", "gone");
    textEl.innerHTML = '<span class="cursor"></span>';
    let i = 0;
    const step = () => {
      if (i < BOOT_LINES.length) {
        textEl.innerHTML =
          BOOT_LINES.slice(0, ++i).map(esc).join("\n") + '\n<span class="cursor"></span>';
        bootTimer = setTimeout(step, i <= 3 ? 220 : 130);
      } else {
        bootTimer = setTimeout(finishBoot, 450);
      }
    };
    bootTimer = setTimeout(step, 250);
  }

  function finishBoot() {
    clearTimeout(bootTimer);
    const screenEl = $("boot-screen");
    screenEl.classList.add("hide");
    setTimeout(() => screenEl.classList.add("gone"), 500);
  }

  $("boot-screen").addEventListener("click", finishBoot); // 點擊跳過
  $("btn-pwr").addEventListener("click", runBoot);        // PWR 鍵重播

  /* ---------- 啟動 ---------- */
  document.querySelectorAll("[data-freq]").forEach((btn) => {
    btn.addEventListener("click", () => setFreq(btn.dataset.freq));
  });
  runBoot();
  buildReticle();
  setupSearch();
  loadMarket();
  loadQuotes().catch((e) => console.warn("報價載入失敗", e));
  loadHot();
  loadSlow();
  connectWS();
  setInterval(loadMarket, 30000);
  setInterval(loadQuotes, 60000);   // 補訊號欄位與名稱（WS 只推報價）
  setInterval(loadHot, 600000);
  setInterval(loadSlow, 300000);
})();
