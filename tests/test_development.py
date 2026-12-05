from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

from backend import development
from backend.app_server import run_turn


FAKE_APP_SERVER = Path(__file__).with_name("fake_development_app_server.py").resolve()
FAKE_GH = """
import json
import os
import subprocess
import sys
from pathlib import Path

action = sys.argv[2]
state = Path(os.environ["DEVELOPMENT_GH_STATE"])
payload = json.loads(state.read_text())
if action == "list":
    print(json.dumps(payload["prs"]))
elif action == "create":
    assert "--draft" in sys.argv
    assert sys.argv[sys.argv.index("--body-file") + 1] == "-"
    assert "Tracks #21." in sys.stdin.read()
    payload["created"] += 1
    payload["prs"].append({
        "number": 711,
        "url": "https://github.com/example/Capital-Compiler/pull/711",
        "state": "OPEN",
        "baseRefName": "main",
        "headRefName": "factory/issue-21",
        "headRefOid": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "isCrossRepository": False,
        "statusCheckRollup": [],
    })
    state.write_text(json.dumps(payload))
    print("Connection interrupted after creating the draft PR", file=sys.stderr)
    sys.exit(1)
elif action == "view":
    print(json.dumps(payload["prs"][0]))
else:
    raise AssertionError(sys.argv)
"""


def _git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(("git", *args), cwd=cwd, stderr=subprocess.DEVNULL, text=True).strip()


def _command(mode: str) -> tuple[str, ...]:
    return sys.executable, str(FAKE_APP_SERVER), mode


class AppServerTests(unittest.TestCase):
    def test_completes_a_structured_turn_with_interleaved_notifications(self):
        with tempfile.TemporaryDirectory() as directory:
            events = []
            answer = run_turn(
                Path(directory), "Propose a typed delay setting",
                cancel=threading.Event(), emit=lambda kind, data: events.append((kind, data)),
                command=_command("proposal"), output_schema={"type": "object"}, timeout=5,
            )
            self.assertEqual({"delay_months": 1}, json.loads(answer))
            usage = [data for kind, data in events if kind == "usage"]
            self.assertEqual(12, usage[0]["inputTokens"])
            self.assertEqual(14, usage[0]["totalTokens"])

    def test_stop_interrupts_the_active_turn(self):
        with tempfile.TemporaryDirectory() as directory:
            cancel = threading.Event()

            def stop_on_start(kind, _data):
                if kind == "turn_started":
                    cancel.set()

            with self.assertRaises(InterruptedError):
                run_turn(
                    Path(directory), "Wait until interrupted",
                    cancel=cancel, emit=stop_on_start, command=_command("wait"), timeout=5,
                )
            self.assertTrue((Path(directory) / "interrupt-received").exists())


class DevelopmentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        checkout = self.root / "checkout"
        remote = self.root / "remote.git"
        _git(self.root, "init", "-b", "main", str(checkout))
        _git(self.root, "init", "--bare", "-b", "main", str(remote))
        _git(checkout, "config", "user.name", "Fixture")
        _git(checkout, "config", "user.email", "fixture@example.invalid")
        (checkout / "README.md").write_text("Fixture repository\n")
        _git(checkout, "add", "README.md")
        _git(checkout, "commit", "-m", "Initial commit")
        _git(checkout, "remote", "add", "origin", str(remote))
        _git(checkout, "push", "origin", "main")
        self.spec = {
            "checkout": str(checkout),
            "repository": "example/Capital-Compiler",
            "number": 21,
            "base": "main",
            "base_sha": _git(checkout, "rev-parse", "HEAD"),
            "branch": "factory/issue-21",
            "title": "Deliver the tested slice",
            "body": "Create implementation.txt.",
            "issue_url": "https://github.com/example/Capital-Compiler/issues/21",
            "publish": False,
            "push_origin": str(remote),
            "worktree_root": str(self.root / "worktrees"),
        }
        self.progress = {}

    def checkpoint(self, _stage, data):
        self.progress = data.copy()

    def run_issue(self, checkpoint=None):
        return development.run_development(
            self.spec, cancel=threading.Event(), emit=lambda *_: None,
            checkpoint=checkpoint or self.checkpoint, progress=self.progress,
        )

    def test_recovers_the_candidate_commit_without_running_the_agent_twice(self):
        def crash_after_commit(stage, data):
            if stage == "coded":
                raise InterruptedError("Controller interrupted after git commit")
            self.checkpoint(stage, data)

        app_server = partial(run_turn, timeout=5)
        with (patch.object(development, "run_turn", app_server),
              patch.object(development, "_development_command", return_value=_command("development"))):
            with self.assertRaises(InterruptedError):
                self.run_issue(checkpoint=crash_after_commit)
        path = self.root / "worktrees" / "Capital-Compiler" / "factory-issue-21"
        self.assertEqual(str(path), self.progress["worktree"])
        self.assertEqual("2", _git(path, "rev-list", "--count", "HEAD"))

        with patch.object(development, "run_turn", side_effect=AssertionError("Agent called twice")):
            result = self.run_issue()
            self.assertEqual(result, self.run_issue())
        self.assertEqual(_git(path, "rev-parse", "HEAD"), result["head_sha"])
        self.assertIn("+Implementation from the fixture.", result["diff"])
        self.assertEqual("2", _git(path, "rev-list", "--count", "HEAD"))

    def test_reconciles_uncertain_draft_pr_creation_and_checks_the_exact_head(self):
        self.spec["publish"] = True
        binary = self.root / "bin"
        binary.mkdir()
        gh = binary / "gh"
        gh.write_text(f"#!{sys.executable}\n{FAKE_GH}")
        gh.chmod(0o755)
        state = self.root / "gh-state.json"
        state.write_text(json.dumps({"created": 0, "prs": []}))
        env = {"DEVELOPMENT_GH_STATE": str(state), "PATH": str(binary) + os.pathsep + os.environ["PATH"]}
        app_server = partial(run_turn, timeout=5)

        def crash_after_publish(stage, data):
            if stage == "published":
                raise InterruptedError("Controller interrupted after PR creation")
            self.checkpoint(stage, data)

        with (patch.dict(os.environ, env), patch.object(development, "run_turn", app_server),
              patch.object(development, "_development_command", return_value=_command("development"))):
            with self.assertRaises(InterruptedError):
                self.run_issue(checkpoint=crash_after_publish)
            self.assertNotIn("pr_number", self.progress)
            result = self.run_issue()
            self.assertEqual(711, result["pr_number"])
            self.assertEqual("pending", result["ci_status"])
            self.assertEqual(result, self.run_issue())
            self.assertEqual(1, json.loads(state.read_text())["created"])

            github = json.loads(state.read_text())
            github["prs"][0]["statusCheckRollup"] = [{"name": "Unit tests", "conclusion": "SUCCESS"}]
            state.write_text(json.dumps(github))
            self.assertEqual("passed", development.refresh_checks(self.spec, result)["ci_status"])
            github["prs"][0]["headRefOid"] = "a" * 40
            state.write_text(json.dumps(github))
            refreshed = development.refresh_checks(self.spec, result)
            self.assertEqual(("stale", []), (refreshed["ci_status"], refreshed["checks"]))


if __name__ == "__main__":
    unittest.main()
