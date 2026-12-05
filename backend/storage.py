"""SQLite ledger shared by diligence jobs and Software Factory development runs."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


class Conflict(ValueError):
    pass


class State:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, work_key TEXT NOT NULL,
                    title TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL,
                    stage TEXT NOT NULL, message TEXT NOT NULL, progress TEXT NOT NULL DEFAULT '{}',
                    result TEXT, attempt INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    UNIQUE (kind, work_key)
                );
                CREATE INDEX IF NOT EXISTS queue ON runs (state, created_at, id);
                CREATE TABLE IF NOT EXISTS attempts (
                    run_id TEXT NOT NULL REFERENCES runs(id), number INTEGER NOT NULL,
                    state TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
                    PRIMARY KEY (run_id, number)
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
                    attempt INTEGER NOT NULL, time TEXT NOT NULL, kind TEXT NOT NULL,
                    message TEXT NOT NULL, detail TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS run_events ON events (run_id, seq);
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def _write(self):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _run(db, run_id):
        row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        run = dict(row)
        for key in ("payload", "progress", "result"):
            run[key] = json.loads(run[key]) if run[key] is not None else None
        return run

    @staticmethod
    def _event(db, run, kind, message, detail=None):
        db.execute(
            "INSERT INTO events (run_id, attempt, time, kind, message, detail) VALUES (?, ?, ?, ?, ?, ?)",
            (run["id"], run["attempt"], now(), kind, message, encode(detail or {})),
        )

    def list_runs(self):
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute("""
                SELECT id, kind, title, state, stage, message, attempt, max_attempts, created_at, updated_at
                FROM runs ORDER BY updated_at DESC, id DESC LIMIT 100
            """)]

    def get(self, run_id, *, history=False):
        with closing(self._connect()) as db:
            run = self._run(db, run_id)
            if history:
                events = db.execute(
                    "SELECT time, kind, message, detail, attempt FROM events WHERE run_id = ? "
                    "ORDER BY seq DESC LIMIT 120", (run_id,),
                ).fetchall()
                run["events"] = [dict(row, detail=json.loads(row["detail"])) for row in reversed(events)]
                run["attempts"] = [dict(row) for row in db.execute(
                    "SELECT number, state, started_at, finished_at FROM attempts WHERE run_id = ? "
                    "ORDER BY number", (run_id,),
                )]
            return run

    def enqueue(self, kind, work_key, title, payload, *, max_attempts=3):
        with self._write() as db:
            return self._enqueue(db, kind, work_key, title, payload, max_attempts)

    def _enqueue(self, db, kind, work_key, title, payload, max_attempts=3):
        run_id = uuid4().hex
        created = now()
        inserted = db.execute("""
            INSERT INTO runs (id, kind, work_key, title, payload, state, stage, message,
                              max_attempts, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'queued', 'queued', ?, ?, ?, ?)
            ON CONFLICT (kind, work_key) DO NOTHING
        """, (run_id, kind, work_key, title, encode(payload), "Waiting for a worker.", max_attempts,
              created, created)).rowcount
        if inserted:
            self._event(db, {"id": run_id, "attempt": 0}, "queued", "Run queued.")
            return run_id
        prior = db.execute("SELECT id FROM runs WHERE kind = ? AND work_key = ?", (kind, work_key)).fetchone()
        run = self._run(db, prior["id"])
        if kind == "development" and "local_id" in payload and payload != run["payload"]:
            raise Conflict("This work order ID is already registered with a different brief or base commit.")
        if kind == "development" and payload.get("acceptance") and payload["acceptance"] != run["payload"].get("acceptance"):
            raise Conflict("This run is already registered with different acceptance conditions.")
        if kind == "development" and payload["publish"] and not run["payload"]["publish"]:
            raise Conflict("This issue is already queued. Use dev publish to allow a draft pull request.")
        return run["id"]

    def allow_publish(self, run_id):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["kind"] != "development":
                raise Conflict("Specify a development run ID.")
            if "local_id" in run["payload"]:
                raise Conflict("Draft pull requests are available for runs created from GitHub issues.")
            if run["payload"]["publish"]:
                return
            if run["state"] in {"running", "stopping"}:
                raise Conflict("Wait for the current attempt to finish before allowing publication.")
            run["payload"]["publish"] = True
            self._reset(db, run, "Draft pull request creation allowed.", payload=run["payload"])

    def claim(self):
        with self._write() as db:
            active_paths = [json.loads(row["payload"]).get("paths", []) for row in db.execute(
                "SELECT payload FROM runs WHERE kind='development' AND state IN ('running', 'stopping')"
            )]
            ready = db.execute("SELECT id, kind, payload FROM runs WHERE state='queued' ORDER BY created_at, id")
            row = next((item for item in ready if item["kind"] != "development" or not any(
                self._overlap(json.loads(item["payload"]).get("paths", []), paths) for paths in active_paths
            )), None)
            if row is None:
                return None
            run_id = row["id"]
            started = now()
            db.execute("""
                UPDATE runs SET state='running', stage='running', message=?, attempt=attempt+1, updated_at=?
                WHERE id=?
            """, ("Run started.", started, run_id))
            run = self._run(db, run_id)
            db.execute("INSERT INTO attempts VALUES (?, ?, 'running', ?, NULL)", (run_id, run["attempt"], started))
            self._event(db, run, "running", run["message"])
            return run

    @staticmethod
    def _overlap(left, right):
        return not left or not right or any(
            a == b or a.startswith(b + "/") or b.startswith(a + "/") for a in left for b in right
        )

    def event(self, run_id, attempt, kind, message, detail):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["attempt"] == attempt and run["state"] in {"running", "stopping"}:
                self._event(db, run, kind, message, detail)

    def checkpoint(self, run_id, attempt, stage, progress):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["attempt"] != attempt or run["state"] not in {"running", "stopping"}:
                raise Conflict("Another attempt is now active for this run.")
            db.execute("UPDATE runs SET stage=?, progress=?, updated_at=? WHERE id=?",
                       (stage, encode(progress), now(), run_id))
            self._event(db, run, "checkpoint", stage)

    def finish(self, run_id, attempt, state, message, result=None):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["attempt"] == attempt and run["state"] in {"running", "stopping"}:
                if run["state"] == "stopping":
                    state, message, result = "stopped", "Run stopped. You can retry it.", None
                self._finish(db, run, state, message, result)

    def _finish(self, db, run, state, message, result=None):
        finished = now()
        db.execute("UPDATE attempts SET state=?, finished_at=? WHERE run_id=? AND number=?",
                   (state, finished, run["id"], run["attempt"]))
        db.execute("UPDATE runs SET state=?, message=?, result=?, updated_at=? WHERE id=?",
                   (state, message, encode(result) if result is not None else None, finished, run["id"]))
        self._event(db, run, state, message)

    def recover(self):
        with self._write() as db:
            for row in db.execute("SELECT id FROM runs WHERE state IN ('running', 'stopping')").fetchall():
                run = self._run(db, row["id"])
                self._finish(db, run, "stopped", "The previous worker stopped. Retry to resume from the recorded progress.")

    def stop(self, run_id):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["state"] in {"stopping", "stopped"}:
                return
            if run["state"] == "queued":
                self._finish(db, run, "stopped", "Run stopped before starting.")
            elif run["state"] == "running":
                message = "Stop requested."
                db.execute("UPDATE runs SET state='stopping', message=?, updated_at=? WHERE id=?",
                           (message, now(), run_id))
                self._event(db, run, "stopping", message)
            else:
                raise Conflict("Select a queued or running job to stop.")

    def _reset(self, db, run, message, *, payload):
        if run["attempt"] >= run["max_attempts"]:
            raise Conflict("The run has used all its attempts.")
        db.execute("UPDATE runs SET state='queued', stage='queued', message=?, payload=?, updated_at=? WHERE id=?",
                   (message, encode(payload), now(), run["id"]))
        self._event(db, run, "queued", message)

    def retry(self, run_id):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["state"] == "queued":
                return
            if run["state"] not in {"stopped", "failed"}:
                raise Conflict("Select a stopped or failed run to retry.")
            self._reset(db, run, "Run queued to resume from the recorded progress.", payload=run["payload"])

    def record_checks(self, run_id, result):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["kind"] != "development" or run["state"] != "completed":
                raise Conflict("Select a completed development run.")
            if run["result"].get("head_sha") != result.get("head_sha"):
                raise Conflict("CI checks must belong to the recorded candidate commit.")
            if result != run["result"]:
                db.execute("UPDATE runs SET result=?, updated_at=? WHERE id=?", (encode(result), now(), run_id))
                self._event(db, run, "checks", "Pull request CI checks refreshed.", {"ci_status": result["ci_status"]})
