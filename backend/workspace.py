"""Case files, immutable evidence and revision-scoped diligence runs."""

import json
from contextlib import closing
from uuid import uuid4

from .diligence import deal_terms, recipe
from .evidence import required_documents, short_text
from .extraction import anchored
from .storage import Conflict, State, encode, now


class Workspace(State):
    def __init__(self, path):
        super().__init__(path)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS workspace_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS deals (
                    id INTEGER PRIMARY KEY, terms TEXT NOT NULL, revision INTEGER NOT NULL,
                    demo INTEGER NOT NULL, last_run TEXT REFERENCES runs(id), updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY, deal_id INTEGER NOT NULL REFERENCES deals(id),
                    kind TEXT NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
                    revision INTEGER NOT NULL, created_at TEXT NOT NULL, raw BLOB NOT NULL, parsed TEXT NOT NULL,
                    UNIQUE (deal_id, kind, revision)
                );
                CREATE INDEX IF NOT EXISTS case_docs ON documents(deal_id, kind, revision);
                CREATE TABLE IF NOT EXISTS decisions (
                    run_id TEXT PRIMARY KEY REFERENCES runs(id), deal_id INTEGER NOT NULL REFERENCES deals(id),
                    action TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL
                );
            """)

    @staticmethod
    def _deal(db, deal_id):
        row = db.execute("SELECT * FROM deals WHERE id=?", (deal_id,)).fetchone()
        if row is None:
            raise KeyError(deal_id)
        return dict(json.loads(row["terms"]), id=row["id"], revision=row["revision"], demo=bool(row["demo"]),
                    last_run=row["last_run"], updated_at=row["updated_at"])

    @staticmethod
    def _add_deal(db, terms, demo=False):
        return db.execute("INSERT INTO deals(terms,revision,demo,updated_at) VALUES (?,1,?,?)",
                          (encode(terms), int(demo), now())).lastrowid

    def create_deal(self, data):
        terms = deal_terms(data)
        with self._write() as db:
            return self._add_deal(db, terms)

    def import_case(self, package):
        with self._write() as db:
            deal_id = self._add_deal(db, deal_terms(package["terms"]))
            for doc, raw in package["documents"]:
                self._insert_doc(db, deal_id, 1, doc, raw)
            self._queue(db, self._deal(db, deal_id))
            return deal_id

    @staticmethod
    def _revision(deal, expected):
        if type(expected) is not int or expected != deal["revision"]:
            raise Conflict("案件が更新されました。最新の資料と条件を確認して再度操作してください。")

    def edit_terms(self, deal_id, expected_revision, data):
        terms = deal_terms(data)
        with self._write() as db:
            deal = self._deal(db, deal_id)
            self._revision(deal, expected_revision)
            if terms["program"] != deal["program"]:
                raise ValueError("審査方式の異なる申込は、新しい案件として登録してください。")
            if all(deal.get(key) == val for key, val in terms.items()):
                return
            db.execute("UPDATE deals SET terms=?, revision=revision+1, updated_at=? WHERE id=?",
                       (encode(terms), now(), deal_id))

    @staticmethod
    def _docs(db, deal_id):
        return [dict(row) for row in db.execute("""
            SELECT id, kind, name, sha256, size, revision, created_at FROM documents AS d
            WHERE deal_id=? AND revision=(
                SELECT MAX(revision) FROM documents WHERE deal_id=d.deal_id AND kind=d.kind
            ) ORDER BY kind
        """, (deal_id,))]

    @staticmethod
    def _insert_doc(db, deal_id, rev, doc, raw):
        db.execute("""
            INSERT INTO documents(deal_id,kind,name,size,sha256,revision,created_at,raw,parsed)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (deal_id, doc["kind"], doc["name"], len(raw), doc["sha256"], rev, now(), raw, encode(doc)))

    def add_documents(self, deal_id, expected_revision, documents, *, run=False):
        with self._write() as db:
            deal = self._deal(db, deal_id)
            self._revision(deal, expected_revision)
            allowed = required_documents(deal["program"])
            existing = {d["kind"]: d for d in self._docs(db, deal_id)}
            changed = False
            seen = set()
            for doc, raw in documents:
                kind = doc["kind"]
                if kind not in allowed or kind in seen:
                    raise ValueError("必要資料に対応する区分を、1区分につき1ファイル選んでください。")
                seen.add(kind)
                old = existing.get(kind, {})
                if old.get("sha256") == doc["sha256"] and old["name"] == doc["name"]:
                    continue
                self._insert_doc(db, deal_id, deal["revision"] + 1, doc, raw)
                changed = True
            if changed:
                db.execute("UPDATE deals SET revision=revision+1, updated_at=? WHERE id=?", (now(), deal_id))
            if run:
                return self._queue(db, self._deal(db, deal_id))
        return None

    def document(self, doc_id, *, raw=False):
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
            if row is None:
                raise KeyError(doc_id)
            if raw:
                return row["name"], row["raw"]
            result = json.loads(row["parsed"])
            result.update(id=row["id"], revision=row["revision"], deal_id=row["deal_id"])
            return result

    def annotate(self, deal_id, revision, doc_id, selections, actor):
        actor = short_text(actor, 80)
        if type(doc_id) is not int or not isinstance(selections, list) or not 1 <= len(selections) <= 16:
            raise ValueError("採用する項目を選択してください。")
        with self._write() as db:
            deal = self._deal(db, deal_id)
            self._revision(deal, revision)
            if doc_id not in {d["id"] for d in self._docs(db, deal_id)}:
                raise Conflict("現在の案件資料から引用してください。")
            row = db.execute("SELECT raw, parsed FROM documents WHERE id=?", (doc_id,)).fetchone()
            doc = json.loads(row["parsed"])
            for selection in selections:
                item = anchored(doc, selection)
                key = item["field"]
                if key in doc["facts"]:
                    raise Conflict("すでに採用された項目があります。原資料を確認してください。")
                doc["facts"][key] = item["typed"]
                doc["locations"][key] = f"p.{item['page']}「{item['quote']}」"
                doc.setdefault("annotations", {})[key] = dict(item, actor=actor)
            self._insert_doc(db, deal_id, revision + 1, doc, row["raw"])
            db.execute("UPDATE deals SET revision=revision+1, updated_at=? WHERE id=?", (now(), deal_id))
            return self._queue(db, self._deal(db, deal_id))

    def decision_for_run(self, run_id):
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM decisions WHERE run_id=?", (run_id,)).fetchone()
            return dict(row) if row else None

    def recent_runs(self):
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute("""
                SELECT id, title, kind, state, stage, message, attempt, created_at, updated_at,
                       json_extract(payload,'$.deal.id') deal_id,
                       json_extract(payload,'$.deal.revision') revision,
                       json_extract(result,'$.verdict') verdict FROM runs
                ORDER BY created_at DESC, rowid DESC LIMIT 150
            """)]

    def _queue(self, db, deal):
        compiled = recipe()
        if deal["last_run"]:
            prior = self._run(db, deal["last_run"])
            if (prior["state"] in {"queued", "running"} and prior["payload"]["deal"]["revision"] == deal["revision"]
                    and prior["payload"]["recipe"]["hash"] == compiled["hash"]):
                return prior["id"]
        docs = self._docs(db, deal["id"])
        frozen = {k: v for k, v in deal.items() if k not in {"last_run", "updated_at"}}
        spec = {"deal": frozen, "documents": [d["id"] for d in docs], "recipe": compiled}
        run_id = self._enqueue(db, "diligence", uuid4().hex, deal["name"], spec)
        db.execute("UPDATE deals SET last_run=?, updated_at=? WHERE id=?", (run_id, now(), deal["id"]))
        return run_id

    def queue(self, deal_id, expected_revision):
        with self._write() as db:
            deal = self._deal(db, deal_id)
            self._revision(deal, expected_revision)
            return self._queue(db, deal)

    def decide(self, deal_id, expected_revision, run_id, action, actor, note):
        if action not in ("advance", "return", "decline"):
            raise ValueError("判定を選択してください。")
        actor, note = short_text(actor, 80), short_text(note, 1500)
        with self._write() as db:
            deal = self._deal(db, deal_id)
            self._revision(deal, expected_revision)
            if not isinstance(run_id, str) or run_id != deal["last_run"]:
                raise Conflict("最新のDD結果で判定してください。")
            run = self._run(db, run_id)
            if (run["state"] != "completed" or run["payload"]["deal"]["revision"] != expected_revision
                    or run["payload"]["recipe"]["hash"] != recipe()["hash"]):
                raise Conflict("最新の条件・資料でDDを完了させてください。")
            if action == "advance" and run["result"]["verdict"] != "ready":
                raise Conflict("未達・未確認の条件を解消し、DDを再実行してください。")
            prior = db.execute("SELECT * FROM decisions WHERE run_id=?", (run_id,)).fetchone()
            if prior:
                if (prior["action"], prior["actor"], prior["note"]) == (action, actor, note):
                    return
                raise Conflict("この実行の判定は記録済みです。")
            db.execute("INSERT INTO decisions VALUES (?,?,?,?,?,?)", (run_id, deal_id, action, actor, note, now()))
            self._event(db, run, "decision", note, {"actor": actor, "action": action})

    def list_deals(self):
        current_hash = recipe()["hash"]
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT d.*, r.state, json_extract(r.payload, '$.deal.revision') run_rev,
                       json_extract(r.payload, '$.recipe.hash') recipe_hash,
                       json_extract(r.result, '$.verdict') verdict, decisions.action decision,
                       (SELECT COUNT(DISTINCT kind) FROM documents WHERE deal_id=d.id) doc_count
                FROM deals d LEFT JOIN runs r ON r.id=d.last_run
                LEFT JOIN decisions ON decisions.run_id=r.id ORDER BY d.id
            """)
            result = []
            for row in rows:
                status = row["state"] or "new"
                if row["last_run"] and (row["run_rev"] != row["revision"] or row["recipe_hash"] != current_hash):
                    status = "stale"
                elif status == "completed":
                    status = row["decision"] or row["verdict"]
                result.append(dict(json.loads(row["terms"]), id=row["id"], revision=row["revision"], status=status,
                                   demo=bool(row["demo"]), doc_count=row["doc_count"], updated_at=row["updated_at"],
                                   last_run=row["last_run"]))
            return result

    def case(self, deal_id):
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            deal = self._deal(db, deal_id)
            deal["documents"] = self._docs(db, deal_id)
            deal["run"] = self._run(db, deal["last_run"]) if deal["last_run"] else None
            deal["decisions"] = [dict(row) for row in db.execute(
                "SELECT * FROM decisions WHERE deal_id=? ORDER BY created_at DESC", (deal_id,))]
            deal["history"] = [dict(row) for row in db.execute("""
                SELECT id,state,created_at,updated_at,json_extract(payload,'$.deal.revision') revision
                FROM runs WHERE kind='diligence' AND json_extract(payload,'$.deal.id')=?
                ORDER BY created_at DESC, rowid DESC
            """, (deal_id,))]
            deal["required"] = required_documents(deal["program"])
            return deal

    def seed_once(self, packages):
        with self._write() as db:
            if db.execute("SELECT 1 FROM workspace_meta WHERE key='initialized'").fetchone():
                return
            if not db.execute("SELECT 1 FROM deals LIMIT 1").fetchone():
                for package in packages:
                    deal_id = self._add_deal(db, deal_terms(package["terms"]), demo=True)
                    for doc, raw in package["documents"]:
                        self._insert_doc(db, deal_id, 1, doc, raw)
                    if package["run"]:
                        self._queue(db, self._deal(db, deal_id))
            db.execute("INSERT INTO workspace_meta VALUES ('initialized','yes')")
