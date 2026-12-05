import io
import json
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from backend import extraction
from backend.diligence import ROOT, deal_terms, recipe, review
from backend.evidence import parse_document
from backend.memo import evidence_pack, memo
from backend.packages import example, package
from backend.runtime import Runner
from backend.storage import Conflict
from backend.workspace import Workspace


def evaluate(data):
    p = package(data)
    return review(deal_terms(p["terms"]), [d for d, _ in p["documents"]], recipe())


class UnderwritingTests(unittest.TestCase):
    def test_factory_contract_through_batch_entrypoint(self):
        checks = json.loads((ROOT / "examples/software-factory/dd-acceptance.json").read_text())
        with TemporaryDirectory() as temp:
            path = Path(temp) / "case.json"
            for check in checks:
                with self.subTest(case=check["name"]):
                    path.write_text(json.dumps(check["fixtures"]["case.json"]))
                    output = subprocess.check_output([sys.executable, "-m", "backend", "review", path], cwd=ROOT)
                    report = json.loads(output)
                    for pointer, expected in check["expected"].items():
                        value = report
                        for part in pointer[1:].split("/"):
                            value = value[int(part)] if isinstance(value, list) else value[part]
                        self.assertEqual(type(value), type(expected))
                        self.assertEqual(value, expected, pointer)

    def test_reference_loan_and_nonzero_yield_purchase(self):
        build = evaluate(example("build"))
        amounts = build["economics"]
        self.assertEqual(build["verdict"], "ready")
        self.assertEqual(amounts["cost"], 200000000)
        self.assertEqual(amounts["payment"], 5391032)
        self.assertEqual(amounts["scenarios"][1]["dscr_bps"], 12242)
        balance = build["deal"]["request_cents"]
        for row in amounts["schedule"]:
            self.assertEqual(row["principal"] + row["interest"], row["payment"])
            self.assertEqual(balance - row["principal"], row["balance"])
            balance = row["balance"]
        self.assertEqual(balance, 0)
        stream = evaluate(example("stream"))
        self.assertEqual(stream["verdict"], "ready")
        self.assertEqual(stream["economics"]["remaining_payments"], 155520000)
        self.assertEqual(stream["economics"]["upfront"], 120493924)
        self.assertEqual(stream["economics"]["deferred"], 13388214)

    def test_foreign_obligor_and_identity_mismatch_cannot_clear(self):
        data = example("stream")
        cert = next(d for d in data["documents"] if d["kind"] == "acceptance")
        cert["text"] = cert["text"].replace("AMR-001,Meridian Logistics", "AMR-099,Another Customer")
        result = evaluate(data)
        self.assertEqual(result["verdict"], "exception")
        self.assertEqual(result["economics"]["accepted_units"], 23)
        self.assertEqual(result["economics"]["screened_request"], 0)
        credit = next(d for d in data["documents"] if d["kind"] == "credit")
        credit["text"] = credit["text"].replace("Meridian Logistics", "Unrelated Credit")
        result = evaluate(data)
        check = next(c for c in result["checks"] if c["title"] == "顧客の支払能力")
        self.assertEqual(check["status"], "fail")
        self.assertEqual(check["refs"][0]["location"], "/customer")

    def test_pilot_cancellation_and_software_continuity(self):
        for kind, old, new in [("contract","commercial: true","commercial: false"),
                               ("contract","termination_protected: true","termination_protected: false"),
                               ("contract","hardware: 1800","hardware: 0"),
                               ("security","continuity: true","continuity: false")]:
            with self.subTest(old=old):
                data = example("stream")
                f = next(f for f in data["documents"] if f["kind"] == kind)
                f["text"] = f["text"].replace(old, new)
                self.assertEqual(evaluate(data)["economics"]["screened_request"], 0)

    def test_bad_files_cannot_be_silently_counted(self):
        with self.assertRaisesRegex(ValueError, "重複"):
            parse_document("fleet","f.csv", b"unit_id,site,uptime_pct,utilization_pct\nA,x,99,23\nA,x,99,23")
        with self.assertRaises(ValueError):
            parse_document("contract","c.json", b'{"hardware": true}')
        with self.assertRaisesRegex(ValueError, "重複"):
            parse_document("contract","c.json", b'{"hardware": 1, "hardware": 3}')
        with self.assertRaises(ValueError):
            parse_document("bom","c.csv", b"category,item,quantity,unit_cost\nrobot,a,1,-2")
        self.assertEqual(parse_document("contract","c.txt", b"Future pricing to be discussed.")["facts"], {})

    def test_pdf_page_provenance(self):
        try:
            from pypdf import PdfWriter
            from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        except ImportError:
            self.skipTest("Run with uv to include PDF checks")
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        page = writer.add_blank_page(width=200, height=200)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        content = DecodedStreamObject()
        content.set_data(b"BT /F1 12 Tf 10 80 Td (units: 3) Tj ET")
        page[NameObject("/Contents")] = content
        out = io.BytesIO()
        writer.write(out)
        doc = parse_document("contract","evidence.pdf",out.getvalue())
        self.assertEqual(doc["facts"]["units"], 3)
        self.assertEqual(doc["locations"]["units"], "p.2 · 1 行")

    def test_extraction_requires_a_real_quote_and_consistent_field(self):
        doc = parse_document("contract","clause.txt",b"We will deliver 12 robots. Monthly hardware fees are USD 35 per robot.")
        candidates = [
            {"field":"units","value":"12","quote":"deliver 12 robots","page":1},
            {"field":"hardware","value":"35","quote":"fees are USD 35","page":1},
            {"field":"hardware","value":"25","quote":"fees are USD 35","page":1},
            {"field":"signed","value":"true","quote":"signed agreement","page":1},
            {"field":"customer","value":"Unused","quote":"12 robots","page":2},
        ]
        with patch.object(extraction, "run_turn", return_value=json.dumps({"candidates":candidates})):
            proposed = extraction.propose(doc)
        self.assertEqual([p["field"] for p in proposed], ["units"])
        self.assertEqual(doc["facts"], {})


class LedgerTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "test.sqlite3"
        self.s = Workspace(self.path)

    def test_revision_guard_and_export_of_historical_evidence(self):
        case = self.s.import_case(package(example("build")))
        run = self.s.case(case)["last_run"]
        Runner(self.s).work(once=True)
        self.s.decide(case, 1, run, "advance", "担当A", "契約と原価を確認")
        data = example("build")["terms"] | {"requested":1900000}
        self.s.edit_terms(case, 1, data)
        self.assertEqual(self.s.list_deals()[0]["status"], "stale")
        with self.assertRaises(Conflict):
            self.s.decide(case, 1, run, "advance", "担当B", "旧条件")
        with ThreadPoolExecutor(4) as pool:
            ids = list(pool.map(lambda _: self.s.queue(case, 2), range(4)))
        self.assertEqual(len(set(ids)), 1)
        Runner(self.s).work(once=True)
        reopened = Workspace(self.path)
        self.assertEqual(reopened.list_deals()[0]["status"], "exception")
        with self.assertRaises(Conflict):
            reopened.decide(case, 2, ids[0], "advance", "担当B", "原価超過")
        original = reopened.get(run)
        note = memo(original, reopened.decision_for_run(run))
        self.assertIn("$1,600,000", note)
        self.assertIn("担当A", note)
        self.assertNotIn("$1,900,000", note)
        self.assertIn("credit-review.json", note)

    def test_source_backed_annotation_preserves_original_and_rechecks(self):
        data = example("build")
        contract = next(f for f in data["documents"] if f["kind"] == "contract")
        contract["text"] = contract["text"].replace("units: 60","納入対象は搬送機60台とする。")
        case = self.s.import_case(package(data))
        old = self.s.case(case)
        doc_id = next(d["id"] for d in old["documents"] if d["kind"] == "contract")
        candidate = {"field":"units","value":"60","page":1,"quote":"搬送機60台"}
        with self.assertRaises(ValueError):
            self.s.annotate(case, 1, doc_id, [candidate | {"quote":"62台"}], "確認者")
        new = self.s.annotate(case, 1, doc_id, [candidate], "確認者")
        Runner(self.s).work(once=True)
        first = self.s.get(old["last_run"])["result"]
        second = self.s.get(new)["result"]
        self.assertEqual(first["verdict"], "missing")
        self.assertEqual(second["verdict"], "ready")
        self.assertNotEqual(first["input_hash"], second["input_hash"])
        source = next(d for d in second["manifest"] if d["kind"] == "contract")
        self.assertEqual(source["annotations"]["units"]["actor"], "確認者")
        self.assertEqual(self.s.document(source["id"],raw=True), self.s.document(doc_id,raw=True))
        self.assertNotIn("units", self.s.document(doc_id)["facts"])

    def test_export_includes_only_the_evidence_of_the_selected_run(self):
        case = self.s.import_case(package(example("stream")))
        first = self.s.case(case)["last_run"]
        original = next(f for f in example("stream")["documents"] if f["kind"] == "security")
        altered = original["text"].replace("clear_title: true", "clear_title: false").encode()
        replaced = parse_document("security", "revised-title.txt", altered)
        latest = self.s.add_documents(case, 1, [(replaced, altered)], run=True)
        Runner(self.s).work(once=True)
        self.assertEqual(self.s.get(latest)["result"]["verdict"], "exception")
        with ZipFile(io.BytesIO(evidence_pack(self.s, self.s.get(first)))) as z:
            self.assertEqual(len(z.namelist()), 7)
            self.assertEqual(z.read("evidence/security/" + original["name"]).decode(), original["text"])
            self.assertNotIn("evidence/security/revised-title.txt", z.namelist())
            self.assertEqual(json.loads(z.read("report.json"))["result"]["verdict"], "ready")
