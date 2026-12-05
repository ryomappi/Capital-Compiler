import { badge, blank, button, code, esc, glyph, icon, model, money, programs, statuses, when } from "./ui.js";

export const needsAction = d => ["missing", "exception", "stale", "failed", "return", "stopped"].includes(d.status);
export const filters = { q: "", status: "all", program: "all" };

function metric(label, value, unit, symbol, href) {
  return `<a class="metric" href="${href}"><div><span>${esc(label)}</span>${icon(symbol)}</div><strong>${esc(value)}${unit ? `<small>${esc(unit)}</small>` : ""}</strong></a>`;
}
function attentionPanel(deals) {
  const follow = deals.filter(needsAction);
  const descriptions = { missing: "未確認の審査資料があります", exception: "条件の見直しが必要です", stale: "資料・条件が更新されています",
    failed: "実行ログを確認してください", stopped: "前回の実行が停止しました", return: "担当者からの差戻しがあります" };
  return `<section class="panel attention-panel"><div class="panel-title"><h2>${icon("inbox", 18)}要対応</h2><span class="count">${follow.length}</span></div>
    <div class="attention-items">${follow.length ? follow.slice(0, 2).map(d => `<a class="attention-item" href="#deal/${d.id}/${d.status === "missing" ? "room" : "review"}">
    <span class="signal ${d.status === "exception" || d.status === "failed" ? "signal-red" : ""}"></span><span><strong>${esc(d.name)}</strong>
    <small>${descriptions[d.status]}</small></span>${icon("right", 14)}</a>`).join("") : '<p class="empty">要対応の案件はありません。</p>'}</div>
    <a class="attention-footer" href="#deals?status=attention">対応が必要な案件を見る ${icon("arrow", 14)}</a></section>`;
}
function feature(deals) {
  const d = deals.find(item => item.demo && item.name === "Atlas Robotics");
  if (!d) return `<section class="panel quickstart"><span class="asset-symbol">${icon("workflow", 24)}</span><h2>案件の審査を始める</h2>
    <p>申込条件と原資料を登録すると、Factoryが契約照合から審査メモ作成まで実行します。</p>${button("new", "案件を登録", "plus")}</section>`;
  return `<a class="feature" href="#deal/${d.id}/review" aria-label="${esc(d.name)} の案件を開く">
    <div class="feature-text"><span class="feature-label"><span class="feature-dash"></span>案件ファイル <b></b><span class="mono">${code(d.id)}</span></span>
    <h2>${esc(d.name)}</h2><p>${esc(d.project)}</p><span class="feature-link">案件を開く ${icon("arrow", 14)}</span></div>
    <span class="image-note">サンプル案件・参考イメージ</span></a>`;
}
export function overview() {
  const deals = model.db.deals;
  const amount = deals.reduce((sum, d) => sum + d.request_cents, 0);
  return `<div class="heading"><div><h1>ワークスペース概要</h1><p>ロボットファイナンスの案件と審査状況</p></div>${button("new", "新規案件", "plus", true)}</div>
    <section class="metrics" aria-label="案件集計">
    ${metric("申込総額", money(amount, true), "USD", "money", "#deals")}
    ${metric("登録案件", deals.length, "件", "layers", "#deals")}
    ${metric("上程可能", deals.filter(d => d.status === "ready").length, "件", "checkcircle", "#deals?status=ready")}
    ${metric("要対応", deals.filter(needsAction).length, "件", "alert", "#deals?status=attention")}</section>
    <div class="feature-grid">${feature(deals)}${attentionPanel(deals)}</div>
    <section class="panel"><div class="panel-title"><h2>案件パイプライン <span class="count">${deals.length}</span></h2>
    <a class="text-link" href="#deals">すべての案件 ${icon("arrow", 14)}</a></div>${table(deals.slice(0, 6))}</section>`;
}
export function table(deals) {
  if (!deals.length) return blank("該当する案件がありません", "検索条件を変更するか、新しい案件を登録してください。");
  return `<div class="table-scroll"><table class="deal-table"><thead><tr><th>案件名</th><th>融資タイプ</th><th class="numeric">申込額</th><th>資料</th><th>審査ステータス</th><th><span class="sr-only">詳細</span></th></tr></thead><tbody>
    ${deals.map(d => `<tr data-href="#deal/${d.id}/review"><td><a class="company" href="#deal/${d.id}/review">${glyph(d.id)}<span><strong>${esc(d.name)}</strong><small><span class="mono">${code(d.id)}</span> · ${esc(d.project)}</small></span></a></td>
    <td class="type-cell">${programs[d.program]}</td><td class="numeric mono amount-cell">${money(d.request_cents)}</td>
    <td><span class="doc-progress" aria-label="資料5件中${d.doc_count}件"><span class="segments" aria-hidden="true">${Array.from({length: 5}, (_, i) => `<i class="${i < d.doc_count ? "filled" : ""}"></i>`).join("")}</span><small class="mono">${d.doc_count}/5</small></span></td>
    <td>${badge(d.status)}</td><td class="end-cell">${icon("right", 14)}</td></tr>`).join("")}</tbody></table></div>`;
}
export function filteredDeals() {
  const q = filters.q.trim().toLowerCase();
  return model.db.deals.filter(d => {
    const searchable = [d.name, d.project, d.customer, code(d.id)].join(" ").toLowerCase();
    const stateMatch = filters.status === "attention" ? needsAction(d) : filters.status === "all" || d.status === filters.status;
    return stateMatch && (filters.program === "all" || d.program === filters.program) && searchable.includes(q);
  });
}
export function dealsPage() {
  return `<div class="heading"><div><h1>案件パイプライン</h1><p>申込条件・資料・審査結果を案件ごとに確認</p></div>${button("new", "新規案件", "plus", true)}</div>
    <section class="panel"><div class="filterbar"><label class="search-field">${icon("search")}<input id="filter-q" type="search" value="${esc(filters.q)}" aria-label="案件を検索" placeholder="案件名・顧客名で検索"></label>
    <label><span class="sr-only">融資タイプ</span><select id="filter-program"><option value="all">すべての融資タイプ</option>${Object.entries(programs).map(([k, v]) => `<option value="${k}" ${filters.program === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
    <label><span class="sr-only">審査ステータス</span><select id="filter-status">${Object.entries({ all: "すべてのステータス", attention: "要対応", ...Object.fromEntries([...new Set(["ready", ...model.db.deals.map(d => d.status)])].map(k => [k, statuses[k]])) }).map(([k, v]) => `<option value="${k}" ${filters.status === k ? "selected" : ""}>${v}</option>`).join("")}</select></label></div>
    <div id="deals-table">${table(filteredDeals())}</div></section>`;
}
export function factoryPage() {
  const runs = model.db.runs;
  const p = model.db.recipe.policy;
  return `<div class="heading factory-heading"><div><h1>Software Factory</h1><p>審査ワークフローと開発ジョブの実行履歴</p></div><div class="actions">${button("recipe", "審査ルール", "workflow")}${button("verify-rules", "ルールを検証", "play", true)}</div></div>
    <section class="panel recipe-strip"><div class="panel-title"><h2>${icon("workflow")}DDワークフロー</h2><span class="token mono">${esc(p.version)}</span></div>
    <div class="flow">${["資料照合", "適格性審査", "リスク審査", "条件試算", "メモ生成"].map((s,i) => `<span>${icon(["folder","filecheck","alert","chart","doc"][i])}${s}</span>`).join(icon("right", 14))}</div></section>
    <section class="panel"><div class="panel-title"><h2>実行履歴 <span class="count">${runs.length}</span></h2><span class="muted small">直近150件</span></div>
    ${runs.length ? `<div class="table-scroll"><table><thead><tr><th>実行対象</th><th>ジョブ</th><th>実行状態</th><th>判定</th><th>更新日時</th><th></th></tr></thead><tbody>
    ${runs.map(r => `<tr data-href="#run/${r.id}"><td><a class="company" href="#run/${r.id}"><span class="glyph run-glyph">${icon("terminal")}</span><span><strong>${esc(r.title)}</strong><small class="mono">${r.id.slice(0,8)}</small></span></a></td>
    <td>${r.kind === "diligence" ? "DD審査 · v" + r.revision : r.kind === "qualification" ? "受入検証" : "ルール開発"}</td><td>${badge(r.state)}</td><td>${r.verdict ? badge(r.verdict) : r.kind === "qualification" && r.state === "completed" ? "合格" : "—"}</td><td class="mono">${when(r.updated_at)}</td><td>${icon("right", 14)}</td></tr>`).join("")}</tbody></table></div>` :
    blank("実行履歴はまだありません", "案件詳細からDDを実行すると、各工程の結果を確認できます。")}</section>`;
}
