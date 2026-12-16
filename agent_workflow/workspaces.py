"""Owned worktrees and explicit setup. Never reset or discard user changes."""
from __future__ import annotations

from pathlib import Path
import copy

from .core import WorkflowError, create_task, git, now, snapshot
from . import profiles, runner_defaults


def create_from_profile(store, task_id, name, goal, criteria, refs=(), checks=(), owner=None,
                        reviewer=None, scope="지정 목표의 로컬 구현·검증", isolate=None, *, check_groups=None,
                        expected_project=None, recommendation_id=None, katakuri_goal=None, goal_mode=None,
                        expected_profile_digest=None, skills=None, skill_digest=None):
    if store.db.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone():
        raise WorkflowError("이미 존재하는 작업 ID: " + task_id)
    record = profiles.get(store, name)
    if expected_profile_digest is not None and record["digest"] != expected_profile_digest:
        raise WorkflowError("프로필이 변경됐습니다. 새 작업 등록을 다시 열어 실행기를 확인하세요.")
    cfg = profiles.validate(record["config"])
    original = Path(cfg["project"])
    if expected_project is not None:
        from .connections import project_key
        if project_key(original) != project_key(expected_project):
            raise WorkflowError("프로필이 다른 프로젝트를 가리킵니다.")
    verify = None
    if recommendation_id is not None:
        from functools import partial
        from .recommendation_records import resolve, verify_input
        receipt, original = resolve(store, recommendation_id, record, expected_project)
        verify = partial(verify_input, receipt, cfg, criteria, original)
        if check_groups is None:
            check_groups = receipt["suggested_groups"]
    plan = profiles.check_plan(cfg, check_groups, checks)
    goal_metadata = {}
    if katakuri_goal is not None:
        goal_metadata["katakuri_goal"] = katakuri_goal
    if goal_mode is not None:
        goal_metadata["goal_mode"] = goal_mode
    if goal_metadata and (len(goal_metadata) != 1 or not plan["checks"] or isolate is not True
                          or (reviewer or cfg["reviewer"]) == "none"):
        raise WorkflowError("목표 작업에는 별도 작업 트리, 실제 검사와 독립 리뷰가 필요합니다.")
    profile = {"name": name, "digest": record["digest"]}
    if recommendation_id is not None:
        profile["recommendation_id"] = recommendation_id
        if checks:
            profile["individual_check_indexes"] = [i for i, argv in enumerate(plan["checks"]) if argv in checks]
    if plan["check_groups"]:
        profile["check_groups"] = plan["check_groups"]
    profiles.identifier(task_id)
    isolated = cfg["workspace"]["isolate"] if isolate is None else isolate
    owner, reviewer = runner_defaults.profile_roles(record, owner, reviewer)
    execution = runner_defaults.reroute(store, cfg["execution"], cfg, owner, reviewer)
    runner_defaults.check_task(store, {"owner": owner, "reviewer": reviewer, "execution": execution})
    if not goal.strip() or not criteria:
        raise WorkflowError("목표와 완료 조건이 필요합니다.")
    project = original
    workspace = {"managed": False, "source": str(original), "prepared": False}
    if isolated:
        root = Path(cfg["workspace"].get("root", store.home / "workspaces" / name)).resolve()
        if root.is_relative_to(original):
            raise WorkflowError("작업 폴더는 원본 저장소 밖에 두세요.")
        project = root / task_id
        if project.exists() or project.is_symlink():
            raise WorkflowError("작업 폴더가 이미 존재합니다: " + str(project))
        branch = cfg["workspace"]["branch_prefix"] + task_id
        with store.lock(original):
            if verify:
                verify()
            before = snapshot(original)
            if recommendation_id is not None and before["dirty"]:
                raise WorkflowError("추천한 미커밋 변경은 새 작업 트리에 없습니다. 현재 트리에서 --no-isolate로 등록하세요.")
            root.mkdir(parents=True, exist_ok=True)
            options = ["-c", "core.autocrlf=false", "-c", "core.eol=lf"] if katakuri_goal is not None else []
            git(original, *options, "worktree", "add", "-b", branch, str(project), before["head"])
        workspace = {"managed": True, "source": str(original), "path": str(project),
                     "branch": branch, "base_head": before["head"], "source_dirty": before["dirty"], "prepared": False}
    try:
        if goal_metadata:
            from .goal_policy import check_checkout, kind
            check_checkout(project, cfg, kind(goal_metadata))
        task = create_task(store, task_id, project, goal, criteria,
                           [*cfg["refs"], *refs], plan["checks"], owner, reviewer, scope,
                           metadata={**goal_metadata, "profile": profile,
                                     "project_config": copy.deepcopy(cfg), "execution": execution, "workspace": workspace},
                           before_snapshot=None if isolated else verify, skills=skills, skill_digest=skill_digest)
    except BaseException:
        # This tree was created by this call and has not run setup or an agent.
        if workspace["managed"] and not snapshot(project)["dirty"]:
            git(original, "worktree", "remove", str(project))
            if git(original, "rev-parse", workspace["branch"]) == workspace["base_head"]:
                git(original, "branch", "-d", workspace["branch"])
        raise
    store.save(task, "profile_applied", {"profile": task["profile"], "workspace": workspace})
    return task


def prepare(store, task, timeout, fd, retry=False):
    from .policy import preflight, scope_check, window_limit
    from .scheduling import prepare_dependencies
    prepare_dependencies(store, task)
    preflight(store, task)
    cfg = task.get("project_config") or {}
    workspace = task.setdefault("workspace", {"managed": False, "source": task["project"], "prepared": False})
    if workspace.get("prepared"):
        return task
    if workspace.get("setup_state") in {"running", "failed"} and not retry:
        raise WorkflowError("이전 환경 준비 결과를 확인하고 prepare --retry-setup으로 명시적으로 재개하세요.")
    from .usage import managed_process
    workspace.setdefault("setup_results", [])
    start = len(workspace["setup_results"])
    for i, argv in enumerate(cfg.get("setup", [])):
        if i < start:
            continue
        workspace.update(setup_state="running", setup_index=i)
        store.save(task, "setup_started", {"index": i, "argv": argv})
        directory = store.directory(task["id"]) / "setup" / str(i)
        try:
            result = managed_process(store, task, argv, task["project"], directory, min(timeout, window_limit(cfg)), fd, role="setup")
            scope_check(task)
            if result["timed_out"] or result["exit_code"]:
                raise WorkflowError("환경 준비 명령 실패. 로그: " + str(directory))
        except BaseException:
            workspace["setup_state"] = "failed"
            store.save(task, "setup_failed", {"index": i, "directory": str(directory)})
            raise
        workspace["setup_results"].append({"argv": argv, **result})
        store.save(task, "setup_finished", {"index": i})
    workspace.update(prepared=True, setup_state="passed", prepared_at=now())
    store.save(task, "workspace_prepared", workspace)
    return task


def cleanup(store, task, remove=False):
    workspace = task.get("workspace") or {}
    result = {"removed": False, "project": task["project"]}
    if not workspace.get("managed"):
        return {**result, "reason": "도구가 만든 작업 폴더가 아닙니다."}
    if workspace.get("removed"):
        return {**result, "removed": True, "reason": "이미 정리한 작업 폴더입니다."}
    with store.lock(task["project"]):
        current = snapshot(task["project"])
        if not remove or current["dirty"] or task["status"] != "completed":
            return {**result, "reason": "작업 폴더와 미반영 변경을 보존합니다.", "dirty": current["dirty"]}
        source = workspace["source"]
        # Only an already integrated, clean tree may be removed. Never use --force.
        import subprocess
        ancestor = subprocess.run(["git", "-C", source, "merge-base", "--is-ancestor", current["head"], "HEAD"], capture_output=True)
        if ancestor.returncode:
            raise WorkflowError("원본 HEAD에 통합되지 않은 작업 폴더는 보존합니다.")
        workspace["last_snapshot"] = current
        git(source, "worktree", "remove", task["project"])
        workspace.update(removed=True, removed_at=now())
        store.save(task, "workspace_removed", workspace)
        return {**result, "removed": True}


def observed_snapshot(task):
    workspace = task.get("workspace") or {}
    if workspace.get("removed"):
        return {**workspace["last_snapshot"], "archived": True}
    return snapshot(task["project"])
