"""Verify a candidate commit against operator-supplied CLI observations."""

import hashlib
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from . import app_server
from .storage import digest, encode


def _engine_hash():
    sources = (Path(__file__), Path(app_server.__file__))
    return hashlib.sha256(b"\0".join(source.read_bytes() for source in sources)).hexdigest()


def load_acceptance(path: Path) -> dict:
    with path.open("rb") as file:
        data = file.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError("受け入れ条件は 1 MiB 以下で指定してください。")
    checks = json.loads(data)
    if not isinstance(checks, list) or not 1 <= len(checks) <= 12:
        raise ValueError("受け入れ条件は 1〜12 件の配列で指定してください。")
    seen = set()
    for check in checks:
        fields = {"name", "module", "args", "fixtures", "expected", "error"}
        if not isinstance(check, dict) or check.keys() - fields:
            raise ValueError("受け入れ条件に未対応の項目があります。")
        name = check.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100 or name in seen:
            raise ValueError("検証ごとに異なる名前を指定してください。")
        seen.add(name)
        module = check.get("module")
        if not isinstance(module, str) or not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", module, re.ASCII):
            raise ValueError(f"{name} の Python モジュール名を確認してください。")
        args = check.get("args")
        if not isinstance(args, list) or any(
            not isinstance(arg, str) or "\0" in arg or len(arg) > 1024 for arg in args
        ):
            raise ValueError(f"{name} の args は文字列の配列で指定してください。")
        fixtures = check.get("fixtures", {})
        if not isinstance(fixtures, dict) or any(
            not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.json", key) for key in fixtures
        ):
            raise ValueError(f"{name} の fixtures には JSON ファイル名を指定してください。")
        for arg in args:
            if arg.startswith("{") and arg.endswith("}") and arg[1:-1] not in fixtures:
                raise ValueError(f"{name} の引数 {arg} に対応する fixture がありません。")
        expected = check.get("expected", {})
        error = check.get("error")
        if not isinstance(expected, dict) or any(
            not re.fullmatch(r"(?:/[A-Za-z0-9_.-]+)+", key) for key in expected
        ):
            raise ValueError(f"{name} の expected には / で始まる JSON のパスを指定してください。")
        if error is None and not expected:
            raise ValueError(f"{name} の expected または error を指定してください。")
        if error is not None and (
            expected or not isinstance(error, str) or not 1 <= len(error.strip()) <= 200
        ):
            raise ValueError(f"{name} の error は期待する標準エラー出力の一部を指定してください。")
    return {"checks": checks, "contract_hash": digest(checks), "engine_hash": _engine_hash()}


def _snapshot(checkout, commit, target, lease_fd):
    with TemporaryFile() as archive:
        subprocess.run(
            ["git", "archive", "--format=tar", commit],
            cwd=checkout, stdout=archive, stderr=subprocess.PIPE, check=True, timeout=20,
            pass_fds=() if lease_fd is None else (lease_fd,),
        )
        archive.seek(0)
        with tarfile.open(fileobj=archive, mode="r:") as tree:
            tree.extractall(target, filter="data")


def _at(value, pointer):
    for key in pointer.split("/")[1:]:
        if isinstance(value, dict):
            value = value[key]
        elif isinstance(value, list) and key.isdigit():
            value = value[int(key)]
        else:
            raise KeyError(key)
    return value


def check_receipt(check, result):
    code = result["exitCode"]
    stdout, stderr = result["stdout"], result["stderr"]
    receipt = {"name": check["name"], "exit_code": code, "observations": []}
    if "error" in check:
        receipt["passed"] = code == 1 and check["error"] in stderr
    elif code != 0:
        receipt["passed"] = False
    else:
        try:
            report = json.loads(stdout)
            receipt["output_hash"] = digest(report)
        except ValueError:
            receipt["passed"] = False
        else:
            observations = receipt["observations"]
            for pointer, expected in check["expected"].items():
                try:
                    actual = _at(report, pointer)
                except (KeyError, IndexError, ValueError):
                    observations.append({"path": pointer, "matched": False, "missing": True})
                else:
                    observations.append({
                        "path": pointer, "matched": encode(actual) == encode(expected), "actual": actual,
                    })
            receipt["passed"] = all(item["matched"] for item in observations)
    if not receipt["passed"]:
        receipt["output"] = (stderr or stdout)[:1500]
    return receipt


def verify(checkout: Path, commit: str, acceptance: dict, *, cancel, lease_fd=None) -> dict:
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise ValueError("検証対象のコミット SHA を確認してください。")
    if acceptance["engine_hash"] != _engine_hash() or acceptance["contract_hash"] != digest(acceptance["checks"]):
        raise ValueError("登録時の検証器または受け入れ条件と一致しません。")
    if cancel.is_set():
        raise InterruptedError("受け入れ検証を停止しました。")
    with TemporaryDirectory(prefix="capital-acceptance-") as directory:
        root = Path(directory).resolve()
        snapshot = root / "candidate"
        snapshot.mkdir()
        try:
            _snapshot(checkout, commit, snapshot, lease_fd)
        except (subprocess.SubprocessError, tarfile.TarError) as error:
            raise RuntimeError(f"候補コミットを検証用に展開できません: {error}") from error
        commands = []
        for index, check in enumerate(acceptance["checks"]):
            fixture_dir = root / str(index)
            fixture_dir.mkdir()
            files = {}
            for name, content in check.get("fixtures", {}).items():
                path = fixture_dir / name
                path.write_text(encode(content) + "\n", encoding="utf-8")
                files["{" + name + "}"] = str(path)
            commands.append([
                sys.executable, "-B", "-E", "-s", "-m", check["module"],
                *(files.get(arg, arg) for arg in check["args"]),
            ])
        results = app_server.run_commands(snapshot, commands, cancel=cancel, lease_fd=lease_fd)
    receipts = [check_receipt(check, result) for check, result in zip(acceptance["checks"], results, strict=True)]
    return {
        "head_sha": commit,
        "contract_hash": acceptance["contract_hash"],
        "engine_hash": acceptance["engine_hash"],
        "passed": all(check["passed"] for check in receipts),
        "checks": receipts,
    }
