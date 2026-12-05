"""Run independent jobs on one host, with SQLite retaining their progress."""

import fcntl
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from .development import run_development
from .diligence import VERDICTS, run_diligence
from .messages import english_error
from .qualification import qualify

LOGGER = logging.getLogger(__name__)

EVENT_LABELS = {
    "agent": "Agent response",
    "usage": "Token usage",
    "command": "Command executed",
    "turn_started": "Agent started.",
    "proposal": "Preparing candidate",
    "evaluation": "Evaluating candidate",
}


class WorkerBusy(RuntimeError):
    pass


@contextmanager
def lease(path):
    with path.open("a+b") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise WorkerBusy("A worker is already active for this run or database.") from error
        yield file.fileno()


class Runner:
    def __init__(self, state, workers=2):
        if not 1 <= workers <= 2:
            raise ValueError("Set the worker count to 1 or 2.")
        self.state = state
        self.workers = workers

    def work(self, shutdown=None, *, once=False):
        shutdown = shutdown or threading.Event()
        worker_guard = self.state.path.with_suffix(self.state.path.suffix + ".worker.lock")
        with lease(worker_guard), ThreadPoolExecutor(max_workers=self.workers) as pool:
            self.state.recover()
            active = {}
            try:
                while not shutdown.is_set():
                    for run_id, (future, cancel) in list(active.items()):
                        if future.done():
                            future.result()
                            del active[run_id]
                        elif self.state.get(run_id)["state"] == "stopping":
                            cancel.set()
                    while len(active) < self.workers and not shutdown.is_set():
                        run = self.state.claim()
                        if run is None:
                            break
                        cancel = threading.Event()
                        active[run["id"]] = (pool.submit(self._execute, run, cancel), cancel)
                    if once and not active:
                        break
                    shutdown.wait(0.25)
            finally:
                for _, cancel in active.values():
                    cancel.set()

    def _execute(self, run, cancel):
        run_id, attempt = run["id"], run["attempt"]

        def emit(kind, detail):
            message = detail.get("message") or detail.get("text") or EVENT_LABELS.get(kind, kind)
            self.state.event(run_id, attempt, kind, str(message)[:1500], detail)

        def checkpoint(stage, progress):
            self.state.checkpoint(run_id, attempt, stage, progress)

        guard = self.state.path.with_name(f"{self.state.path.name}.{run_id}.lock")
        try:
            with lease(guard) as lease_fd:
                if cancel.is_set():
                    raise InterruptedError("Run stopped.")
                options = dict(cancel=cancel, emit=emit, checkpoint=checkpoint, progress=run["progress"], lease_fd=lease_fd)
                if run["kind"] == "diligence":
                    result = run_diligence(self.state, run["payload"], **options)
                elif run["kind"] == "qualification":
                    result = qualify(run["payload"], **options)
                elif run["kind"] == "development":
                    result = run_development(run["payload"], **options)
                else:
                    raise ValueError("対応するワーカーがありません。")
            if run["kind"] == "diligence":
                state, message = "completed", VERDICTS[result["verdict"]]
            elif run["kind"] == "qualification":
                state = "completed" if result["passed"] else "failed"
                count = sum(check["passed"] for check in result["checks"])
                message = f"{count} / {len(result['checks'])} 件の受入ケースに合格"
            else:
                state = "completed"
                message = "Draft pull request recorded." if result.get("pr_url") else "Worktree changes committed."
                verification = result.get("verification")
                if verification:
                    if verification["passed"]:
                        message = f"Acceptance checks passed. {message}"
                    else:
                        state, message = "failed", "Acceptance checks failed. Retry to revise the candidate."
            self.state.finish(run_id, attempt, state, message, result)
        except InterruptedError:
            self.state.finish(run_id, attempt, "stopped", "Run stopped. Retry to resume from the recorded progress.")
        except (OSError, ValueError, RuntimeError) as error:
            self.state.finish(run_id, attempt, "failed", english_error(error)[:2000])
        except Exception:
            LOGGER.exception("Unexpected failure in run %s", run_id)
            self.state.finish(run_id, attempt, "failed", "An unexpected error interrupted the run.")
