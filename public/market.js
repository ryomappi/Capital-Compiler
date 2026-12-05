import { esc, icon as baseIcon, statuses } from "/ui.js";
import { openForm, attachForms } from "/forms.js";

const extra = {
  bookmark: '<path d="M6 4h12v17l-6-4-6 4z"/>',
  bell: '<path d="M18 9a6 6 0 0 0-12 0c0 6-3 7-3 9h18c0-2-3-3-3-9ZM10 21h4"/>',
  discover: '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5z"/>',
  portfolio:
    '<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M8 7V4h8v3M3 12q9 5 18 0M11 13h2"/>',
  settings:
    '<path d="M3 7h10m4 0h4M3 17h3m4 0h11"/><circle cx="15" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
  pulse: '<path d="M2 13h5l3-8 4 15 3-8h5"/>',
  factory: '<path d="M3 21V9l6 4V7l7 5V3h4l1 18zM7 17h2m4 0h2"/>',
  building:
    '<path d="M3 21h18M5 21V5l10-2v18m0-13h4v13M8 8h1m2 0h1m-4 4h1m2 0h1m-4 4h1"/>',
  compare: '<path d="M4 20V10m5 10V4m6 16v-7m5 7V7"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10h.01"/>',
};
export function icon(n, s = 16) {
  return extra[n]
    ? '<svg aria-hidden="true" width="' +
        s +
        '" height="' +
        s +
        '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.65">' +
        extra[n] +
        "</svg>"
    : baseIcon(n, s);
}
export const state = {
  db: null,
  actor: Number(localStorage.getItem("cc-investor") || 1),
  range: 6,
  q: "",
  sector: "すべて",
  filter: "all",
  page: "overview",
  id: 0,
};
const main = document.querySelector("main");
const pages = {
  overview: [
    "Market overview",
    "ロボットを裏付けとする資金調達案件と稼働実績を一覧できます。",
  ],
  discovery: [
    "Deal discovery",
    "用途・調達条件・稼働実績から投資候補を探せます。",
  ],
  watchlist: [
    "Watchlist",
    "保存した案件の募集条件と最新の稼働実績を比較できます。",
  ],
  portfolio: [
    "Portfolio",
    "実行済みの投資と対象フリートの収益性を確認できます。",
  ],
  monitor: [
    "Monitoring",
    "月次台帳に基づく運用実績と投資条件の変化を追跡できます。",
  ],
  issuer: [
    "Company workspace",
    "資金調達案件、提出資料、資金提供者からの関心表明を管理します。",
  ],
  settings: [
    "Workspace settings",
    "投資条件、資金提供者、利用料を管理します。",
  ],
  about: [
    "Capital for physical AI",
    "収益を生み出すロボットと資金提供者をつなぐ市場。",
  ],
  deal: ["Investment intelligence", ""],
  compare: [
    "Asset comparison",
    "企業・機種・用途を横断して、同じ単位で実績を比較できます。",
  ],
};
const navs = [
  ["overview", "overview", "Market overview"],
  ["discovery", "discover", "Deal discovery"],
  ["watchlist", "bookmark", "Watchlist"],
  ["portfolio", "portfolio", "Portfolio"],
  ["monitor", "pulse", "Monitoring"],
];
const ops = [
  ["issuer", "building", "Company workspace"],
  ["factory", "workflow", "Software Factory"],
  ["settings", "settings", "Settings"],
  ["about", "info", "About the market"],
];
let chartData = null,
  toastTimer,
  requestNumber = 0;
export const money = (c, compact = false) => {
  if (c == null) return "—";
  const v = c / 100,
    abs = Math.abs(v);
  if (compact && abs >= 1e6)
    return (v < 0 ? "−" : "") + "$" + (abs / 1e6).toFixed(2) + "M";
  if (compact && abs >= 1e3)
    return (
      (v < 0 ? "−" : "") +
      "$" +
      (abs / 1e3).toFixed(abs >= 1e5 ? 0 : 1).replace(/\.0$/, "") +
      "K"
    );
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(v);
};
const pct = (x) => (x == null ? "—" : (x / 100).toFixed(1) + "%");
const count = (x) => Number(x).toLocaleString("en-US");
const programs = { build: "設備導入融資", stream: "固定債権買取" };
const names = (x) =>
  x
    .split(/\s+/)
    .map((w) => w[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
const mostRecent = (d) => d.history.at(-1);
export function flash(msg) {
  const t = document.querySelector("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 2600);
}
export async function api(path, body) {
  const r = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const v = await r.json();
  if (!r.ok) throw Error(v.error || "通信に失敗しました");
  return v;
}
export function mutate(action, body) {
  return api("/api/market/" + action + "?investor=" + state.actor, body);
}
export const button = (label, act, ic = "", primary = false) =>
  '<button type="button" class="btn' +
  (primary ? " primary" : "") +
  '" data-act="' +
  act +
  '">' +
  (ic ? icon(ic, 15) : "") +
  label +
  "</button>";
const link = (label, href, ic = "arrow") =>
  '<a class="text-link" href="' + href + '">' + label + icon(ic, 14) + "</a>";
const pill = (text, variant = "") =>
  '<span class="pill ' + variant + '"><i></i>' + esc(text) + "</span>";
const mark = (d) =>
  '<b class="monogram m' + (d.id % 5) + '">' + esc(names(d.name)) + "</b>";
const savedBtn = (d) =>
  '<button class="bookmark ' +
  (d.saved ? "saved" : "") +
  '" data-act="watch" data-id="' +
  d.id +
  '" aria-label="' +
  esc(d.name) +
  (d.saved ? " を保存解除" : " を保存") +
  '" aria-pressed="' +
  d.saved +
  '">' +
  icon("bookmark", 16) +
  "</button>";
function navigation() {
  const db = state.db;
  const build = (item) => {
    const [key, ic, text] = item;
    const n =
      key === "watchlist"
        ? db.deals.filter((d) => d.saved).length
        : key === "monitor"
          ? db.alerts.filter((a) => !a.read).length
          : 0;
    return (
      '<a class="link ' +
      (key === state.page ||
      (key === "discovery" && ["deal", "compare"].includes(state.page))
        ? "active"
        : "") +
      '" href="' +
      (key === "factory" ? "/underwriting#factory" : "#" + key) +
      '">' +
      icon(ic, 17) +
      text +
      (n ? "<em>" + n + "</em>" : "") +
      "</a>"
    );
  };
  document.querySelector("#nav").innerHTML = navs.map(build).join("");
  document.querySelector("#ops").innerHTML = ops.map(build).join("");
  document.querySelector("#account").textContent = db.investor.name;
  document.querySelector(".avatar").textContent = names(db.investor.name);
  document.querySelector("#crumb").textContent = pages[state.page][0];
  document.querySelector("#unread").hidden = !db.alerts.some((a) => !a.read);
}
function heading(page, action = "", title = null, desc = null) {
  return (
    '<div class="page-head"><div><h1>' +
    esc(title ?? pages[page][0]) +
    "</h1><p>" +
    esc(desc ?? pages[page][1]) +
    '</p></div><div class="actions">' +
    action +
    "</div></div>"
  );
}
function stat(label, value, note, ic) {
  return (
    '<section class="stat"><div class="metric-title">' +
    esc(label) +
    icon(ic, 15) +
    '</div><div class="stat-value">' +
    esc(value) +
    '</div><div class="stat-note">' +
    esc(note) +
    "</div></section>"
  );
}
function chartPoints(deals, key = "net") {
  const by = new Map();
  for (const d of deals)
    for (const r of d.history) {
      const val =
        key === "net" ? r.revenue - r.operating - r.maintenance : r.revenue;
      by.set(r.period, (by.get(r.period) || 0) + val);
    }
  return [...by].sort((a, b) => a[0].localeCompare(b[0]));
}
function chart(points, title = "営業キャッシュフロー") {
  const slice = points.slice(-state.range);
  chartData = slice;
  const last = slice.at(-1)?.[1],
    prev = slice.at(-2)?.[1];
  const delta = prev ? (100 * (last - prev)) / Math.abs(prev) : null;
  return (
    '<section class="chart-card card"><div class="minihead"><h2>' +
    esc(title) +
    '</h2><div class="range">' +
    [3, 6, 12]
      .map(
        (n) =>
          '<button data-act="range" data-n="' +
          n +
          '" class="' +
          (n === state.range ? "on" : "") +
          '">' +
          n +
          "M</button>",
      )
      .join("") +
    '</div></div><div class="chart-num"><strong>' +
    money(last, true) +
    "</strong>" +
    (delta == null
      ? ""
      : '<span class="delta ' +
        (delta < 0 ? "neg" : "") +
        '">' +
        (delta >= 0 ? "↗ +" : "↘ ") +
        delta.toFixed(1) +
        "%</span>") +
    '</div><div class="chart-wrap"><canvas id="trend" role="img" aria-label="' +
    esc(title + " " + slice.map(([p, v]) => p + " " + money(v)).join("、")) +
    '"></canvas></div><div class="chart-foot"><span class="legend"><i></i>月次実績 · USD</span><span>' +
    (slice.at(-1)?.[0] || "実績待ち") +
    "</span></div></section>"
  );
}
function paint() {
  const canvas = document.querySelector("#trend");
  if (!canvas || !chartData) return;
  const rect = canvas.getBoundingClientRect(),
    w = rect.width,
    h = rect.height,
    px = window.devicePixelRatio || 1;
  if (!w || !h) return;
  canvas.width = w * px;
  canvas.height = h * px;
  const g = canvas.getContext("2d");
  g.scale(px, px);
  g.font = "9px -apple-system, sans-serif";
  if (!chartData.length) {
    g.fillStyle = "#77887b";
    g.fillText("月次台帳の登録後に表示されます", 10, h / 2);
    return;
  }
  const left = 35,
    right = w - 7,
    top = 8,
    bot = h - 17,
    vals = chartData.map((d) => d[1] / 100);
  let min = Math.min(...vals),
    max = Math.max(...vals);
  const span = Math.max(max - min, Math.abs(max) * 0.12, 1);
  min -= 0.2 * span;
  max += 0.14 * span;
  const x = (i) => left + ((right - left) * i) / Math.max(1, vals.length - 1),
    y = (v) => top + ((bot - top) * (max - v)) / (max - min);
  g.textBaseline = "middle";
  g.lineWidth = 1;
  for (let j = 0; j < 3; j++) {
    const v = min + ((max - min) * j) / 2,
      yy = y(v);
    g.strokeStyle = "#e4eae3";
    g.setLineDash([3, 3]);
    g.beginPath();
    g.moveTo(left, yy);
    g.lineTo(right, yy);
    g.stroke();
    g.fillStyle = "#758178";
    const a = Math.abs(v);
    g.fillText(
      a >= 1e6
        ? (v / 1e6).toFixed(1) + "M"
        : a >= 1000
          ? Math.round(v / 1000) + "k"
          : Math.round(v),
      0,
      yy,
    );
  }
  g.setLineDash([]);
  const line = () => {
    g.moveTo(x(0), y(vals[0]));
    for (let i = 1; i < vals.length; i++) {
      const mid = (x(i) + x(i - 1)) / 2;
      g.bezierCurveTo(mid, y(vals[i - 1]), mid, y(vals[i]), x(i), y(vals[i]));
    }
  };
  g.beginPath();
  line();
  g.lineTo(x(vals.length - 1), bot);
  g.lineTo(x(0), bot);
  g.closePath();
  const fill = g.createLinearGradient(0, top, 0, bot);
  fill.addColorStop(0, "rgba(72,157,101,.27)");
  fill.addColorStop(1, "rgba(115,185,134,.025)");
  g.fillStyle = fill;
  g.fill();
  g.beginPath();
  line();
  g.strokeStyle = "#39855b";
  g.lineWidth = 2.4;
  g.stroke();
  g.beginPath();
  g.arc(x(vals.length - 1), y(vals.at(-1)), 3, 0, Math.PI * 2);
  g.fillStyle = "#39855b";
  g.fill();
  g.fillStyle = "#718077";
  g.textBaseline = "bottom";
  chartData.forEach(([p], i) => {
    if (vals.length > 6 && i % 2 === 1 && i !== vals.length - 1) return;
    g.textAlign = i === 0 ? "left" : i === vals.length - 1 ? "right" : "center";
    g.fillText(Number(p.slice(5)) + "月", x(i), h);
  });
}
function listing(ds, mode = "market") {
  if (!ds.length) return '<div class="empty">該当する案件がありません。</div>';
  return (
    '<div class="table-scroll"><table><thead><tr><th>企業・対象資産</th><th>資金調達額</th><th>提示年率</th><th>設備利用率</th><th>' +
    (mode === "portfolio" ? "投資額" : "募集状況") +
    '</th><th aria-label="保存"></th></tr></thead><tbody>' +
    ds
      .map(
        (d) =>
          '<tr data-href="#deal/' +
          d.id +
          '"><td><a class="row-name" href="#deal/' +
          d.id +
          '">' +
          mark(d) +
          "<span><strong>" +
          esc(d.name) +
          "</strong><small>" +
          esc(d.asset?.model || d.project) +
          " · " +
          esc(d.asset?.sector || "未分類") +
          "</small></span></a></td><td>" +
          money(d.request_cents, true) +
          "</td><td>" +
          pct(d.rate_bps) +
          "</td><td>" +
          pct(mostRecent(d)?.utilization) +
          "</td><td>" +
          (mode === "portfolio"
            ? money(d.interest.amount, true)
            : d.remaining
              ? pill("募集中")
              : pill("調達済み", "gray")) +
          "</td><td>" +
          savedBtn(d) +
          "</td></tr>",
      )
      .join("") +
    "</tbody></table></div>"
  );
}
function overview() {
  const ds = state.db.deals,
    open = ds.filter((d) => d.remaining > 0),
    robots = ds.reduce((s, d) => s + (mostRecent(d)?.units || 0), 0),
    usage = ds.reduce(
      (s, d) =>
        s + (mostRecent(d)?.units || 0) * (mostRecent(d)?.utilization || 0),
      0,
    );
  const feature =
    ds.find((d) => d.name === "Forma Systems") || open[0] || ds[0];
  return (
    heading(
      "overview",
      '<a class="btn primary" href="#discovery">' +
        icon("discover", 15) +
        "案件を探す</a>",
    ) +
    '<div class="stats">' +
    stat(
      "募集総額",
      money(
        open.reduce((s, d) => s + d.remaining, 0),
        true,
      ),
      "募集中案件の未調達額",
      "money",
    ) +
    stat(
      "募集中の案件",
      count(open.length),
      "登録 " + ds.length + " 案件",
      "folder",
    ) +
    stat(
      "モニタリング機体数",
      count(robots),
      "各案件の直近台帳から集計",
      "box",
    ) +
    stat(
      "平均設備利用率",
      robots ? pct(usage / robots) : "—",
      "機体数による加重平均",
      "pulse",
    ) +
    '</div><div class="feature-grid">' +
    (feature
      ? '<a class="hero" href="#deal/' +
        feature.id +
        '"><div class="eyebrow"><i></i> FEATURED OPPORTUNITY</div><div><h2>' +
        esc(feature.name) +
        "</h2><p>" +
        esc(feature.project) +
        '</p></div><div class="hero-bottom"><div class="hero-terms"><div><small>資金調達額</small><b>' +
        money(feature.request_cents, true) +
        "</b></div><div><small>提示年率</small><b>" +
        pct(feature.rate_bps) +
        "</b></div><div><small>用途</small><b>" +
        esc(feature.asset?.sector || "—") +
        '</b></div></div><span class="hero-go">' +
        icon("external", 18) +
        "</span></div></a>"
      : '<div class="panel"><h2>最初の案件を登録</h2>' +
        button("案件登録", "new", "plus") +
        "</div>") +
    chart(chartPoints(ds)) +
    '</div><div class="section-heading"><h2>Deal pipeline <span class="count">' +
    ds.length +
    "</span></h2>" +
    link("すべての案件", "#discovery") +
    '</div><section class="table-card">' +
    listing(ds.slice(0, 5)) +
    "</section>" +
    foot(ds)
  );
}
function foot(ds) {
  return (
    '<div class="bottom-line"><span>CapitalCompiler · Physical AI Capital Markets</span><span class="demo-label">' +
    (ds.some((d) => d.demo) ? "サンプル案件を含む · " : "") +
    "金額単位 USD</span></div>"
  );
}
function filterList(ds) {
  return ds.filter(
    (d) =>
      (state.sector === "すべて" || d.asset?.sector === state.sector) &&
      (state.filter !== "match" || d.matched) &&
      (state.filter !== "open" || d.remaining > 0) &&
      [d.name, d.project, d.asset?.model, d.asset?.sector, d.asset?.region]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(state.q.toLowerCase()),
  );
}
function discovery(page) {
  const ds =
    page === "watchlist"
      ? state.db.deals.filter((d) => d.saved)
      : state.db.deals;
  return (
    heading(page, link("資産比較", "#compare", "compare")) +
    '<div class="tabs">' +
    [
      ["all", "すべて"],
      ["open", "募集中"],
      ["match", "投資条件に一致"],
    ]
      .map(
        ([k, v]) =>
          '<button data-act="filter" data-k="' +
          k +
          '" class="' +
          (state.filter === k ? "on" : "") +
          '">' +
          v +
          "</button>",
      )
      .join("") +
    '</div><section class="table-card"><div class="table-toolbar"><div class="filterbar"><input id="filter-q" aria-label="案件を絞り込み" placeholder="企業名・機種を検索" value="' +
    esc(state.q) +
    '"><select id="filter-sector" aria-label="用途で絞り込み">' +
    ["すべて", ...state.db.sectors]
      .map(
        (s) =>
          "<option " +
          (s === state.sector ? "selected" : "") +
          ">" +
          esc(s) +
          "</option>",
      )
      .join("") +
    "</select></div>" +
    button("投資条件", "mandate", "settings") +
    '</div><div id="results">' +
    listing(filterList(ds)) +
    "</div></section>" +
    foot(ds)
  );
}
function facts(pairs) {
  return (
    '<dl class="facts">' +
    pairs
      .map(
        ([k, v]) => "<div><dt>" + esc(k) + "</dt><dd>" + esc(v) + "</dd></div>",
      )
      .join("") +
    "</dl>"
  );
}
function metricsRows(d) {
  const r = mostRecent(d),
    m = d.analysis;
  return [
    ["対象月", r?.period || "—"],
    ["稼働機体数", r ? count(r.units) + " 台" : "—"],
    ["設備利用率", pct(r?.utilization)],
    ["月次売上", money(r?.revenue)],
    ["運営費", money(r?.operating)],
    ["メンテナンス費", money(r?.maintenance)],
    ["1台当たり月間営業CF", money(m?.per_unit)],
  ];
}
function detail(d) {
  const a = d.asset,
    m = d.analysis,
    r = mostRecent(d),
    dd = "/underwriting#deal/" + d.id;
  const source = d.demo ? "サンプル案件" : "企業登録案件";
  const actions =
    savedBtn(d) +
    (d.interest
      ? pill(d.interest.status === "funded" ? "投資記録あり" : "関心表明済み")
      : d.remaining
        ? button("関心を表明", "interest", "plus", true)
        : pill("調達済み", "gray"));
  return (
    link("案件一覧", "#discovery", "back") +
    '<div class="back"></div>' +
    heading("deal", actions, d.name, d.project + " · " + source) +
    '<div class="stats">' +
    stat(
      "資金調達額",
      money(d.request_cents, true),
      programs[d.program],
      "money",
    ) +
    stat("提示年率", pct(d.rate_bps), "企業提示の調達条件", "chart") +
    stat("設備利用率", pct(r?.utilization), r?.period || "台帳待ち", "pulse") +
    stat(
      "1台当たり営業CF",
      money(m?.per_unit),
      "直近月 · 運営費・保守費控除後",
      "box",
    ) +
    '</div><div class="twocol"><section class="panel"><h2>Asset profile</h2>' +
    facts([
      ["事業用途", a?.sector || "—"],
      ["機種・地域", a ? [a.model, a.region].join(" · ") : "—"],
      ["契約顧客", d.customer],
      ["募集残高", money(d.remaining)],
      ["審査状況", statuses[d.status] || d.status],
      ["審査資料", d.doc_count + " 件"],
    ]) +
    '<div class="actions"><a class="btn" href="' +
    dd +
    '/room">' +
    icon("folder", 14) +
    '資料室</a><a class="btn" href="' +
    dd +
    '/review">' +
    icon("filecheck", 14) +
    "審査レポート</a></div></section>" +
    chart(chartPoints([d])) +
    '</div><div class="twocol"><section class="panel"><h2>Unit economics</h2>' +
    facts(metricsRows(d)) +
    '</section><section class="panel"><h2>Cash flow scenarios</h2><p>直近3観測の1台当たり実績を新しい順に加重し、現在の機体数で12か月稼働すると仮定します。</p>' +
    facts(
      (m?.scenarios || []).map((s) => [
        s.name + " · 年間営業CF",
        money(s.annual),
      ]),
    ) +
    "<p>下振れは売上20%減・保守費15%増、上振れは売上10%増。契約・返済条件は条件試算で確認できます。</p>" +
    link("契約別の条件試算", dd + "/pricing") +
    '</section></div><div class="twocol"><section class="panel"><h2>Technology & residual value</h2>' +
    facts([
      ["取得価額 / 台", money(a?.unit_cost)],
      [
        "経過月数 / 耐用月数",
        a ? (m?.age ?? a.age) + " / " + a.life + " か月" : "—",
      ],
      ["技術陳腐化率（年率）", pct(a?.obsolescence)],
      ["現在の推定残存価値", money(m?.residual)],
      ["12か月後の残存価値", money(m?.residual_12m)],
    ]) +
    '<p>定額減価後のフリート価値に技術陳腐化率を年複利で適用した推計です。</p></section><section class="panel"><h2>Due diligence</h2><p>顧客信用、契約、実機の稼働状況、担保・保守を原資料と照合し、試算と審査メモを生成します。</p><div class="stack">' +
    facts([
      ["顧客", d.customer],
      ["審査結果", statuses[d.status] || d.status],
      ["案件番号", "CC-" + String(d.id).padStart(3, "0")],
    ]) +
    '<a class="btn" href="' +
    dd +
    '/review">審査結果と出典を開く ' +
    icon("arrow", 15) +
    '</a></div></section></div><section class="panel"><div class="panel-title"><h2>Operating history</h2>' +
    button("月次実績を追加", "observation", "plus") +
    "</div>" +
    historyTable(d) +
    "</section>" +
    foot([d])
  );
}
function historyTable(d) {
  return d.history.length
    ? '<div class="table-scroll"><table><thead><tr><th>対象月</th><th>台数</th><th>利用率</th><th>売上</th><th>運営費</th><th>保守費</th><th>出典</th></tr></thead><tbody>' +
        [...d.history]
          .reverse()
          .map(
            (r) =>
              "<tr><td>" +
              r.period +
              "</td><td>" +
              count(r.units) +
              "</td><td>" +
              pct(r.utilization) +
              "</td><td>" +
              money(r.revenue) +
              "</td><td>" +
              money(r.operating) +
              "</td><td>" +
              money(r.maintenance) +
              "</td><td>" +
              esc(r.source) +
              "</td></tr>",
          )
          .join("") +
        "</tbody></table></div>"
    : '<p class="empty">月次実績の登録を待っています。</p>';
}
function comparisons() {
  const ds = state.db.deals;
  return (
    heading("compare", link("案件一覧", "#discovery", "back")) +
    '<section class="table-card"><div class="table-toolbar"><h2>Fleet benchmarks</h2><small class="period">最新の報告月 · USD</small></div><div class="table-scroll"><table><thead><tr><th>企業</th><th>機種 / 用途</th><th>基準月</th><th>設備利用率</th><th>営業利益率</th><th>1台当たり月間営業CF</th><th>残存価値</th></tr></thead><tbody>' +
    ds
      .map(
        (d) =>
          "<tr><td>" +
          link(esc(d.name), "#deal/" + d.id, "right") +
          "</td><td>" +
          esc(d.asset?.model || "—") +
          " / " +
          esc(d.asset?.sector || "—") +
          "</td><td>" +
          esc(d.analysis?.period || "—") +
          "</td><td>" +
          pct(mostRecent(d)?.utilization) +
          "</td><td>" +
          (d.analysis?.margin == null ? "—" : d.analysis.margin + "%") +
          "</td><td>" +
          money(d.analysis?.per_unit) +
          "</td><td>" +
          money(d.analysis?.residual, true) +
          "</td></tr>",
      )
      .join("") +
    "</tbody></table></div></section>" +
    foot(ds)
  );
}
function alertRows() {
  const alerts = state.db.alerts;
  return alerts.length
    ? alerts
        .map(
          (a) =>
            '<div class="line-item"><div><a class="linktitle" href="#deal/' +
            a.deal_id +
            '"><strong>' +
            esc(a.name) +
            "</strong></a><p>" +
            esc(a.message) +
            "</p><small>" +
            a.period +
            "</small></div>" +
            (a.read
              ? pill("確認済み", "gray")
              : '<button class="btn" data-act="ack" data-key="' +
                esc(a.key) +
                '">確認済みにする</button>') +
            "</div>",
        )
        .join("")
    : '<p class="empty">保存・投資した案件に新たな基準抵触はありません。</p>';
}
function portfolio() {
  const ds = state.db.deals.filter((d) => d.interest?.status === "funded");
  return (
    heading("portfolio", link("モニタリング", "#monitor", "pulse")) +
    '<div class="stats">' +
    stat(
      "投資記録額",
      money(
        ds.reduce((s, d) => s + d.interest.amount, 0),
        true,
      ),
      "成立を記録した金額",
      "portfolio",
    ) +
    stat("投資先", String(ds.length), "記録済み案件", "building") +
    stat(
      "稼働機体数",
      String(ds.reduce((s, d) => s + (mostRecent(d)?.units || 0), 0)),
      "投資先の対象フリート",
      "box",
    ) +
    stat(
      "未確認アラート",
      String(state.db.alerts.filter((a) => !a.read).length),
      "ウォッチリストを含む",
      "bell",
    ) +
    '</div><div class="twocol">' +
    chart(chartPoints(ds), "投資先の営業CF") +
    '<section class="panel"><h2>Risk alerts</h2>' +
    alertRows() +
    '</section></div><div class="section-heading"><h2>Holdings</h2></div><section class="table-card">' +
    listing(ds, "portfolio") +
    "</section>" +
    foot(ds)
  );
}
function monitoring() {
  const ds = state.db.deals.filter((d) => d.saved || d.interest);
  return (
    heading("monitor", button("投資条件", "mandate", "settings")) +
    '<section class="panel"><h2>Risk alerts</h2>' +
    alertRows() +
    '</section><div class="twocol">' +
    chart(chartPoints(ds), "追跡中の営業CF") +
    '<section class="panel"><h2>最新の受信実績</h2>' +
    ds
      .map(
        (d) =>
          '<div class="line-item">' +
          link(esc(d.name), "#deal/" + d.id, "right") +
          "<small>" +
          esc(mostRecent(d)?.period || "未受信") +
          " · " +
          pct(mostRecent(d)?.utilization) +
          "</small></div>",
      )
      .join("") +
    '</section></div><div class="section-heading"><h2>Monitored assets</h2></div><section class="table-card">' +
    listing(ds) +
    "</section>" +
    foot(ds)
  );
}
function issuer() {
  const ds = state.db.deals,
    tickets = ds.flatMap((d) => d.interests.map((t) => ({ d, t })));
  return (
    heading("issuer", button("案件を登録", "new", "plus", true)) +
    '<section class="panel"><div class="panel-title"><h2>資金提供者からの関心表明</h2></div>' +
    (tickets
      .map(
        ({ d, t }) =>
          '<div class="line-item"><div><strong>' +
          esc(t.provider) +
          "</strong><p>" +
          esc(d.name) +
          " · " +
          money(t.amount) +
          " · " +
          esc(t.note) +
          "</p></div>" +
          (t.status === "funded"
            ? pill("成立記録済み", "gray")
            : '<button class="btn" data-act="fund" data-id="' +
              d.id +
              '" data-party="' +
              t.investor +
              '">成立を記録</button>') +
          "</div>",
      )
      .join("") || '<p class="empty">関心表明はまだありません。</p>') +
    '</section><section class="table-card"><div class="table-toolbar"><h2>案件と提出資料</h2>' +
    button("月次実績を登録", "observation", "upload") +
    '</div><div class="table-scroll"><table><thead><tr><th>企業・案件</th><th>審査状況</th><th>資産情報</th><th>原資料</th></tr></thead><tbody>' +
    ds
      .map(
        (d) =>
          '<tr><td><a class="row-name" href="#deal/' +
          d.id +
          '">' +
          mark(d) +
          "<span><strong>" +
          esc(d.name) +
          "</strong><small>" +
          esc(d.project) +
          "</small></span></a></td><td>" +
          esc(statuses[d.status] || d.status) +
          '</td><td><button class="text-link" data-act="profile" data-id="' +
          d.id +
          '">編集</button></td><td>' +
          link(
            "資料室 ( " + d.doc_count + " )",
            "/underwriting#deal/" + d.id + "/room",
          ) +
          "</td></tr>",
      )
      .join("") +
    "</tbody></table></div></section>" +
    foot(ds)
  );
}
function settings() {
  const db = state.db,
    m = db.investor.mandate,
    b = db.bill;
  return (
    heading("settings", button("投資家の切替", "workspace", "building")) +
    '<div class="twocol"><section class="panel"><h2>Investment mandate</h2>' +
    facts([
      ["資金提供者", db.investor.name],
      ["種別", db.investor.kind],
      ["用途", m.sector],
      ["提示年率の下限", m.min_rate + "%"],
      ["案件募集額の上限", money(m.max_amount * 100)],
      ["設備利用率の下限", m.min_util + "%"],
      ["営業利益率の下限", m.min_margin + "%"],
    ]) +
    button("投資条件を編集", "mandate", "edit") +
    '</section><section class="panel"><h2>利用料の試算</h2><p>' +
    db.period +
    " · ワークスペースの設定料金に基づく月額試算</p>" +
    facts([
      ["分析サブスクリプション", money(b.subscription)],
      ["投資後モニタリング", money(b.monitoring)],
      ["取引成立に伴う手数料", money(b.transaction)],
      ["分析API（" + db.api_calls + " calls）", money(b.api)],
      ["合計", money(Object.values(b).reduce((x, y) => x + y, 0))],
    ]) +
    button("料金設定", "fees", "settings") +
    '</section></div><section class="panel"><h2>Analytics API</h2><p>案件条件、実績、シナリオ、リスク指標をJSONで取得できます。API利用回数は投資家ごとに記録されます。</p>' +
    link(
      "分析JSONを開く",
      "/api/v1/analytics?investor=" + state.actor,
      "external",
    ) +
    "</section>"
  );
}
function about() {
  return (
    heading("about") +
    '<section class="panel about"><h2>Build a new capital market for Physical AI.</h2><p>エンジェル・VCの出資で研究を進めた企業が量産に移ると、企業の信用力だけでは必要な設備資金を確保しにくくなります。CapitalCompilerでは、顧客契約と機体の実績から個々のフリートの収益力を評価できます。</p><p>企業は案件を登録して資金提供者にアクセスし、出資による希薄化を抑えた調達を検討できます。資金提供者は稼働実績、契約、顧客信用、費用、陳腐化、残存価値を同じ条件で比較できます。</p></section><div class="twocol"><section class="panel"><h2>Technology & financing</h2>' +
    facts([
      ["鉄道", "鉄道債券"],
      ["自動車", "自動車ローン・リース"],
      ["航空機", "航空機リース"],
      ["再生可能エネルギー", "プロジェクトファイナンス"],
      ["Physical AI", "ロボットを裏付けとする資金調達"],
    ]) +
    '</section><section class="panel about"><h2>投資の全期間を支える仕組み</h2><p>企業の資金調達案件を発掘し、原資料をSoftware Factoryで照合します。投資実行後も運用実績を取り込み、収益予測とリスク指標を更新します。</p><p>投資分析の利用料、資産の監視料、分析API利用料、規制上の要件を満たす場合の成立手数料を設定できます。</p><p>We connect capital with physical intelligence.</p></section></div>'
  );
}
function render() {
  const [p, id] = (location.hash.slice(1) || "overview").split("/");
  state.page = pages[p] ? p : "overview";
  state.id = Number(id) || 0;
  chartData = null;
  navigation();
  let html;
  switch (state.page) {
    case "overview":
      html = overview();
      break;
    case "deal": {
      const d = state.db.deals.find((x) => x.id === state.id);
      html = d ? detail(d) : '<p class="empty">案件が見つかりません。</p>';
      break;
    }
    case "watchlist":
    case "discovery":
      html = discovery(state.page);
      break;
    case "portfolio":
      html = portfolio();
      break;
    case "monitor":
      html = monitoring();
      break;
    case "compare":
      html = comparisons();
      break;
    case "issuer":
      html = issuer();
      break;
    case "settings":
      html = settings();
      break;
    default:
      html = about();
  }
  main.innerHTML = html;
  document.title = pages[state.page][0] + " · CapitalCompiler";
  requestAnimationFrame(paint);
}
export async function refresh() {
  const ticket = ++requestNumber;
  const data = await api("/api/market?investor=" + state.actor);
  if (ticket !== requestNumber) return;
  state.db = data;
  render();
}
export function navigate(hash) {
  if (location.hash === "#" + hash) render();
  else location.hash = hash;
}
document.querySelector("#searchicon").innerHTML = icon("search", 14);
document.querySelector("#bell").innerHTML = icon("bell", 19);
document.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-act]");
  if (!el) {
    if (
      document.body.classList.contains("menu") &&
      !e.target.closest("aside")
    ) {
      document.body.classList.remove("menu");
      return;
    }
    const row = e.target.closest("[data-href]");
    if (row && !e.target.closest("a,button")) location.hash = row.dataset.href;
    return;
  }
  const act = el.dataset.act;
  try {
    if (act === "menu") {
      document.body.classList.toggle("menu");
      return;
    }
    if (act === "alerts") {
      navigate("monitor");
      return;
    }
    if (act === "close") {
      document.querySelector("dialog").close();
      return;
    }
    if (act === "range") {
      state.range = Number(el.dataset.n);
      render();
      return;
    }
    if (act === "filter") {
      state.filter = el.dataset.k;
      render();
      return;
    }
    if (act === "watch") {
      const d = state.db.deals.find((x) => x.id === Number(el.dataset.id));
      await mutate("watch", { deal_id: d.id, saved: !d.saved });
      await refresh();
      flash(d.saved ? "保存を解除しました" : "ウォッチリストに保存しました");
      return;
    }
    if (act === "ack") {
      await mutate("ack", { key: el.dataset.key });
      await refresh();
      flash("アラートを確認しました");
      return;
    }
    openForm(
      act,
      Number(el.dataset.id) || state.id,
      Number(el.dataset.party) || 0,
    );
  } catch (err) {
    flash(err.message);
  }
});
function updateFilter() {
  const ds =
    state.page === "watchlist"
      ? state.db.deals.filter((d) => d.saved)
      : state.db.deals;
  document.querySelector("#results").innerHTML = listing(filterList(ds));
}
document.addEventListener("input", (e) => {
  if (e.target.id === "filter-q") {
    state.q = e.target.value;
    updateFilter();
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "filter-sector") {
    state.sector = e.target.value;
    updateFilter();
  }
});
window.addEventListener("hashchange", () => {
  document.querySelector("dialog").close();
  document.body.classList.remove("menu");
  state.q = "";
  state.filter = "all";
  state.sector = "すべて";
  if (state.db) render();
  window.scrollTo(0, 0);
});
window.addEventListener("resize", paint);
document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (state.db) openForm("search");
  }
  if (e.key === "Escape") document.body.classList.remove("menu");
});
attachForms();
refresh().catch((err) => {
  main.textContent = err.message;
});
setInterval(() => {
  if (
    !document.hidden &&
    !document.querySelector("dialog").open &&
    !["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)
  )
    refresh().catch(() => {});
}, 15000);
