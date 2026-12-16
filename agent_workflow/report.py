"""Human-facing Korean summaries from the same observation as the machine handoff."""
from .release_status import summarize_release
from .runner_defaults import next_models

_FAILURES = {
    "authentication": "로그인이 필요해요. 작업을 실행하는 계정으로 다시 로그인해 주세요.",
    "permission": "실행 권한이 부족해요. 계정과 프로젝트 권한을 확인해 주세요.",
    "quota": "사용 한도에 걸렸어요. 한도가 풀린 뒤 같은 작업을 이어갈 수 있어요.",
    "timeout": "응답을 기다리다 멈췄어요. 남아 있는 변경과 시간 한도를 확인해 주세요.",
    "transient": "모델에 연결하지 못했어요. 서비스가 복구되면 같은 작업에서 이어갈 수 있어요.",
    "process_failure": "실행 프로그램이 중간에 종료됐어요. 실행 기록에서 오류 메시지를 확인해 주세요.",
    "invalid_response": "모델의 답을 확인하지 못했어요. 남아 있는 변경과 응답 형식을 확인해 주세요.",
}
_NEXT = {
    "held": "잠시 보류한 이유를 확인하고 준비되면 보류를 풀어 주세요.",
    "review": "이제 검토자가 변경 내용을 확인할 차례예요.",
    "recheck": "코드와 검사 환경을 확인하고 등록한 검사를 다시 실행해 주세요.",
    "reassess": "리뷰가 끝난 뒤 코드나 검사 환경이 달라졌어요. 바뀐 부분을 확인하고 다시 검토해 주세요.",
    "verify_partial": "도중에 멈췄지만 수정한 파일은 남아 있어요. 남은 변경부터 검사하고 리뷰할 수 있어요.",
    "assign_reviewer": "작업 도중 수정한 파일이 남았어요. 변경을 검증할 독립 검토자를 지정해 주세요.",
    "repair": "리뷰에서 수정을 요청했어요. 지적한 내용을 확인해 주세요.",
    "finish": "검증 결과를 확인한 뒤 작업을 마무리할 수 있어요.",
    "plan": "먼저 목표를 확인할 수 있는 완료 조건을 정할 차례예요.",
    "continue_goal": "남은 완료 조건부터 이어갈 수 있어요.",
    "wait_for_input": "기다리고 있는 자료가 있어요. 조건별로 필요한 자료를 확인해 주세요.",
    "inspect_completion": "완료 당시와 달라진 부분을 확인해 주세요. 추가 검증은 새 작업으로 시작해 주세요.",
    "inspect_dependencies": "먼저 끝나야 할 작업이 있어요. 선행 작업의 결과를 확인해 주세요.",
    "inspect_release": "병합과 배포를 진행하기 전에 대상과 범위를 확인해 주세요.",
    "continue_pr": "병합하기 전에 PR에서 자동 검사 결과와 승인 상태를 확인해 주세요.",
    "verify_integration": "병합한 코드가 함께 잘 동작하는지 통합 검사로 확인해 주세요.",
    "deploy": "배포 대상과 버전을 확인한 뒤 배포를 이어갈 수 있어요.",
    "health": "배포한 버전이 정상적으로 동작하는지 상태 검사를 진행해 주세요.",
    "checkpoint": "마지막으로 저장한 작업 메모에서 다음 단계를 확인해 주세요.",
    "complete": "지금은 따로 하실 일이 없어요.",
}
_STAGES = {"implementing": "코드 수정 단계예요.", "checking": "검사 단계예요.",
           "reviewing": "독립 리뷰 단계예요.", "needs_review": "리뷰를 기다리고 있어요.",
           "ready_to_finish": "마무리할 준비가 됐어요.", "blocked": "작업이 멈췄어요.",
           "ready": "작업을 등록했어요."}


def _release(task):
    if not task.get("release"):
        return "자동 병합과 배포는 설정하지 않았어요."
    r = summarize_release(task)
    sentences = [{"succeeded": "병합을 확인했어요.", "not_attempted": "아직 병합하지 않았어요."}
                 .get(r["merge"], "병합 결과를 확인해야 해요.")]
    if r["integration_check"] == "failed":
        sentences.append("통합 검사를 통과하지 못했어요.")
    sentences.append({"applied": "배포를 적용했어요.", "failed": "배포 명령이 실패했어요. 실제로 반영됐는지 확인이 필요해요.",
                      "not_attempted": "아직 배포하지 않았어요.", "not_configured": "배포는 설정하지 않았어요."}
                     .get(r["deployment"], "배포 결과를 확인해야 해요."))
    if r["health"] not in ("not_configured", "not_attempted"):
        sentences.append({"succeeded": "배포 당시 상태 검사도 통과했어요.",
                          "failed": "배포 후 상태 검사를 통과하지 못했어요."}
                         .get(r["health"], "배포 후 상태는 아직 확인하지 못했어요."))
    return " ".join(sentences)


def build(task, view):
    packet = view["resume_packet"]
    evidence = {item["kind"] for item in packet["valid_evidence"]}
    status = task["status"]
    action = packet["next_action"]["action"]
    done = "completion" in evidence
    current = "verification" in evidence
    headline = _STAGES.get(status, "작업 기록을 확인해 주세요.")
    next_step = _NEXT.get(action, "작업 상세에서 다음 단계를 확인해 주세요.")
    if done:
        headline = "로컬 작업을 마쳤어요."
    elif status == "completed":
        headline = "이전 작업은 끝났지만 지금 코드에서는 다시 확인해야 해요."
    if done and task.get("release"):
        release = summarize_release(task)
        if release["health"] == "failed":
            headline = "배포 후 상태 검사에서 문제가 생겼어요."
        elif release["deployment"] == "failed":
            headline = "배포 결과를 확인해야 해요."
        elif release["integration_check"] == "failed":
            headline = "통합 검사에서 문제가 생겼어요."
    if action == "inspect" and status == "ready":
        next_step = "실행기와 검사 명령을 확인한 뒤 작업을 시작해 주세요."
    if action == "wait_for_input":
        headline = "작업을 이어가려면 자료가 필요해요."
    if status == "blocked":
        failure = task.get("failure") or {}
        reason = task.get("blocker") or ""
        if reason and reason == failure.get("message"):
            next_step = _FAILURES.get(failure.get("kind"), next_step)
        elif "차이를 안전하게 전달" in reason or "이 원장에서는" in reason:
            next_step = reason
        elif action == "inspect_blocker":
            next_step = "멈춘 이유를 확인해 주세요. 같은 작업 번호로 이어갈 수 있어요."
    if view["observed_git"].get("error"):
        headline = "현재 코드를 확인할 수 없어요."
        next_step = "작업 폴더의 위치와 접근 권한을 확인해 주세요."
    if action in ("reconcile_pr", "reconcile_merge", "observe_deployment", "confirm_deployment"):
        next_step = "같은 작업을 반복하기 전에 원격 저장소나 서비스에서 실제 반영 결과를 확인해 주세요."
    if action == "inspect" and status in ("implementing", "reviewing", "checking") and not view["observed_git"].get("error"):
        next_step = "이 단계가 계속 진행 중인지 실행 기록에서 확인할 수 있어요."
    if task.get("hold"):
        headline, next_step = "작업을 잠시 보류했어요.", _NEXT["held"]
    verify = task.get("verification") or {}
    results = verify.get("results") or []
    if current and verify.get("passed"):
        checks = (f"등록한 검사 명령 {len(results)}개를 모두 통과했어요." if len(results) > 1
                  else "등록한 검사 명령 1개를 통과했어요." if results else "등록한 검사를 통과했어요.")
    elif current:
        failed = [str(i) for i, r in enumerate(results, 1) if r.get("exit_code") != 0 or r.get("timed_out")]
        if failed:
            checks = f"검사 명령 {len(results)}개 중 {len(failed)}개가 실패했어요."
            if action in ("recheck", "inspect_blocker") and not task.get("hold"):
                next_step = f"먼저 {failed[0]}번째 검사 로그를 확인해 주세요. 수정한 뒤 같은 작업에서 다시 검사할 수 있어요."
        else:
            checks = "검사 도중 코드나 문서, 실행 환경이 달라져 결과를 인정할 수 없어요."
            if action == "inspect_blocker" and not task.get("hold"):
                next_step = _NEXT["recheck"]
    elif verify:
        checks = "코드나 검사 환경이 달라졌는지 다시 확인해 주세요."
    else:
        checks = "아직 확인된 검사 결과가 없어요."
    review = task.get("review") or {}
    if task.get("reviewer") == "none":
        audit = "독립 리뷰는 요청하지 않았어요."
    elif "review" in evidence:
        audit = {"pass": "독립 리뷰를 통과했어요.", "changes_requested": "리뷰에서 수정을 요청했어요."}.get(
            review.get("verdict"), "리뷰를 마치려면 확인이 필요해요.")
    else:
        audit = "현재 코드의 독립 리뷰는 아직 확인되지 않았어요."
    usage = task.get("usage") or {}
    notes = [checks, audit, _release(task)]
    if action == "inspect_skills":
        headline = "선택한 스킬을 다시 확인해야 해요."
        next_step = packet["next_action"]["text"]
    skills = task.get("skills") or {}
    if skills.get("items"):
        notes.append("선택한 스킬 · " + ", ".join(item.get("title") or item["name"] for item in skills["items"]))
    if current:
        from .skill_results import summary
        notes.extend(dict.fromkeys(summary(results)))
    if skills.get("suggested") and not skills.get("items") and not done:
        notes.append("추천 스킬 · " + ", ".join(skills["suggested"]))
    history = []
    for item in usage.get("observations", []):
        history.append({k: item.get(k) for k in ("role", "agent", "model", "observed_model", "seconds")})
    if "review" in evidence:
        paths = (review.get("changes") or {}).get("paths", [])
        names = {"added": "추가", "edited": "수정", "removed": "삭제"}
        if paths:
            changes = [p["path"] + " " + names[p["kind"]] for p in paths[:4]]
            rest = f" 외 {len(paths) - 4}개" if len(paths) > 4 else ""
            notes.append(f"검토한 파일 {len(paths)}개 · " + " · ".join(changes) + rest)
    if task.get("model_routes"):
        notes.append("일시적인 오류로 대체 모델을 선택했어요.")
    if usage.get("agent_calls"):
        seconds = usage.get("seconds")
        elapsed = (f" 실행에 약 {round(seconds)}초 걸렸어요." if seconds and seconds >= 1
                   else " 실행에 1초도 걸리지 않았어요." if seconds else "")
        notes.append(f"모델을 {usage['agent_calls']}번 호출했어요." + elapsed)
    return {"task_id": task["id"], "headline": headline, "goal": task["goal"], "details": notes,
            "next": next_step, "history": history, "next_models": {} if done else next_models(task)}


def model_line(item):
    role = "리뷰" if item.get("role") == "review" else "구현"
    return (f"{role} · {item.get('agent')} · 요청 모델 {item.get('model') or 'CLI 기본값'}"
            f" · 실행 기록에서 확인된 모델 {item.get('observed_model') or '미확인'}")


def render(report):
    lines = [report["headline"], f"{report['task_id']} · {report['goal']}", "", *report["details"], "", report["next"]]
    if report["history"]:
        lines.extend(["", "최근 모델 호출", *map(model_line, report["history"][-4:])])
    if report["next_models"]:
        requests = [("구현" if role == "implement" else "리뷰") + " " + (model or "CLI 기본값")
                    for role, model in report["next_models"].items()]
        lines.extend(["", "다음 모델 설정 · " + " · ".join(requests)])
    return "\n".join(lines)
