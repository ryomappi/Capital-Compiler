"""Compare typed delay settings using an evaluator the proposer cannot change."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import warehouse
from .app_server import run_turn
from .storage import digest

PROJECT = Path(__file__).resolve().parent.parent
CASE_PATH = PROJECT / "examples" / "warehouse.json"
HOLDOUT_PATH = PROJECT / "examples" / "warehouse-holdout.json"

PROPOSAL_SCHEMA = {
    "type": "object",
    "properties": {
        "delay_months": {"type": "integer", "enum": [1, 2, 3]},
        "rationale": {"type": "string"},
    },
    "required": ["delay_months", "rationale"],
    "additionalProperties": False,
}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def evaluator_hash():
    evaluator = Path(__file__).read_bytes()
    calculation = Path(warehouse.__file__).read_bytes()
    return hashlib.sha256(evaluator + b"\x00" + calculation).hexdigest()


def validate_delay(value):
    if type(value) is not int or value not in (1, 2, 3):
        raise ValueError("入金遅延は1〜3か月で指定してください。")
    return value


def enqueue_comparison(state, delay_months=None):
    if delay_months is not None:
        validate_delay(delay_months)
    baseline = state.active_model()
    payload = {
        "baseline": baseline,
        "delay_months": delay_months,
        "case": read_json(CASE_PATH),
        "holdout": read_json(HOLDOUT_PATH),
        "evaluator_hash": evaluator_hash(),
    }
    title = "入金遅延モデルの比較" if delay_months is None else f"入金遅延モデルの比較（{delay_months}か月）"
    return state.enqueue("factory", digest(payload), title, payload, repeat_after_completion=True)


def _propose(spec, *, cancel, emit, lease_fd):
    if spec["delay_months"] is not None:
        return {"delay_months": spec["delay_months"], "rationale": "担当者が指定した比較候補。"}
    prompt = (
        "倉庫ロボットの固定払い債権を扱う合成デモです。"
        f"現在は遅延した入金を {spec['baseline']['delay_months']} か月後に見込んでいます。"
        "別に作った合成の観測メモでは、期日を過ぎた支払いの多くが翌月に着金しました。"
        "1〜3か月の遅延設定を1種類選び、理由を日本語で簡潔に返してください。"
        "指定されたJSONだけを返してください。"
    )
    with TemporaryDirectory(prefix="capital-proposal-") as folder:
        response = run_turn(Path(folder), prompt, cancel=cancel, emit=emit, output_schema=PROPOSAL_SCHEMA,
                            timeout=120, lease_fd=lease_fd)
    proposed = json.loads(response)
    if not isinstance(proposed, dict) or set(proposed) != {"delay_months", "rationale"}:
        raise ValueError("候補の出力が指定の形式と一致しません。")
    validate_delay(proposed["delay_months"])
    if not isinstance(proposed["rationale"], str) or not 1 <= len(proposed["rationale"].strip()) <= 1000:
        raise ValueError("候補の理由を1〜1000文字で返してください。")
    return proposed


def _verify_rows(report, fixture):
    for scenario in report["scenarios"]:
        for row in scenario["rows"]:
            disbursed = [row[name] for name in (
                "fees_paid_minor", "senior_paid_minor", "junior_paid_minor", "reserve_funding_minor", "residual_minor",
            )]
            if row["collections_minor"] + row["reserve_draw_minor"] != sum(disbursed):
                raise ValueError(f"支払明細の現金が一致しません（{row['period']}）。")
            if min(row["reserve_ending_minor"], *disbursed) < 0:
                raise ValueError(f"支払明細に負の金額があります（{row['period']}）。")
    target = next(scenario for scenario in report["scenarios"] if scenario["scenario_id"] == fixture["scenario_id"])
    first = target["rows"][0]
    if any(first.get(key) != expected for key, expected in fixture["expected_first_row"].items()):
        raise ValueError("初月の支払明細が独立に検算した正解と一致しません。")
    return {row["period"]: row["collections_minor"] for row in target["rows"]}


def compare(spec, proposal):
    if spec["evaluator_hash"] != evaluator_hash():
        raise ValueError("評価器の版が変わりました。現行の評価器で比較を登録してください。")
    baseline = spec["baseline"]
    candidate_delay = validate_delay(proposal["delay_months"])
    fixture = spec["holdout"]
    baseline_review = warehouse.review_case(spec["case"], baseline["delay_months"])
    candidate_review = warehouse.review_case(spec["case"], candidate_delay)
    baseline_cf = _verify_rows(baseline_review, fixture)
    candidate_cf = _verify_rows(candidate_review, fixture)
    actuals = fixture["actuals_minor"]
    if (not actuals or actuals.keys() != baseline_cf.keys() or actuals.keys() != candidate_cf.keys()
            or any(type(amount) is not int or amount < 0 for amount in actuals.values())):
        raise ValueError("比較用の回収実績が評価対象の月と一致しません。")
    rows = [
        {"period": month, "actual_minor": actuals[month], "baseline_minor": baseline_cf[month],
         "candidate_minor": candidate_cf[month]}
        for month in sorted(actuals)
    ]
    baseline_error = sum(abs(row["actual_minor"] - row["baseline_minor"]) for row in rows)
    candidate_error = sum(abs(row["actual_minor"] - row["candidate_minor"]) for row in rows)
    passed = candidate_error < baseline_error
    evidence = {
        "input_hash": baseline_review["input_hash"],
        "holdout_hash": digest(fixture),
        "evaluator_hash": spec["evaluator_hash"],
        "baseline_package_hash": baseline_review["package_hash"],
        "candidate_package_hash": candidate_review["package_hash"],
    }
    return {
        "passed": passed,
        "reason": "固定ケースの検算を通過し、回収額の平均絶対誤差が減りました。" if passed
        else "現行版より回収額の平均絶対誤差が小さくならなかったため、棄却しました。",
        "baseline": {"id": baseline["id"], "delay_months": baseline["delay_months"],
                     "mae_minor": baseline_error / len(rows)},
        "candidate": {"delay_months": candidate_delay, "rationale": proposal["rationale"],
                      "mae_minor": candidate_error / len(rows),
                      "hash": digest({"baseline": baseline["id"], "proposal": proposal, "evidence": evidence})},
        "scenario_id": fixture["scenario_id"],
        "evidence": evidence,
        "rows": rows,
    }


def run_comparison(spec, *, cancel, emit, checkpoint, progress, lease_fd=None):
    if spec["evaluator_hash"] != evaluator_hash():
        raise ValueError("評価器の版が変わりました。現行の評価器で比較を登録してください。")
    proposal = progress.get("proposal")
    if proposal is None:
        emit("proposal", {"message": "入金遅延の候補を準備しています。"})
        proposal = _propose(spec, cancel=cancel, emit=emit, lease_fd=lease_fd)
        checkpoint("proposed", {"proposal": proposal})
    if cancel.is_set():
        raise InterruptedError("比較を停止しました。")
    emit("evaluation", {"message": "固定した回収実績と正解明細を使って比較しています。"})
    return compare(spec, proposal)
