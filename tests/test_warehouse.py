import json
import unittest
from copy import deepcopy
from pathlib import Path

from backend.warehouse import review_case


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def fixture(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def scenario(report, name):
    return next(entry for entry in report["scenarios"] if entry["scenario_id"] == name)


class WarehouseReviewTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture("warehouse.json")
        self.holdout = fixture("warehouse-holdout.json")

    def test_documented_first_month(self):
        report = review_case(self.case)
        self.assertEqual(["base", "downside", "severe"], [entry["scenario_id"] for entry in report["scenarios"]])
        expected_base = {
            "collections_minor": 1_000_000,
            "reserve_draw_minor": 0,
            "fees_paid_minor": 100_000,
            "senior_paid_minor": 700_000,
            "junior_paid_minor": 100_000,
            "reserve_funding_minor": 50_000,
            "residual_minor": 50_000,
            "junior_unpaid_minor": 0,
            "reserve_ending_minor": 150_000,
            "dscr": 1.125,
        }
        for name, expected in (("base", expected_base), ("downside", self.holdout["expected_first_row"])):
            with self.subTest(scenario=name):
                first = scenario(report, name)["rows"][0]
                self.assertEqual(expected, {key: first[key] for key in expected})

    def test_ledger_replay_keeps_financial_result_and_evidence_identity(self):
        first = review_case(self.case)
        self.case["cash_events"].append(deepcopy(self.case["cash_events"][0]))
        replay = review_case(self.case)
        self.assertEqual(first["scenarios"], replay["scenarios"])
        self.assertEqual(first["asset_snapshot"], replay["asset_snapshot"])
        self.case["cash_events"][-1]["amount_minor"] += 1
        with self.assertRaisesRegex(ValueError, "conflicting cash event"):
            review_case(self.case)

    def test_unconfirmed_rights_exclude_receivable_and_keep_evidence(self):
        report = review_case(self.case)
        receivables = {row["invoice_id"]: row for row in report["asset_snapshot"]["receivables"]}
        self.assertEqual("rights_unconfirmed", receivables["D-01"]["exclusion_reason"])
        self.assertEqual("synthetic:contracts/ROBOT-D/v1#pending", receivables["D-01"]["contract_evidence_ref"])
        self.assertEqual("synthetic:invoices/D-01", receivables["D-01"]["invoice_evidence_ref"])
        self.assertEqual(20_000, receivables["B-01"]["allocated_minor"])
        for entry in report["scenarios"]:
            for row in entry["rows"]:
                self.assertNotIn("D-01", [source["invoice_id"] for source in row["forecast_sources"]])

    def test_actual_collections_are_cut_off_by_recording_date(self):
        self.case["as_of"] = "2027-01-20"
        earlier = review_case(self.case)
        self.case["as_of"] = "2027-01-21"
        later = review_case(self.case)
        self.assertEqual(0, scenario(earlier, "base")["rows"][0]["actual_collections_minor"])
        january = scenario(later, "base")["rows"][0]
        self.assertEqual(100_000, january["actual_collections_minor"])
        self.assertEqual(900_000, january["projected_collections_minor"])
        self.assertEqual("synthetic:ledger/A-PARTIAL", january["cash_events"][0]["evidence_ref"])
        self.assertNotEqual(earlier["asset_snapshot"]["snapshot_id"], later["asset_snapshot"]["snapshot_id"])

    def test_payment_accounting_and_reserve_transition(self):
        for delay in (1, 2, 3):
            for entry in review_case(self.case, delay)["scenarios"]:
                reserve = self.case["waterfall"]["opening_reserve_minor"]
                for row in entry["rows"]:
                    with self.subTest(delay=delay, scenario=entry["scenario_id"], period=row["period"]):
                        self.assertEqual(reserve, row["reserve_opening_minor"])
                        self.assertEqual(
                            row["collections_minor"] + row["reserve_draw_minor"],
                            sum(row[key] for key in (
                                "fees_paid_minor", "senior_paid_minor", "junior_paid_minor",
                                "reserve_funding_minor", "residual_minor",
                            )),
                        )
                        self.assertLessEqual(row["reserve_draw_minor"], row["senior_paid_minor"])
                        self.assertGreaterEqual(row["reserve_ending_minor"], 0)
                        reserve += row["reserve_funding_minor"] - row["reserve_draw_minor"] - row["reserve_release_minor"]
                        self.assertEqual(reserve, row["reserve_ending_minor"])

    def test_next_review_preserves_delay_measured_from_due_month(self):
        self.case["as_of"] = "2027-01-31"
        rows = scenario(review_case(self.case, 2), "downside")["rows"]
        self.assertEqual(0, rows[0]["projected_collections_minor"])
        self.assertIn("B-01", [source["invoice_id"] for source in rows[2]["forecast_sources"]])
        self.assertNotIn("B-01", [source["invoice_id"] for source in rows[3]["forecast_sources"]])

    def test_unpaid_fees_prevent_draw_and_deferred_debt_keeps_due_month(self):
        report = review_case(self.case)
        severe = scenario(report, "severe")["rows"][0]
        self.assertEqual(0, severe["reserve_draw_minor"])
        self.assertEqual(100_000, severe["arrears_by_due_period_minor"]["fees"]["2027-01"])
        february = scenario(report, "downside")["rows"][1]
        self.assertEqual({"2027-01": 20_000, "2027-02": 80_000},
                         february["arrears_by_due_period_minor"]["junior_principal"])
        base_maturity = scenario(report, "base")["rows"][-1]
        self.assertEqual(150_000, base_maturity["reserve_release_minor"])
        self.assertEqual(0, base_maturity["reserve_ending_minor"])

    def test_holdout_distinguishes_delay_settings_on_the_same_horizon(self):
        errors = {}
        for delay in (1, 2, 3):
            rows = scenario(review_case(self.case, delay), self.holdout["scenario_id"])["rows"]
            expected = self.holdout["actuals_minor"]
            self.assertEqual(list(expected), [row["period"] for row in rows])
            self.assertEqual(sum(expected.values()), sum(row["collections_minor"] for row in rows))
            errors[delay] = sum(abs(row["collections_minor"] - expected[row["period"]]) for row in rows)
        self.assertEqual({1: 0, 2: 600_000, 3: 600_000}, errors)

    def test_review_hashes_are_deterministic_and_pin_inputs(self):
        report = review_case(self.case)
        self.assertEqual(report, review_case(self.case))
        self.assertEqual(report["input_hash"], review_case(self.case, 1)["input_hash"])
        self.assertNotEqual(report["package_hash"], review_case(self.case, 1)["package_hash"])
        self.case["invoices"][0]["evidence_ref"] += "/revision"
        self.assertNotEqual(report["input_hash"], review_case(self.case)["input_hash"])

    def test_invalid_input_produces_value_error(self):
        for delay in (True, 0, 4, "2"):
            with self.subTest(delay=delay), self.assertRaises(ValueError):
                review_case(self.case, delay)
        self.case["invoices"][0]["amount_minor"] = True
        with self.assertRaisesRegex(ValueError, "amount_minor"):
            review_case(self.case)


if __name__ == "__main__":
    unittest.main()
