"""Read-only resume guidance. Never use a note as a source of task evidence."""
import json
import os
import stat

from .closure import worklog_metadata


def _header(path, fields):
    """Read only the small, flat scalar header produced by closure.worklog."""
    remaining = 64 * 1024
    values = {}
    try:
        fd = os.open(path.expanduser(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            first = stream.readline(10)
            if first.decode("utf-8-sig").rstrip("\r\n") != "---":
                return None
            remaining -= len(first)
            while remaining > 0:
                line = stream.readline(remaining + 1)
                if not line or len(line) > remaining:
                    return None
                remaining -= len(line)
                text = line.decode().rstrip("\r\n")
                if text == "---":
                    return values
                key, sep, raw = text.partition(":")
                if not sep or not key.isidentifier() or key in values:
                    return None
                if key not in fields:
                    continue
                raw = raw.strip()
                values[key] = json.loads(raw) if raw.startswith('"') else raw
                if not values[key]:
                    return None
    except (OSError, ValueError, RuntimeError):
        return None


def _compare(path, current):
    optional = {"code_fingerprint", "verification_status"}
    fields = current.keys() | optional
    saved = _header(path, fields)
    if not saved or saved.get("type") != "worklog" or not (fields - optional).issubset(saved):
        return {"status": "unknown", "different_fields": []}
    changed = sorted(k for k in fields if saved.get(k) != current.get(k))
    return {"status": "changed" if changed else "match", "different_fields": changed,
            "current": {k: current.get(k) for k in changed}}


def resume_view(task, view, *, worklog=None, prepare_only=False):
    packet = view["resume_packet"]
    if worklog is not None:
        comparison = _compare(worklog, worklog_metadata(task, view))
        packet = {**packet, "worklog_comparison": comparison}
    if prepare_only:
        action = {"action": "prepare_only", "text": "현재 근거와 남은 조건만 정리하세요. 수정과 실행은 보류하세요."}
    elif worklog is not None and comparison["status"] != "match":
        action = {"action": "inspect_worklog",
                  "text": "일지의 작업과 현재 원장·코드 근거를 대조하세요. 차이와 미확인 항목을 알리고 실행은 보류하세요."}
    else:
        return packet
    return {**packet, "ledger_next_action": packet["next_action"], "next_action": action}
