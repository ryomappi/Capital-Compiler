"""Executable underwriting recipe used by the worker and the batch interface."""

import hashlib
import json
from pathlib import Path

from . import economics, evidence, extraction
from .storage import digest

ROOT = Path(__file__).resolve().parent.parent
STAGES = {"intake": "資料照合", "eligibility": "契約・資産の適格性", "risk": "信用・稼働リスク",
          "pricing": "条件試算・ストレス分析", "memo": "審査メモ生成"}
VERDICTS = {"ready": "上程可能", "missing": "資料待ち", "exception": "条件未達"}
PROGRAMS = {"build": "設備導入融資", "stream": "固定債権買取"}
ENGINE_HASH = hashlib.sha256(b"\x00".join(Path(path).read_bytes() for path in
    (__file__, economics.__file__, evidence.__file__, extraction.__file__))).hexdigest()


def recipe():
    policy = json.loads((ROOT / "backend/policy.json").read_text())
    limits = {"max_ltc_bps": (1, 10000), "min_stress_dscr_bps": (1, 100000),
              "min_stream_months": (1, 240), "min_uptime_bps": (0, 10000),
              "max_overdue_days": (0, 36500), "concentration_watch_bps": (0, 10000)}
    if not isinstance(policy, dict) or not isinstance(policy.get("version"), str) or not policy["version"].strip():
        raise ValueError("審査ルールにバージョン名が必要です。")
    for key, (lower, upper) in limits.items():
        if type(policy.get(key)) is not int or not lower <= policy[key] <= upper:
            raise ValueError(f"審査ルールの {key} は {lower}〜{upper} の整数で指定してください。")
    scenarios = policy.get("scenarios")
    if (not isinstance(scenarios, dict) or set(scenarios) != {"base", "downside", "severe"}
            or not all(type(n) is int for n in scenarios.values())
            or not (0 == scenarios["base"] <= scenarios["downside"] <= scenarios["severe"] <= 10000)):
        raise ValueError("回収額の減少幅は基本0、下振れ、厳しい下振れの順に0〜10000bpで指定してください。")
    return {"policy": policy, "engine": ENGINE_HASH, "hash": digest({"engine": ENGINE_HASH, "policy": policy})}


def deal_terms(data):
    program = data.get("program")
    if not isinstance(program, str) or program not in PROGRAMS:
        raise ValueError("融資タイプを選んでください。")
    amount = evidence.number(data.get("requested"), scale=100, minimum=1, maximum=10**13)
    rate = evidence.number(data.get("rate"), scale=100, maximum=10000)
    date = evidence.normalized(data.get("as_of"), "date")
    terms = {"name": evidence.short_text(data.get("name"), 80),
             "project": evidence.short_text(data.get("project"), 150),
             "customer": evidence.short_text(data.get("customer"), 100), "program": program,
             "request_cents": amount, "rate_bps": rate, "as_of": date}
    if program == "build":
        terms["tenor"] = evidence.number(data.get("tenor"), minimum=1, maximum=240)
    else:
        terms["holdback_bps"] = evidence.number(data.get("holdback"), scale=100, maximum=10000)
    return terms


def usd(amount):
    if amount is None:
        return "未算定"
    sign = "−" if amount < 0 else ""
    dollars, fraction = divmod(abs(amount), 100)
    return sign + "$" + f"{dollars:,}" + (f".{fraction:02}" if fraction else "")


class Checks:
    def __init__(self, documents):
        self.docs = {doc["kind"]: doc for doc in documents}
        self.items = []

    def facts(self, kind):
        return self.docs.get(kind, {}).get("facts", {})

    def rows(self, kind):
        return self.docs.get(kind, {}).get("rows", [])

    def test(self, stage, title, keys, evaluate, follow_up, *, advisory=False):
        """Run only when every operand can be located in the evidence."""
        missing, refs, values = [], [], []
        for path in keys.split():
            kind, key = path.split(".")
            doc = self.docs.get(kind, {})
            location = doc.get("locations", {}).get(key)
            if location is None:
                label = evidence.FIELDS.get(kind, {}).get(key, ("明細",))[0]
                missing.append(f"{evidence.TITLES[kind]}の{label}")
            else:
                refs.append({"kind": kind, "name": doc["name"], "sha256": doc["sha256"],
                             "id": doc.get("id"), "location": location, "field": key})
                values.append(doc["rows"] if key == "rows" else doc["facts"][key])
        if missing:
            status, detail = "missing", "未確認 · " + "、".join(missing)
        else:
            passed, detail = evaluate(*values)
            status = "pass" if passed else "watch" if advisory else "fail"
        self.items.append({"stage": stage, "title": title, "status": status, "detail": detail,
                           "action": "" if status == "pass" else follow_up, "refs": refs})


def review(deal, documents, compiled, stage=lambda *_: None):
    policy = compiled["policy"]
    required = evidence.required_documents(deal["program"])
    checks = Checks(documents)
    test = checks.test
    build = deal["program"] == "build"
    matched = economics.accepted_ids(deal, checks.rows("fleet"), checks.rows("acceptance"))
    stage("intake", f"{len(documents)} 件の原資料を読み込み")
    manifest = []
    for doc in documents:
        source = {k: doc[k] for k in ("kind", "name", "size", "sha256", "id", "annotations") if k in doc}
        source["extraction_hash"] = digest([doc["facts"], doc["locations"], doc["rows"], doc.get("annotations")])
        manifest.append(source)
    stage("eligibility", "契約当事者・支払義務・設備記録を照合")
    test("eligibility", "契約当事者", "contract.customer",
         lambda customer: (customer.casefold() == deal["customer"].casefold(), f"申込先 {deal['customer']} ／ 契約先 {customer}"),
         "申込書と契約書の法人名を照合する。")
    test("eligibility", "署名済み商用契約", "contract.signed contract.commercial",
         lambda signed, commercial: (signed and commercial, f"署名 {'あり' if signed else 'なし'} ／ {'商用契約' if commercial else '試験導入'}"),
         "当事者が署名した商用契約または発注書を確認する。")
    test("eligibility", "譲渡・中途解約条項", "contract.assignable contract.termination_protected",
         lambda assigned, protected: (assigned and protected,
             f"債権譲渡 {'可' if assigned else '不可'} ／ 中途解約時の支払保護 {'あり' if protected else 'なし'}"),
         "譲渡承諾書と中途解約時の残額支払条項を確認する。")
    minimum = deal["tenor"] if build else policy["min_stream_months"]
    test("eligibility", "残存契約期間", "contract.months",
         lambda m: (m >= minimum, f"残存 {m} か月 ／ 必要 {minimum} か月以上"), "残存期間に合わせて条件を見直す。")
    test("eligibility", "固定ハードウェア料金", "contract.units contract.hardware",
         lambda n, hw: (hw > 0, f"{n} 台 × 月額 {usd(hw)} ／ 固定ハードウェア部分 {usd(n * hw)}"),
         "最低支払額とハード・サービス料金の内訳を契約に明記する。")
    if build:
        def build_units(units, rows):
            purchased = sum(row["quantity"] for row in rows if row["category"] == "robot")
            return units == purchased, f"契約 {units} 台 ／ 原価明細のロボット {purchased} 台"
        test("eligibility", "製造台数の照合", "contract.units bom.rows", build_units,
             "原価明細の台数と契約対象の機器を照合する。")
        test("eligibility", "第一順位の設備担保", "security.first_lien",
             lambda ok: (ok, "第一順位を確認" if ok else "第一順位を確認できず"), "既存担保の解除または順位合意を取得する。")
    else:
        test("eligibility", "対象債権の既存担保", "security.clear_title",
             lambda clear: (clear, "先行担保なし・解除済み" if clear else "先行する担保権が残存"),
             "既存金融機関の担保解除書と対象債権の範囲を確認する。")
        def accepted(units, fleet, records):
            ok = units == len(fleet) == len(records) == len(matched)
            return ok, f"契約 {units} 台 ／ 稼働台帳 {len(fleet)} 台 ／ 基準日までに顧客検収と一致 {len(matched)} 台"
        test("eligibility", "顧客検収と機体ID", "contract.units fleet.rows acceptance.rows", accepted,
             "顧客が正式検収した機体のID・日付を確認し、未検収分を対象から除く。")

    stage("risk", "信用資料と機体別の稼働記録を検証")
    test("risk", "顧客の支払能力", "credit.customer credit.current_assets credit.current_liabilities credit.overdue_days",
         lambda customer, assets, liabilities, days: (
             customer.casefold() == deal["customer"].casefold() and assets > 0 and assets >= liabilities and days <= policy["max_overdue_days"],
             f"{customer} ／ 流動資産 {usd(assets)}・流動負債 {usd(liabilities)} ／ 最大延滞 {days} 日"),
         "顧客の財務資料・支払履歴・対象法人を再確認する。")
    test("risk", "顧客集中", "credit.concentration",
         lambda share: (share < policy["concentration_watch_bps"], f"OEM売上の {share / 100:g}% が当該顧客に集中"),
         "単一顧客の解約時の影響と他拠点への再配置を審査メモで検討する。", advisory=True)

    def operational(rows):
        uptime = min(r["uptime_pct"] for r in rows)
        usage = min(r["utilization_pct"] for r in rows)
        return (uptime >= policy["min_uptime_bps"] and usage > 0,
                f"記録 {len(rows)} 台 ／ 最低稼働率 {uptime / 100:g}% ／ 最低利用率 {usage / 100:g}% ／ {len({r['site'] for r in rows})} 拠点")
    test("risk", "実機の稼働実績", "fleet.rows", operational, "低稼働機の保守履歴と直近のテレメトリーを取得する。")
    test("risk", "運用継続・設備回収", "security.continuity security.recovery",
         lambda cont, rec: (cont and rec, f"保守継続策 {'あり' if cont else 'なし'} ／ 再配置計画 {'あり' if rec else 'なし'}"),
         "代替保守会社・ソフトウェア利用権・撤去手順の記録を取得する。")

    stage("pricing", "月末払いのキャッシュフローを3シナリオで計算")
    amounts = economics.calculate(deal, checks.facts("contract"), checks.facts("credit"), checks.rows("bom"),
                                  policy, accepted=len(matched))
    if build:
        test("pricing", "原価・自己資金と申込額", "bom.rows credit.cash_equity",
             lambda rows, equity: (deal["request_cents"] <= amounts["max_advance"] and equity >= amounts["own_funds"],
                 f"原価 {usd(amounts['cost'])} ／ 融資上限 {usd(amounts['max_advance'])} ／ 必要自己資金 {usd(amounts['own_funds'])}・確認額 {usd(equity)}"),
             "融資額を原価上限まで引き下げるか、必要な自己資金を確認する。")
        def coverage(*_):
            ratio = next(s["dscr_bps"] for s in amounts["scenarios"] if s["name"] == "downside")
            return ratio is not None and ratio >= policy["min_stress_dscr_bps"], (
                f"下振れDSCR {(ratio or 0) / 10000:.2f}× ／ 基準 {policy['min_stress_dscr_bps'] / 10000:.2f}×")
        test("pricing", "下振れ時の返済余力", "contract.units contract.hardware contract.service credit.monthly_opex",
             coverage, "申込額・返済期間と運営費の前提を見直す。")
    else:
        test("pricing", "固定債権の買取余力", "contract.units contract.hardware contract.months fleet.rows acceptance.rows",
             lambda *_: (deal["request_cents"] <= amounts["accepted_upfront"],
                 f"申込額 {usd(deal['request_cents'])} ／ 検収一致分の留保控除後対価 {usd(amounts['accepted_upfront'])}"),
             "固定ハード料金のみの割引現在価値と留保額に合わせて申込額を見直す。")
    stage("memo", "判定・要確認事項・出典を確定")
    states = {item["status"] for item in checks.items}
    verdict = "exception" if "fail" in states else "missing" if "missing" in states else "ready"
    amounts["screened_request"] = deal["request_cents"] if verdict == "ready" else 0
    return {"deal": deal, "verdict": verdict, "checks": checks.items, "economics": amounts, "manifest": manifest,
            "required": required, "policy": policy, "recipe_hash": compiled["hash"],
            "input_hash": digest({"deal": deal, "files": sorted((d["kind"], d["sha256"], d["extraction_hash"]) for d in manifest)})}


def run_diligence(state, spec, *, cancel, emit, checkpoint, **_):
    compiled = recipe()
    if compiled["hash"] != spec["recipe"]["hash"]:
        raise ValueError("審査ルールが更新されました。案件画面から新たにDDを実行してください。")
    def record(key, detail):
        if cancel.is_set():
            raise InterruptedError("審査を停止しました。")
        checkpoint(key, {"stage": key})
        emit("stage", {"stage": key, "message": detail})
    documents = []
    for doc_id in spec["documents"]:
        stored = state.document(doc_id)
        name, raw = state.document(doc_id, raw=True)
        parsed = evidence.parse_document(stored["kind"], name, raw)
        if parsed["sha256"] != stored["sha256"]:
            raise ValueError("原本のハッシュと登録記録が一致しません。")
        for key, annotation in stored.get("annotations", {}).items():
            item = extraction.anchored(parsed, annotation)
            if key in parsed["facts"] and parsed["facts"][key] != item["typed"]:
                raise ValueError("新しい抽出結果が確認済みの引用と競合しました。資料を再確認してください。")
            parsed["facts"][key] = item["typed"]
            parsed["locations"][key] = stored["locations"][key]
        parsed.update(id=doc_id)
        if stored.get("annotations"):
            parsed["annotations"] = stored["annotations"]
        documents.append(parsed)
    return review(spec["deal"], documents, spec["recipe"], record)
