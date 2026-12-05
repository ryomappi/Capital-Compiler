"""Run the development Factory's frozen acceptance cases on the loaded DD recipe."""

from .acceptance import check_receipt, load_acceptance
from .diligence import ROOT, deal_terms, recipe, review
from .packages import package
from .storage import digest, encode

SUITE = ROOT / "examples/software-factory/dd-acceptance.json"


def verification_inputs():
    return {"recipe": recipe(), "acceptance": load_acceptance(SUITE)}


def enqueue_verification(state):
    spec = verification_inputs()
    return state.enqueue("qualification", digest(spec), "審査ルールの受入検証", spec)


def qualify(spec, *, cancel, emit, **_):
    compiled = recipe()
    contract = spec["acceptance"]
    if (compiled["hash"] != spec["recipe"]["hash"] or digest(contract["checks"]) != contract["contract_hash"]
            or load_acceptance(SUITE)["engine_hash"] != contract["engine_hash"]):
        raise ValueError("登録後にルールまたは検証器が変更されました。新しい版で検証してください。")
    receipts = []
    for check in contract["checks"]:
        if cancel.is_set():
            raise InterruptedError
        if check["module"] != "backend" or check["args"] != ["review", "{case.json}"]:
            raise ValueError("DDの検証ケースには backend review のケース入力を指定してください。")
        try:
            p = package(check["fixtures"]["case.json"])
            report = review(deal_terms(p["terms"]), [d for d, _ in p["documents"]], compiled)
            observed = {"exitCode": 0, "stdout": encode(report), "stderr": ""}
        except ValueError as exc:
            observed = {"exitCode": 1, "stdout": "", "stderr": str(exc)}
        receipt = check_receipt(check, observed)
        receipts.append(receipt)
        emit("verification", {"message": check["name"], "passed": receipt["passed"]})
    return {"passed": all(r["passed"] for r in receipts), "checks": receipts,
            "contract_hash": contract["contract_hash"], "recipe_hash": compiled["hash"]}
