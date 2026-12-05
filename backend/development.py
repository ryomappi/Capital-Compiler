"""Run a GitHub issue in its own Git worktree and observe its draft PR."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from .acceptance import verify
from .app_server import run_turn


_READY_LABEL = "factory-ready"
_DEVELOPMENT_TIMEOUT_S = 1200
_PR_FIELDS = "number,url,state,baseRefName,headRefName,headRefOid,isCrossRepository,statusCheckRollup"
_FAILED_CHECKS = {"FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STALE", "STARTUP_FAILURE"}
_PASSED_CHECKS = {"SUCCESS", "NEUTRAL", "SKIPPED"}


def _command(
    args: tuple[str, ...],
    cwd: Path,
    *,
    input_text: str | None = None,
    lease_fd: int | None = None,
    timeout: int = 45,
) -> str:
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GIT_TERMINAL_PROMPT": "0"}
    try:
        result = subprocess.run(
            args,
            cwd=cwd,
            env=env,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL if input_text is None else None,
            input=input_text,
            capture_output=True,
            pass_fds=() if lease_fd is None else (lease_fd,),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(f"{args[0]} timed out") from error
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"{args[0]} exited with status {result.returncode}: {detail[:2000]}")
    return result.stdout


def _git(cwd: Path, *args: str, lease_fd: int | None = None) -> str:
    return _command(("git", "-c", "core.hooksPath=/dev/null", *args), cwd, lease_fd=lease_fd)


def _gh(cwd: Path, repository: str, group: str, action: str, *args: str, **options) -> str:
    return _command(("gh", group, action, "--repo", repository, *args), cwd, **options)


def _branch(number: int) -> str:
    if type(number) is not int or number < 1:
        raise ValueError("GitHub issue number must be a positive integer")
    return f"factory/issue-{number}"


def _local_branch(work_id: str) -> str:
    if not isinstance(work_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", work_id):
        raise ValueError("Use lowercase letters, digits, and hyphens for the work order ID.")
    return f"factory/local-{work_id}"


def _repo_name(repository: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Repository must have the form owner/repository")
    name = repository.split("/")[1]
    if name in {".", ".."}:
        raise ValueError("Invalid GitHub repository name")
    return name


def _github_origin(url: str, repository: str) -> bool:
    accepted = {
        f"https://github.com/{repository}",
        f"git@github.com:{repository}",
        f"ssh://git@github.com/{repository}",
    }
    return url.lower().removesuffix(".git") in {item.lower() for item in accepted}


def _remote_base(cwd: Path, base: str) -> str:
    ref = f"refs/heads/{base}"
    line = _git(cwd, "ls-remote", "--refs", "origin", ref).strip().split()
    if len(line) != 2 or line[1] != ref:
        raise RuntimeError(f"origin does not have the base branch {base}")
    sha = line[0]
    _git(cwd, "fetch", "--no-write-fetch-head", "--no-tags", "origin", sha)
    return _git(cwd, "rev-parse", "--verify", f"{sha}^{{commit}}").strip()


def prepare_issue(
    checkout: Path,
    repository: str,
    number: int,
    *,
    base: str = "main",
    publish: bool = False,
) -> dict:
    """Fetch an opted-in issue and freeze the base commit for its attempts."""
    _repo_name(repository)
    branch = _branch(number)
    checkout = Path(_git(checkout, "rev-parse", "--show-toplevel").strip()).resolve()
    if base.startswith("-") or _git(checkout, "check-ref-format", "--branch", base).strip() != base:
        raise ValueError("Invalid base branch")
    if base == branch:
        raise ValueError("Issue branch and base branch must differ")
    origin = _git(checkout, "remote", "get-url", "origin").strip()
    push_origin = _git(checkout, "remote", "get-url", "--push", "origin").strip()
    if not _github_origin(origin, repository) or not _github_origin(push_origin, repository):
        raise ValueError(f"Git origin must fetch and push GitHub repository {repository}")
    issue = json.loads(_gh(
        checkout, repository, "issue", "view", str(number),
        "--json", "number,title,body,state,labels,url",
    ))
    labels = {label["name"] for label in issue["labels"]}
    if issue["number"] != number or issue["state"] != "OPEN" or _READY_LABEL not in labels:
        raise ValueError(f"Issue #{number} must be open and labeled {_READY_LABEL}")
    return {
        "checkout": str(checkout),
        "repository": repository,
        "number": number,
        "base": base,
        "base_sha": _remote_base(checkout, base),
        "branch": branch,
        "title": issue["title"],
        "body": issue["body"],
        "issue_url": issue["url"],
        "publish": publish,
        "push_origin": push_origin,
        "worktree_root": str(Path.home() / "worktrees"),
    }


def prepare_local(checkout: Path, document: dict, *, base: str, acceptance: dict) -> tuple[str, dict]:
    """Freeze a local development brief without a GitHub dependency."""
    if not isinstance(document, dict) or document.keys() != {"id", "title", "body", "paths"}:
        raise ValueError("The local brief requires id, title, body, and paths.")
    branch = _local_branch(document["id"])
    for field, limit in (("title", 250), ("body", 32_000)):
        value = document[field]
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            raise ValueError(f"The brief's {field} must contain 1 to {limit} characters.")
    paths = document["paths"]
    if not isinstance(paths, list) or not paths or any(not isinstance(path, str) for path in paths):
        raise ValueError("List the relative paths the agent can edit in the brief's paths field.")
    checkout = Path(_git(checkout, "rev-parse", "--show-toplevel").strip()).resolve()
    common = Path(_git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).resolve()
    base_sha = _git(checkout, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
    return f"{common}#{document['id']}", {
        "local_id": document["id"],
        "checkout": str(checkout),
        "repo_directory": common.parent.name if common.name == ".git" else checkout.name,
        "base_sha": base_sha,
        "branch": branch,
        "title": document["title"],
        "body": document["body"],
        "paths": normalize_paths(paths),
        "acceptance": acceptance,
        "publish": False,
    }


def _worktree_fields(checkout: Path) -> list[dict[str, str]]:
    entries = _git(checkout, "worktree", "list", "--porcelain", "-z")
    return [
        dict(field.partition(" ")[::2] for field in entry.split("\0") if field)
        for entry in entries.split("\0\0") if entry
    ]


def _confirm_branch(cwd: Path, branch: str) -> None:
    if _git(cwd, "symbolic-ref", "--short", "HEAD").strip() != branch:
        raise RuntimeError(f"Expected worktree to be on branch {branch}")


def _worktree(spec: dict, lease_fd: int | None) -> Path:
    checkout = Path(spec["checkout"]).resolve(strict=True)
    if "local_id" in spec:
        branch = _local_branch(spec["local_id"])
        repo_directory = spec["repo_directory"]
    else:
        branch = _branch(spec["number"])
        repo_directory = _repo_name(spec["repository"])
    if spec["branch"] != branch:
        raise ValueError(f"Expected issue branch {branch}")
    base_sha = spec["base_sha"]
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", base_sha):
        raise ValueError("Invalid pinned base commit")
    registered = _worktree_fields(checkout)
    for entry in registered:
        if entry.get("branch") == f"refs/heads/{branch}":
            worktree = Path(entry["worktree"]).resolve(strict=True)
            _confirm_branch(worktree, branch)
            _git(worktree, "merge-base", "--is-ancestor", base_sha, "HEAD")
            return worktree
    root = Path(spec.get("worktree_root", Path.home() / "worktrees"))
    path = root / repo_directory / branch.replace("/", "-")
    worktree = path.resolve()
    if any(worktree.is_relative_to(Path(entry["worktree"]).resolve()) for entry in registered):
        raise ValueError("Issue worktree must be outside existing repository worktrees")
    if path.exists() or path.is_symlink():
        raise RuntimeError(f"Worktree path is already occupied: {path}")
    worktree.parent.mkdir(parents=True, exist_ok=True)
    existing = _git(checkout, "branch", "--list", "--format=%(refname:short)", branch).strip()
    if existing:
        _git(checkout, "merge-base", "--is-ancestor", base_sha, f"refs/heads/{branch}")
        _git(checkout, "worktree", "add", str(worktree), branch, lease_fd=lease_fd)
    else:
        _git(checkout, "worktree", "add", "-b", branch, str(worktree), base_sha, lease_fd=lease_fd)
    return worktree


def _cancelled(cancel: threading.Event) -> None:
    if cancel.is_set():
        raise InterruptedError("Issue execution stopped")


def _development_command() -> tuple[str, ...]:
    path = json.dumps(os.environ.get("PATH", os.defpath), ensure_ascii=False)
    return ("codex", "app-server", "-c", 'model_reasoning_effort="medium"', "-c",
            f"shell_environment_policy.set.PATH={path}")


def _prompt(spec: dict, brief: Path, failed_checks: list[str] | None = None) -> str:
    paths = spec.get("paths", [])
    scope = f"\nAuthorized paths: {', '.join(paths)}. Edit only those files or directories.\n" if paths else "\n"
    identifier = f"Work order {spec['local_id']}" if "local_id" in spec else f"Issue #{spec['number']}"
    repair = ""
    if failed_checks:
        repair = "\nThe previous candidate failed these acceptance checks: " + ", ".join(failed_checks) + ".\n"
    return (
        f"{identifier}: {spec['title']}\n"
        f"Read the frozen brief at {brief}, then implement it in this worktree. Follow repository instructions. "
        "Make changes only in this worktree and leave them uncommitted for the controller. "
        "The controller owns branching, committing, verification and any remote operations. "
        "Summarize the changes and tests you ran. Existing changes may be from an interrupted attempt; "
        f"read them before continuing.\n{scope}{repair}"
    )


def normalize_paths(values: list[str]) -> list[str]:
    paths = []
    for value in values:
        path = PurePosixPath(value)
        if path.is_absolute() or not path.parts or ".." in path.parts or "\\" in value:
            raise ValueError("Use paths relative to the repository root.")
        paths.append(path.as_posix())
    return sorted(set(paths))


def _verify_scope(worktree: Path, spec: dict, *diff_args: str) -> None:
    paths = spec.get("paths", [])
    if not paths:
        return
    changed = _git(worktree, "diff", "--no-renames", "--name-only", "-z", *diff_args, "--").split("\0")
    for name in filter(None, changed):
        if not any(name == path or name.startswith(path + "/") for path in paths):
            raise ValueError(f"The candidate changes a path outside the allowed scope: {name}")


def _head(worktree: Path) -> str:
    return _git(worktree, "rev-parse", "--verify", "HEAD").strip()


def _dirty(worktree: Path) -> bool:
    return bool(_git(worktree, "status", "--porcelain", "--untracked-files=all"))


def _capture(
    spec: dict,
    worktree: Path,
    result: dict,
    cancel: threading.Event,
    lease_fd: int | None,
) -> dict:
    _cancelled(cancel)
    _confirm_branch(worktree, spec["branch"])
    initial_head = result["start_head"]
    if "local_id" in spec:
        title = f"feat: implement {spec['local_id']}"
        marker = f"Capital-Compiler-Work: {spec['local_id']}"
    else:
        title = f"feat: implement issue #{spec['number']}"
        marker = f"Capital-Compiler-Issue: {spec['repository']}#{spec['number']}"
    if _head(worktree) == initial_head:
        if not _dirty(worktree):
            raise RuntimeError("The agent produced no changes")
        _git(worktree, "add", "--all", lease_fd=lease_fd)
        _verify_scope(worktree, spec, "--cached", spec["base_sha"])
        _cancelled(cancel)
        _git(
            worktree, "-c", "commit.gpgsign=false", "commit",
            "-m", title, "-m", marker,
            lease_fd=lease_fd,
        )
    else:
        parent, _, message = _git(worktree, "log", "-1", "--format=%P%x00%B").partition("\0")
        if parent.strip() != initial_head or marker not in message.splitlines() or _dirty(worktree):
            raise RuntimeError("Unexpected worktree changes after the agent turn")
    head_sha = _head(worktree)
    _verify_scope(worktree, spec, spec["base_sha"], head_sha)
    diff = _git(
        worktree, "diff", "--no-ext-diff", "--no-textconv", spec["base_sha"], head_sha, "--",
    )
    if not diff:
        raise RuntimeError("The candidate has no changes against the pinned base")
    if len(diff) > 120000:
        diff = diff[:120000] + "\n[Diff truncated. Review the complete diff in the worktree or PR.]"
    return {**result, "head_sha": head_sha, "diff": diff, "ci_status": "not_published", "checks": []}


def _checks(pr: dict) -> tuple[str, list[dict]]:
    checks = [
        {
            "name": item.get("name") or item.get("context") or "CI check",
            "state": item.get("conclusion") or item.get("state") or item.get("status") or "PENDING",
            "link": item.get("detailsUrl") or item.get("targetUrl"),
        }
        for item in (pr.get("statusCheckRollup") or [])
    ]
    states = {item["state"] for item in checks}
    if states & _FAILED_CHECKS:
        return "failed", checks
    if "SUCCESS" in states and states <= _PASSED_CHECKS:
        return "passed", checks
    return "pending", checks


def _pr_matches(spec: dict, pr: dict, head_sha: str) -> bool:
    return (
        pr["isCrossRepository"] is False
        and pr["baseRefName"] == spec["base"]
        and pr["headRefName"] == spec["branch"]
        and pr["headRefOid"] == head_sha
    )


def _pr_result(result: dict, pr: dict) -> dict:
    status, checks = _checks(pr)
    return {
        **result, "pr_url": pr["url"], "pr_number": pr["number"], "pr_state": pr["state"],
        "ci_status": status, "checks": checks,
    }


def _existing_pr(spec: dict, worktree: Path, head_sha: str) -> dict | None:
    listed = json.loads(_gh(
        worktree, spec["repository"], "pr", "list", "--state", "all",
        "--head", spec["branch"], "--limit", "100", "--json", _PR_FIELDS,
    ))
    own_prs = [pr for pr in listed if not pr["isCrossRepository"]]
    if not own_prs:
        return None
    matching = [pr for pr in own_prs if _pr_matches(spec, pr, head_sha)]
    if len(matching) != 1:
        raise RuntimeError("An existing issue-branch PR conflicts with the pinned head or base")
    return matching[0]


def _publish(
    spec: dict,
    worktree: Path,
    result: dict,
    cancel: threading.Event,
    lease_fd: int | None,
) -> dict:
    head_sha = result["head_sha"]
    pr = _existing_pr(spec, worktree, head_sha)
    if pr is not None:
        return _pr_result(result, pr)
    push_origin = _git(worktree, "remote", "get-url", "--push", "origin").strip()
    if push_origin != spec["push_origin"]:
        raise RuntimeError("Git origin push URL changed after issue intake")
    _cancelled(cancel)
    ref = f"refs/heads/{spec['branch']}"
    # Publish the reviewed commit by SHA even if the local branch is changed later.
    _git(worktree, "push", "origin", f"{head_sha}:{ref}", lease_fd=lease_fd)
    _cancelled(cancel)
    try:
        _gh(
            worktree, spec["repository"], "pr", "create", "--draft",
            "--head", spec["branch"], "--base", spec["base"],
            "--title", f"#{spec['number']} {spec['title']}"[:250], "--body-file", "-",
            input_text=f"Tracks #{spec['number']}.\n\nCandidate commit {head_sha}.\n",
            lease_fd=lease_fd,
        )
    except (RuntimeError, TimeoutError):
        pr = _existing_pr(spec, worktree, head_sha)
        if pr is None:
            raise
        return _pr_result(result, pr)
    pr = _existing_pr(spec, worktree, head_sha)
    if pr is None:
        raise RuntimeError("Draft PR publication is not yet observable. Retry to reconcile it.")
    return _pr_result(result, pr)


def run_development(
    spec: dict,
    *,
    cancel: threading.Event,
    emit: Callable[[str, dict], None],
    checkpoint: Callable[[str, dict], None],
    progress: dict,
    lease_fd: int | None = None,
) -> dict:
    """Continue a single issue without duplicating its worktree, commit or PR."""
    _cancelled(cancel)
    worktree = _worktree(spec, lease_fd)
    result = {**progress, "base_sha": spec["base_sha"]}
    if "issue_url" in spec:
        result["issue_url"] = spec["issue_url"]
    if progress:
        if result.get("worktree") != str(worktree) or result.get("branch") != spec["branch"]:
            raise RuntimeError("Recorded issue worktree does not match Git")
    else:
        if _dirty(worktree):
            raise RuntimeError("Existing worktree has unrecorded edits")
        start_head = _head(worktree)
        if "local_id" in spec and start_head != spec["base_sha"]:
            raise RuntimeError("Local worktree already has a candidate. Resume with its original run record.")
        result.update(worktree=str(worktree), branch=spec["branch"], start_head=start_head)
        checkpoint("workspace", result)
    if "head_sha" in result and (_head(worktree) != result["head_sha"] or _dirty(worktree)):
        raise RuntimeError("Worktree changed after the candidate commit was recorded")
    previous = result.get("verification")
    if previous and not previous["passed"]:
        result = {
            "worktree": str(worktree), "branch": spec["branch"], "base_sha": spec["base_sha"],
            "start_head": result["head_sha"],
            "failed_checks": [check["name"] for check in previous["checks"] if not check["passed"]],
        }
        if "issue_url" in spec:
            result["issue_url"] = spec["issue_url"]
        checkpoint("workspace", result)
    if "head_sha" not in result:
        if "summary" not in result:
            _cancelled(cancel)
            if _head(worktree) != result["start_head"]:
                raise RuntimeError("Issue worktree HEAD changed before the agent rejoined")
            with TemporaryDirectory(prefix="capital-brief-") as directory:
                brief = Path(directory).resolve() / "brief.md"
                brief.write_text(spec["body"] or "", encoding="utf-8")
                summary = run_turn(worktree, _prompt(spec, brief, result.get("failed_checks")),
                                   cancel=cancel, emit=emit, lease_fd=lease_fd, command=_development_command(),
                                   timeout=_DEVELOPMENT_TIMEOUT_S)
            result = {**result, "summary": summary[:16000]}
            checkpoint("agent_completed", result)
        result = _capture(spec, worktree, result, cancel, lease_fd)
        checkpoint("coded", result)
    if "acceptance" in spec and "verification" not in result:
        _cancelled(cancel)
        emit("verification", {"message": "Checking the candidate commit against the recorded acceptance conditions."})
        receipt = verify(worktree, result["head_sha"], spec["acceptance"], cancel=cancel, lease_fd=lease_fd)
        result = {**result, "verification": receipt}
        checkpoint("verified" if receipt["passed"] else "verification_failed", result)
        emit("verification", {"message": "The candidate passed acceptance checks." if receipt["passed"]
                              else "At least one acceptance check failed.", "receipt": receipt})
    if "verification" in result and not result["verification"]["passed"]:
        return result
    if spec["publish"] and "pr_number" not in result:
        _cancelled(cancel)
        result = _publish(spec, worktree, result, cancel, lease_fd)
        checkpoint("published", result)
    _cancelled(cancel)
    return result


def refresh_checks(spec: dict, result: dict) -> dict:
    """Read GitHub checks for the exact candidate commit tracked in this run."""
    if "pr_number" not in result:
        return result
    pr = json.loads(_gh(
        Path(spec["checkout"]), spec["repository"], "pr", "view", str(result["pr_number"]),
        "--json", _PR_FIELDS,
    ))
    if not _pr_matches(spec, pr, result["head_sha"]):
        return {**result, "ci_status": "stale", "checks": []}
    return _pr_result(result, pr)
