from unittest.mock import patch
import tempfile
import unittest
from datetime import date
from pathlib import Path
from backend.market import Market, collect
from backend.packages import example
from backend.storage import Conflict
from backend.workspace import Workspace


class MarketTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Workspace(Path(self.tmp.name) / "market.sqlite")
        self.m = Market(self.db)
        self.id = self.m.create(
            dict(
                example("build")["terms"],
                sector="物流",
                model="A",
                region="JP",
                units=2,
                unit_cost=1000,
                life=60,
                age=0,
                obsolescence=10,
            )
        )["id"]
        self.row = {
            "deal_id": self.id,
            "period": date.today().strftime("%Y-%m"),
            "units": 2,
            "utilization": 60,
            "revenue": 1000,
            "operating": 400,
            "maintenance": 100,
        }

    def test_funding_monitoring_forecast_and_fees(self):
        change = lambda a, p: self.m.change(a, dict(p, deal_id=self.id), 1)
        change("watch", {"saved": True})
        self.m.ingest({"rows": [self.row, self.row]})
        change("interest", {"amount": 500, "note": "test"})
        change("fund", {"investor": 1})
        change("fund", {"investor": 1})
        change(
            "fees",
            {
                "subscription": 20,
                "monitoring": 5,
                "api": 1,
                "transaction_bps": 100,
                "transaction_enabled": True,
            },
        )
        snap = self.m.snapshot(1, metered=True)
        d = snap["deals"][0]
        self.assertEqual(len(d["history"]), 1)
        self.assertEqual(d["analysis"]["per_unit"], 25000)
        self.assertEqual(d["analysis"]["scenarios"][1]["annual"], 600000)
        self.assertLess(d["analysis"]["residual_12m"], d["analysis"]["residual"])
        self.assertFalse(d["matched"])
        self.assertEqual(d["remaining"], d["request_cents"] - 50000)
        self.assertEqual(
            snap["bill"],
            {"subscription": 2000, "monitoring": 500, "api": 100, "transaction": 500},
        )
        self.assertEqual(len(snap["alerts"]), 1)
        change("ack", {"key": snap["alerts"][0]["key"]})
        self.assertTrue(Market(self.db).snapshot(1)["alerts"][0]["read"])
        with self.assertRaises(Conflict):
            self.m.ingest({"rows": [dict(self.row, revenue=2000)]})

    def test_atomic_file_import_and_investor_isolation(self):
        folder = Path(self.tmp.name) / "inbox"
        folder.mkdir()
        file = folder / "monthly.csv"
        file.write_text(
            ",".join(self.row) + "\n" + ",".join(map(str, self.row.values())) + "\n"
        )

        class Once:
            stopped = False

            def is_set(self):
                return self.stopped

            def wait(self, _):
                self.stopped = True

        collect(self.m, Once())
        self.assertTrue((folder / "monthly.csv.done").exists())
        self.m.change("watch", {"deal_id": self.id, "saved": True}, 1)
        second = self.m.change(
            "investor", {"name": "Provider B", "kind": "Asset manager"}, 1
        )["id"]
        self.assertFalse(self.m.snapshot(second)["deals"][0]["saved"])
        self.assertEqual(self.m.snapshot(second)["alerts"], [])

    def test_ai_draft_preserves_all_explicit_floors_before_saving(self):
        import json
        from backend.mandate import draft
        from backend.market import DEFAULT_MANDATE

        with patch(
            "backend.mandate.run_turn", return_value=json.dumps(DEFAULT_MANDATE)
        ):
            result = draft("設備利用率は８０％以上、提示年率は8%以上", DEFAULT_MANDATE)
        self.assertEqual(result, dict(DEFAULT_MANDATE, min_rate=8, min_util=80))
        self.assertEqual(self.m.snapshot(1)["investor"]["mandate"], DEFAULT_MANDATE)
