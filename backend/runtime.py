"""Run independent jobs on one host, with SQLite retaining their progress."""

import fcntl
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from .development import run_development
from .factory import run_comparison

LOGGER = logging.getLogger(__name__)

EVENT_LABELS = {
    "agent": "Codex の応答",
    "usage": "使用トークン",
    "command": "コマンド実行",
    "turn_started": "Codex の処理を開始しました。",
    "proposal": "候補の準備",
    "evaluation": "独立評価",
}


class WorkerBusy(RuntimeError):
    pass


@contextmanager
def lease(path):
    with path.open("a+b") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise WorkerBusy("同じ実行のワーカーが動いています。") from error
        yield file.fileno()


class Runner:
    def __init__(self, state, workers=2):
        if not 1 <= workers <= 2:
            raise ValueError("並列数は1または2を指定してください。")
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
                    raise InterruptedError("実行を停止しました。")
                handler = run_development if run["kind"] == "development" else run_comparison
                result = handler(run["payload"], cancel=cancel, emit=emit, checkpoint=checkpoint,
                                 progress=run["progress"], lease_fd=lease_fd)
            if run["kind"] == "factory":
                state = "awaiting_approval" if result["passed"] else "rejected"
                message = result["reason"]
            else:
                state = "completed"
                message = "ドラフト PR を記録しました。" if result.get("pr_url") else "worktree の変更を記録しました。"
            self.state.finish(run_id, attempt, state, message, result)
        except InterruptedError:
            self.state.finish(run_id, attempt, "stopped", "停止しました。途中の記録から再試行できます。")
        except (OSError, ValueError, RuntimeError) as error:
            self.state.finish(run_id, attempt, "failed", str(error)[:2000])
        except Exception:
            LOGGER.exception("Unexpected failure in run %s", run_id)
            self.state.finish(run_id, attempt, "failed", "実行中に予期しないエラーが発生しました。")
