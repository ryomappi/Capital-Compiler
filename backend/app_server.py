"""One bounded Codex App Server connection per attempt."""

from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO


_MAX_MESSAGE_BYTES = 4 * 1024 * 1024
_OPT_OUT = [
    "item/agentMessage/delta",
    "item/commandExecution/outputDelta",
    "item/reasoning/summaryTextDelta",
    "item/reasoning/textDelta",
]


class _Connection:
    def __init__(
        self,
        process: subprocess.Popen[bytes],
        diagnostic: BinaryIO,
        cancel: threading.Event,
        timeout: float,
    ) -> None:
        self.process = process
        self.diagnostic = diagnostic
        self.cancel = cancel
        self.deadline = time.monotonic() + timeout
        self.buffer = bytearray()
        self.request_id = 0
        assert process.stdin is not None and process.stdout is not None
        self.input = process.stdin
        self.output = process.stdout

    def send(self, message: dict) -> None:
        try:
            self.input.write((json.dumps(message, ensure_ascii=True) + "\n").encode())
            self.input.flush()
        except BrokenPipeError as error:
            raise RuntimeError(self.exit_message()) from error

    def exit_message(self) -> str:
        self.diagnostic.seek(0, os.SEEK_END)
        size = self.diagnostic.tell()
        self.diagnostic.seek(max(0, size - 1600))
        detail = self.diagnostic.read().decode(errors="replace").strip()
        return f"Codex App Server exited before completing the request. {detail}".strip()

    def receive(self, *, stopping: bool = False) -> dict:
        while True:
            if self.cancel.is_set() and not stopping:
                raise InterruptedError("Codex turn stopped")
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Codex App Server timed out")
            newline = self.buffer.find(b"\n")
            if newline >= 0:
                if newline > _MAX_MESSAGE_BYTES:
                    raise RuntimeError("Codex App Server message is too large")
                line = bytes(self.buffer[:newline])
                del self.buffer[: newline + 1]
                try:
                    message = json.loads(line)
                except (ValueError, UnicodeError) as error:
                    raise RuntimeError("Invalid JSON from Codex App Server") from error
                if not isinstance(message, dict):
                    raise RuntimeError("Expected a JSON-RPC object from Codex App Server")
                return message
            if len(self.buffer) > _MAX_MESSAGE_BYTES:
                raise RuntimeError("Codex App Server message is too large")
            readable, _, _ = select.select([self.output], [], [], min(0.1, remaining))
            if readable:
                data = os.read(self.output.fileno(), 65536)
                if not data:
                    raise RuntimeError(self.exit_message())
                self.buffer.extend(data)

    def request(self, method: str, params: dict) -> int:
        self.request_id += 1
        self.send({"id": self.request_id, "method": method, "params": params})
        return self.request_id

    def deny_request(self, message: dict) -> None:
        method = message["method"]
        if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            response = {"result": {"decision": "decline"}}
        else:
            response = {"error": {"code": -32601, "message": "Request is unavailable in this worker"}}
        self.send({"id": message["id"], **response})

    def call(self, method: str, params: dict, event: Callable[[dict], None]) -> dict:
        request = self.request(method, params)
        while True:
            message = self.receive()
            if "method" in message:
                if "id" in message:
                    self.deny_request(message)
                else:
                    event(message)
                continue
            if message.get("id") == request:
                if "error" in message:
                    description = _object(message["error"]).get("message", "unknown error")
                    raise RuntimeError(f"Codex App Server {method}: {description}")
                return _object(message.get("result"))


def _object(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _id(value: Any, name: str) -> str:
    identifier = _object(value).get("id")
    if not isinstance(identifier, str) or not identifier:
        raise RuntimeError(f"Codex App Server did not return a {name} ID")
    return identifier


def _args(command: tuple[str, ...], proposal: bool) -> list[str]:
    args = [
        *command,
        "--strict-config",
        "--listen", "stdio://",
        "-c", 'web_search="disabled"',
        "-c", "mcp_servers={}",
        "-c", 'shell_environment_policy.inherit="none"',
        "--disable", "apps",
        "--disable", "hooks",
        "--disable", "multi_agent",
    ]
    if proposal:
        args.extend([
            "--disable", "shell_tool",
            "--disable", "unified_exec",
            "--disable", "plugins",
            "-c", "project_doc_max_bytes=0",
        ])
    return args


def _env() -> dict[str, str]:
    # The controller authenticates GitHub outside of the agent process.
    allowed = {
        "HOME", "USER", "LOGNAME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR",
        "CODEX_HOME", "OPENAI_API_KEY", "SSL_CERT_FILE", "SSL_CERT_DIR",
    }
    return {key: os.environ[key] for key in allowed if key in os.environ}


def _agent_text(item: dict) -> str | None:
    value = item.get("text")
    if item.get("type") == "agentMessage" and isinstance(value, str):
        return value
    return None


def _observe(message: dict, emit: Callable[[str, dict], None]) -> str | None:
    method = message.get("method")
    params = _object(message.get("params"))
    if method == "item/completed":
        item = _object(params.get("item"))
        text = _agent_text(item)
        if text is not None:
            emit("agent", {"text": text[:16000]})
            return text
        if item.get("type") == "commandExecution":
            emit("command", {
                "command": str(item.get("command", ""))[:4000],
                "status": item.get("status"),
                "exit_code": item.get("exitCode"),
            })
    if method == "thread/tokenUsage/updated":
        emit("usage", _object(_object(params.get("tokenUsage")).get("total")))
    if method == "turn/started":
        emit("turn_started", {"turn_id": _object(params.get("turn")).get("id")})
    if method == "error":
        error = _object(params.get("error"))
        emit("agent_error", {"message": str(error.get("message", ""))[:1600]})
    return None


def _terminate(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except PermissionError:
        process.terminate()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            process.kill()
        process.wait()


@contextmanager
def _session(cwd, cancel, timeout, command, proposal, lease_fd):
    if cancel.is_set():
        raise InterruptedError("Codex App Server execution stopped")
    with tempfile.TemporaryFile() as diagnostic, subprocess.Popen(
        _args(command, proposal),
        cwd=cwd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=diagnostic,
        env=_env(),
        start_new_session=True,
        pass_fds=() if lease_fd is None else (lease_fd,),
    ) as process:
        connection = _Connection(process, diagnostic, cancel, timeout)
        try:
            connection.call("initialize", {
                "clientInfo": {"name": "capital_compiler", "version": "0.1.0"},
                "capabilities": {"optOutNotificationMethods": _OPT_OUT},
            }, lambda _: None)
            connection.send({"method": "initialized"})
            yield connection
        finally:
            _terminate(process)


def run_commands(cwd: Path, commands: list[list[str]], *, cancel, lease_fd=None) -> list[dict]:
    """Execute bounded checks without an agent turn or write access to the checkout."""
    timeout_ms = 20000
    with _session(cwd, cancel, 20 + len(commands) * 22, ("codex", "app-server"), True, lease_fd) as connection:
        return [
            connection.call("command/exec", {
                "command": argv,
                "cwd": str(cwd),
                "timeoutMs": timeout_ms,
                "outputBytesCap": 512 * 1024,
                "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
            }, lambda _: None)
            for argv in commands
        ]


def run_turn(
    cwd: Path,
    prompt: str,
    *,
    cancel: threading.Event,
    emit: Callable[[str, dict], None],
    output_schema: dict | None = None,
    timeout: float = 600,
    command: tuple[str, ...] = ("codex", "app-server"),
    lease_fd: int | None = None,
) -> str:
    """Run one turn in a workspace, or a read-only structured proposal turn."""
    proposal = output_schema is not None
    worktree = str(cwd.resolve(strict=True))
    with _session(worktree, cancel, timeout, command, proposal, lease_fd) as connection:
        thread_id = None
        turn_id = None
        try:
            thread = connection.call("thread/start", {
                "cwd": worktree,
                "sandbox": "read-only" if proposal else "workspace-write",
                "approvalPolicy": "never",
                "ephemeral": True,
            }, lambda _: None)
            thread_id = _id(thread.get("thread"), "thread")
            policy: dict[str, Any] = {"type": "readOnly", "networkAccess": False}
            if not proposal:
                policy = {
                    "type": "workspaceWrite",
                    "writableRoots": [worktree],
                    "networkAccess": False,
                    "excludeTmpdirEnvVar": True,
                    "excludeSlashTmp": True,
                }
            turn_params = {
                "threadId": thread_id,
                "input": [{"type": "text", "text": prompt}],
                "sandboxPolicy": policy,
            }
            if output_schema is not None:
                turn_params["outputSchema"] = output_schema
                turn_params["effort"] = "low"
            early: list[dict] = []
            started = connection.call("turn/start", turn_params, early.append)
            turn_id = _id(started.get("turn"), "turn")
            last_text = ""
            pending = iter(early)
            while True:
                message = next(pending, None)
                if message is None:
                    message = connection.receive()
                if "id" in message:
                    if "method" in message:
                        connection.deny_request(message)
                    continue
                method = message.get("method")
                params = _object(message.get("params"))
                if params.get("threadId", thread_id) != thread_id:
                    continue
                turn = _object(params.get("turn"))
                if method in ("turn/started", "turn/completed"):
                    event_turn_id = turn.get("id")
                else:
                    event_turn_id = params.get("turnId", turn_id)
                if event_turn_id != turn_id:
                    continue
                text = _observe(message, emit)
                if text is not None:
                    last_text = text
                if method != "turn/completed":
                    continue
                if cancel.is_set():
                    raise InterruptedError("Codex turn stopped")
                if turn.get("status") != "completed":
                    detail = _object(turn.get("error")).get("message") or turn.get("status")
                    raise RuntimeError(f"Codex turn did not complete: {detail}")
                for item in turn.get("items", []):
                    text = _agent_text(_object(item))
                    if text is not None:
                        last_text = text
                if proposal and not last_text.strip():
                    raise RuntimeError("Codex App Server returned an empty proposal")
                return last_text
        except (InterruptedError, TimeoutError):
            if turn_id is not None and thread_id is not None:
                try:
                    request = connection.request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id})
                    connection.deadline = time.monotonic() + 0.5
                    while connection.receive(stopping=True).get("id") != request:
                        pass
                except (RuntimeError, TimeoutError):
                    pass
            raise
