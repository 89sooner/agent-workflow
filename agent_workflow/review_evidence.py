"""Bounded, text-only evidence of changes since registration, including the index."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
from pathlib import Path
import stat
import time

from .check_advisor_git import _patch_text, _read_git, _sensitive
from .core import WorkflowError, atomic_write, encode, snapshot
from .policy import changed_files

MAX_SOURCE = 512 * 1024
MAX_LINE = 4096
MAX_BASELINE = 2 * 1024 * 1024
MAX_PATCH = 96 * 1024
MAX_FILES = 128


class Omitted(Exception):
    pass


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _check_name(name, excluded):
    if (_sensitive(Path(name), excluded) or len(os.fsencode(name)) > 512
            or not name.isprintable() or ".." in Path(name).parts):
        raise Omitted


def _git(root, args, deadline, limit=MAX_SOURCE):
    raw, cut = _read_git(root, args, limit, deadline)
    if cut:
        raise Omitted
    return raw


def _file(root, name):
    path = root / name
    if any(parent.is_symlink() for parent in path.parents if parent != root):
        raise Omitted
    try:
        mode = path.lstat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not stat.S_ISREG(mode):
        raise Omitted
    with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW)) as stream:
        return _text("100755" if mode & 0o111 else "100644", stream.read(MAX_SOURCE + 1))


def _text(mode, raw):
    if len(raw) > MAX_SOURCE or b"\0" in raw or b"PRIVATE KEY-----" in raw:
        raise Omitted
    # Keep generated/minified lines out of the secret scanner and diff input.
    if any(len(line) > MAX_LINE for line in raw.splitlines()):
        raise Omitted
    return [mode, raw.decode("utf-8")]


def _blob(root, name, deadline, head=None):
    args = (["ls-tree", "-z", head] if head else ["ls-files", "--stage", "-z"])
    raw = _git(root, [*args, "--", name], deadline, 2048)
    if not raw:
        return None
    if raw.count(b"\0") != 1:
        raise Omitted
    info, path = raw[:-1].split(b"\t", 1)
    fields = info.split()
    if os.fsdecode(path) != name or fields[0] not in (b"100644", b"100755") or (not head and fields[2] != b"0"):
        raise Omitted
    oid = fields[2 if head else 1].decode("ascii")
    return _text(fields[0].decode(), _git(root, ["cat-file", "blob", oid], deadline))


def capture(store, task):
    """Only retain safe, dirty inputs. Never put their contents in the DB or handoff."""
    base = task["baseline"]
    if not base["changed_files"]:
        return
    root = Path(task["project"])
    excluded = {Path(n) for n in (task.get("project_config") or {}).get("forbidden_paths", [])}
    deadline = time.monotonic() + 15
    remaining = MAX_BASELINE
    saved = {}
    for name in sorted(base["changed_files"])[:MAX_FILES]:
        try:
            _check_name(name, excluded)
            pair = [_file(root, name), _blob(root, name, deadline)]
            for entry in pair:
                if entry and _patch_text(entry[1].encode(), False) != entry[1]:
                    raise Omitted
            size = len(encode(pair).encode())
            if size <= remaining:
                saved[name] = pair
                remaining -= size
        except (Omitted, OSError, ValueError, WorkflowError):
            continue  # Unavailable inputs only block review if the file changes again.
    if snapshot(root)["fingerprint"] != base["fingerprint"]:
        raise WorkflowError("등록 중 파일이 바뀌었어요. 변경을 확인한 뒤 다시 등록해 주세요.")
    if saved:
        body = encode(saved)
        key = _sha(body.encode())
        atomic_write(store.directory(task["id"]) / ("baseline-" + key + ".json"), body)
        base["dirty_text_digest"] = key


def _baseline(task, home):
    key = task["baseline"].get("dirty_text_digest")
    if key and home:
        path = Path(home) / "tasks" / task["id"] / ("baseline-" + key + ".json")
        try:
            raw = path.read_bytes()
            if _sha(raw) == key:
                return json.loads(raw)
        except (OSError, ValueError):
            pass
    return {}


def _patch(name, old, new):
    if old == new:
        return None
    before, after = (item[1].splitlines(keepends=True) if item else [] for item in (old, new))
    lines = difflib.unified_diff(before, after, "a/" + name if old else "/dev/null",
                                 "b/" + name if new else "/dev/null", n=3)
    text = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)
    safe = _patch_text(text.encode(), False)
    if safe is None or safe != text:
        raise Omitted
    return {"old_mode": old[0] if old else None, "new_mode": new[0] if new else None, "diff": text}


def collect(task, home, current, *, read_only=False):
    """Compare actual before/after contents. A missing baseline is never guessed from HEAD."""
    base = task["baseline"]
    if not current.get("fingerprint") or current.get("head") != base["head"]:
        raise WorkflowError("기준 커밋을 확인할 수 없어 리뷰를 멈췄어요. 작업 폴더와 브랜치를 확인해 주세요.")
    root = Path(task["project"])
    excluded = {Path(n) for n in (task.get("project_config") or {}).get("forbidden_paths", [])}
    initial = base.get("changed_files", {})
    from .session_notes import read_only_git
    options = {"read_git": read_only_git()} if read_only else {}
    now = changed_files(root, **options)
    paths = sorted(k for k in set(initial) | set(now) if initial.get(k) != now.get(k))
    saved = _baseline(task, home)
    deadline = time.monotonic() + 30
    rows, remaining = [], MAX_PATCH
    omitted = max(0, len(paths) - MAX_FILES)
    for name in paths[:MAX_FILES]:
        try:
            _check_name(name, excluded)
            if name in initial:
                if name not in saved:
                    raise Omitted
                before, staged = saved[name]
            else:
                before = staged = _blob(root, name, deadline, base["head"])
            after, index = _file(root, name), _blob(root, name, deadline)
            row = {"path": name, "previously_modified": name in initial,
                   "working_tree": _patch(name, before, after)}
            if index != staged and (after != index or staged != before):
                row["index"] = _patch(name, staged, index)
            if not row["working_tree"] and not row.get("index"):
                raise Omitted
            remaining -= len(encode(row).encode())
            if remaining < 0:
                raise Omitted
            rows.append(row)
        except (Omitted, OSError, ValueError, WorkflowError):
            omitted += 1
    if snapshot(root, **options)["fingerprint"] != current["fingerprint"]:
        raise WorkflowError("리뷰 자료를 모으는 중 코드가 바뀌었어요. 다시 검사해 주세요.")
    if omitted:
        raise WorkflowError(f"변경 파일 {len(paths)}개 중 {omitted}개의 차이를 안전하게 전달할 수 없어 리뷰를 멈췄어요. "
                            "민감정보, 바이너리, 크기 제한과 등록 당시 원본을 확인하고 변경을 나눠 주세요.")
    return {"base": base["fingerprint"], "current": current["fingerprint"], "files": rows}


def receipt(packet):
    # Store file classifications, never patch text, in the task JSON.
    paths = []
    for row in packet["files"]:
        diff = row["working_tree"] or row.get("index", {})
        kind = "added" if not diff.get("old_mode") else "removed" if not diff["new_mode"] else "edited"
        paths.append({"path": row["path"], "kind": kind, "previously_modified": row["previously_modified"]})
    return {"digest": _sha(encode(packet).encode()), "files": len(paths), "paths": paths,
            "base": packet["base"], "current": packet["current"]}
