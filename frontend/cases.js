import { badge, blank, button, code, esc, glyph, icon, isCurrent, model, money, programs, scenarioNames, stages, statuses, when } from "./ui.js";

function facts(items) {
  return `<dl class="fact-list">${items.map(([k,v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
}
function exportsFor(run) {
  return `<details class="exports"><summary class="btn">${icon("download")}出力</summary><div class="dropdown">
    <a href="/api/runs/${run.id}/evidence.zip" download>原資料付き審査パッケージ（ZIP）</a>
    <a href="/api/runs/${run.id}/memo.md" download>審査メモ（Markdown）</a><a href="/api/runs/${run.id}/report.json" download>実行記録（JSON）</a></div></details>`;
}
function refs(checks) {
  const seen = new Set();
  return checks.refs.filter(r => r.id && !seen.has(r.id) && seen.add(r.id)).map(r =>
    `<button class="source-link" data-action="document" data-id="${r.id}" data-field="${esc(r.field)}">${icon("doc", 13)}${esc(r.name)} ${icon("external", 12)}</button>`).join("");
}
function checkTable(result) {
  const openItems = result.checks.filter(c => c.status !== "pass");
  return `<section class="panel"><div class="panel-title"><h2>要確認事項 <span class="count">${openItems.length}</span></h2></div>
    ${openItems.length ? openItems.map(c => `<div class="finding"><div>${badge(c.status)} <strong>${esc(c.title)}</strong></div><p>${esc(c.detail)}</p>
      <p class="followup">${esc(c.action)}</p><div class="source-links">${refs(c)}</div></div>`).join("") :
      '<div class="padded muted">現在の資料はすべての審査基準を満たしています。</div>'}</section>
    <section class="panel"><div class="panel-title"><h2>審査チェック <span class="count">${result.checks.length}</span></h2></div>
    ${["eligibility", "risk", "pricing"].map(stage => `<details class="check-group"><summary><span>${icon("right", 14)}${stages[stage]}</span>
    <small>${result.checks.filter(c => c.stage === stage && c.status === "pass").length} / ${result.checks.filter(c => c.stage === stage).length} 確認済み</small></summary>
    ${result.checks.filter(c => c.stage === stage).map(c => `<div class="check-item"><div><strong>${esc(c.title)}</strong>${badge(c.status)}</div><p>${esc(c.detail)}</p>
    <div class="source-links">${refs(c)}</div></div>`).join("")}</details>`).join("")}</section>`;
}
function reviewTab(d) {
  const r = d.run;
  if (!r || r.state !== "completed") {
    const active = r && ["queued","running","stopping"].includes(r.state);
    return `<div class="panel">${blank(active ? "Factoryで審査しています" : r ? "実行記録を確認してください" : "審査を始めましょう",
      active ? "完了すると、この画面に審査結果が表示されます。" : r ? r.message : "資料室から契約書や稼働台帳を登録すると、自動でDDが始まります。",
      r ? `<a class="btn" href="#run/${r.id}">実行記録を見る</a>` : `<a class="btn" href="#deal/${d.id}/room">資料室を開く</a>`)}</div>`;
  }
  const result = r.result;
  const decision = d.decisions.find(item => item.run_id === r.id);
  return `<div class="review-grid"><div class="stack">${checkTable(result)}</div><aside class="stack">
    <section class="panel"><div class="panel-title"><h2>審査メモ</h2>${exportsFor(r)}</div><div class="padded"><span class="small muted">自動判定 · 資料 v${result.deal.revision}</span>
    <div class="memo-verdict">${badge(result.verdict)}</div>${facts([["申込額", money(result.deal.request_cents)], ["審査基準内の申込額", money(result.economics.screened_request)], ["顧客", result.deal.customer], ["基準日", result.deal.as_of], ["審査ルール", result.policy.version]])}
    <a class="text-link" href="#run/${r.id}">実行記録 ${icon("arrow",14)}</a></div></section>
    <section class="panel"><div class="panel-title"><h2>担当者判定</h2></div><div class="padded">${decision ?
      `${badge(decision.action)}<p>${esc(decision.note)}</p><small class="muted">${esc(decision.actor)} · ${when(decision.created_at)}</small>` :
      `<p class="hint">審査メモを確認した担当者が、上程・差戻し・見送りを記録します。</p>${button("decide", "判定を記録", "edit", false, isCurrent(d) ? "" : "disabled")}`}</div></section>
    </aside></div>`;
}
function roomTab(d) {
  return `<section class="panel"><div class="panel-title"><h2>案件資料 <span class="count">${d.documents.length} / ${d.required.length}</span></h2>${button("upload", "資料を追加", "upload")}</div>
    <div class="table-scroll"><table><thead><tr><th>資料区分</th><th>ファイル名</th><th>登録版</th><th>更新日時</th><th></th></tr></thead><tbody>
    ${d.required.map(k => {
      const doc = d.documents.find(f => f.kind === k);
      return `<tr><td><span class="row-label">${icon("doc")}${esc(model.db.categories[k])}</span></td>
      <td>${doc ? `<button class="link-button" data-action="document" data-id="${doc.id}">${esc(doc.name)}</button>` : '<span class="badge amber"><b></b>未提出</span>'}</td>
      <td class="mono">${doc ? "v" + doc.revision : "—"}</td><td class="mono">${when(doc?.created_at)}</td>
      <td>${button("upload", doc ? "差し替え" : "追加", doc ? "" : "plus", false, `data-kind="${k}"`)}</td></tr>`;
    }).join("")}</tbody></table></div></section>
    <section class="info-note">${icon("filecheck", 20)}<div><strong>資料の登録と再審査</strong><p>登録時にDDが実行されます。差し替え前の資料は過去の実行記録から確認できます。各区分の記入例は追加画面からダウンロードできます。</p></div></section>`;
}
function priceTab(d) {
  const r = d.run?.result;
  if (!r) return `<div class="panel">${blank("試算はまだありません", "案件のDDを実行すると、計算結果を確認できます。")}</div>`;
  const e = r.economics, terms = r.deal, build = terms.program === "build";
  const scenarios = e.scenarios, s = scenarios.find(s => s.name === model.scenario) || scenarios[0];
  const metrics = build ? [["申込額", money(terms.request_cents)], ["原価に基づく上限", money(e.max_advance)], ["初回月次返済額", money(e.payment)]] :
    [["残存固定ハード料金", money(e.remaining_payments)], ["検収一致分の当初対価", money(e.accepted_upfront)], ["審査基準内の申込額", money(e.screened_request)]];
  return `<div class="price-metrics">${metrics.map(([k,v]) => `<div><span>${k}</span><strong>${v}</strong></div>`).join("")}</div>
    <div class="review-grid"><section class="panel"><div class="panel-title"><h2>回収額のストレス分析</h2></div><div class="padded">
    ${s ? `<div class="segmented">${scenarios.map(row => `<button data-action="scenario" data-name="${row.name}" aria-pressed="${row.name === s.name}">${scenarioNames[row.name]}</button>`).join("")}</div>
    <div class="scenario-figure"><span>${build ? "返済余力（DSCR）" : "留保控除後の当初対価"}</span><strong class="mono">${build ? (s.dscr_bps / 10000).toFixed(2) + "×" : money(s.upfront)}</strong>
    <small>回収額の減少 ${s.haircut_bps / 100}%${build ? "" : " · 全契約台数を検収した場合"}</small></div>
    ${facts(build ? [["月間回収額", money(s.receipts)], ["運営費控除後の返済原資", money(s.available)], ["最大月次返済額", money(e.peak_payment)], ["返済後の月間収支", money(s.net)]] :
      [["対象の月間固定料金", money(s.receipts)], ["買取価格（現在価値）", money(s.purchase)], ["留保対価", money(s.deferred)], ["初期支払額", money(s.upfront)]])}` :
      '<p class="empty">試算に必要な契約条件・収支資料が不足しています。</p>'}</div></section>
    <section class="panel"><div class="panel-title"><h2>計算前提</h2></div><div class="padded">${facts([
      ["基準日", terms.as_of], [build ? "固定金利（年率）" : "割引利回り（年率）", terms.rate_bps / 100 + "%"],
      [build ? "返済期間" : "留保率", build ? terms.tenor + " か月" : terms.holdback_bps / 100 + "%"],
      ["契約残存期間", e.contract_months ? e.contract_months + " か月" : "未確認"], ["固定ハード料金 / 月", money(e.monthly_hardware)],
      ["サービス料金 / 月", money(e.monthly_service)]])}
    <p class="hint">${build ? "元利均等・月末払い。DSCRは運営費控除後の月間回収額を、期間中の最大月次返済額で割った値です。" :
      "月末払いの固定ハード料金を月次割引し、留保分を控除します。サービス料金と設備残価は買取価格に含めません。"}</p></div></section></div>
    ${build ? `<section class="panel balance-panel"><div class="panel-title"><h2>元金残高の推移</h2><span class="muted small">月末残高 · USD</span></div>
      <div class="balance-chart"><canvas id="balance-plot" height="140" role="img" aria-label="元金残高は${money(terms.request_cents)}から${e.schedule.length}か月でゼロになります。月別の値は返済表に掲載しています。"></canvas></div></section>
      <details class="panel schedule"><summary>月次返済表 <span class="muted">${e.schedule.length} か月</span>${icon("down")}</summary><div class="table-scroll"><table><thead><tr><th>月</th><th>元金</th><th>利息</th><th>月次返済額</th><th>期末残高</th></tr></thead><tbody>
      ${e.schedule.map(row => `<tr><td>${row.month}</td>${["principal","interest","payment","balance"].map(k => `<td class="mono">${money(row[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>` : ""}`;
}
export function drawBalance() {
  const canvas = document.querySelector("#balance-plot");
  if (!canvas) return;
  const result = model.deal.run.result;
  const balances = [result.deal.request_cents, ...result.economics.schedule.map(row => row.balance)];
  const width = canvas.clientWidth, height = 140, dpr = window.devicePixelRatio || 1;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr,dpr);
  const css = getComputedStyle(document.documentElement);
  const left = 64, right = width - 12, top = 12, bottom = height - 22;
  ctx.font = "10px ui-monospace, monospace";
  ctx.textBaseline = "middle";
  for (const step of [0,0.5,1]) {
    const y = top + (bottom-top)*step;
    ctx.strokeStyle = css.getPropertyValue("--line");
    ctx.beginPath(); ctx.moveTo(left,y); ctx.lineTo(right,y); ctx.stroke();
    ctx.fillStyle = css.getPropertyValue("--muted"); ctx.fillText(money(Math.round(balances[0]*(1-step)),true),0,y);
  }
  const points = balances.map((value,i) => [left+(right-left)*i/(balances.length-1), bottom-(bottom-top)*value/balances[0]]);
  ctx.beginPath(); points.forEach(([x,y],i) => { if (i) ctx.lineTo(x,y); else ctx.moveTo(x,y); });
  ctx.strokeStyle = css.getPropertyValue("--fg"); ctx.lineWidth = 2; ctx.stroke();
  ctx.lineTo(right,bottom); ctx.lineTo(left,bottom); ctx.closePath();
  const gradient = ctx.createLinearGradient(0,top,0,bottom);
  gradient.addColorStop(0,"rgba(128,128,136,.22)"); gradient.addColorStop(1,"rgba(128,128,136,.02)");
  ctx.fillStyle = gradient; ctx.fill();
  ctx.fillStyle = css.getPropertyValue("--muted"); ctx.fillText("0",left,height-7);
  ctx.textAlign = "right"; ctx.fillText((balances.length-1)+" か月",right,height-7);
}
function historyTab(d) {
  return `<section class="panel"><div class="panel-title"><h2>この案件の実行履歴</h2></div>${d.history.length ?
    d.history.map(r => `<a class="history-row" href="#run/${r.id}">${icon("terminal")}<strong class="mono">${r.id.slice(0,8)}</strong><span>資料 v${r.revision}</span>
    ${badge(r.state)}<small>${when(r.created_at)}</small>${icon("right",14)}</a>`).join("") : blank("実行履歴はありません", "DDを実行するとここに記録されます。")}</section>`;
}
export function casePage(d, tab) {
  const row = model.db.deals.find(row => row.id === d.id);
  const isBusy = ["queued","running","stopping"].includes(d.run?.state);
  const tabs = { review:"審査結果", pricing:"条件試算", room:"資料室", history:"履歴" };
  if (!Object.hasOwn(tabs, tab)) tab = "review";
  const stale = d.run?.result && !isCurrent(d);
  return `<div class="breadcrumb"><a href="#deals">案件</a>${icon("right",12)}<span class="mono">${code(d.id)}</span>${d.demo ? '<span class="demo-tag">サンプル</span>' : ""}</div>
    <div class="heading case-heading"><div><div class="title-line">${glyph(d.id)}<h1>${esc(d.name)}</h1>${badge(row?.status || "new")}</div>
    <p>${esc(d.project)} <span class="divider-dot">·</span> ${programs[d.program]} <span class="divider-dot">·</span> ${money(d.request_cents)}</p></div>
    <div class="actions">${button("edit", "条件を編集", "edit")}${button("queue", isBusy ? "実行中" : "DDを実行", "play", true, isBusy ? "disabled" : "")}</div></div>
    <nav class="tabs" aria-label="案件詳細">${Object.entries(tabs).map(([k,v]) => `<a href="#deal/${d.id}/${k}" ${tab === k ? 'aria-current="page"' : ""}>${v}${k === "room" ? `<small>${d.documents.length}</small>` : ""}</a>`).join("")}</nav>
    ${stale ? '<div class="notice">資料・条件または審査ルールが更新されています。表示中の結果は前回実行時のものです。最新の条件でDDを実行してください。</div>' : ""}
    ${{review: reviewTab, pricing: priceTab, room: roomTab, history: historyTab}[tab](d)}`;
}
export function runPage(r) {
  const dd = r.kind === "diligence", qa = r.kind === "qualification", spec = r.payload;
  const events = r.events.filter(e => !["checkpoint","usage","agent"].includes(e.kind));
  return `<div class="breadcrumb"><a href="#factory">Software Factory</a>${icon("right",12)}<span class="mono">${r.id.slice(0,8)}</span></div>
    <div class="heading"><div><div class="title-line"><h1>${esc(r.title)}</h1>${badge(r.state)}</div><p>${dd ? "デューデリジェンス" : qa ? "受入検証" : "審査ルールの開発"} · 実行 <span class="mono">${r.id.slice(0,8)}</span> · ${when(r.created_at)}</p></div>
    <div class="actions">${["failed","stopped"].includes(r.state) ? button("retry", "再試行", "play") : ""}
    ${["queued","running"].includes(r.state) ? button("stop", "実行を停止", "") : ""}
    ${dd && r.result ? exportsFor(r) : ""}${dd ? `<a class="btn" href="#deal/${spec.deal.id}/review">案件を開く ${icon("arrow",14)}</a>` : ""}</div></div>
    <div class="review-grid"><section class="panel"><div class="panel-title"><h2>実行ログ</h2><span class="count">${events.length}</span></div><ol class="timeline">
    ${events.map(e => `<li><i></i><div><strong>${e.kind === "stage" ? stages[e.detail.stage] : ({queued:"ジョブ受付",running:"実行開始",completed:"完了",failed:"実行エラー",stopped:"停止",decision:"担当者判定"})[e.kind] || esc(e.kind)}</strong>
      <time class="mono">${when(e.time)}</time><p>${esc(({queued:"ワーカーに実行を依頼しました。",running:"入力スナップショットで処理を開始しました。"})[e.kind] || e.message)}</p></div></li>`).join("")}</ol></section>
    <aside class="panel"><div class="panel-title"><h2>実行情報</h2></div><div class="padded">${facts(dd ? [["案件", code(spec.deal.id)], ["資料の版", "v" + spec.deal.revision], ["ルール", spec.recipe.policy.version], ["試行回数", r.attempt],
      ["自動判定", statuses[r.result?.verdict] || "処理待ち"]] : qa ? [["ルール",spec.recipe.policy.version],["ケース数",spec.acceptance.checks.length],["結果",r.result ? r.message : "処理待ち"]] : [["ブランチ", spec.branch], ["ベース", spec.base_sha?.slice(0,12)], ["候補", r.result?.head_sha?.slice(0,12) || "—"]])}
      ${dd || qa ? `<small class="muted">ルール SHA-256</small><p class="hash">${esc(spec.recipe.hash)}</p>` : ""}</div></aside></div>
    ${dd && r.result ? `<section class="panel"><div class="panel-title"><h2>実行時の原資料</h2></div><div class="padded source-links">
      ${r.result.manifest.map(f => `<button class="btn" data-action="document" data-id="${f.id}">${icon("doc")}${esc(f.name)}</button>`).join("") || "資料の登録はありません。"}</div></section>
      ${checkTable(r.result)}` : ""}
    ${qa && r.result ? `<section class="panel balance-panel"><div class="panel-title"><h2>受入ケースの検証結果</h2></div>
      ${r.result.checks.map(c => `<details class="check-group"><summary><span>${icon("right",14)}${esc(c.name)}</span>${badge(c.passed ? "pass" : "fail")}</summary>
      <div class="table-scroll"><table><thead><tr><th>出力項目</th><th>期待値</th><th>実測値</th></tr></thead><tbody>
      ${c.observations.map(o => `<tr><td class="mono">${esc(o.path)}</td><td>${esc(JSON.stringify(spec.acceptance.checks.find(k => k.name === c.name).expected[o.path]))}</td><td>${o.missing ? "未出力" : esc(JSON.stringify(o.actual))}</td></tr>`).join("")}</tbody></table></div></details>`).join("")}</section>` : ""}
    ${!dd && !qa && r.result ? `<details class="panel schedule"><summary>開発結果と検証記録 ${icon("down")}</summary><pre>${esc(JSON.stringify(r.result,null,2))}</pre></details>` : ""}`;
}
