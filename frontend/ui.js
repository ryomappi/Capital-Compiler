export const model = { db: null, deal: null, run: null, scenario: "base" };
export const programs = { build: "設備導入融資", stream: "固定債権買取" };
export const stages = { intake: "資料照合", eligibility: "契約・資産の適格性", risk: "信用・稼働リスク", pricing: "条件試算・ストレス分析", memo: "審査メモ生成" };
export const statuses = {
  new: "受付済み", queued: "待機中", running: "実行中", stopping: "停止中", stopped: "停止済み", failed: "実行エラー",
  completed: "完了", ready: "上程可能", missing: "資料待ち", exception: "条件未達", stale: "再審査待ち",
  advance: "上程済み", return: "差戻し", decline: "見送り", pass: "確認済み", fail: "条件未達", watch: "留意事項",
};
export const scenarioNames = { base: "基本", downside: "下振れ", severe: "厳しい下振れ" };
const icons = {
  search: '<circle cx="10.5" cy="10.5" r="6.8"/><path d="m16 16 5 5"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 0 1 5 .6c0 1.6-2.5 1.9-2.5 4M12 17h.01"/>',
  moon: '<path d="M20.5 13a8.5 8.5 0 0 1-9.5-9.5A8.5 8.5 0 1 0 20.5 13Z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M19 5l-1.5 1.5m-11 11L5 19"/>',
  overview: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  folder: '<path d="M3 7V5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7z"/>',
  workflow: '<rect x="2.5" y="3" width="6" height="6" rx="1.5"/><rect x="15.5" y="3" width="6" height="6" rx="1.5"/><rect x="15.5" y="15" width="6" height="6" rx="1.5"/><path d="M9 6h6M5.5 9v6a3 3 0 0 0 3 3h7"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  right: '<path d="m9 5 7 7-7 7"/>', back: '<path d="m14 5-7 7 7 7"/>', down: '<path d="m6 9 6 6 6-6"/>',
  external: '<path d="M6 18 18 6M7 6h11v11"/>', close: '<path d="m6 6 12 12M18 6 6 18"/>',
  money: '<path d="M3 7h18v12H3z"/><circle cx="12" cy="13" r="2.8"/><path d="M6 13h.01M18 13h.01M5 4h14"/>',
  layers: '<path d="m3 7 9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5"/>',
  check: '<path d="m5 12 4.5 4.5L19 7"/>', checkcircle: '<circle cx="12" cy="12" r="9"/><path d="m7.5 12 3 3 6-6"/>',
  alert: '<path d="m10.2 4-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.8-3l-8-14a2 2 0 0 0-3.6 0Z"/><path d="M12 9v5m0 3h.01"/>',
  inbox: '<path d="m3 14 3-9h12l3 9v5H3zM3 14h5l1.5 3h5l1.5-3h5"/>',
  doc: '<path d="M5 3h9l5 5v13H5zM14 3v6h5M8 13h8M8 17h6"/>',
  time: '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
  play: '<path d="m7 4 13 8-13 8z"/>', upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 16v4h16v-4"/>',
  download: '<path d="M12 3v13m-5-5 5 5 5-5M4 17v4h16v-4"/>', pin: '<path d="m16 3 5 5-4 1-3 6-2-2-6 6 5-7-3-3 6-3z"/>',
  box: '<path d="m3 7 9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5M12 12v10M7.5 4.5l9 5"/>',
  edit: '<path d="m4 16 12-12 4 4L8 20H4zM14 6l4 4"/>',
  filter: '<path d="M3 6h18M6 12h12m-9 6h6"/>', filecheck: '<path d="M5 3h9l5 5v13H5zM14 3v6h5m-11 7 3 3 5-6"/>',
  terminal: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m6 9 3 3-3 3m6 0h4"/>',
  chart: '<path d="M3 3v18h18M6 16l4-6 4 2 5-7"/>', bolt: '<path d="m13 2-9 12h7l-1 8 10-13h-7z"/>',
};

export function icon(name, size = 16) {
  return '<svg aria-hidden="true" class="icon" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">'+(icons[name] || "")+'</svg>';
}
export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
export function badge(status) {
  const color = ({
    ready: "green", completed: "green", pass: "green", advance: "green",
    missing: "amber", watch: "amber", stale: "amber", return: "amber",
    exception: "red", fail: "red", failed: "red", decline: "red", queued: "blue", running: "blue",
  })[status] || "neutral";
  return `<span class="badge ${color}"><b></b>${esc(statuses[status] || status)}</span>`;
}
export function money(cents, compact = false) {
  if (cents == null) return "—";
  const dollars = cents / 100;
  if (compact && Math.abs(dollars) >= 1000000) return "$" + (dollars / 1000000).toFixed(2) + "M";
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD",
    maximumFractionDigits: cents % 100 === 0 ? 0 : 2, minimumFractionDigits: cents % 100 === 0 ? 0 : 2 }).format(dollars);
}
export const code = id => "CC-" + String(id).padStart(3, "0");
export function when(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("ja-JP", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}
export function glyph(id) {
  const marks = [
    '<path fill="currentColor" d="m3 19 7-14 3.1 6.2L9.2 19zm9.2 0 3.5-7 3.6 7z"/>',
    '<path d="m5 8 7-4 7 4-7 4zM5 12l7 4 7-4M5 16l7 4 7-4" fill="none" stroke="currentColor" stroke-width="2"/>',
    '<path d="m3 17 6-12h3l-6 12zm6 1 6-12h3l-6 12zm6 1 5-10h2l-5 10z" fill="currentColor"/>',
    '<path d="M5 4h14v4H9v3h8v4H9v5H5z" fill="currentColor"/>',
    '<path d="m3 15 17-11-6 16-4-6z" fill="currentColor"/>',
  ];
  const i = (id - 1) % 5;
  return `<span class="glyph glyph-${i}"><svg viewBox="0 0 24 24" aria-hidden="true">${marks[i]}</svg></span>`;
}
export function button(action, label, symbol, primary = false, attrs = "") {
  return `<button type="button" class="btn${primary ? " primary" : ""}" data-action="${action}" ${attrs}>${symbol ? icon(symbol) : ""}${esc(label)}</button>`;
}
export async function api(path, payload, options = {}) {
  const response = await fetch(path, { ...options, ...(payload === undefined ? {} : { method: "POST",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "処理を完了できませんでした。");
  return data;
}
let toastTimer;
export function toast(text) {
  const node = document.querySelector("#toast");
  node.textContent = text;
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 4200);
}
export function blank(title, body, action = "") {
  return `<div class="blank-state">${icon("inbox", 24)}<h3>${esc(title)}</h3><p>${esc(body)}</p>${action}</div>`;
}
export function isCurrent(d) {
  return d.run?.state === "completed" && d.run.payload.deal.revision === d.revision && d.run.payload.recipe.hash === model.db.recipe.hash;
}
