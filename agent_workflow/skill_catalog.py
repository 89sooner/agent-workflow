"""Local, opt-in skill discovery. Catalogs contain data, never runnable commands."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from .core import WorkflowError, encode

VERSION = 1
MODES = ("off", "manual", "suggest", "auto")
LIMIT = 8


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def names(items):
    if not isinstance(items, list) or any(not isinstance(i, str) or
            not re.fullmatch(r"[a-z][a-z0-9_-]{0,79}", i) for i in items):
        raise WorkflowError("스킬 이름은 영문 소문자로 시작하는 80자 이내의 이름을 사용해 주세요.")
    return list(dict.fromkeys(items))


def _read(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise WorkflowError(f"스킬 파일의 경로와 크기를 확인해 주세요. {path.name}")
    return path.read_bytes()


def _string(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise WorkflowError(f"스킬 정보는 {limit}자 이내의 한 줄로 작성해 주세요.")
    return value.strip()


def _entry(folder, config, adapter):
    name = names([folder.name])[0]
    if folder.is_symlink() or not isinstance(config, dict) or set(config) - {
            "title", "guide", "match", "auto", "tools", "reserved", "uses"}:
        raise WorkflowError(f"{name}의 스킬 폴더와 설정 항목을 확인해 주세요.")
    source = _read(folder / "SKILL.md", 256 * 1024).decode("utf-8").replace("\r\n", "\n")
    meta = source.split("\n---", 1)
    if (len(meta) != 2 or not source.startswith("---\n")
            or not re.search(r"""(?m)^name:[ \t]*['"]?""" + re.escape(name) + r"""['"]?[ \t]*$""", meta[0])):
        raise WorkflowError(f"{name}의 SKILL.md 이름과 폴더가 일치하지 않아요.")
    # A native skill without a portable guide can still provide short instructions.
    # Never interpret its frontmatter as shell code or load arbitrary referenced paths.
    default = " ".join(meta[1].split())
    needs_guide = "guide" not in config and (not default or len(default) > 1800)
    guide = "" if needs_guide else _string(config.get("guide", default), 1800)
    title = _string(config.get("title", name), 120)
    match = config.get("match", [])
    if not isinstance(match, list) or len(match) > 40:
        raise WorkflowError("추천 키워드는 최대 40개예요.")
    terms = [_string(word, 60) for word in match]
    tools = names(config.get("tools", []))
    files = {"SKILL.md": hashlib.sha256(source.encode()).hexdigest()}
    scripts = folder / "scripts"
    if scripts.is_symlink():
        raise WorkflowError("스크립트 경로에 심볼릭 링크를 쓸 수 없어요.")
    if scripts.exists():
        for path in scripts.rglob("*"):
            if path.is_symlink():
                raise WorkflowError("스킬 스크립트에 심볼릭 링크를 쓸 수 없어요.")
            if "__pycache__" in path.parts or path.suffix == ".pyc" or path.is_dir():
                continue
            if len(files) > 256:
                raise WorkflowError("스킬 스크립트의 파일 수를 확인해 주세요.")
            files[str(path.relative_to(folder))] = hashlib.sha256(_read(path, 2**21)).hexdigest()
    if any(type(config.get(k, False)) is not bool for k in ("auto", "reserved")):
        raise WorkflowError("auto와 reserved에는 true 또는 false를 지정해 주세요.")
    return {"name": name, "title": title, "guide": guide, "match": terms, "tools": tools,
            "missing": [program for program in tools if not shutil.which(program)],
            "scripts": sorted(filename for filename in files if filename.startswith("scripts/")),
            "uses": names(config.get("uses", [])),
            "auto": config.get("auto", False), "needs_guide": needs_guide,
            "reserved": needs_guide or name == "agent-workflow" or config.get("reserved", False),
            "digest": digest([VERSION, config, files, adapter])}


def discover(root):
    try:
        return _discover(root)
    except (OSError, ValueError, RecursionError) as exc:
        raise WorkflowError("스킬 폴더와 workflow.json의 형식을 확인해 주세요.") from exc


def _discover(root):
    folder = Path(root)
    if not folder.is_dir() or folder.resolve() != folder:
        raise WorkflowError("등록한 스킬 폴더를 찾을 수 없어요. skills register로 경로를 확인해 주세요.")
    path = folder / "workflow.json"
    manifest = {"version": VERSION, "skills": {}}
    if path.exists() or path.is_symlink():
        manifest = json.loads(_read(path, 512 * 1024))
    if (not isinstance(manifest, dict) or set(manifest) != {"version", "skills"}
            or type(manifest["version"]) is not int or manifest["version"] != VERSION
            or not isinstance(manifest["skills"], dict)):
        raise WorkflowError("지원하지 않는 workflow.json 형식이에요. 양쪽 저장소의 버전을 확인해 주세요.")
    metadata = manifest["skills"]
    bridge = folder / "workflow_check.py"
    adapter = hashlib.sha256(_read(bridge, 2**20)).hexdigest() if bridge.exists() or bridge.is_symlink() else None
    result = {}
    for child in sorted(folder.iterdir()):
        if child.is_symlink():
            raise WorkflowError("실제 스킬 폴더를 등록해 주세요. 연결된 경로는 사용할 수 없어요.")
        if child.is_dir() and (child / "SKILL.md").exists():
            if len(result) >= 256:
                raise WorkflowError("한 원장에는 최대 256개 스킬을 등록할 수 있어요.")
            result[child.name] = _entry(child, metadata.get(child.name, {}), adapter)
    if not result or set(metadata) - result.keys():
        raise WorkflowError("workflow.json에 있는 스킬과 실제 SKILL.md 폴더를 확인해 주세요.")
    # Pin the scripts of any declared helper too. References do not grant additional permissions.
    original = {n: e["digest"] for n, e in result.items()}
    for name, entry in result.items():
        dependencies = entry["uses"]
        if set(dependencies) - result.keys() or name in dependencies:
            raise WorkflowError("uses에는 다른 스킬의 실제 이름을 지정해 주세요.")
        if dependencies:
            entry["digest"] = digest([original[name], *[original[n] for n in dependencies]])
    return result


def settings(store):
    if store and store.db.execute("SELECT 1 FROM sqlite_master WHERE name='skill_catalog' AND type='table'").fetchone():
        row = store.db.execute("SELECT data FROM skill_catalog WHERE id=1").fetchone()
        if row:
            return json.loads(row[0])
    return {"root": None, "mode": "off", "allow": [], "pins": {}, "follow": False}


def save(store, config, previous):
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        if settings(store) != previous:
            raise WorkflowError("다른 명령이 먼저 스킬 설정을 변경했어요. 목록을 확인하고 다시 시도해 주세요.")
        store.db.execute("CREATE TABLE IF NOT EXISTS skill_catalog(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL)")
        store.db.execute("INSERT OR REPLACE INTO skill_catalog VALUES(1,?)", (encode(config),))


def changes(config, entries):
    before = config["pins"]
    return {"added": sorted(entries.keys() - before.keys()), "removed": sorted(before.keys() - entries.keys()),
            "changed": sorted(n for n in before.keys() & entries.keys() if entries[n]["digest"] != before[n])}


def _update_checkout(root):
    def git(*args):
        try:
            return subprocess.run(["git", "-C", root, *args], stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, timeout=90, check=True).stdout.strip()
        except (subprocess.SubprocessError, OSError) as exc:
            raise WorkflowError("스킬 저장소를 업데이트하지 못했어요. 원격 연결과 브랜치를 확인해 주세요.") from exc

    if git("status", "--porcelain") or git("branch", "--show-current") != "main":
        raise WorkflowError("스킬 저장소의 변경을 보존하고 깨끗한 main에서 다시 동기화해 주세요.")
    git("-c", "core.hooksPath=/dev/null", "pull", "--ff-only", "--no-rebase", "--no-recurse-submodules",
        "origin", "main")
    if git("rev-parse", "HEAD") != git("rev-parse", "FETCH_HEAD") or git("status", "--porcelain"):
        raise WorkflowError("원격 main과 로컬 버전이 일치하지 않아 자동 승인하지 않았어요.")


def configure(store, args):
    previous = settings(store)
    config = dict(previous)
    op = args.operation
    if op == "register":
        config = {"root": str(Path(args.path).expanduser().resolve()), "mode": args.mode,
                  "follow": args.follow, "pins": {}, "allow": []}
    if not config["root"]:
        if op in ("list", "scan", "doctor"):
            return {**config, "skills": [], "note": "skills register로 사용할 폴더를 연결해 주세요."}
        raise WorkflowError("먼저 skills register로 스킬 폴더를 연결해 주세요.")
    if op == "set-mode" and args.mode == "off":
        config["mode"] = "off"
        save(store, config, previous)
        return {"mode": "off"}
    if op == "sync" and args.pull:
        _update_checkout(config["root"])
    entries = discover(config["root"])
    delta = changes(config, entries)
    if op == "set-mode":
        config["mode"] = args.mode
    if op in ("register", "allow"):
        requested = args.allow if op == "register" else args.names
        allowed = names(requested) if requested is not None else [n for n, e in entries.items() if not e["reserved"]]
        if any(n not in entries or entries[n]["reserved"] for n in allowed):
            raise WorkflowError("목록에 없는 스킬이나 별도 실행기를 선택할 수 없어요.")
        config["allow"] = allowed
    if op in ("register", "sync") or op == "scan" and args.apply:
        config["pins"] = {n: v["digest"] for n, v in entries.items()}
        config["allow"] = [n for n in config["allow"] if n in entries and not entries[n]["reserved"]]
    if op in ("register", "sync", "set-mode", "allow") or op == "scan" and args.apply:
        save(store, config, previous)
    stale = changes(config, entries)
    return {**{k: v for k, v in config.items() if k != "pins"}, "version": VERSION,
            "changes": delta, "pending": stale,
            "skills": [{k: v for k, v in e.items() if k != "guide"} for e in entries.values()],
            "healthy": all(n in entries and not entries[n]["reserved"] and not entries[n]["missing"] and
                           (config["follow"] or config["pins"].get(n) == entries[n]["digest"]) for n in config["allow"])}
