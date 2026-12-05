import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.factory import CASE_PATH, enqueue_comparison, read_json
from backend.runtime import Runner
from backend.storage import Conflict, State
from backend.warehouse import review_case


class FactoryRuntimeTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "runs.sqlite3"
        self.state = State(self.path)

    def test_compare_and_restore_reproduces_review(self):
        case = read_json(CASE_PATH)
        original_review = review_case(case, self.state.active_model()["delay_months"])
        good = enqueue_comparison(self.state, 1)
        rejected = enqueue_comparison(self.state, 3)
        self.assertEqual(enqueue_comparison(self.state, 1), good)

        Runner(self.state).work(once=True)

        change = self.state.get(good, history=True)
        bad_change = self.state.get(rejected)
        self.assertEqual(change["state"], "awaiting_approval")
        self.assertEqual(change["result"]["baseline"]["mae_minor"], 150000)
        self.assertEqual(change["result"]["candidate"]["mae_minor"], 0)
        self.assertEqual(bad_change["state"], "rejected")
        with self.assertRaises(Conflict):
            self.state.approve(rejected, "reviewer", bad_change["result"]["candidate"]["hash"])
        with self.assertRaises(Conflict):
            self.state.approve(good, "reviewer", "wrong-hash")

        evidence_hash = change["result"]["candidate"]["hash"]
        activated = self.state.approve(good, "reviewer", evidence_hash)
        self.assertEqual(activated, self.state.approve(good, "reviewer", evidence_hash))
        self.assertEqual(activated["delay_months"], 1)
        self.assertNotEqual(review_case(case, activated["delay_months"])["package_hash"], original_review["package_hash"])
        reopened = State(self.path)
        self.assertEqual(reopened.active_model(), activated)
        restored = reopened.rollback("reviewer", activated["id"])
        self.assertEqual(review_case(case, restored["delay_months"]), original_review)
        self.assertEqual(reopened.get(good, history=True)["events"][-1]["kind"], "rollback")

    def test_recovery_reuses_checkpoint_and_original_issue_id(self):
        spec = {"publish": False}
        run_id = self.state.enqueue("development", "owner/repo#42", "sample issue", spec)
        first = self.state.claim()
        self.assertEqual(first["id"], run_id)
        self.state.checkpoint(run_id, 1, "coded", {"head_sha": "test-sha", "diff": "test-diff"})

        resumed = State(self.path)
        resumed.recover()
        self.assertEqual(resumed.get(run_id)["state"], "stopped")
        resumed.retry(run_id)
        resumed.retry(run_id)
        self.assertEqual(resumed.enqueue("development", "owner/repo#42", "same issue", spec), run_id)

        def resume(_spec, *, progress, **_):
            self.assertEqual(progress["head_sha"], "test-sha")
            return progress

        with patch("backend.runtime.run_development", side_effect=resume) as executed:
            Runner(resumed).work(once=True)
        self.assertEqual(executed.call_count, 1)
        final = resumed.get(run_id, history=True)
        self.assertEqual(final["state"], "completed")
        self.assertEqual([attempt["state"] for attempt in final["attempts"]], ["stopped", "completed"])

    def test_stop_waits_for_worker_and_retains_attempt(self):
        run_id = self.state.enqueue("development", "owner/repo#6", "sample issue", {"publish": False})
        entered = threading.Event()
        observed_cancel = threading.Event()

        def execute(_spec, *, cancel, **_):
            entered.set()
            if cancel.wait(3):
                observed_cancel.set()
                raise InterruptedError
            raise TimeoutError("Test did not stop the work")

        with patch("backend.runtime.run_development", side_effect=execute):
            worker = threading.Thread(target=Runner(self.state).work, kwargs={"once": True})
            worker.start()
            try:
                self.assertTrue(entered.wait(3))
                self.state.stop(run_id)
            finally:
                worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        self.assertTrue(observed_cancel.is_set())
        final = self.state.get(run_id, history=True)
        self.assertEqual(final["state"], "stopped")
        self.assertEqual(final["attempts"][0]["state"], "stopped")

    def test_claim_blocks_overlapping_paths_but_allows_independent_work(self):
        def enqueue(number, paths):
            return self.state.enqueue("development", f"owner/repo#{number}", "issue",
                                      {"publish": False, "paths": paths})

        first = enqueue(1, ["backend"])
        self.assertEqual(self.state.claim()["id"], first)
        overlap = enqueue(2, ["backend/warehouse.py"])
        parallel = enqueue(3, ["frontend"])
        self.assertEqual(self.state.claim()["id"], parallel)
        self.assertIsNone(self.state.claim())
        self.state.finish(first, 1, "completed", "done", {})
        self.assertEqual(self.state.claim()["id"], overlap)
