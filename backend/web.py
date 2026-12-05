"""Loopback dashboard over the same ledger used by the batch commands."""

import json
import logging
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .development import refresh_checks
from .factory import CASE_PATH, PROJECT, enqueue_comparison, read_json
from .runtime import Runner, WorkerBusy
from .storage import Conflict, encode
from .warehouse import review_case

LOGGER = logging.getLogger(__name__)

ASSETS = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/styles.css": ("styles.css", "text/css"),
}
RUN_PATH = re.compile(r"/api/runs/([0-9a-f]{32})(?:/(stop|retry|approve|refresh))?\Z")


def refresh_run(state, run_id):
    run = state.get(run_id)
    if run["kind"] != "development" or run["state"] != "completed" or not run["result"].get("pr_url"):
        raise Conflict("PR が記録された開発実行を選んでください。")
    result = refresh_checks(run["payload"], run["result"])
    state.record_checks(run_id, result)
    return result


def public_run(run):
    run.pop("work_key", None)
    if run["kind"] == "factory":
        run["payload"] = {key: run["payload"][key] for key in ("baseline", "delay_months", "evaluator_hash")}
    return run


class Dashboard(ThreadingHTTPServer):
    def __init__(self, state, port):
        self.state = state
        super().__init__(("127.0.0.1", port), DashboardHandler)

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_port}"


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        LOGGER.debug(fmt, *args)

    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, value):
        self._send(status, encode(value).encode(), "application/json")

    def _allowed_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _dispatch(self, method):
        if not self._allowed_host():
            self._json(HTTPStatus.FORBIDDEN, {"error": "ローカルのダッシュボードからアクセスしてください。"})
            return
        try:
            path = urlsplit(self.path).path
            if method == "GET":
                self._get(path)
            else:
                self._post(path)
        except KeyError:
            self._json(HTTPStatus.NOT_FOUND, {"error": "実行が見つかりません。"})
        except Conflict as error:
            self._json(HTTPStatus.CONFLICT, {"error": str(error)})
        except ValueError as error:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except (OSError, RuntimeError) as error:
            self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(error)[:1500]})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def _get(self, path):
        state = self.server.state
        if path in ASSETS:
            name, content_type = ASSETS[path]
            self._send(HTTPStatus.OK, (PROJECT / "frontend" / name).read_bytes(), content_type)
            return
        if path == "/api/state":
            active = state.active_model()
            try:
                review = review_case(read_json(CASE_PATH), active["delay_months"])
                error = None
            except (OSError, ValueError) as failure:
                review, error = None, str(failure)
            self._json(HTTPStatus.OK, {"active_model": active, "runs": state.list_runs(), "review": review, "review_error": error})
            return
        match = RUN_PATH.fullmatch(path)
        if match and match[2] is None:
            self._json(HTTPStatus.OK, public_run(state.get(match[1], history=True)))
            return
        raise KeyError(path)

    def _post(self, path):
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{self.headers['Host']}":
            self._json(HTTPStatus.FORBIDDEN, {"error": "画面と同じオリジンから操作してください。"})
            return
        if self.headers.get_content_type() != "application/json":
            raise ValueError("JSON 形式のリクエストが必要です。")
        length = int(self.headers.get("Content-Length", 0))
        if not 1 <= length <= 16384:
            raise ValueError("リクエストのサイズが範囲外です。")
        payload = json.loads(self.rfile.read(length))
        if not isinstance(payload, dict):
            raise ValueError("JSON オブジェクトを送信してください。")
        state = self.server.state
        if path == "/api/factory":
            self._json(HTTPStatus.ACCEPTED, {"id": enqueue_comparison(state, payload.get("delay_months"))})
            return
        if path == "/api/model/rollback":
            self._json(HTTPStatus.OK, state.rollback(payload.get("actor"), payload.get("expected_version")))
            return
        match = RUN_PATH.fullmatch(path)
        if not match or not match[2]:
            raise KeyError(path)
        run_id, action = match.groups()
        if action == "stop":
            state.stop(run_id)
        elif action == "retry":
            state.retry(run_id)
        elif action == "refresh":
            refresh_run(state, run_id)
        else:
            state.approve(run_id, payload.get("actor"), payload.get("candidate_hash"))
        self._json(HTTPStatus.OK, {"id": run_id})


def serve(state, port, *, workers=2, run_worker=True):
    shutdown = threading.Event()
    thread = None

    def work():
        try:
            Runner(state, workers).work(shutdown)
        except WorkerBusy:
            LOGGER.warning("既存のワーカーを監視します。")

    with Dashboard(state, port) as server:
        if run_worker:
            thread = threading.Thread(target=work, name="factory-worker")
            thread.start()
        print(f"Steel Street — {server.origin}", flush=True)
        try:
            server.serve_forever()
        finally:
            shutdown.set()
            if thread is not None:
                thread.join()
