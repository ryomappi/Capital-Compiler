import { api, esc, icon, model, toast } from "./ui.js";
import { dealsPage, factoryPage, filteredDeals, filters, overview, table } from "./overview.js";
import { casePage, drawBalance, runPage } from "./cases.js";
import { closeDialog, decisionDialog, documentDialog, extractDialog, getProposals, guideDialog, importFile, searchDialog, submitForm, termsDialog,
  updateProgram, updateSearch, updateUpload, uploadDialog } from "./dialogs.js";

const main = document.querySelector("#main"), dialog = document.querySelector("#dialog");
let sequence = 0, pollTimer;
function theme(mode) {
  document.documentElement.dataset.theme = mode;
  document.querySelector('[data-action="theme"]').innerHTML = icon(mode === "dark" ? "sun" : "moon");
  drawBalance();
  try { localStorage.setItem("cc-theme", mode); } catch {}
}
document.querySelectorAll("[data-icon]").forEach(node => { node.outerHTML = icon(node.dataset.icon); });
try { theme(localStorage.getItem("cc-theme") || "light"); } catch { theme("light"); }

async function render({ navigation = false, background = false } = {}) {
  const ticket = ++sequence;
  clearTimeout(pollTimer);
  const hash = location.hash.slice(1) || "overview";
  const [route, query] = hash.split("?");
  const [page, id, tab] = route.split("/");
  const current = ["deal", "deals"].includes(page) ? "deals" : ["factory", "run"].includes(page) ? "factory" : "overview";
  if (navigation) {
    if (dialog.open) closeDialog();
    model.scenario = "base";
    if (page === "deals") Object.assign(filters, {q:"", program:"all", status:new URLSearchParams(query).get("status") || "all"});
  }
  try {
    const detailPage = page === "deal" || page === "run";
    const [db, detail] = await Promise.all([api("/api/workspace"), detailPage ?
      api((page === "deal" ? "/api/deals/" : "/api/runs/") + encodeURIComponent(id)) : null]);
    if (ticket !== sequence) return;
    model.db = db;
    model.deal = page === "deal" ? detail : null;
    model.run = page === "run" ? detail : null;
    const connection = document.querySelector("#connection");
    connection.classList.remove("offline");
    connection.innerHTML = '<span class="dot"></span>ローカル環境';
    document.querySelectorAll("[data-nav]").forEach(link => {
      if (link.dataset.nav === current) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
    });
    const open = background ? [...main.querySelectorAll("details")].map(el => el.open) : [];
    if (page === "deal") main.innerHTML = casePage(detail, tab);
    else if (page === "run") main.innerHTML = runPage(detail);
    else if (page === "deals") main.innerHTML = dealsPage();
    else if (page === "factory") main.innerHTML = factoryPage();
    else main.innerHTML = overview();
    drawBalance();
    main.querySelectorAll("details").forEach((el,i) => { if (open[i]) el.open = true; });
    document.title = (detail?.name || detail?.title || ({factory:"Software Factory",deals:"案件",overview:"概要"})[page] || "概要") + " · Capital Compiler";
    if (navigation) { window.scrollTo(0,0); main.focus({preventScroll:true}); }
    if (db.runs.some(r => ["queued","running","stopping"].includes(r.state)) ||
        (page === "deal" && ["queued","running","stopping"].includes(detail.run?.state)) ||
        (page === "run" && ["queued","running","stopping"].includes(detail.state))) {
      pollTimer = setTimeout(() => render({background:true}), 650);
    }
  } catch (err) {
    if (ticket !== sequence) return;
    main.innerHTML = `<section class="panel blank-state"><h2>画面を読み込めませんでした</h2><p>${esc(err.message)}</p><button class="btn" data-action="refresh">再読み込み</button><a class="text-link" href="#overview">概要へ戻る</a></section>`;
    const connection = document.querySelector("#connection");
    connection.classList.add("offline");
    connection.textContent = "接続を確認";
  }
}
function go(hash) {
  if (dialog.open) closeDialog();
  if (location.hash === hash) return render();
  location.hash = hash;
}
function showError(form, err) {
  const node = form?.querySelector(".form-error");
  if (node) { node.hidden = false; node.textContent = err.message; }
  else toast(err.message);
}
const actions = {
  new: () => termsDialog(), edit: () => termsDialog(true), search: searchDialog,
  guide: () => guideDialog(), recipe: () => guideDialog(true), close: closeDialog, "search-go": closeDialog,
  theme: () => theme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"),
  decide: decisionDialog, upload: el => uploadDialog(el.dataset.kind), document: el => documentDialog(el.dataset.id, el.dataset.field),
  extract: extractDialog, propose: getProposals,
  "verify-rules": async () => { const r=await api("/api/factory/verify",{}); return go("#run/"+r.id); },
  scenario: el => {
    model.scenario = el.dataset.name;
    main.innerHTML = casePage(model.deal,"pricing");
    drawBalance();
    main.querySelector('[data-name="'+model.scenario+'"]')?.focus({preventScroll:true});
  },
  refresh: () => render(),
  queue: async () => {
    const d = model.deal;
    await api("/api/deals/"+d.id+"/runs", {revision:d.revision});
    toast("DDを開始しました。");
    return render();
  },
  retry: async () => { await api("/api/runs/"+model.run.id+"/retry",{}); return render(); },
  stop: async () => { await api("/api/runs/"+model.run.id+"/stop",{}); return render(); },
};
document.addEventListener("click", async event => {
  const trigger = event.target.closest("[data-action]");
  if (trigger) {
    const handler = actions[trigger.dataset.action];
    if (!handler) return;
    const isButton = trigger.tagName === "BUTTON";
    if (isButton) trigger.disabled = true;
    try { await handler(trigger); }
    catch (err) { toast(err.message); }
    finally { if (isButton) trigger.disabled = false; }
  } else if (!event.target.closest("a,button,input,select,label,summary")) {
    const row = event.target.closest("[data-href]");
    if (row) location.hash = row.dataset.href;
  }
});
dialog.addEventListener("click", event => {
  if (event.target !== dialog) return;
  const bounds = dialog.getBoundingClientRect();
  if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) closeDialog();
});
document.addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.target, submit = form.querySelector('[type="submit"]');
  if (!submit || submit.disabled) return;
  submit.disabled = true;
  try {
    const destination = await submitForm(form);
    if (destination) await go(destination);
  } catch (err) { showError(form, err); }
  finally { submit.disabled = false; }
});
function filterView() {
  document.querySelector("#deals-table").innerHTML = table(filteredDeals());
}
document.addEventListener("input", e => {
  if (e.target.id === "filter-q") { filters.q = e.target.value; filterView(); }
  if (e.target.id === "global-search") updateSearch(e.target.value);
});
document.addEventListener("change", async e => {
  const el = e.target;
  if (el.name === "program") updateProgram(el.value);
  if (el.id === "upload-kind") updateUpload();
  if (["filter-program","filter-status"].includes(el.id)) { filters[el.id.slice(7)] = el.value; filterView(); }
  if (el.id === "import-file" && el.files.length) {
    el.disabled = true;
    try { await go(await importFile(el.files[0])); }
    catch (err) { showError(el.closest("form"),err); }
    finally { el.disabled = false; el.value = ""; }
  }
});
document.addEventListener("keydown", e => {
  if (e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey) && model.db) {
    e.preventDefault();
    if (!dialog.open) searchDialog();
  } else if (e.key === "Enter" && e.target.id === "global-search") {
    e.preventDefault(); document.querySelector("#search-results a")?.click();
  }
});
window.addEventListener("hashchange", () => render({navigation:true}));
window.addEventListener("resize", drawBalance);
render({navigation:true});
