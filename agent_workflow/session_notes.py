"""Git session notes and read-only discovery of matching managed tasks."""
from __future__ import annotations

from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time
from contextlib import closing

from . import resume_metrics

from .connections import ledger_home, load_registry, project_key, resume_links, state_home
from .core import Store, WorkflowError, atomic_write, now, read_tasks, snapshot


PATH_LIMIT = 100


def _git(project, *args, input_bytes=None):
    # Ignore inherited repository overrides so --project identifies the actual tree.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    command = ["git", "--no-optional-locks", "-C", str(project),
               "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
               "-c", "core.untrackedCache=false", *args]
    result = subprocess.run(command, input=input_bytes, capture_output=True, env=env, timeout=60)
    if result.returncode:
        raise WorkflowError("Git 작업 트리와 상태를 확인할 수 없습니다.")
    return result.stdout


def _display(raw):
    return raw.decode("utf-8", errors="backslashreplace")


def _filter_drivers(root):
    # Git can invoke external clean filters while refreshing a changed path.
    raw = _git(root, "config", "--null", "--name-only", "--list")
    return {key.rsplit(b".", 1)[0].removeprefix(b"filter.") for key in raw.split(b"\0")
            if key.startswith(b"filter.") and key.endswith((b".clean", b".process"))}


def _filter_overrides(drivers):
    args = []
    for driver in sorted(drivers):
        for setting in ("clean=", "process=", "required=false"):
            args.extend(["-c", "filter." + os.fsdecode(driver) + "." + setting])
    return args


def read_only_git():
    """Create a read-only Git reader with per-observation filter configuration."""
    filters = {}
    all_drivers = set()

    def read_git(root, *args, binary=False):
        root = Path(root)
        if root not in filters:
            git_root = os.fsdecode(_git(root, "rev-parse", "--show-toplevel").removesuffix(b"\n"))
            if root != Path(git_root):
                raise WorkflowError("하위 저장소의 작업 트리를 확인할 수 없습니다.")
            filters[root] = _filter_drivers(root)
            all_drivers.update(filters[root])
        raw = _git(root, *_filter_overrides(all_drivers), *args)
        if filters[root] and "--others" in args and raw:
            # A clean filter can change Git status. Its fingerprint cannot be reproduced
            # faithfully without executing project code. Only decline when a path uses it.
            attrs = _git(root, "check-attr", "-z", "--stdin", "filter", input_bytes=raw)
            if filters[root].intersection(attrs.split(b"\0")[2::3]):
                raise WorkflowError("외부 Git 필터가 적용된 파일의 검증 지문을 조회할 수 없습니다.")
        return raw if binary else raw.decode("utf-8", errors="replace").strip()

    return read_git


def _evidence_snapshot(project):
    return snapshot(project, read_git=read_only_git())


def _snapshot(project, notes_root, exclude=None):
    directory = Path(project).expanduser().resolve(strict=True)
    root = Path(os.fsdecode(_git(directory, "rev-parse", "--show-toplevel").removesuffix(b"\n")))
    overrides = _filter_overrides(_filter_drivers(root))
    paths = ["--", "."]
    for path in (notes_root, exclude):
        if path is not None and path.is_relative_to(root):
            paths.append(":(top,exclude,literal)" + str(path.relative_to(root)))
    raw = _git(root, *overrides, "status", "--porcelain=v2", "-z", "--branch",
               "--no-ahead-behind", "--untracked-files=all", "--no-renames",
               "--ignore-submodules=dirty", *paths)
    rows = []
    head = branch = None
    for record in raw.split(b"\0"):
        if record.startswith(b"# branch.oid "):
            oid = record.removeprefix(b"# branch.oid ")
            head = None if oid == b"(initial)" else _display(oid)
        elif record.startswith(b"# branch.head "):
            ref = record.removeprefix(b"# branch.head ")
            branch = None if ref == b"(detached)" else _display(ref)
        elif record.startswith(b"? "):
            rows.append((record[2:], b"??"))
        elif record.startswith((b"1 ", b"u ")):
            fields = record.split(b" ", 8 if record.startswith(b"1 ") else 10)
            rows.append((fields[-1], fields[1]))

    rows.sort()
    digest = hashlib.sha256()
    for path, status in rows:
        digest.update(status + b"\0" + path + b"\0")
    return {
        "project": str(root), "branch": branch, "head": head,
        "dirty_count": len(rows), "dirty_digest": digest.hexdigest(),
        "submodule_contents_included": False,
        "dirty_paths": [{"status": _display(status), "path": _display(path)}
                        for path, status in rows[:PATH_LIMIT]],
    }


def _location(notes_root, git):
    identity = [git["project"], git["branch"], None if git["branch"] else git["head"]]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    return notes_root / key


def _latest(directory):
    try:
        names = [p for p in directory.iterdir() if re.fullmatch(r"[0-9]{12}", p.name)]
    except FileNotFoundError:
        return None
    return max(names, default=None)


def _read(folder):
    note = json.loads((folder / "note.json").read_text(encoding="utf-8"))
    return {**note, "worklog": str(folder / "현황.md"), "resume": str(folder / "재개용.md")}


def _markdown(note, resume):
    git = note["git"]
    title = "세션 재개" if resume else "세션 메모"
    lines = ["# " + title, "", note["created_at"], ""]
    sections = [("작업 요약", note["summary"]), ("다음 작업", note["next_action"])]
    if resume:
        sections.reverse()
    for heading, body in sections:
        lines.extend(["## " + heading, "", body, ""])
    lines.extend(["## 저장 당시 Git 상태", "",
                  "    " + json.dumps(git["project"], ensure_ascii=False),
                  "    " + (git["branch"] or "(detached HEAD)"),
                  "    " + (git["head"] or "(첫 커밋 전)"), "",
                  f"변경 경로 {git['dirty_count']}개 (하위 모듈 내부 파일 제외)", ""])
    for row in git["dirty_paths"]:
        lines.append("    " + row["status"] + "  " + json.dumps(row["path"], ensure_ascii=False))
    remaining = git["dirty_count"] - len(git["dirty_paths"])
    if remaining:
        lines.extend(["", f"그 외 {remaining}개 경로가 있습니다."])
    return "\n".join(lines) + "\n"


def _export_path(worklog_dir, note):
    project = Path(note["git"]["project"]).name
    label = re.sub(r"[^\w.-]+", "-", project).strip(".-")[:40] or "project"
    key = hashlib.sha256(os.fsencode(note["worklog"])).hexdigest()[:16]
    day = note.get("local_date", note["created_at"][:10])
    filename = f"{day}_{label}_{key}.md"
    return Path(worklog_dir).expanduser().resolve() / filename


def _export(note, worklog_dir):
    if worklog_dir is None:
        return note
    try:
        path = _export_path(worklog_dir, note)
        contents = Path(note["worklog"]).read_bytes()
        # The link publishes a complete file and fails if another writer got there first.
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".worklog-") as stage:
            stage.write(contents)
            stage.flush()
            os.fsync(stage.fileno())
            try:
                os.link(stage.name, path)
            except FileExistsError:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
                with os.fdopen(fd, "rb") as existing:
                    meta = os.fstat(fd)
                    if (not stat.S_ISREG(meta.st_mode) or meta.st_size != len(contents)
                            or existing.read(len(contents) + 1) != contents):
                        raise WorkflowError(f"대상에 다른 내용이 있습니다. {path}")
    except (OSError, RuntimeError, WorkflowError) as exc:
        raise WorkflowError(f"세션 메모 내보내기 실패. 로컬 세션 메모 {note['worklog']}\n{exc}") from exc
    return {**note, "exported_worklog": str(path)}


def _finish_close(home, note, worklog_dir, started_ms):
    try:
        draft = resume_metrics.record_close(home, note, started_ms)
        if draft is not None:
            note["authoring_measurement"] = draft
    except WorkflowError as exc:
        # The immutable note is already durable. A retry can recover its timing receipt.
        note["measurement_error"] = str(exc)
    return _export(note, worklog_dir)


def close_note(home, project, summary, next_action, worklog_dir=None):
    started_ms = resume_metrics.wall_ms()
    tool_start = time.monotonic_ns()
    if not all(isinstance(value, str) and value.strip() for value in (summary, next_action)):
        raise WorkflowError("작업 요약과 다음 작업을 입력하세요.")
    notes_root = state_home(home) / "session-notes"
    git = _snapshot(project, notes_root)
    directory = _location(notes_root, git)
    notes_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.mkdir(mode=0o700, exist_ok=True)
    with os.fdopen(os.open(directory / ".lock", os.O_RDWR | os.O_CREAT, 0o600), "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        latest = _latest(directory)
        note = {"summary": summary.strip(), "next_action": next_action.strip(), "git": git}
        if latest is not None:
            previous = _read(latest)
            if previous["summary"] == note["summary"] and previous["next_action"] == note["next_action"]:
                comparable = git
                if worklog_dir is not None and previous["git"] != git:
                    # A previous export into this very worktree is itself a new Git path.
                    try:
                        candidate = _export_path(worklog_dir, previous)
                    except (OSError, RuntimeError):
                        # Commit the current note before reporting a target-path failure.
                        candidate = None
                    if candidate is not None and candidate.is_relative_to(Path(git["project"])):
                        comparable = _snapshot(project, notes_root, exclude=candidate)
                if previous["git"] == comparable:
                    return _finish_close(home, {**previous, "saved": False}, worklog_dir, started_ms)
        note["created_at"] = now()
        note["local_date"] = datetime.fromisoformat(note["created_at"]).astimezone().date().isoformat()
        number = int(latest.name) + 1 if latest else 1
        folder = directory / f"{number:012d}"
        # Readers discover only complete, numbered directories.
        staging = Path(tempfile.mkdtemp(prefix=".pending-", dir=directory))
        try:
            atomic_write(staging / "현황.md", _markdown(note, resume=False))
            atomic_write(staging / "재개용.md", _markdown(note, resume=True))
            # Covers Git lookup, lock wait and rendering/writing both notes. Export is separate.
            note["close_tool_ms"] = (time.monotonic_ns() - tool_start) // 1_000_000
            note["close_started_ms"] = started_ms
            atomic_write(staging / "note.json", json.dumps(note, ensure_ascii=True, indent=2))
            staging.rename(folder)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        return _finish_close(home, {**_read(folder), "saved": True}, worklog_dir, started_ms)


def _evidence(task, current, problem, *, flags=None):
    from .task_observation import freshness

    verification = task.get("verification") or {}
    review = task.get("review") or {}
    review_required = task.get("reviewer") != "none"
    if current is not None and flags is None:
        try:
            flags = freshness(task, current)
        except (OSError, WorkflowError, RuntimeError):
            problem = "등록된 검증 입력을 확인할 수 없습니다."
    flags = flags or {}
    if current is not None and task.get("refs") and flags.get("refs_fingerprint") is None:
        problem = problem or "등록된 참조 문서를 읽을 수 없습니다."

    def state(receipt, is_current, succeeded):
        if not receipt:
            return "missing"
        if problem:
            return "unavailable"
        if not is_current:
            return "stale"
        return "current" if succeeded else "failed"

    checks = state(verification, flags.get("verification_is_current"), verification.get("passed") is True)
    reviewed = state(review, flags.get("review_is_current"),
                     review.get("verdict", review.get("outcome")) == "pass"
                     and review.get("reviewer") == task.get("reviewer")) if review_required else "not_required"
    completed = state(task.get("status") == "completed", flags.get("completion_is_current"),
                      checks == "current" and reviewed in ("current", "not_required"))
    rerun = checks != "current" if task.get("checks") and checks != "unavailable" else None
    if problem:
        reason = problem
    elif checks == "stale" and not flags.get("protected_paths_are_current"):
        reason = "보호 경로 또는 보호 경로의 기준 기록이 변경됐습니다."
    elif checks == "stale" and task.get("refs") and verification.get("refs_fingerprint") != flags.get("refs_fingerprint"):
        reason = "검사 당시의 참조 문서 지문과 현재 지문이 다릅니다."
    elif checks == "stale" and flags.get("check_context_is_current") is False:
        reason = "검사 명령·환경 입력의 지문을 현재 설정과 대조해 재검사해야 합니다."
    elif checks == "stale":
        reason = "검사 당시의 작업 트리 지문과 현재 지문이 다르거나 기록에 지문이 없습니다."
    elif checks == "failed":
        reason = "현재 코드에서 마지막 검사가 실패했습니다."
    elif checks == "missing":
        reason = "검사 결과가 아직 등록되지 않았습니다."
    elif task.get("status") != "completed" and flags.get("check_context_is_current") is None:
        rerun = True
        reason = "코드·참조 근거는 현재와 일치합니다. 이전 검사에 명령·환경 지문이 없어 재개 시 재검사합니다."
    elif reviewed in ("failed", "stale", "missing"):
        reason = "현재 코드와 검토자에 해당하는 독립 리뷰 통과 기록이 필요합니다."
    else:
        reason = "현재 코드와 입력에 유효한 검사 결과가 있습니다."
    return {"verification": checks, "review": reviewed, "completion": completed,
            "rerun_checks": rerun, "reason": reason,
            "bound_via_release": bool(flags.get("evidence_bound_via_release") and not problem)}


def _matching_profiles(reader, project):
    from .profiles import list_profiles
    for record in list_profiles(reader):
        cfg = record["config"]
        if cfg["project"] == project:
            yield {"name": record["name"], "ledger": str(reader.home),
                   "isolated": cfg.get("workspace", {}).get("isolate", True),
                   "check_groups": sorted(cfg.get("check_groups", {})),
                   "show": shlex.join(["agent-workflow", "--home", str(reader.home),
                                      "profile", "show", record["name"]])}


def _candidate(source, task):
    return {"id": task["id"], "ledger": str(source), "goal": task["goal"], "project": task["project"],
            "recorded_status": task["status"], "held": bool(task.get("hold")),
            "updated_at": task.get("updated_at"), **resume_links(source, task["id"])}


def _registered_tasks(home, current, *, classic=False, goal=None, compact=False):
    """Only attest evidence for this exact worktree and branch."""
    primary = state_home(home)
    homes = {primary}
    unavailable = []
    registration = None
    try:
        projects = load_registry(primary)["projects"]
    except WorkflowError:
        projects = []
        unavailable.append(str(primary / "connections.json"))
    if projects:
        key = project_key(current["project"])
        for item in projects:
            if item["id"] == key:
                homes.update(ledger_home(ledger["home"]) for ledger in item["ledgers"])
                if item.get("path") == current["project"]:
                    registration = {k: item.get(k) for k in ("registration_home", "profile", "criteria", "scope")}
    matches, related, profiles = [], [], []
    executions = {}
    params = {"project": current["project"], "branch": current["branch"] or "",
              "head": current["head"], "goal": goal}
    # Apply the same priority before both the per-ledger limit and global merge.
    priority = "" if classic else "(json_extract(t.data, '$.status') = 'completed') ASC,"
    query = f"""
        WHERE json_extract(t.data, '$.project') = :project
          AND (:goal IS NULL OR json_extract(t.data, '$.goal') = :goal)
          AND (json_extract(t.data, '$.baseline.branch') = :branch
               OR (json_extract(t.data, '$.release.commit') IS NOT NULL
                   AND json_extract(t.data, '$.release.config.branch') = :branch))
          AND (:branch <> '' OR json_extract(t.data, '$.baseline.head') = :head)
        ORDER BY {priority} json_extract(t.data, '$.updated_at') DESC, t.id LIMIT 6
    """
    for source in sorted(homes):
        db = source / "state.sqlite3"
        if not db.is_file():
            if source != primary:
                unavailable.append(str(db))
            continue
        try:
            with closing(Store(source, read_only=True)) as reader:
                reader.db.execute("BEGIN")
                rows = list(read_tasks(reader.db, query, params, classic=classic))
                matches.extend((source, task["id"], task) for task in rows)
                if not classic:
                    from .observability import open_executions
                    profiles.extend(_matching_profiles(reader, current["project"]))
                    # The source checkout cannot certify a managed worktree. Only return pointers.
                    linked = list(read_tasks(reader.db, """
                        WHERE json_extract(t.data, '$.workspace.source') = :project
                          AND json_extract(t.data, '$.workspace.managed') = 1
                          AND json_extract(t.data, '$.project') <> :project
                          AND (:goal IS NULL OR json_extract(t.data, '$.goal') = :goal)
                          AND (:goal IS NOT NULL OR json_extract(t.data, '$.status') <> 'completed')
                        ORDER BY (json_extract(t.data, '$.status') = 'completed') ASC,
                                 json_extract(t.data, '$.updated_at') DESC, t.id LIMIT 6
                    """, params))
                    related.extend(_candidate(source, task) for task in linked)
                    states = open_executions(reader.db, {t["id"] for t in rows + linked})
                    executions.update({(str(source), key): state for key, state in states.items()})
        except (sqlite3.Error, OSError, WorkflowError, ValueError, TypeError, KeyError):
            unavailable.append(str(db))
    matches.sort(key=lambda item: (not classic and item[2].get("status") != "completed",
                                   item[2].get("updated_at") or ""), reverse=True)
    related.sort(key=lambda row: (row["recorded_status"] != "completed", row["updated_at"] or ""), reverse=True)
    visible = matches[:5]
    tasks = ([_candidate(source, task) for source, _, task in visible] if compact
             else _inspect_matches(visible, current, classic))
    result = {"registered_tasks": tasks, "more_registered_tasks": len(matches) > 5,
              "unavailable_ledgers": unavailable}
    if not classic:
        for row in tasks + related[:5]:
            row["execution"] = executions.get((row["ledger"], row["id"]))
        result.update(related_worktrees=related[:5], more_related_worktrees=len(related) > 5,
                      profiles=profiles, registration=registration)
    return result


def _inspect_matches(visible, current, classic):
    observed, problem = None, None
    from .resume_packet import needs_fingerprint
    if any(task.get("verification") or task.get("review") or task.get("status") == "completed"
           or (not classic and needs_fingerprint(task)) for _, _, task in visible):
        try:
            observed = _evidence_snapshot(current["project"])
            if observed["head"] != current["head"] or (observed["branch"] or None) != current["branch"]:
                problem = "조회 중 HEAD 또는 브랜치가 변경됐습니다. pickup을 다시 실행하세요."
        except (OSError, WorkflowError, subprocess.TimeoutExpired, RecursionError) as exc:
            problem = str(exc) if isinstance(exc, WorkflowError) else "현재 작업 트리의 지문을 읽을 수 없습니다."

    from .release_status import summarize_release
    from .task_observation import observe
    tasks = []
    for source, task_id, task in visible:
        review = task.get("review") or {}
        view = None
        if not classic:
            position = {"error": problem} if problem else observed or {"head": current["head"], "branch": current["branch"]}
            view = observe(task, source, current=position)
        row = {"id": task_id, "recorded_status": task.get("status"),
                      "updated_at": task.get("updated_at"), "next_action": (task.get("checkpoint") or {}).get("next"),
                      "recorded_checks_passed": (task.get("verification") or {}).get("passed"),
                      "recorded_review": review.get("outcome", review.get("verdict")),
                      "evidence": _evidence(task, observed, view["observed_git"].get("error", problem) if view else problem,
                                            flags=view["freshness"] if view else None),
                      "release_status": summarize_release(task),
                      "show": shlex.join(["agent-workflow", "--home", str(source), "show", task_id])}
        if view:
            row.update(ledger=str(source), **resume_links(source, task_id))
            row["resume_packet"] = view["resume_packet"]
            row["next_action"] = view["resume_packet"]["next_action"]["text"]
        tasks.append(row)
    return tasks


def _guidance(result, goal):
    """Only select a unique open candidate. Never turn a lookup into execution."""
    if result["unavailable_ledgers"]:
        return {"action": "check_ledgers"}
    tasks = [row for row in result["registered_tasks"] if row["recorded_status"] != "completed"]
    related = [row for row in result["related_worktrees"] if row["recorded_status"] != "completed"]
    if len(tasks) + len(related) > 1:
        return {"action": "choose_task"}
    if tasks or related:
        row = (tasks or related)[0]
        selection = {"action": "inspect_task" if tasks else "inspect_worktree",
                     "task_id": row["id"], "ledger": row["ledger"], "command": row["resume"],
                     "dashboard_path": row["dashboard_path"]}
        if related:
            selection["project"] = row["project"]
        if row.get("execution"):
            selection.update(action="inspect_execution", execution=row["execution"])
        elif "resume_packet" in row:
            selection["next_action"] = row["resume_packet"]["next_action"]
        return selection
    if goal is None and result["found"]:
        return {"action": "read_note"}
    if result["registered_tasks"] or result["related_worktrees"]:
        return {"action": "inspect_history"}
    return {"action": "no_match"}


def pickup(home, project, *, measure=False, classic=False, goal=None, compact=False, prepare_only=False):
    compact = compact or prepare_only
    if compact and (classic or measure):
        raise WorkflowError("--compact와 --prepare-only는 후보만 조회합니다. --measure 또는 --classic과 함께 쓸 수 없습니다.")
    if goal is not None and (classic or not goal.strip()):
        raise WorkflowError("--goal에는 목표 원문이 필요하며 --classic과 함께 사용할 수 없습니다.")
    started = resume_metrics.wall_ms() if measure else None
    notes_root = state_home(home) / "session-notes"
    current = _snapshot(project, notes_root)
    context_folder = Path(current["project"]) / "agent-context"
    project_context = [str(context_folder / name) for name in
                       ("_handoff/context-index.md", "session-summary.md", "todos.md")
                       if (context_folder / name).is_file()]
    result = {"current": current, "project_context": project_context,
              **_registered_tasks(home, current, classic=classic, goal=goal, compact=compact)}
    latest = _latest(_location(notes_root, current))
    if compact:
        result["current"] = {k: current[k] for k in ("project", "branch", "head", "dirty_count")}
        result["found"] = latest is not None
        if latest:
            result["resume"] = str(latest / "재개용.md")
    elif latest is None:
        result.update(found=False, head_changed=None, dirty_paths_changed=None)
    else:
        note = _read(latest)
        result.update(note, found=True, head_changed=note["git"]["head"] != current["head"],
                      dirty_paths_changed=note["git"]["dirty_digest"] != current["dirty_digest"])
    if prepare_only:
        result["prepare_only"] = True
        for row in result["registered_tasks"] + result["related_worktrees"]:
            row["resume"] += " --prepare-only"
    if not classic:
        result = {"guidance": _guidance(result, goal), **result}
    if measure:
        result["measurement"] = resume_metrics.start_pickup(home, result, started, classic=classic)
    return result
