import { api, badge, button, code, esc, glyph, icon, isCurrent, model, money, programs, statuses, toast } from "./ui.js";

const dialog = document.querySelector("#dialog");
const content = document.querySelector("#dialog-body");
let selectedDocument;
let extractionCandidates = [];
export function closeDialog() { dialog.close(); }

function openDialog(title, body, wide = false) {
  dialog.classList.toggle("wide", wide);
  content.innerHTML = `<div class="dialog-title"><h2 id="dialog-heading">${esc(title)}</h2><button type="button" class="icon-button" aria-label="閉じる" data-action="close">${icon("close",18)}</button></div>${body}`;
  dialog.setAttribute("aria-labelledby", "dialog-heading");
  const form = content.querySelector("form");
  if (form && model.deal) {
    form.dataset.deal = model.deal.id;
    form.dataset.revision = model.deal.revision;
    form.dataset.run = model.deal.last_run || "";
  }
  if (!dialog.open) dialog.showModal();
  content.scrollTop = 0;
}
function formEnd(submit) {
  return `<p class="error form-error" role="alert" hidden></p><div class="dialog-actions">${button("close", "キャンセル")}<button class="btn primary" type="submit">${esc(submit)}</button></div></form>`;
}
function field(key, label, val = "", attrs = "") {
  return `<label class="field">${label}<input name="${key}" value="${esc(val)}" ${attrs} required></label>`;
}
function today() {
  const d = new Date();
  return [d.getFullYear(), String(d.getMonth()+1).padStart(2,"0"), String(d.getDate()).padStart(2,"0")].join("-");
}
export function termsDialog(edit = false) {
  const d = edit ? model.deal : {};
  const program = d.program || "build";
  openDialog(edit ? "申込条件を編集" : "新規案件", `<form id="terms-form" data-edit="${edit}"><div class="form-body">
    <fieldset class="program-picker"><legend>融資タイプ</legend>${Object.entries(programs).map(([k,v]) => `<label><input type="radio" name="program" value="${k}" ${k === program ? "checked" : ""} ${edit && k !== program ? "disabled" : ""}>
      <span>${icon(k === "build" ? "box" : "layers",18)}<strong>${v}</strong><small>${k === "build" ? "契約に基づく製造・設置費" : "検収後の固定ハード料金"}</small></span></label>`).join("")}</fieldset>
    <div class="form-grid">${field("name","メーカー名",d.name,'maxlength="80" placeholder="例 Atlas Robotics"')}
    ${field("customer","契約先の顧客名",d.customer,'maxlength="100" placeholder="契約書の法人名"')}</div>
    ${field("project","案件名",d.project,'maxlength="150" placeholder="例 物流センター向け搬送ロボット"')}
    <div class="form-grid">${field("requested","申込額（USD）",edit ? d.request_cents/100 : "",'type="number" min="0.01" max="100000000000" step=".01"')}
    ${field("as_of","審査基準日",d.as_of || today(),'type="date"')}</div>
    <div class="form-grid">${field("rate",'<span id="rate-label">固定金利（年率%）</span>',edit ? d.rate_bps/100 : 13,'type="number" min="0" max="100" step=".01"')}
    <label class="field" id="tenor-field">返済期間（か月）<input name="tenor" type="number" min="1" max="240" value="${d.tenor || 36}"></label>
    <label class="field" id="holdback-field">留保率（%）<input name="holdback" type="number" min="0" max="100" step=".01" value="${d.holdback_bps == null ? 10 : d.holdback_bps/100}"></label></div>
    ${!edit ? `<div class="import-line">${icon("upload",14)}<label class="file-link" tabindex="0">案件パッケージから取り込む<input id="import-file" type="file" accept=".json" class="sr-only"></label>
      <a href="/api/examples/build" download>記入例</a></div>` : ""}</div>${formEnd(edit ? "変更を保存" : "案件を作成")}`);
  updateProgram(program, false);
}
export function updateProgram(program, resetRate = true) {
  const build = program === "build";
  for (const [id, show] of [["tenor-field", build], ["holdback-field", !build]]) {
    const label = document.querySelector("#" + id);
    label.hidden = !show;
    const input = label.querySelector("input");
    input.disabled = !show;
    input.required = show;
  }
  document.querySelector("#rate-label").textContent = build ? "固定金利（年率%）" : "買取利回り（年率%）";
  if (resetRate) document.querySelector('[name="rate"]').value = build ? 13 : 10;
}
export function uploadDialog(kind) {
  const d = model.deal;
  openDialog("審査資料を登録", `<form id="upload-form"><div class="form-body"><p class="hint">${esc(d.name)} · ${code(d.id)} · 資料 v${d.revision}</p>
    <label class="field">資料区分<select name="kind" id="upload-kind">${d.required.map(k => `<option value="${k}" ${k === kind ? "selected" : ""}>${model.db.categories[k]}</option>`).join("")}</select></label>
    <div class="upload-zone">${icon("upload",24)}<label for="upload-file">原資料を選択</label><input id="upload-file" name="file" type="file" required></div>
    <div id="upload-guide"></div></div>${formEnd("保存してDDを実行")}`);
  updateUpload();
}
export function updateUpload() {
  const d = model.deal, kind = document.querySelector("#upload-kind").value;
  const structured = ["bom","fleet","acceptance"].includes(kind);
  const file = document.querySelector("#upload-file");
  file.value = "";
  file.accept = structured ? ".csv" : ".pdf,.txt,.md,.json";
  const old = d.documents.find(f => f.kind === kind);
  document.querySelector("#upload-guide").innerHTML = `<p class="hint">${structured ? "UTF-8のCSV明細。1行を1機体または1原価項目として読み取ります。" :
    "PDF・テキストは「項目名: 値」の行から、JSONは項目キーから抽出します。読み取れない項目は未確認として記録します。"}（最大4 MiB）</p>
    ${old ? `<p class="hint">差し替え対象 <strong>${esc(old.name)}</strong></p>` : ""}<a class="text-link" href="/api/examples/${d.program}/${kind}" download>${icon("download",14)} この区分の記入例</a>`;
}
export function decisionDialog() {
  const d = model.deal;
  if (!isCurrent(d)) return;
  openDialog("担当者判定を記録", `<form id="decision-form"><div class="form-body"><p class="hint">${esc(d.name)} · 資料 v${d.revision} · 実行 ${d.run.id.slice(0,8)}</p>
    <label class="field">判定<select name="action">${d.run.result.verdict === "ready" ? '<option value="advance">上程</option>' : ""}<option value="return">差戻し</option><option value="decline">見送り</option></select></label>
    ${field("actor","担当者名","","maxlength=80 autocomplete=name")}
    <label class="field">判断理由<textarea name="note" maxlength="1500" rows="3" required></textarea></label></div>${formEnd("判定を記録")}`);
}
export async function documentDialog(id, focus) {
  const d = await api("/api/documents/" + id);
  selectedDocument = d;
  const schema = model.db.fields[d.kind] || {};
  const facts = Object.entries(d.facts);
  const canExtract = model.deal?.documents.some(file => file.id === d.id) &&
    Object.keys(schema).some(k => !(k in d.facts)) && d.pages.some(p => p.trim());
  const fmt = (key, val) => {
    const type = schema[key]?.[1];
    if (type === "money") return money(val);
    if (type === "pct") return val / 100 + "%";
    if (type === "bool") return val ? "はい" : "いいえ";
    return val;
  };
  openDialog(d.name, `<div class="form-body"><div class="between"><span class="token">${model.db.categories[d.kind]} · v${d.revision}</span>
    <a class="btn" href="/api/documents/${d.id}/original" download>${icon("download")}原本</a></div>
    ${facts.length ? `<table class="extracted"><thead><tr><th>抽出項目</th><th>値</th><th>原本上の位置</th></tr></thead><tbody>${facts.map(([k,v]) =>
      `<tr ${k === focus ? 'class="focused"' : ""}><td>${esc(schema[k]?.[0] || k)}</td><td>${esc(fmt(k,v))}</td><td class="mono">${esc(d.locations[k])}</td></tr>`).join("")}</tbody></table>` :
      `<p class="hint">${d.rows.length ? d.rows.length + " 行の明細を読み取りました。" : "自動抽出できた項目はありません。本文を確認してください。"}</p>`}
    <details class="original-text" ${!facts.length ? "open" : ""}><summary>原本のテキスト</summary>${d.pages.map((page,i) =>
      `<small>p.${i+1}</small><pre>${esc(page.slice(0,20000) || "テキストなし")}</pre>`).join("")}</details>
    ${canExtract ? button("extract", "原文から不足項目を補う", "filecheck") : ""}
    <div><small class="muted">原本 SHA-256</small><p class="hash">${esc(d.sha256)}</p></div></div>`, true);
}
export function extractDialog() {
  const doc = selectedDocument, schema = model.db.fields[doc.kind];
  extractionCandidates = [];
  const missing = Object.keys(schema).filter(k => !(k in doc.facts));
  openDialog("原文と審査項目の照合", `<form id="annotations-form"><div class="form-body">
    <p class="hint">${esc(doc.name)} · 原文の引用と採用値を確認して資料に追加します。</p>
    <div class="extract-proposal">${button("propose","Codexで抽出候補を作成","bolt")}
    <small class="hint">この操作で、この資料の本文をログイン済みのCodexに送信します。</small></div>
    <div id="proposals"></div><div id="transcription"><label class="field">審査項目<select name="field">${missing.map(k => `<option value="${k}">${esc(schema[k][0])}</option>`).join("")}</select></label>
    <div class="form-grid">${field("value","採用値","","placeholder=\"数値・法人名・true / false\"") }${field("page","引用ページ",1,`type="number" min="1" max="${doc.pages.length}"`)}</div>
    <label class="field">根拠となる原文<textarea name="quote" rows="2" minlength="2" maxlength="600" required></textarea></label></div>
    <details class="original-text"><summary>原本を参照</summary>${doc.pages.map((p,i) => `<small>p.${i+1}</small><pre>${esc(p.slice(0,30000))}</pre>`).join("")}</details>
    ${field("actor","確認者名","","maxlength=80 autocomplete=name")}</div>${formEnd("採用してDDを再実行")}`, true);
}
export async function getProposals() {
  const form = document.querySelector("#annotations-form");
  const doc = selectedDocument;
  const box = form.querySelector("#proposals");
  box.textContent = "原文と抽出候補を照合しています…";
  try {
    const result = await api("/api/documents/"+doc.id+"/propose",{});
    if (!form.isConnected || !dialog.open) return;
    extractionCandidates = result.candidates;
    if (!extractionCandidates.length) {
      box.textContent = "原文で裏付けられる候補がありません。下の欄から入力できます。";
      return;
    }
    box.innerHTML = `<strong>採用する候補を選択</strong>${extractionCandidates.map((c,i) =>
      `<label class="candidate"><input type="checkbox" name="candidate" value="${i}"><span><strong>${esc(model.db.fields[doc.kind][c.field][0])} · ${esc(c.value)}</strong>
      <small>p.${c.page}「${esc(c.quote)}」</small></span></label>`).join("")}`;
    const manual = form.querySelector("#transcription");
    manual.hidden = true;
    manual.querySelectorAll("input,select,textarea").forEach(el => { el.disabled=true; });
  } catch (err) {
    box.textContent = err.message;
  }
}
export function searchDialog() {
  openDialog("案件を検索", `<div class="form-body"><label class="search-field">${icon("search")}<input id="global-search" type="search" aria-label="案件名、顧客名、案件ID" placeholder="案件名、顧客名、案件ID…" autocomplete="off"></label><div id="search-results"></div></div>`);
  updateSearch("");
  document.querySelector("#global-search").focus();
}
export function updateSearch(q) {
  const results = model.db.deals.filter(d => [d.name,d.customer,d.project,code(d.id)].join(" ").toLowerCase().includes(q.toLowerCase().trim())).slice(0,12);
  document.querySelector("#search-results").innerHTML = results.map(d => `<a class="search-result" href="#deal/${d.id}/review" data-action="search-go">
    ${glyph(d.id)}<span><strong>${esc(d.name)}</strong><small>${code(d.id)} · ${esc(d.customer)}</small></span>${icon("right",14)}</a>`).join("") || '<p class="empty">該当する案件はありません。</p>';
}
export function guideDialog(policyOnly = false) {
  const p = model.db.recipe.policy;
  openDialog(policyOnly ? "審査ルール" : "ワークスペースの使い方", `<div class="form-body guide">
    ${policyOnly ? "" : `<ol><li><strong>案件を登録</strong><p>融資タイプ、申込額、顧客、金利と審査基準日を入力します。</p></li>
    <li><strong>資料室に原資料を追加</strong><p>Factoryが資料・契約・リスクを照合し、条件試算と審査メモを作成します。</p></li>
    <li><strong>根拠を確認して判定</strong><p>指摘から元の資料を開き、上程・差戻し・見送りを記録します。</p></li></ol>`}
    <h3>審査の前提 <span class="token mono">${esc(p.version)}</span></h3><p>設備導入融資は製造・設置原価の${p.max_ltc_bps/100}%を上限とし、回収額${p.scenarios.downside/100}%減少時のDSCRに${(p.min_stress_dscr_bps/10000).toFixed(2)}倍以上を求めます。</p>
    <p>債権買取は正式検収済みの固定ハード料金を対象に、残存${p.min_stream_months}か月以上を確認します。留保額は当初対価から控除します。</p>
    <p class="hint">金利・閾値はこのワークスペースの審査前提です。サンプルの契約・財務・稼働記録は架空です。</p>
    <div class="rule-links"><a href="https://avoutcapital.com/deals/deal-003" rel="noreferrer" target="_blank">Avout の設備融資例 ${icon("external",13)}</a>
    <a href="https://spotlightcapital.com/#faq" rel="noreferrer" target="_blank">Spotlight の買取条件 ${icon("external",13)}</a></div>
    <div class="rule-links"><a href="/api/examples/build" download>設備融資の記入例（JSON）</a><a href="/api/examples/stream" download>債権買取の記入例（JSON）</a></div></div>`);
}
export async function submitForm(form) {
  const fields = Object.fromEntries(new FormData(form));
  const d = {id:Number(form.dataset.deal),revision:Number(form.dataset.revision)};
  if (form.id === "terms-form") {
    if (form.dataset.edit === "true") {
      await api("/api/deals/"+d.id+"/terms", { ...fields, revision: d.revision });
      toast("申込条件を保存しました。");
      return "#deal/" + d.id + "/review";
    }
    const result = await api("/api/deals", fields);
    toast("案件を作成しました。資料を登録できます。");
    return "#deal/" + result.id + "/room";
  }
  if (form.id === "upload-form") {
    const file = fields.file;
    if (!file || !file.size || file.size > 4*1024*1024) throw new Error("4 MiB以内のファイルを選択してください。");
    const b64 = await new Promise((resolve,reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(",")[1]);
      reader.onerror = () => reject(new Error("ファイルを読み取れませんでした。"));
      reader.readAsDataURL(file);
    });
    await api("/api/deals/"+d.id+"/documents", { revision: d.revision, documents: [{kind:fields.kind, name:file.name, base64:b64}] });
    toast("資料を保存し、DDを開始しました。");
    return "#deal/" + d.id + "/review";
  }
  if (form.id === "decision-form") {
    await api("/api/deals/"+d.id+"/decision", {...fields, revision:d.revision, run_id:form.dataset.run});
    toast("担当者判定を記録しました。");
    return "#deal/" + d.id + "/review";
  }
  if (form.id === "annotations-form") {
    const selections = extractionCandidates.length
      ? new FormData(form).getAll("candidate").map(i => extractionCandidates[Number(i)])
      : [{field:fields.field,value:fields.value,quote:fields.quote,page:Number(fields.page)}];
    if (!selections.length) throw new Error("採用する候補を選んでください。");
    await api("/api/deals/"+d.id+"/annotations", {revision:d.revision,document_id:selectedDocument.id,actor:fields.actor,selections});
    toast("引用と確認者を記録し、DDを開始しました。");
    return "#deal/" + d.id + "/review";
  }
}
export async function importFile(file) {
  if (file.size > 24*1024*1024) throw new Error("パッケージが大きすぎます。");
  const result = await api("/api/import", JSON.parse(await file.text()));
  toast("案件資料を取り込み、DDを開始しました。");
  return "#deal/" + result.id + "/review";
}
