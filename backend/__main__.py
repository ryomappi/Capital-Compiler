import argparse
import json
import sys
import threading
from pathlib import Path

from .acceptance import load_acceptance, verify
from .development import prepare_local
from .diligence import ROOT, deal_terms, recipe, review
from .packages import package
from .qualification import qualify, verification_inputs
from .runtime import Runner
from .web import serve
from .workspace import Workspace


def main():
    cli = argparse.ArgumentParser(description="Capital Compiler · Robotics financing workspace")
    cli.add_argument("--db", type=Path, default=ROOT / ".capital/workspace.sqlite3")
    cmds = cli.add_subparsers(dest="cmd", required=True)
    web = cmds.add_parser("serve", help="Open the local workspace and start its Factory worker")
    web.add_argument("--port", type=int, default=8840)
    web.add_argument("--empty", action="store_true", help="Start a new workspace without example cases")
    for name in ("review", "import"):
        cmds.add_parser(name).add_argument("package", type=Path)
    cmds.add_parser("worker").add_argument("--once", action="store_true")
    for name in ("show", "retry"):
        cmds.add_parser(name).add_argument("id")
    cmds.add_parser("enqueue").add_argument("id", type=int)
    cmds.add_parser("check-rules", help="Verify the loaded rules against the Factory acceptance cases")
    dev = cmds.add_parser("dev", help="Build a new rule from a brief with pinned acceptance cases")
    actions = dev.add_subparsers(dest="action", required=True)
    brief = actions.add_parser("enqueue-local")
    brief.add_argument("brief", type=Path)
    brief.add_argument("--accept", type=Path, required=True)
    brief.add_argument("--base", default="HEAD")
    check = actions.add_parser("verify")
    check.add_argument("id")
    check.add_argument("--base", action="store_true")
    args = cli.parse_args()
    result = None
    try:
        if args.cmd == "review":
            p = package(json.loads(args.package.read_text()))
            result = review(deal_terms(p["terms"]), [d for d, _ in p["documents"]], recipe())
        elif args.cmd == "check-rules":
            result = qualify(verification_inputs(), cancel=threading.Event(), emit=lambda *_: None)
        else:
            state = Workspace(args.db)
            if args.cmd == "serve":
                serve(state, args.port, demo=not args.empty)
            elif args.cmd == "import":
                result = {"id": state.import_case(package(json.loads(args.package.read_text())))}
            elif args.cmd == "enqueue":
                result = {"id": state.queue(args.id, state.case(args.id)["revision"])}
            elif args.cmd == "worker":
                Runner(state).work(once=args.once)
            elif args.cmd == "show":
                result = state.get(args.id, history=True)
            elif args.cmd == "retry":
                state.retry(args.id)
            elif args.action == "enqueue-local":
                key, spec = prepare_local(ROOT, json.loads(args.brief.read_text()), base=args.base,
                                          acceptance=load_acceptance(args.accept))
                result = {"id": state.enqueue("development", key, spec["title"], spec)}
            else:
                run = state.get(args.id)
                if run["kind"] != "development":
                    raise ValueError("開発ジョブのIDを指定してください。")
                spec = run["payload"]
                head = spec["base_sha"] if args.base else (run["result"] or run["progress"]).get("head_sha")
                if not head:
                    raise ValueError("候補コミットが記録されていません。")
                result = verify(Path(spec["checkout"]), head, spec["acceptance"], cancel=threading.Event())
        if result is not None:
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
            if (args.cmd == "check-rules" or args.cmd == "dev" and args.action == "verify") and not result["passed"]:
                return 1
    except (OSError, KeyError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
