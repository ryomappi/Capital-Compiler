import hashlib
import io
import json
from zipfile import ZIP_DEFLATED, ZipFile

from .diligence import PROGRAMS, VERDICTS, usd

STATUS = {"pass": "確認済み", "missing": "未確認", "watch": "留意事項", "fail": "条件未達"}
SCENARIOS = {"base": "基本", "downside": "下振れ", "severe": "厳しい下振れ"}
ACTIONS = {"advance": "上程", "return": "差戻し", "decline": "見送り"}


def memo(run, decision=None):
    result = run["result"]
    d, e = result["deal"], result["economics"]
    lines = [f"# {d['name']} 審査メモ", "", d["project"], "",
             f"{'サンプル案件 · ' if d.get('demo') else ''}{PROGRAMS[d['program']]} ／ {d['customer']} ／ 基準日 {d['as_of']}",
             f"申込額 {usd(d['request_cents'])} ／ 自動判定 **{VERDICTS[result['verdict']]}**",
             f"審査基準内の申込額 {usd(e.get('screened_request'))}", "",
             "## 条件試算", ""]
    if d["program"] == "build":
        lines.extend([f"年率 {d['rate_bps'] / 100:g}%、{d['tenor']}か月の元利均等返済。"
                      f"製造・設置原価 {usd(e.get('cost'))}、原価に基づく融資上限 {usd(e.get('max_advance'))}。",
                      f"初回返済額 {usd(e['payment'])}、必要自己資金 {usd(e.get('own_funds'))}。",
                      "ストレス時の返済余力は、固定収入から運営費を引いた額を期間中の最大月次返済額で割って算出。"])
        for s in e["scenarios"]:
            lines.append(f"- {SCENARIOS[s['name']]}（回収額 −{s['haircut_bps'] / 100:g}%）"
                         f" 月次返済原資 {usd(s['available'])} ／ DSCR {s['dscr_bps'] / 10000:.2f}×")
    else:
        lines.extend([f"固定ハード料金のみを年率 {d['rate_bps'] / 100:g}% で月末割引。留保率 {d['holdback_bps'] / 100:g}%。",
                      f"検収一致 {e.get('accepted_units', 0)} 台の当初対価 {usd(e.get('accepted_upfront'))}。",
                      f"全契約台数を検収した場合の固定債権総額 {usd(e.get('remaining_payments'))}、条件付き留保対価 {usd(e.get('deferred'))}。"])
        for s in e["scenarios"]:
            lines.append(f"- {SCENARIOS[s['name']]}（回収額 −{s['haircut_bps'] / 100:g}%） 当初買取対価 {usd(s['upfront'])}")
    if not e["scenarios"]:
        lines.append("資料が揃うとストレスシナリオを計算できます。")
    lines.extend(["", "## 審査項目と根拠", ""])
    for c in result["checks"]:
        lines.extend([f"### {c['title']} · {STATUS[c['status']]}", "", c["detail"]])
        if c["action"]:
            lines.append("確認事項　" + c["action"])
        for ref in c["refs"]:
            lines.append(f"- {ref['name']} · {ref['location']}（{ref['field']}）")
        lines.append("")
    lines.extend(["## 入力資料", ""])
    for doc in result["manifest"]:
        lines.append(f"- {doc['name']} · SHA-256 {doc['sha256']}")
    if decision:
        lines.extend(["", "## 担当者判定", "", f"{ACTIONS[decision['action']]} ／ {decision['actor']} ／ {decision['created_at']}",
                      "", decision["note"]])
    lines.extend(["", f"Factory 実行 {run['id']} ／ 資料版 {d.get('revision', 1)} ／ {run['updated_at']}",
                  f"ルール {result['policy']['version']} · {result['recipe_hash']}", f"入力 {result['input_hash']}"])
    return "\n".join(lines) + "\n"


def evidence_pack(state, run):
    """Package only the original documents referenced by this completed run."""
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("memo.md", memo(run, run.get("decision")))
        archive.writestr("report.json", json.dumps(run, ensure_ascii=False, indent=2))
        for document in run["result"]["manifest"]:
            name, raw = state.document(document["id"], raw=True)
            if hashlib.sha256(raw).hexdigest() != document["sha256"]:
                raise ValueError("登録時のハッシュと原本が一致しません。")
            archive.writestr(f"evidence/{document['kind']}/{name}", raw)
    return output.getvalue()
