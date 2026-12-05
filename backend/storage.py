"""The run ledger and the demo's model registry."""

import hashlib
import json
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
        self.path.parent.mkdir(parents=True, exist_ok=True)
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
                CREATE TABLE IF NOT EXISTS model_versions (
                    id TEXT PRIMARY KEY, delay_months INTEGER NOT NULL CHECK (delay_months BETWEEN 1 AND 3),
                    previous_id TEXT REFERENCES model_versions(id),
                    run_id TEXT UNIQUE REFERENCES runs(id), candidate_hash TEXT
                );
                CREATE TABLE IF NOT EXISTS active_model (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    version_id TEXT NOT NULL REFERENCES model_versions(id)
                );
                CREATE TABLE IF NOT EXISTS model_events (
                    seq INTEGER PRIMARY KEY, action TEXT NOT NULL, actor TEXT NOT NULL,
                    from_id TEXT NOT NULL REFERENCES model_versions(id),
                    to_id TEXT NOT NULL REFERENCES model_versions(id), time TEXT NOT NULL
                );
                INSERT OR IGNORE INTO model_versions (id, delay_months) VALUES ('baseline', 2);
                INSERT OR IGNORE INTO active_model (singleton, version_id) VALUES (1, 'baseline');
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

    def enqueue(self, kind, work_key, title, payload, *, max_attempts=3, repeat_after_completion=False):
        with self._write() as db:
            if repeat_after_completion:
                current = db.execute("""
                    SELECT id FROM runs WHERE kind = ? AND work_key GLOB ?
                    AND state IN ('queued', 'running', 'stopping', 'awaiting_approval')
                    ORDER BY created_at DESC LIMIT 1
                """, (kind, work_key + ":*")).fetchone()
                if current:
                    return current["id"]
                work_key += ":" + uuid4().hex
            run_id = uuid4().hex
            created = now()
            inserted = db.execute("""
                INSERT INTO runs (id, kind, work_key, title, payload, state, stage, message,
                                  max_attempts, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'queued', 'queued', ?, ?, ?, ?)
                ON CONFLICT (kind, work_key) DO NOTHING
            """, (run_id, kind, work_key, title, encode(payload), "実行を待っています。", max_attempts,
                  created, created)).rowcount
            if inserted:
                self._event(db, {"id": run_id, "attempt": 0}, "queued", "実行を登録しました。")
                return run_id
            prior = db.execute("SELECT id FROM runs WHERE kind = ? AND work_key = ?", (kind, work_key)).fetchone()
            run = self._run(db, prior["id"])
            if kind == "development" and payload["publish"] and not run["payload"]["publish"]:
                raise Conflict("この Issue はローカル実行として登録済みです。dev publish でドラフト PR の作成を許可できます。")
            return run["id"]

    def allow_publish(self, run_id):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["kind"] != "development":
                raise Conflict("開発の実行 ID を指定してください。")
            if run["payload"]["publish"]:
                return
            if run["state"] in {"running", "stopping"}:
                raise Conflict("現在の試行が終了してから公開を指定してください。")
            run["payload"]["publish"] = True
            self._reset(db, run, "ドラフト PR の作成を許可しました。", payload=run["payload"])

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
            """, ("実行を開始しました。", started, run_id))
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
                raise Conflict("実行中の試行が切り替わりました。")
            db.execute("UPDATE runs SET stage=?, progress=?, updated_at=? WHERE id=?",
                       (stage, encode(progress), now(), run_id))
            self._event(db, run, "checkpoint", stage)

    def finish(self, run_id, attempt, state, message, result=None):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["attempt"] == attempt and run["state"] in {"running", "stopping"}:
                if run["state"] == "stopping":
                    state, message, result = "stopped", "停止しました。再試行できます。", None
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
                self._finish(db, run, "stopped", "前回のワーカーが中断されました。記録から再試行できます。")

    def stop(self, run_id):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["state"] in {"stopping", "stopped"}:
                return
            if run["state"] == "queued":
                self._finish(db, run, "stopped", "開始前に停止しました。")
            elif run["state"] == "running":
                message = "停止を要求しました。"
                db.execute("UPDATE runs SET state='stopping', message=?, updated_at=? WHERE id=?",
                           (message, now(), run_id))
                self._event(db, run, "stopping", message)
            else:
                raise Conflict("実行待ちまたは実行中の試行を停止できます。")

    def _reset(self, db, run, message, *, payload):
        if run["attempt"] >= run["max_attempts"]:
            raise Conflict("再試行の上限に達しました。")
        db.execute("UPDATE runs SET state='queued', stage='queued', message=?, payload=?, updated_at=? WHERE id=?",
                   (message, encode(payload), now(), run["id"]))
        self._event(db, run, "queued", message)

    def retry(self, run_id):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["state"] == "queued":
                return
            if run["state"] not in {"stopped", "failed"}:
                raise Conflict("停止済みまたは失敗した実行を再試行できます。")
            self._reset(db, run, "前回の実行記録を使って再試行します。", payload=run["payload"])

    def record_checks(self, run_id, result):
        with self._write() as db:
            run = self._run(db, run_id)
            if run["kind"] != "development" or run["state"] != "completed":
                raise Conflict("完了した開発実行を選んでください。")
            if run["result"].get("head_sha") != result.get("head_sha"):
                raise Conflict("別のコミットの CI 結果を記録できません。")
            if result != run["result"]:
                db.execute("UPDATE runs SET result=?, updated_at=? WHERE id=?", (encode(result), now(), run_id))
                self._event(db, run, "checks", "PR の CI 結果を更新しました。", {"ci_status": result["ci_status"]})

    @staticmethod
    def _active(db):
        return dict(db.execute("""
            SELECT versions.* FROM model_versions versions
            JOIN active_model active ON active.version_id = versions.id
        """).fetchone())

    def active_model(self):
        with closing(self._connect()) as db:
            return self._active(db)

    @staticmethod
    def _actor(value):
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 100:
            raise ValueError("担当者名を1〜100文字で入力してください。")
        return value.strip()

    def approve(self, run_id, actor, candidate_hash):
        actor = self._actor(actor)
        with self._write() as db:
            run = self._run(db, run_id)
            if run["kind"] != "factory" or run["state"] not in {"awaiting_approval", "approved"}:
                raise Conflict("評価に合格した Factory の比較結果を選んでください。")
            candidate = run["result"]["candidate"]
            if candidate["hash"] != candidate_hash:
                raise Conflict("比較した候補のハッシュと一致しません。")
            version_id = "model-" + run_id
            if run["state"] == "approved":
                return dict(db.execute("SELECT * FROM model_versions WHERE id=?", (version_id,)).fetchone())
            current = self._active(db)
            if current["id"] != run["result"]["baseline"]["id"]:
                raise Conflict("現行版が切り替わりました。現行版を使って候補を比較し直してください。")
            db.execute("INSERT INTO model_versions VALUES (?, ?, ?, ?, ?)",
                       (version_id, candidate["delay_months"], current["id"], run_id, candidate_hash))
            self._switch(db, "approve", actor, current["id"], version_id)
            message = "比較した候補をデモに適用しました。"
            db.execute("UPDATE runs SET state='approved', message=?, updated_at=? WHERE id=?", (message, now(), run_id))
            self._event(db, run, "approved", message, {"actor": actor, "candidate_hash": candidate_hash, "version_id": version_id})
            return self._active(db)

    @staticmethod
    def _switch(db, action, actor, previous, target):
        db.execute("UPDATE active_model SET version_id=? WHERE singleton=1", (target,))
        db.execute("INSERT INTO model_events (action, actor, from_id, to_id, time) VALUES (?, ?, ?, ?, ?)",
                   (action, actor, previous, target, now()))

    def rollback(self, actor, expected_version):
        actor = self._actor(actor)
        with self._write() as db:
            current = self._active(db)
            if current["id"] != expected_version:
                raise Conflict("現行版が切り替わりました。画面を更新してください。")
            previous = current["previous_id"]
            if previous is None:
                raise Conflict("復元できる旧版がありません。")
            self._switch(db, "rollback", actor, current["id"], previous)
            run = self._run(db, current["run_id"])
            self._event(db, run, "rollback", "旧版に復元しました。", {"actor": actor, "version_id": previous})
            return self._active(db)
