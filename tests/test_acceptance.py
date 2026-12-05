import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.acceptance import load_acceptance, verify
from backend.development import prepare_local
from backend.runtime import Runner
from backend.storage import Conflict, State


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True,
    ).stdout.strip()


def execute_python(cwd, commands, **_options):
    results = []
    for argv in commands:
        result = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=5)
        results.append({"exitCode": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
    return results


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.repo = self.root / "Product"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.name", "Factory test")
        git(self.repo, "config", "user.email", "factory@example.invalid")
        self.write_cli(self.repo, "amount")
        git(self.repo, "add", "size.py")
        git(self.repo, "-c", "commit.gpgsign=false", "commit", "-qm", "Base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        acceptance = self.root / "accept.json"
        acceptance.write_text(json.dumps([{
            "name": "Holdout loan size",
            "module": "size",
            "args": ["{case.json}"],
            "fixtures": {"case.json": {"pledged": 175}},
            "expected": {"/term/principal": 350},
        }]), encoding="utf-8")
        self.acceptance = load_acceptance(acceptance)

    @staticmethod
    def write_cli(checkout, calculation):
        (checkout / "size.py").write_text(
            "import json\nimport sys\nfrom pathlib import Path\n"
            'amount = json.loads(Path(sys.argv[1]).read_text())["pledged"]\n'
            f'print(json.dumps({{"term": {{"principal": {calculation}}}}}))\n',
            encoding="utf-8",
        )

    @patch("backend.acceptance.app_server.run_commands", side_effect=execute_python)
    def test_acceptance_uses_the_pinned_commit_and_exact_values(self, _commands):
        self.write_cli(self.repo, "amount * 2")
        receipt = verify(self.repo, self.base, self.acceptance, cancel=threading.Event())
        self.assertFalse(receipt["passed"])
        self.assertEqual(receipt["checks"][0]["observations"][0]["actual"], 175)

        git(self.repo, "add", "size.py")
        git(self.repo, "-c", "commit.gpgsign=false", "commit", "-qm", "Candidate")
        head = git(self.repo, "rev-parse", "HEAD")
        self.write_cli(self.repo, "amount * 3")
        receipt = verify(self.repo, head, self.acceptance, cancel=threading.Event())
        self.assertTrue(receipt["passed"])
        self.assertEqual(receipt["head_sha"], head)
        self.assertEqual(receipt["contract_hash"], self.acceptance["contract_hash"])

        self.acceptance["checks"][0]["expected"]["/term/principal"] = 525
        with self.assertRaisesRegex(ValueError, "登録時"):
            verify(self.repo, head, self.acceptance, cancel=threading.Event())

    @patch("backend.acceptance.app_server.run_commands", side_effect=execute_python)
    @patch("backend.development.run_turn")
    def test_failed_candidate_is_retained_and_next_attempt_repairs_it(self, develop, _commands):
        document = {"id": "synthetic-finance", "title": "Synthetic sizing", "body": "Double the eligible amount.",
                    "paths": ["size.py"]}
        key, spec = prepare_local(self.repo, document, base="HEAD", acceptance=self.acceptance)
        spec["worktree_root"] = str(self.root / "worktrees")
        state = State(self.root / "ledger.sqlite3")
        run_id = state.enqueue("development", key, document["title"], spec)
        self.assertEqual(state.enqueue("development", key, document["title"], spec), run_id)
        with self.assertRaises(Conflict):
            state.allow_publish(run_id)

        def propose(cwd, prompt, **_options):
            self.write_cli(cwd, "amount * 2" if "Holdout loan size" in prompt else "amount * 2.0")
            return "Implementation ready"

        develop.side_effect = propose
        Runner(state, 1).work(once=True)
        first = state.get(run_id)
        self.assertEqual(first["state"], "failed")
        self.assertFalse(first["result"]["verification"]["passed"])
        self.assertEqual(first["result"]["verification"]["checks"][0]["observations"][0]["actual"], 350.0)
        state.retry(run_id)
        Runner(state, 1).work(once=True)
        done = state.get(run_id, history=True)
        self.assertEqual(done["state"], "completed")
        self.assertEqual([attempt["state"] for attempt in done["attempts"]], ["failed", "completed"])
        self.assertEqual(done["result"]["worktree"], first["result"]["worktree"])
        self.assertTrue(done["result"]["verification"]["passed"])
        candidate = Path(done["result"]["worktree"])
        self.assertEqual(git(candidate, "rev-parse", "HEAD^"), first["result"]["head_sha"])
