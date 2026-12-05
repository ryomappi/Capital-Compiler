import { esc } from "/ui.js";
import {
  state,
  icon,
  money,
  mutate,
  refresh,
  navigate,
  flash,
} from "/market.js";
const dialog = document.querySelector("dialog"),
  body = document.querySelector("#dialogbody");
const today = () => new Intl.DateTimeFormat("sv-SE").format(new Date());
const field = (key, label, value = "", type = "text", opts = "") =>
  '<label class="field"><span>' +
  label +
  '</span><input required name="' +
  key +
  '" type="' +
  type +
  '" value="' +
  esc(value ?? "") +
  '" ' +
  opts +
  "></label>";
const num = (key, label, v = "", max = "", step = "0.01") =>
  field(
    key,
    label,
    v,
    "number",
    'min="0" step="' + step + '" ' + (max === "" ? "" : 'max="' + max + '"'),
  );
const select = (key, label, items, chosen) =>
  '<label class="field"><span>' +
  label +
  '</span><select name="' +
  key +
  '">' +
  items
    .map((item) => {
      let [k, v] = Array.isArray(item) ? item : [item, item];
      return (
        '<option value="' +
        esc(k) +
        '" ' +
        (String(k) === String(chosen) ? "selected" : "") +
        ">" +
        esc(v) +
        "</option>"
      );
    })
    .join("") +
  "</select></label>";
const note = (s) => '<p class="form-note">' + s + "</p>";
function title(text) {
  return (
    '<div class="dialog-top"><h2>' +
    esc(text) +
    '</h2><button type="button" class="iconbtn" data-act="close" aria-label="閉じる">' +
    icon("close") +
    "</button></div>"
  );
}
function form(action, label, fields, id, party, submit = "保存") {
  body.innerHTML =
    title(label) +
    '<form data-form="' +
    action +
    '" data-id="' +
    (id || 0) +
    '" data-party="' +
    (party || 0) +
    '"><div class="form-grid">' +
    fields +
    '</div><p class="form-error" role="alert" hidden></p><div class="form-actions"><button type="button" class="btn" data-act="close">キャンセル</button><button type="submit" class="btn primary">' +
    submit +
    "</button></div></form>";
}
function assetFields(a = {}) {
  return (
    select("sector", "事業用途", state.db.sectors, a.sector) +
    field("model", "ロボット機種", a.model) +
    field("region", "地域", a.region) +
    num("units", "対象台数", a.units, 1e6, 1) +
    num(
      "unit_cost",
      "1台当たり取得価額 (USD)",
      a.unit_cost == null ? "" : a.unit_cost / 100,
    ) +
    num("life", "耐用月数", a.life || 60, 360, 1) +
    num("age", "現在の経過月数", a.age || 0, 600, 1) +
    num("floor", "物理的な残存価額の下限 (%)", (a.floor ?? 1000) / 100, 100) +
    num(
      "obsolescence",
      "年間の技術陳腐化率 (%)",
      (a.obsolescence ?? 1000) / 100,
      100,
    )
  );
}
function search(q) {
  const ds = state.db.deals.filter((d) =>
    (d.name + " " + d.project + " " + (d.asset?.model || ""))
      .toLowerCase()
      .includes(q.toLowerCase()),
  );
  document.querySelector("#search-list").innerHTML =
    ds
      .map(
        (d) =>
          '<a href="#deal/' +
          d.id +
          '"><b>' +
          esc(d.name) +
          "</b><small>" +
          esc(d.asset?.model || d.project) +
          "</small></a>",
      )
      .join("") || '<p class="empty">該当する案件がありません。</p>';
}
export function openForm(action, id = 0, party = 0) {
  const db = state.db,
    d = db.deals.find((x) => x.id === id);
  if (!db) return;
  if (action === "new") {
    form(
      action,
      "資金調達案件を登録",
      field("name", "企業名") +
        field("project", "案件名") +
        field("customer", "契約顧客") +
        select(
          "program",
          "調達方式",
          [
            ["build", "設備導入融資"],
            ["stream", "固定債権買取"],
          ],
          "build",
        ) +
        num("requested", "希望調達額 (USD)") +
        num("rate", "提示年率 (%)", "", 100) +
        field("as_of", "基準日", today(), "date") +
        '<div id="program-terms">' +
        num("tenor", "融資期間（月）", 36, 240, 1) +
        "</div>" +
        note("対象とする機体の取得価額と運用前提を入力してください。") +
        assetFields(),
      id,
      party,
      "案件を登録",
    );
  } else if (action === "profile") {
    form(action, "資産情報を編集", assetFields(d.asset || {}), id);
  } else if (action === "interest") {
    form(
      action,
      "関心を表明",
      note(esc(d.name) + " · 募集残高 " + money(d.remaining)) +
        num("amount", "希望投資額 (USD)", "", d.remaining / 100) +
        field("note", "企業へのメモ", "", "text", 'maxlength="500"') +
        note("企業の案件画面に関心表明が記録されます。"),
      id,
      0,
      "関心を表明",
    );
  } else if (action === "fund") {
    const t = d.interests.find((t) => t.investor === party);
    form(
      action,
      "資金調達の成立を記録",
      note(
        esc(t.provider) +
          " から " +
          esc(d.name) +
          " への " +
          money(t.amount) +
          " の成立を台帳に記録します。資金移動は別途行います。",
      ),
      id,
      party,
      "成立を記録",
    );
  } else if (action === "observation") {
    const first = d || db.deals[0];
    if (!first) {
      flash("先に案件を登録してください");
      return;
    }
    form(
      action,
      "月次稼働・財務実績",
      select(
        "deal_id",
        "対象案件",
        db.deals.map((d) => [d.id, d.name]),
        first.id,
      ) +
        field("period", "対象月", today().slice(0, 7), "month") +
        num("units", "稼働機体数", first.asset?.units || 1, 1e6, 1) +
        num("utilization", "設備利用率 (%)", "", 100) +
        num("revenue", "月次売上 (USD)") +
        num("operating", "運営費 (USD・保守費を除く)") +
        num("maintenance", "メンテナンス費 (USD)") +
        note(
          "複数月分はCSV・JSONをデータベースと同じフォルダの inbox/ に配置すると自動で取り込まれます。",
        ),
      id,
      0,
      "実績を登録",
    );
  } else if (action === "mandate") {
    const m = db.investor.mandate;
    form(
      action,
      "投資条件を編集",
      '<label class="field wide"><span>自然言語の投資方針（任意）</span><textarea name="brief" maxlength="2000" placeholder="例：物流案件で、利用率80%以上を希望"></textarea></label><button type="button" class="btn" id="draft-mandate">Codexで条件案を生成</button>' +
        note(
          "入力した方針をCodexに送り、確認・編集できる条件案を作成します。",
        ) +
        select("sector", "対象用途", ["すべて", ...db.sectors], m.sector) +
        num("min_rate", "提示年率の下限 (%)", m.min_rate, 100) +
        num("max_amount", "募集額の上限 (USD)", m.max_amount, 1e12, 1) +
        num("min_util", "設備利用率の下限 (%)", m.min_util, 100) +
        num("min_margin", "営業利益率の下限 (%)", m.min_margin, 100) +
        note(
          "条件は案件探索に反映されます。追跡中の資産は利用率・利益率を毎月照合します。",
        ),
    );
  } else if (action === "workspace") {
    form(
      action,
      "ワークスペースを切替",
      select(
        "actor",
        "資金提供者",
        db.investors.map((x) => [x.id, x.name]),
        state.actor,
      ) +
        note("投資家ごとに投資条件、保存案件、投資記録を管理します。") +
        '<button class="btn" type="button" data-act="investor">新しい資金提供者</button>',
      0,
      0,
      "切り替え",
    );
  } else if (action === "investor") {
    form(
      action,
      "資金提供者を登録",
      field("name", "組織名") +
        select("kind", "種別", db.provider_types, db.provider_types[0]),
      0,
      0,
      "登録",
    );
  } else if (action === "fees") {
    const f = db.fees;
    form(
      action,
      "プラットフォーム料金",
      num("subscription", "月額利用料 (USD)", f.subscription / 100) +
        num("monitoring", "投資先1社・月額 (USD)", f.monitoring / 100) +
        num("api", "API 1回 (USD)", f.api / 100) +
        num("transaction_bps", "成立手数料 (bp)", f.transaction_bps, 10000, 1) +
        '<label class="field wide"><span><input type="checkbox" name="transaction_enabled" ' +
        (f.transaction_enabled ? "checked" : "") +
        "> 規制要件を確認済みの取引について、成立手数料を試算する</span></label>" +
        note("料金は全ワークスペースに適用され、画面に試算額を表示します。"),
    );
  } else if (action === "search") {
    body.innerHTML =
      title("案件を検索") +
      '<label class="field"><input id="search-query" type="search" placeholder="企業名・案件・機種" aria-label="案件を検索"></label><div class="search-list" id="search-list"></div>';
    search("");
  } else return;
  if (!dialog.open) dialog.showModal();
  if (action === "search") document.querySelector("#search-query").focus();
}
export function attachForms() {
  body.addEventListener("click", async (e) => {
    if (e.target.id !== "draft-mandate") return;
    const b = e.target,
      f = b.form,
      err = f.querySelector(".form-error");
    b.disabled = true;
    b.textContent = "条件案を生成中…";
    err.hidden = true;
    try {
      const v = await mutate("draft-mandate", { text: f.elements.brief.value });
      for (const [k, val] of Object.entries(v)) f.elements[k].value = val;
      flash("条件案を確認して保存してください");
    } catch (ex) {
      err.hidden = false;
      err.textContent = ex.message;
    } finally {
      b.disabled = false;
      b.textContent = "Codexで条件案を生成";
    }
  });
  body.addEventListener("input", (e) => {
    if (e.target.id === "search-query") search(e.target.value);
  });
  body.addEventListener("change", (e) => {
    if (e.target.name === "program")
      document.querySelector("#program-terms").innerHTML =
        e.target.value === "build"
          ? num("tenor", "融資期間（月）", 36, 240, 1)
          : num("holdback", "留保率 (%)", 10, 100);
    if (e.target.name === "deal_id") {
      const d = state.db.deals.find((x) => x.id === Number(e.target.value));
      e.target.form.elements.units.value = d?.asset?.units || 1;
    }
  });
  dialog.addEventListener("click", (e) => {
    if (e.target.closest(".search-list a")) dialog.close();
    if (e.target === dialog) {
      const r = dialog.getBoundingClientRect();
      if (
        e.clientX < r.left ||
        e.clientX > r.right ||
        e.clientY < r.top ||
        e.clientY > r.bottom
      )
        dialog.close();
    }
  });
  body.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target,
      act = f.dataset.form,
      submit = f.querySelector("[type=submit]"),
      err = f.querySelector(".form-error");
    if (submit.disabled) return;
    submit.disabled = true;
    err.hidden = true;
    const data = Object.fromEntries(new FormData(f)),
      id = Number(f.dataset.id);
    let dest;
    try {
      if (act === "workspace") {
        state.actor = Number(data.actor);
        localStorage.setItem("cc-investor", state.actor);
      } else if (act === "new") {
        const v = await mutate("create", data);
        dest = "deal/" + v.id;
      } else if (act === "investor") {
        const v = await mutate(act, data);
        state.actor = v.id;
        localStorage.setItem("cc-investor", v.id);
      } else if (act === "observation")
        await mutate("observations", { rows: [data] });
      else if (act === "fees")
        await mutate(act, {
          ...data,
          transaction_enabled: data.transaction_enabled === "on",
        });
      else
        await mutate(act, {
          ...data,
          deal_id: id,
          investor: Number(f.dataset.party),
        });
      await refresh();
      dialog.close();
      if (dest) navigate(dest);
      flash("保存しました");
    } catch (ex) {
      err.hidden = false;
      err.textContent = ex.message;
    } finally {
      submit.disabled = false;
    }
  });
}
