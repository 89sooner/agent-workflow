"""Only pass bounded structured diagnostics to runners, never raw check output."""
import json

from .core import WorkflowError
from .task_skills import verified_entries

KINDS = {"normal": "정상 입력", "failure": "잘못된 입력", "boundary": "경계값", "retry": "재시도",
         "partial": "부분 실패", "concurrency": "동시 실행"}


def capture(store, task, command, directory, result):
    groups = (task.get("project_config") or {}).get("check_groups", {})
    bound = [item["name"] for item in task.get("skills", {}).get("items", [])
             if command in groups.get(item["group"], [])]
    if not bound:
        return
    verified_entries(store, task)
    result["skill_names"] = bound
    path = directory / "skill-result.json"
    if not path.exists() and not path.is_symlink():
        return  # Plain registered checks have a process receipt only.
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
            raise ValueError
        data = json.loads(path.read_bytes())
        keys = {"schema", "affected", "test_candidates", "gaps", "warnings", "missing"}
        if (not isinstance(data, dict) or set(data) != keys or data["schema"] != "workflow-skill/1"
                or any(type(data[k]) is not int or not 0 <= data[k] <= 10**7
                       for k in ("affected", "test_candidates", "gaps", "warnings"))
                or not isinstance(data["missing"], list) or len(data["missing"]) > len(KINDS)
                or any(not isinstance(k, str) or k not in KINDS for k in data["missing"])):
            raise ValueError
        result["skill_result"] = data
    except (ValueError, OSError, RecursionError) as exc:
        raise WorkflowError("스킬 검사 결과를 읽을 수 없어요. skill-result.json 형식을 확인해 주세요.") from exc


def summary(results):
    for item in results:
        data = item.get("skill_result")
        if not data:
            continue
        yield f"영향받는 파일은 {data['affected']}개예요. 관련 테스트 파일 후보는 {data['test_candidates']}개예요."
        if data["gaps"]:
            kinds = ", ".join(KINDS[k] for k in data["missing"])
            yield f"{kinds or '요구사항'} 검증에서 누락되거나 확인이 필요한 항목이 {data['gaps']}개 있어요."
        if data["warnings"]:
            yield f"자동으로 확인하지 못한 의존성이나 파일이 {data['warnings']}개 있어요."
