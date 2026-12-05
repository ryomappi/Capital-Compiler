"""A subprocess fixture that exercises the JSONL App Server transport."""

import json
import sys
import time
from pathlib import Path


def send(**message):
    print(json.dumps(message), flush=True)


mode = sys.argv[1]
for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    identifier = request.get("id")
    params = request.get("params", {})
    if method == "initialize":
        assert params["clientInfo"]["name"] == "capital_compiler"
        send(id=identifier, result={})
    elif method == "thread/start":
        expected = "read-only" if mode == "proposal" else "workspace-write"
        assert params["sandbox"] == expected
        assert params["approvalPolicy"] == "never"
        assert params["cwd"] == str(Path.cwd())
        send(id=identifier, result={"thread": {"id": "thread-1"}})
    elif method == "turn/start":
        assert params["threadId"] == "thread-1"
        assert params["sandboxPolicy"]["networkAccess"] is False
        if mode == "proposal":
            assert params["sandboxPolicy"]["type"] == "readOnly"
            assert params["outputSchema"]["type"] == "object"
            assert "shell_tool" in sys.argv
            assert "plugins" in sys.argv
        else:
            assert params["sandboxPolicy"]["writableRoots"] == [str(Path.cwd())]
            assert params["sandboxPolicy"]["excludeSlashTmp"]
        turn = {"id": "turn-1", "status": "inProgress", "items": []}
        send(method="turn/started", params={"threadId": "thread-1", "turn": turn})
        if mode == "wait":
            send(id=identifier, result={"turn": turn})
            continue
        if mode == "development":
            Path("implementation.txt").write_text("Implementation from the fixture.\n")
        text = '{"delay_months":1}' if mode == "proposal" else "Implemented the issue."
        item = {"id": "message-1", "type": "agentMessage", "text": text}
        send(
            method="item/completed",
            params={"threadId": "thread-1", "turnId": "turn-1", "item": item, "completedAtMs": int(time.time() * 1000)},
        )
        send(id=identifier, result={"turn": turn})
        usage = {
            "inputTokens": 12, "cachedInputTokens": 0, "outputTokens": 2,
            "reasoningOutputTokens": 0, "totalTokens": 14,
        }
        send(
            method="thread/tokenUsage/updated",
            params={"threadId": "thread-1", "turnId": "turn-1", "tokenUsage": {"total": usage, "last": usage}},
        )
        send(
            method="turn/completed",
            params={"threadId": "thread-1", "turn": {"id": "turn-1", "status": "completed", "items": [item]}},
        )
    elif method == "turn/interrupt":
        assert params == {"threadId": "thread-1", "turnId": "turn-1"}
        Path("interrupt-received").touch()
        send(id=identifier, result={})
