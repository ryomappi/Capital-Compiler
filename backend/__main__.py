"""CLI entry points for the review batch, Factory and development runs."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from .development import normalize_paths, prepare_issue
from .factory import CASE_PATH, PROJECT, enqueue_comparison, read_json
from .runtime import Runner
from .storage import State
from .warehouse import review_case
from .web import public_run, refresh_run, serve


def parser():
    app = argparse.ArgumentParser(prog="python3 -m backend")
    state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    app.add_argument("--db", type=Path, default=state_home / "capital-compiler" / "state.sqlite3")
    commands = app.add_subparsers(dest="command", required=True)
    review = commands.add_parser("review", help="合成案件の審査パッケージを出力")
    review.add_argument("--case", type=Path, default=CASE_PATH)
    review.add_argument("--delay-months", type=int, choices=(1, 2, 3))
    review.add_argument("--output", type=Path)
    dashboard = commands.add_parser("serve", help="監視画面とワーカーを起動")
    dashboard.add_argument("--port", type=int, default=8765)
    dashboard.add_argument("--jobs", type=int, choices=(1, 2), default=2)
    dashboard.add_argument("--no-worker", action="store_true")
    worker = commands.add_parser("worker", help="実行待ちのジョブを処理")
    worker.add_argument("--jobs", type=int, choices=(1, 2), default=2)
    worker.add_argument("--once", action="store_true", help="実行可能なジョブを処理して終了")
    for name in ("show", "stop", "retry"):
        commands.add_parser(name).add_argument("run_id")

    factory = commands.add_parser("factory").add_subparsers(dest="action", required=True)
    compare = factory.add_parser("enqueue", help="入金遅延モデルの比較を登録")
    compare.add_argument("--delay-months", type=int, choices=(1, 2, 3))
    approval = factory.add_parser("approve", help="比較済みの候補を承認")
    approval.add_argument("run_id")
    approval.add_argument("--actor", required=True)
    approval.add_argument("--candidate-hash", required=True)
    restore = factory.add_parser("rollback", help="一つ前のモデル版を復元")
    restore.add_argument("--actor", required=True)
    restore.add_argument("--expected-version", required=True)

    development = commands.add_parser("dev").add_subparsers(dest="action", required=True)
    issue = development.add_parser("enqueue", help="factory-ready の GitHub Issue を登録")
    issue.add_argument("repository", help="owner/repository")
    issue.add_argument("number", type=int)
    issue.add_argument("--checkout", type=Path, default=PROJECT)
    issue.add_argument("--base", default="main")
    issue.add_argument("--path", action="append", default=[], help="変更を許可する相対パス。複数回指定可能")
    issue.add_argument("--publish", action="store_true", help="完了時にドラフト PR を作成")
    development.add_parser("publish", help="この実行にドラフト PR の作成を許可").add_argument("run_id")
    development.add_parser("refresh", help="記録済み PR の CI を取得").add_argument("run_id")
    return app


def run(args):
    if args.command == "review":
        delay = args.delay_months or State(args.db).active_model()["delay_months"]
        review = review_case(read_json(args.case), delay)
        if args.output:
            args.output.write_text(json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return None
        return review
    state = State(args.db)
    if args.command == "serve":
        serve(state, args.port, workers=args.jobs, run_worker=not args.no_worker)
    elif args.command == "worker":
        Runner(state, args.jobs).work(once=args.once)
    elif args.command == "show":
        return public_run(state.get(args.run_id, history=True))
    elif args.command == "stop":
        state.stop(args.run_id)
    elif args.command == "retry":
        state.retry(args.run_id)
    elif args.command == "factory":
        if args.action == "enqueue":
            return {"id": enqueue_comparison(state, args.delay_months)}
        if args.action == "approve":
            return state.approve(args.run_id, args.actor, args.candidate_hash)
        return state.rollback(args.actor, args.expected_version)
    elif args.command == "dev":
        if args.action == "enqueue":
            paths = normalize_paths(args.path)
            spec = prepare_issue(args.checkout, args.repository, args.number, base=args.base, publish=args.publish)
            spec["paths"] = paths
            key = f"{args.repository.casefold()}#{args.number}"
            return {"id": state.enqueue("development", key, spec["title"], spec)}
        if args.action == "publish":
            state.allow_publish(args.run_id)
        else:
            return refresh_run(state, args.run_id)
    return None


def main():
    args = parser().parse_args()
    try:
        result = run(args)
        if result is not None:
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except KeyboardInterrupt:
        return 130
    except KeyError:
        print("実行が見つかりません。", file=sys.stderr)
        return 1
    except sqlite3.Error as error:
        print(f"実行記録を開けません（{args.db}）: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
