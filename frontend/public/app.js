/* TWStockRadar dashboard
   即時報價走 WebSocket 推播，其餘資料（籌碼、公告、訊號）定時輪詢。 */
(() => {
  const USER = new URLSearchParams(location.search).get("user") || "default";
  const state = {
    quotes: new Map(),   // symbol -> quote（含 signal）
    order: [],           // 雷達/表格顯示順序（依自選清單）
    marketOpen: false,
  };
  let instChart = null;

  const $ = (id) => document.getElementById(id);
  const fmt = (n, digits = 2) =>
    n == null ? "—" : Number(n).toLocaleString("zh-Hant", {
      minimumFractionDigits: digits, maximumFractionDigits: digits,
    });
  const goldColor = () =>
    matchMedia("(prefers-color-scheme: dark)").matches ? "#BA7517" : "#EF9F27";
  const cssVar = (name) =>
    getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  /* ---------- Header 狀態 ---------- */
  function renderStatus(open, lastUpdate) {
    state.marketOpen = open;
    $("status-dot").className = "status-dot " + (open ? "open" : "closed");
    $("status-text").textContent = open ? "盤中" : "收盤";
    if (lastUpdate) {
      const d = new Date(lastUpdate);
      $("status-time").textContent = d.toLocaleTimeString("zh-Hant", { hour12: false });
    }
  }

  /* ---------- 指標卡 ---------- */
  function renderMarket(m) {
    if (m.tse_index) {
      $("metric-index").textContent = fmt(m.tse_index.price);
      const chg = m.tse_index.change ?? 0;
      const el = $("metric-index-chg");
      el.textContent = `${chg >= 0 ? "+" : ""}${fmt(chg)} (${fmt(m.tse_index.change_pct)}%)`;
      el.className = "card-sub mono " + (chg > 0 ? "up" : chg < 0 ? "down" : "");
      // 大盤指數頻道的 v 為累計成交金額（億元），收盤後可能為 0
      $("metric-volume").textContent = m.tse_index.volume
        ? fmt(m.tse_index.volume, 0) : "—";
    }
    renderStatus(m.status === "open", m.last_update);
  }

  function renderMetricsFromQuotes() {
    $("metric-count").textContent = state.order.length;
  }

  /* ---------- 雷達 ---------- */
  const SVG_NS = "http://www.w3.org/2000/svg";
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
        ring.setAttribute("stroke", goldColor());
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
      const q = state.quotes.get(sym);
      if (!q) continue;
      const tr = document.createElement("tr");
      const up = (q.change ?? 0) > 0;
      const down = (q.change ?? 0) < 0;
      const cls = up ? "up" : down ? "down" : "";
      const sig = q.signal && q.signal.tier === "gold"
        ? `<span class="signal-badge" title="${esc(q.signal.reason)}（score ${q.signal.score}，僅供參考）">◎ ${q.signal.score}</span>`
        : "";
      tr.innerHTML =
        `<td class="ticker">${esc(q.symbol)}</td>` +
        `<td>${esc(q.name || "")}</td>` +
        `<td class="num">${fmt(q.price)}</td>` +
        `<td class="num ${cls}">${q.change_pct >= 0 ? "+" : ""}${fmt(q.change_pct)}%</td>` +
        `<td class="num">${fmt(q.volume, 0)}</td>` +
        `<td>${sig}</td>`;
      tbody.appendChild(tr);
    }
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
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
      ul.innerHTML = '<li class="empty-hint" style="border:none">尚無公告資料（等收盤批次或 MOPS 更新）</li>';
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
  async function getJSON(url) {
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(`${url} -> ${resp.status}`);
    return resp.json();
  }

  async function loadQuotes() {
    const data = await getJSON(`/api/quotes?user=${encodeURIComponent(USER)}`);
    state.order = data.quotes.map((q) => q.symbol);
    for (const q of data.quotes) state.quotes.set(q.symbol, q);
    renderMetricsFromQuotes();
    renderRadar();
    renderTable();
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
          if (!state.order.includes(q.symbol)) state.order.push(q.symbol);
        }
        renderStatus(msg.market_open, new Date().toISOString());
        renderMetricsFromQuotes();
        renderRadar();
        renderTable();
      } catch { /* 忽略非 JSON 訊息 */ }
    };
    ws.onopen = () => {
      // 心跳維持連線
      const timer = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send("ping");
        else clearInterval(timer);
      }, 30000);
    };
    ws.onclose = () => setTimeout(connectWS, 5000);
  }

  /* ---------- 啟動 ---------- */
  loadMarket();
  loadQuotes().catch((e) => console.warn("報價載入失敗", e));
  loadSlow();
  connectWS();
  setInterval(loadMarket, 30000);
  setInterval(loadQuotes, 60000);   // 補訊號欄位與名稱（WS 只推報價）
  setInterval(loadSlow, 300000);
})();
