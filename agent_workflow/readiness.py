"""Explicit local checks. Probes use synthetic input and never use the checkout."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil

from . import runner_defaults
from .agents import provider_for
from .core import Store, WorkflowError
from .session_notes import read_only_git


def suggest(project):
    """Draft a reusable profile. Inspect known manifests without running their scripts."""
    root = Path(project).expanduser().resolve()
    if not root.is_dir():
        raise WorkflowError("프로젝트 폴더를 찾을 수 없어요.")
    root = Path(os.fsdecode(read_only_git()(root, "rev-parse", "--show-toplevel", binary=True).rstrip(b"\n")))
    checks = []

    def has(name):
        file = root / name
        return not file.is_symlink() and file.is_file()

    if has("pom.xml"):
        checks.append(["./mvnw" if has("mvnw") else "mvn", "test"])
    if has("build.gradle") or has("build.gradle.kts"):
        checks.append(["./gradlew" if has("gradlew") else "gradle", "test"])
    if has("package.json") and (root / "package.json").stat().st_size <= 1024 * 1024:
        project_data = json.loads((root / "package.json").read_text(encoding="utf-8"))
        scripts = project_data.get("scripts") if isinstance(project_data, dict) else None
        manager = "pnpm" if has("pnpm-lock.yaml") else "yarn" if has("yarn.lock") else "npm"
        if isinstance(scripts, dict):
            checks.extend([manager, "run", name] for name in ("typecheck", "test", "build")
                          if isinstance(scripts.get(name), str) and "no test specified" not in scripts[name])
    if has("pyproject.toml") or has("requirements.txt") or has("pytest.ini"):
        checks.append(["python3", "-m", "pytest"] if has("pytest.ini") or not (root / "tests").is_dir()
                      else ["python3", "-m", "unittest", "discover", "-s", "tests"])
    if has("go.mod"):
        checks.append(["go", "test", "./..."])
    if has("Cargo.toml"):
        checks.append(["cargo", "test"])
    if any(has(p.name) for p in root.glob("*.sln")):
        checks.append(["dotnet", "test"])
    return {"project": str(root), "checks": checks, "workspace": {"isolate": True},
            "refs": ["AGENTS.md"] if has("AGENTS.md") else []}


def assess(home, diagnostics, ident=None, probe=False):
    from . import check_advisor_models
    from .policy import window_limit
    from .usage import ensure_call_budget

    settings = runner_defaults.show(home)
    issues = []
    task = None
    if ident:
        with closing(Store(home, read_only=True)) as store:
            task = store.get(ident)
            try:
                from .task_skills import verified_entries
                runner_defaults.check_task(store, task)
                verified_entries(store, task)
                window_limit(task.get("project_config") or {})
                ensure_call_budget(task)
            except WorkflowError as exc:
                issues.append(str(exc))
        root = Path(task["project"])
        if task.get("hold"):
            issues.append("이 작업은 보류 중이에요.")
        if task["status"] == "completed":
            issues.append("이 작업은 이미 마쳤어요. 현재 결과는 report로 확인해 주세요.")
        if not root.is_dir() or (task.get("workspace") or {}).get("removed"):
            issues.append("작업 폴더를 확인할 수 없어요.")
        else:
            try:
                head = read_only_git()(root, "rev-parse", "HEAD")
                if head != task["baseline"]["head"]:
                    issues.append("등록했을 때와 기준 커밋이 달라졌어요.")
            except WorkflowError as exc:
                issues.append(str(exc))
        if not task["checks"]:
            issues.append("등록된 검사 명령이 없어요.")
        for command in task["checks"]:
            program = command[0]
            if not (os.access(root / program, os.X_OK) if "/" in program else shutil.which(program)):
                issues.append(f"검사에 필요한 {program} 실행 파일을 찾지 못했어요.")
        if any(not Path(p).is_file() for p in task["refs"]):
            issues.append("확인할 수 없는 참조 문서가 있어요.")
        if task.get("release") and settings["allowed_models"]:
            issues.append("전용 제한이 켜져 있어 이 작업의 자동 릴리스를 실행할 수 없어요.")
        models = runner_defaults.next_models(task)
        fallbacks = task["execution"].get("fallback_models", {})
    else:
        models = {"implement": settings["model"], "review": settings["review_model"] or settings["model"]}
        fallbacks = {"implement": [settings["fallback_model"]]} if settings["fallback_model"] else {}
    roles = task or settings
    required = {provider_for(roles[key]) for key in ("owner", "reviewer") if roles[key] != "none"}
    for name in sorted(required | {"git"}):
        entry = diagnostics["agents"][name]
        if not entry.get("available") or entry.get("exit_code") != 0:
            issues.append(f"{name} 실행 경로와 버전을 확인해 주세요.")
    probes = []
    if probe and required != {"opencode"}:
        issues.append("호출 시험은 OpenCode 전용 구성에서만 제공해요.")
    if probe and not issues:
        candidates = list(models.values()) + [m for group in fallbacks.values() for m in group]
        if None in candidates:
            issues.append("호출 시험에 쓸 OpenCode 모델 ID를 먼저 지정해 주세요.")
        else:
            for model in dict.fromkeys(candidates):
                runner_defaults.check_call(home, "opencode", model)
                try:
                    response = check_advisor_models.ask("opencode", 'Only group "unit" is available. Select "unit".',
                                                        timeout=60, model=model)
                    if response["groups"] != ["unit"]:
                        raise WorkflowError("요청한 응답 형식을 확인하지 못했어요.")
                    probes.append({"requested_model": model, "passed": True})
                except WorkflowError as exc:
                    probes.append({"requested_model": model, "passed": False})
                    issues.append(f"{model} 시험에 실패했어요. {exc}")
    return {**diagnostics, "task": ident, "local_checks_passed": not issues, "issues": issues,
            "next_models": models, "probes": probes,
            "note": ("모의 입력으로 모델 응답을 확인했어요." if probe and not issues else
                     "확인할 항목이 있어요." if issues else "기본 점검을 마쳤어요. 모델 응답과 실제 검사 실행은 확인하지 않았어요.")}
