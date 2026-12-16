"""Evidence-backed closure and opt-in exports; repository notes are verified before finish."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
from zoneinfo import ZoneInfo

from .connections import task_key
from .core import WorkflowError, atomic_write, ensure_not_held, now


def plain(value):
    text = str(value).replace("<!--", "&lt;!--").replace("-->", "--&gt;")
    text = re.sub(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{16,}", "[REDACTED]", text)
    return re.sub(r"(?i)(\b(?:api[_-]?key|access[_-]?token|password|authorization)\s*[:=]\s*)\S+", r"\1[REDACTED]", text)


def sync_documents(store, task):
    ensure_not_held(store, task)
    documents = (task.get("project_config") or {}).get("documents", [])
    if not documents:
        return False
    if task["status"] == "completed":
        raise WorkflowError("완료 후 저장소 문서를 변경하지 않습니다. 새 작업을 등록하세요.")
    root = Path(task["project"]).resolve()
    begin = f"<!-- agent-workflow:{task['id']}:begin -->"
    end = f"<!-- agent-workflow:{task['id']}:end -->"
    summary = (task.get("implementation") or {}).get("summary") or task["checkpoint"]["summary"]
    content = "\n".join([begin, f"### {task['id']}", "", "목표: " + plain(task["goal"]),
                          "구현 기록: " + plain(summary), "", "완료 조건:",
                          *["- " + plain(x) for x in task["criteria"]], "",
                          "최종 검사·리뷰·완료 상태는 생성된 작업 원장과 인계를 참조한다.",
                          "인계: `" + str(store.directory(task["id"]) / "handoff/state.json") + "`", end])
    changed = []
    for name in documents:
        path = (root / name).resolve()
        if not path.is_relative_to(root):
            raise WorkflowError("문서 경로가 저장소 밖을 가리킵니다.")
        from .policy import under
        cfg = task["project_config"]
        relative = path.relative_to(root).as_posix()
        if not any(under(relative, x) for x in (cfg.get("allowed_paths") or ["."])) or any(under(relative, x) for x in cfg.get("forbidden_paths", [])):
            raise WorkflowError("문서의 실제 대상이 허용 범위 밖입니다: " + name)
        old = path.read_text() if path.exists() else ""
        if old.count(begin) > 1 or old.count(end) > 1 or (begin in old) != (end in old):
            raise WorkflowError("문서의 관리 구역 표시가 손상됐습니다: " + name)
        if begin in old:
            left, right = old.index(begin), old.index(end)
            if right < left:
                raise WorkflowError("문서 관리 구역의 순서가 잘못됐습니다.")
            updated = old[:left] + content + old[right + len(end):]
        else:
            updated = old.rstrip() + ("\n\n" if old.strip() else "") + content + "\n"
        if old != updated:
            mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
            atomic_write(path, updated)
            os.chmod(path, mode)
            changed.append(name)
    if changed:
        task.update(verification=None, review=None)
        task["document_sync"] = {"paths": documents, "at": now()}
        store.save(task, "documents_updated", {"paths": changed})
    return bool(changed)


def worklog_metadata(task, view):
    """Shared projection for export and comparison. Saving an export advances the revision."""
    packet = view["resume_packet"]
    evidence = {item["kind"] for item in packet["valid_evidence"]}
    # Two checks can have the same outcome while referring to different inputs.
    # Compare the ledger-scoped key separately, as in snapshots predating its inclusion in the packet.
    context = {k: v for k, v in packet.items() if k not in {"revision", "ledger", "task_key"}}
    context.update(created_at=task["created_at"], blocker=task.get("blocker"))
    fields = {
        "type": "worklog",
        "title": plain(task["goal"]),
        "task_id": task["id"],
        "task_key": task_key(packet["ledger"], task["id"]),
        "resume_fingerprint": hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest(),
        "task_status": task["status"],
        "status": "done" if "completion" in evidence else "blocked" if task["status"] == "blocked" else "partial",
        "resume_action": packet["next_action"]["action"],
        "next_action": " ".join(plain(packet["next_action"]["text"]).splitlines()),
    }
    current = view["observed_git"]
    if current.get("fingerprint") and not current.get("archived") and not current.get("error"):
        fields["code_fingerprint"] = current["fingerprint"]
    if "verification" in evidence:
        fields["verification_status"] = "passed" if task["verification"]["passed"] else "failed"
    elif not task.get("verification"):
        fields["verification_status"] = "not_run"
    return fields


def worklog(store, task, view):
    current = view["observed_git"]
    cfg = (task.get("project_config") or {}).get("exports", {})
    date = dt.datetime.fromisoformat(task["created_at"]).astimezone(ZoneInfo(cfg.get("timezone", "UTC"))).date().isoformat()
    fields = worklog_metadata(task, view)
    status, title, next_step = fields["status"], fields["title"], fields["next_action"]
    from .report import build
    report = build(task, view)
    metadata = [key + ": " + (value if key in {"type", "status", "verification_status"}
                              else json.dumps(value, ensure_ascii=False)) for key, value in fields.items()]
    lines = ["---", *metadata, f"date: {date}",
             "agent: " + ("claude-code" if task["owner"] == "claude" else task["owner"]),
             "sensitivity: private", "tags: [agent-workflow, worklog]", "---", "", "# " + title, "", "## 작업 개요",
             report["headline"], "", *("- " + plain(line) for line in report["details"]), "", "## 배경 / 요청",
             "> " + title.replace("\n", "\n> "), "", "## 변경 사항", "| 파일 | 변경 | 요지 |", "|---|---|---|"]
    from .policy import changed_files
    from .session_notes import read_only_git
    readable = current.get("fingerprint") and not current.get("archived")
    reader = read_only_git()
    paths = changed_files(task["project"], read_git=reader) if readable else {}
    initial = task["baseline"].get("changed_files", {})
    touched = sorted({p for p, value in paths.items() if initial.get(p) != value} | {p for p in initial if p not in paths}) if readable else []
    # A committed release has a clean tree; list its actual committed diff instead.
    if not touched and (task.get("release") or {}).get("commit") and readable:
        raw = reader(task["project"], "diff", "--name-only", "-z", task["baseline"]["head"], task["release"]["commit"], binary=True)
        touched = [os.fsdecode(x) for x in raw.split(b"\0") if x]
    for path in touched:
        lines.append("| `" + plain(path).replace("|", "\\|") + "` | 변경 | Git 변경 목록에서 확인했어요. |")
    if not readable:
        lines.append("| 미확인 | 미확인 | 현재 작업 폴더를 확인할 수 없어요. |")
    elif not touched:
        lines.append("| 없음 | 없음 | 새로 바뀐 파일이 없어요. |")
    lines += ["", "## 진행 과정", "1. 작업 목표와 완료 조건을 등록했어요."]
    if task.get("implementation"):
        lines.append("2. 구현 결과를 기록했어요.")
    if task.get("recoveries"):
        lines.append(f"- 복구를 {len(task['recoveries'])}회 시도했어요.")
    lines += ["", "## 검증"]
    if "verification_status" not in fields:
        lines.append("- 이전 검사 결과는 현재 코드와 검사 환경에서 다시 확인해야 해요.")
    elif fields["verification_status"] == "not_run":
        lines.append("- 검증 없음")
    else:
        for item in task["verification"].get("results", []):
            lines.append(f"- `{plain(shlex.join(item['argv']))}` → 종료 코드 `{item['exit_code']}`")
    lines += ["- " + report["details"][0], "- " + report["details"][1], "", "## 이슈 / 미해결"]
    issue = task.get("blocker") or (task.get("release") or {}).get("error")
    if status == "blocked":
        condition = "원장에서 차단 사유가 해소된 근거를 확인해야 해요."
        if task.get("hold"):
            condition = "수동 보류가 해제된 뒤 원장의 차단 사유를 다시 확인해야 해요."
        elif fields.get("verification_status") == "failed":
            condition = "실패 원인을 수정하고 현재 입력으로 필수 검사를 통과해야 해요."
        elif fields["resume_action"] == "repair":
            condition = "리뷰 지적을 수정하고 현재 변경에 대한 독립 리뷰를 통과해야 해요."
        lines += ["- 원인: " + plain(issue or "원장에 차단 사유가 기록되지 않았어요."), "- 해제 조건: " + condition]
    else:
        lines.append("- " + plain(issue or "없음"))
    if status == "partial":
        scope = "작업 목표와 완료 조건을 등록했어요."
        if task.get("implementation"):
            scope += " 구현 결과를 기록했어요."
        if fields.get("verification_status") == "passed":
            scope += " " + report["details"][0]
        lines += ["- 완료 범위: " + scope, "- 남은 범위: " + next_step]
    follow_up = "- 없음" if fields["resume_action"] == "complete" else "- [ ] " + next_step
    lines += ["", "## 후속 작업", follow_up, "", "## 참고 / 링크",
              "- 작업 ID · `" + task["id"] + "`",
              "- 근거: `" + str(store.directory(task["id"]) / "handoff/state.json") + "`", "", "## 작업 흐름도", "```mermaid", "flowchart TD",
              '    A["작업 등록"] --> B["현재 변경 확인"]', '    B --> C["검사 기록 확인"]',
              '    C --> D["리뷰 기록 확인"]', f'    D --> E["결과: {status}"]', "```", "", "## 요약",
              f"- {report['headline']} · `{task['id']}`", "- " + report["details"][2],
              "- " + next_step]
    return date, "\n".join(lines) + "\n"


def finalize(store, task, *, locked=False):
    """Export the latest state under the same worktree lock as configuration writes."""
    if not locked:
        with store.lock(task["project"]):
            return finalize(store, task, locked=True)
    latest = store.get(task["id"])
    task.clear()
    task.update(latest)
    from .cli import write_handoff_snapshot
    from .task_observation import observe
    view = observe(task, store.home)
    directory = str(write_handoff_snapshot(store, task, view))
    date, text = worklog(store, task, view)
    atomic_write(Path(directory) / "worklog.md", text)
    result = {"handoff": directory, "worklog": str(Path(directory) / "worklog.md"), "at": now()}
    target = (task.get("project_config") or {}).get("exports", {}).get("directory")
    if target:
        root = Path(target).expanduser().resolve()
        source = Path((task.get("workspace") or {}).get("source", task["project"])).resolve()
        if root.is_relative_to(Path(task["project"]).resolve()) or root.is_relative_to(source):
            raise WorkflowError("완료 후 내보내기는 검증한 저장소 밖의 폴더를 사용하세요.")
        path = root / f"{date}_{task['id']}.md"
        receipt = (task.get("closure") or {}).get("export") or {}
        if path.exists():
            existing = hashlib.sha256(path.read_bytes()).hexdigest()
            if receipt.get("path") != str(path) or receipt.get("sha256") != existing:
                raise WorkflowError("기존 작업일지에 별도 변경이 있습니다. 덮어쓰지 않습니다: " + str(path))
        digest = hashlib.sha256(text.encode()).hexdigest()
        if not path.exists() or receipt.get("sha256") != digest:
            atomic_write(path, text)
        result["export"] = {"path": str(path), "sha256": digest}
    task["closure"] = result
    store.save(task, "closure_finished", result)
    # Closure adds a ledger revision. Publish that revision, even when the code
    # and next action stayed the same. A later session always refreshes from SQLite.
    write_handoff_snapshot(store, task, observe(task, store.home))
    if not os.environ.get("AGENT_WORKFLOW_JOB_ID"):
        from .operations import publish_notification
        publish_notification(store, task)
    return result
