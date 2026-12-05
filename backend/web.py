"""Local HTTP API for the diligence workspace and evidence room."""

import json
import logging
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

from .diligence import ROOT, STAGES, recipe
from .evidence import FIELDS, TITLES
from .extraction import propose
from .mandate import draft
from .market import Market, collect
from .memo import evidence_pack, memo
from .packages import demo_packages, example, package, parse_files
from .qualification import enqueue_verification
from .runtime import Runner, WorkerBusy
from .storage import Conflict, encode

ASSETS = {
    "/underwriting": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/assets/warehouse-amr.webp": ("assets/warehouse-amr.webp", "image/webp"),
    "/assets/mark.svg": ("assets/mark.svg", "image/svg+xml"),
}
for module in ("ui", "cases", "dialogs", "overview"):
    ASSETS[f"/{module}.js"] = (f"{module}.js", "text/javascript; charset=utf-8")
MAX_BODY = 30 * 1024 * 1024
LOG = logging.getLogger(__name__)


class Dashboard(ThreadingHTTPServer):
    def __init__(self, state, port):
        self.state = state
        self.market = Market(state)
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        LOG.debug(fmt, *args)

    def send(self, body, mime, *, status=200, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if filename:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(filename, safe=""))
        self.end_headers()
        self.wfile.write(body)

    def json(self, value, status=200):
        self.send(encode(value).encode(), "application/json; charset=utf-8", status=status)

    def dispatch(self, action):
        host = self.headers.get("Host")
        allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if host not in allowed or self.headers.get("Origin") not in (None, f"http://{host}"):
            self.json({"error": "ローカルのワークスペースからアクセスしてください。"}, 403)
            return
        try:
            action(urlsplit(self.path).path)
        except KeyError:
            self.json({"error": "対象が見つかりません。"}, 404)
        except Conflict as exc:
            self.json({"error": str(exc)}, 409)
        except (ValueError, RecursionError) as exc:
            self.json({"error": str(exc)}, 400)
        except (ConnectionResetError, BrokenPipeError):
            return
        except (RuntimeError, OSError) as exc:
            self.json({"error": f"処理を実行できませんでした。 {str(exc)[:400]}"}, 503)
        except Exception:
            LOG.exception("Workspace request failed")
            self.json({"error": "処理を完了できませんでした。サーバーのログを確認してください。"}, 500)

    def do_GET(self):
        self.dispatch(self.get)

    def do_POST(self):
        self.dispatch(self.post)

    def get(self, path):
        state = self.server.state
        portal = {"/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
                  "/market.js": ("market.js", "text/javascript; charset=utf-8"), "/market.css": ("market.css", "text/css; charset=utf-8"),
                  "/forms.js": ("forms.js", "text/javascript; charset=utf-8"), "/assets/robot-arm.jpg": ("assets/robot-arm.jpg", "image/jpeg")}
        if path in portal:
            file, mime = portal[path]
            self.send((ROOT / "public" / file).read_bytes(), mime)
        elif path in ("/api/market", "/api/v1/analytics"):
            party = int(parse_qs(urlsplit(self.path).query).get("investor", ["1"])[0])
            self.json(self.server.market.snapshot(party, metered=path.startswith("/api/v1/")))
        elif path in ASSETS:
            name, mime = ASSETS[path]
            self.send((ROOT / "frontend" / name).read_bytes(), mime)
        elif path == "/api/workspace":
            self.json({"deals": state.list_deals(), "runs": state.recent_runs(), "recipe": recipe(),
                       "stages": STAGES, "categories": TITLES, "fields": FIELDS})
        elif m := re.fullmatch(r"/api/deals/(\d+)", path):
            self.json(state.case(int(m[1])))
        elif m := re.fullmatch(r"/api/runs/([a-f0-9]{32})(?:/(memo\.md|report\.json|evidence\.zip))?", path):
            run = state.get(m[1], history=True)
            run["decision"] = state.decision_for_run(m[1])
            if not m[2]:
                self.json(run)
            elif run["kind"] != "diligence" or run["state"] != "completed":
                raise Conflict("DDが完了すると出力できます。")
            elif m[2] == "memo.md":
                self.send(memo(run, run["decision"]).encode(), "text/markdown; charset=utf-8",
                          filename=f"CC-{run['result']['deal']['id']:03d}-{m[1][:8]}-memo.md")
            elif m[2] == "evidence.zip":
                self.send(evidence_pack(state, run), "application/zip", filename=f"CC-{run['result']['deal']['id']:03d}-{m[1][:8]}.zip")
            else:
                self.send(json.dumps(run, ensure_ascii=False, indent=2).encode(), "application/json", filename=f"DD-{m[1][:8]}.json")
        elif m := re.fullmatch(r"/api/documents/(\d+)(/original)?", path):
            if m[2]:
                name, data = state.document(int(m[1]), raw=True)
                self.send(data, "application/octet-stream", filename=name)
            else:
                self.json(state.document(int(m[1])))
        elif m := re.fullmatch(r"/api/examples/(build|stream)(?:/([a-z]+))?", path):
            data = example(m[1])
            if m[2]:
                file = next((f for f in data["documents"] if f["kind"] == m[2]), None)
                if not file:
                    raise KeyError(m[2])
                self.send(file["text"].encode(), "application/octet-stream", filename=file["name"])
            else:
                self.send(json.dumps(data, ensure_ascii=False, indent=2).encode(), "application/json",
                          filename=f"{m[1]}-example.json")
        else:
            raise KeyError(path)

    def post(self, path):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("JSONで送信してください。")
        length = int(self.headers.get("Content-Length", 0))
        if not 1 <= length <= MAX_BODY:
            raise ValueError("リクエストの容量が上限を超えています。")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("JSONオブジェクトを指定してください。")
        state = self.server.state
        if path.startswith("/api/market/"):
            actor = int(parse_qs(urlsplit(self.path).query).get("investor", ["1"])[0])
            if path == "/api/market/draft-mandate":
                current = self.server.market.snapshot(actor)["investor"]["mandate"]
                self.json(draft(data.get("text"), current))
                return
            self.json(self.server.market.change(path.rsplit("/",1)[-1], data, actor))
            return
        if path == "/api/deals":
            self.json({"id": state.create_deal(data)}, 201)
            return
        if path == "/api/import":
            self.json({"id": state.import_case(package(data))}, 201)
            return
        if path == "/api/factory/verify":
            self.json({"id": enqueue_verification(state)}, 202)
            return
        if m := re.fullmatch(r"/api/documents/(\d+)/propose", path):
            candidates = propose(state.document(int(m[1])))
            self.json({"candidates": candidates})
            return
        if m := re.fullmatch(r"/api/deals/(\d+)/(documents|annotations|terms|runs|decision)", path):
            deal_id, revision = int(m[1]), data.get("revision")
            if m[2] == "runs":
                self.json({"id": state.queue(deal_id, revision)}, 202)
            elif m[2] == "documents":
                docs = parse_files(data.get("documents"))
                if not docs:
                    raise ValueError("ファイルを1つ以上選んでください。")
                self.json({"run_id": state.add_documents(deal_id, revision, docs, run=True)}, 202)
            elif m[2] == "annotations":
                self.json({"run_id": state.annotate(deal_id, revision, data.get("document_id"),
                           data.get("selections"), data.get("actor"))}, 202)
            elif m[2] == "terms":
                state.edit_terms(deal_id, revision, data)
                self.json({"id": deal_id})
            else:
                state.decide(deal_id, revision, data.get("run_id"), data.get("action"), data.get("actor"), data.get("note"))
                self.json({"id": deal_id})
        elif m := re.fullmatch(r"/api/runs/([a-f0-9]{32})/(stop|retry)", path):
            action = state.stop if m[2] == "stop" else state.retry
            action(m[1])
            self.json({"id": m[1]})
        else:
            raise KeyError(path)


def serve(state, port, *, workers=2, demo=True):
    stop = threading.Event()
    def work():
        try:
            Runner(state, workers).work(stop)
        except WorkerBusy:
            LOG.info("Another worker is processing this database.")

    with Dashboard(state, port) as server:
        state.seed_once(demo_packages() if demo else [])
        server.market.seed()
        collector = threading.Thread(target=collect, args=(server.market, stop), name="monthly-import")
        collector.start()
        worker = threading.Thread(target=work, name="factory-worker")
        worker.start()
        print(f"Capital Compiler  http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        finally:
            stop.set()
            worker.join()
            collector.join()
