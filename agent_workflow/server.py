"""Loopback-only dashboard and lifecycle management for the queue worker."""
from __future__ import annotations

import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__
from .agents import PROVIDERS, REVIEWERS
from .core import Store, WorkflowError, atomic_write, encode, new_task_id, now
from .daemon import cancel, enqueue, list_jobs, run_daemon, stop_job, resume_job


def identity(pid):
    try:
        # Field 22 survives PID reuse; comm may contain spaces/parentheses.
        return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def status(home):
    path = Path(home) / "server.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {"running": False}
    data["running"] = bool(identity(data["pid"]) == data["process_identity"])
    return data


def start_background(home, port=8765):
    home = Path(home).resolve()
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    if status(home)["running"]:
        return status(home)
    command = [sys.executable, "-m", "agent_workflow", "--home", str(home), "serve", "--port", str(port)]
    with (home / "server.log").open("ab") as log:
        p = subprocess.Popen(command, cwd=Path(__file__).resolve().parent.parent,
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             start_new_session=True)
    for _ in range(100):
        if p.poll() is not None:
            raise WorkflowError(f"데몬 시작 실패. 로그: {home / 'server.log'}")
        data = status(home)
        if data["running"] and data["pid"] == p.pid:
            return data
        time.sleep(0.05)
    p.terminate()
    raise WorkflowError("데몬 시작 시간 초과")


def stop_background(home):
    data = status(home)
    if not data["running"]:
        return data
    os.kill(data["pid"], signal.SIGTERM)
    for _ in range(160):
        if not status(home)["running"]:
            return {"running": False, "stopped_pid": data["pid"]}
        time.sleep(0.05)
    raise WorkflowError("데몬 종료 처리 중입니다. 로그를 확인하세요.")


def registration_settings(store, read_only=False):
    from . import goals, katakuri_goal, profiles, runner_defaults
    registered = profiles.list_profiles(store)
    if read_only:
        return {"profiles": registered}
    from .skill_catalog import settings
    connected = settings(store)["mode"] != "off"
    return {"runner_defaults": runner_defaults.describe(store, registered),
            "profiles": [{**p, "skills_enabled": connected and p["config"].get("skills", {}).get("mode") != "off",
                          "katakuri_goal_available": katakuri_goal.supported(p["config"]),
                          "goal_mode_available": goals.supported(p["config"])} for p in registered]}


def handler(home, token, *, read_only=False, observer=False):
    from .opencode import Observer
    opencode = Observer(home)
    native_lock = threading.Lock()
    advisor_lock = threading.Lock()
    # Discovery is read-only; only opaque IDs from this local allowlist are accepted.
    discovery_lock = threading.Lock()
    discovery_cache = {"at": 0, "value": None}
    last_success = {}

    def connections():
        from .connections import discover, load_registry
        with discovery_lock:
            if discovery_cache["value"] is None or time.monotonic() - discovery_cache["at"] > 15:
                registry = load_registry(home)
                homes = [item["home"] for project in registry["projects"] for item in project["ledgers"]]
                if (Path(home) / "state.sqlite3").is_file():
                    homes.append(home)
                result = discover(homes=homes, include_processes=observer, include_temporary=observer, include_default=observer)
                result["ledgers"].extend(opencode.ledgers())
                for item in result["ledgers"]:
                    if item["status"] == "available":
                        last_success[item["id"]] = now()
                    item["last_success_at"] = last_success.get(item["id"])
                result["observer"] = observer
                discovery_cache.update(at=time.monotonic(), value=result)
            return discovery_cache["value"]

    def selected_home(query):
        from .connections import ledger_id
        requested = query.get("ledger", [None])[0]
        if not requested and (Path(home) / "state.sqlite3").is_file():
            return Path(home), ledger_id(home)
        candidates = [item for item in connections()["ledgers"] if item.get("kind") != "opencode"]
        if not requested:
            candidate = next((item for item in candidates if item.get("task_count") and item.get("status") == "available"), None)
            candidate = candidate or next((item for item in candidates if item.get("status") == "available"), None)
        else:
            candidate = next((item for item in candidates if item["id"] == requested), None)
            if candidate is None:
                raise WorkflowError("연결 목록에 없는 원장입니다. 원장 목록을 다시 확인하세요.")
        return (Path(candidate["home"]), candidate["id"]) if candidate else (None, None)

    assets = Path(__file__).with_name("static")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            # Do not log CSRF tokens or arbitrary request bodies.
            pass

        def origin(self):
            host = self.headers.get("Host", "")
            port = self.server.server_address[1]
            if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                raise WorkflowError("허용되지 않은 Host")
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + host:
                raise WorkflowError("다른 출처의 요청은 허용하지 않습니다.")

        def response(self, data, status_code=200, content_type="application/json; charset=utf-8", attachment=None):
            body = data if isinstance(data, bytes) else encode(data).encode()
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if attachment:
                self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            try:
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                # The client can cancel an obsolete poll when changing ledgers.
                self.close_connection = True

        def do_GET(self):
            store = None
            try:
                self.origin()
                parsed = urlparse(self.path)
                path = unquote(parsed.path)
                if path in ("/", "/mission", "/mission/", "/sessions", "/overview",
                            "/static/mission.js", "/static/mission-chunk.js", "/static/mission-Room.js",
                            "/static/mission.css", "/static/MISSION_LICENSES.txt", "/static/mission-icon.svg"):
                    name = path.rsplit("/", 1)[-1] if path.startswith("/static/") else "mission.html"
                    mime = "text/html" if name.endswith(".html") else "text/javascript" if name.endswith(".js") else "text/css" if name.endswith(".css") else "image/svg+xml" if name.endswith(".svg") else "text/plain"
                    return self.response((assets / name).read_bytes(), content_type=mime + "; charset=utf-8")
                if path.startswith("/static/"):
                    return self.response({"error": "정적 파일 없음"}, 404)
                if path == "/demo":
                    p = Path(home) / "demo/site/index.html"
                    if not p.exists():
                        return self.response({"error": "시범 배포가 아직 없습니다."}, 404)
                    return self.response(p.read_bytes(), content_type="text/html; charset=utf-8")
                query = parse_qs(parsed.query)
                if path == "/api/overview":
                    from .overview import snapshot as overview_snapshot
                    from .native import snapshot as native_snapshot
                    try:
                        with native_lock:
                            sessions = native_snapshot(home, opencode, refresh=observer or not read_only)
                    except (WorkflowError, OSError, ValueError, sqlite3.Error):
                        sessions = {"sessions": [], "errors": [{"source": "native", "error": "일상 세션을 조회할 수 없습니다."}]}
                    try:
                        ledgers = connections()["ledgers"]
                    except (WorkflowError, OSError, ValueError, sqlite3.Error):
                        ledgers = []
                        sessions["errors"] = sessions.get("errors", []) + [{"source": "connections", "error": "원장 연결을 조회할 수 없습니다."}]
                    return self.response(overview_snapshot(ledgers, sessions))
                if path == "/api/native/metrics":
                    from .session_metrics import snapshot as metrics_snapshot
                    return self.response(metrics_snapshot(home,query.get("days",["1"])[0],query.get("project",[None])[0],query.get("provider",[None])[0]))
                if path == "/api/native/bookmarks":
                    from .bookmarks import view as bookmark_view
                    return self.response(bookmark_view(home))
                if path == "/api/native/bookmarks/export":
                    from .bookmarks import export as bookmark_export
                    return self.response(bookmark_export(home,query.get("id", [""])[0]),attachment="observation-bookmark.json")
                if path == "/api/native/evidence":
                    from .session_evidence import view as evidence_view, sources as evidence_sources
                    result = evidence_view(home, query.get("session", [""])[0])
                    try:
                        result["ledgers"] = evidence_sources(home)
                    except (WorkflowError, OSError, sqlite3.Error, ValueError):
                        result.update(ledgers=[], sources_error="등록 원장 목록을 조회할 수 없습니다. 연결 설정을 확인하세요.")
                    return self.response(result)
                if path == "/api/native/history":
                    from .native import history
                    return self.response({"history": history(home, query.get("session", [None])[0])})
                if path == "/api/native/sessions":
                    from .native import snapshot
                    with native_lock:
                        return self.response(snapshot(home, opencode, query.get("session", [None])[0], refresh=observer or not read_only))
                if path == "/api/connections/diagnostics":
                    from .diagnostics import connection
                    return self.response(connection(home, query.get("project", [""])[0], query.get("provider", ["claude"])[0]))
                if path == "/api/native/setup":
                    from .native import setup
                    return self.response(setup(home, query.get("project", [""])[0], query.get("provider", ["claude"])[0]))
                if path == "/api/capabilities":
                    from .onboarding import capabilities
                    return self.response(capabilities(home, token, read_only=read_only, observer=observer))
                if path == "/api/connections":
                    return self.response(connections())
                source_id = query.get("ledger", [""])[0]
                if source_id.startswith("opencode-"):
                    if path == "/api/project-observability":
                        return self.response(opencode.view(source_id, project=query.get("project", [None])[0]))
                    if path in {"/api/observability", "/api/observability/export"}:
                        task_id = query.get("task_id", [None])[0]
                        if not task_id:
                            raise WorkflowError("OpenCode 세션 ID가 필요합니다.")
                        data = opencode.view(source_id, task_id, query.get("run_id", [None])[0])
                        return self.response(data, attachment="opencode-observation.json" if path.endswith("/export") else None)
                    raise WorkflowError("이 OpenCode 서버 연결은 관측 전용입니다. 실행 작업은 관리 원장에 등록하세요.")
                ledger_home, ledger = selected_home(query)
                effective_read_only = read_only or observer or ledger_home != Path(home)
                if path == "/api/recommendations":
                    from .recommendation_records import recent
                    store = Store(ledger_home, read_only=True) if ledger_home is not None else None
                    return self.response(recent(store, query.get("profile", [None])[0]))
                if ledger_home is None:
                    if path == "/api/state":
                        return self.response({"tasks": [], "jobs": [], "profiles": [], "notifications": [],
                                              "daemon": status(home), "version": __version__, "csrf_token": token,
                                              "read_only": True, "ledger": None, "state_home": None})
                    if path == "/api/project-observability":
                        return self.response({"tasks": [], "actors": [], "spans": [], "edges": [], "events": [],
                                              "executions": [], "runs": [], "counts": {}, "truncated": False})
                    raise WorkflowError("연결된 원장이 없습니다. connect로 프로젝트를 연결하세요.")
                # GET may read the writable ledger, but must not take a writer lock or initialize tables.
                store = Store(ledger_home, read_only=True)
                store.db.execute("BEGIN")
                if path == "/api/project-observability":
                    from .observability import project_view
                    return self.response(project_view(store, query.get("project", [None])[0]))
                if path in {"/api/observability", "/api/observability/export"}:
                    from .observability import view
                    task_id = query.get("task_id", [None])[0]
                    if not task_id:
                        raise WorkflowError("task_id가 필요합니다.")
                    try:
                        limit = int(query.get("limit", ["200"])[0])
                        before = int(query["before"][0]) if "before" in query else None
                    except ValueError as exc:
                        raise WorkflowError("limit와 before는 정수입니다.") from exc
                    exporting = path.endswith("/export")
                    result = view(store, task_id, query.get("run_id", [None])[0], before, limit, exporting)
                    return self.response(result, attachment="agent-workflow-trace.json" if exporting else None)
                if path.startswith("/api/observability/artifacts/"):
                    from .observability import artifact
                    parts = path.removeprefix("/api/observability/artifacts/").split("/")
                    if len(parts) != 2:
                        raise WorkflowError("실행 단계와 로그 종류가 필요합니다.")
                    return self.response(artifact(store, *parts))
                if path == "/api/state":
                    from .connections import task_project, project_key, task_key
                    tasks, sources, keys = store.all(), {}, {}
                    for task in tasks:
                        source = task_project(task)
                        if not source:
                            task["task_key"] = task_key(ledger_home, task["id"])
                            continue
                        if source not in keys:
                            keys[source] = project_key(source)
                        key = keys[source]
                        task["project_source"] = sources.setdefault(key, source)
                        task["project_key"] = key
                        task["task_key"] = task_key(ledger_home, task["id"])
                    if query.get("compact") == ["1"]:
                        from .observability import task_summary
                        tasks = [{**task_summary(task), **{key: task.get(key) for key in (
                            "project", "project_source", "project_key", "task_key", "agent_names", "revision", "release",
                            "blocker")}} for task in tasks]
                        for task in tasks:
                            release = task.get("release")
                            if release:
                                task["release"] = {key: release.get(key) for key in ("stage", "error", "merge_commit", "integration_verification")}
                                task["release"]["config"] = {"deploy": bool((release.get("config") or {}).get("deploy"))}
                    from .operations import notifications
                    return self.response({"tasks": tasks, "jobs": list_jobs(store),
                                          **registration_settings(store, effective_read_only),
                                          "notifications": notifications(store),
                                          "daemon": status(ledger_home), "version": __version__, "csrf_token": token,
                                          "read_only": effective_read_only, "ledger": ledger, "state_home": str(ledger_home)})
                if path.startswith("/api/job-log/"):
                    job_id = path.removeprefix("/api/job-log/")
                    jobs = list_jobs(store)
                    job = next((item for item in jobs if item["id"] == job_id), None)
                    if not job or not job.get("log_path"):
                        raise WorkflowError("실행 로그가 아직 없습니다.")
                    log = Path(job["log_path"]).resolve()
                    if log != (store.home / "jobs" / (job_id + ".log")).resolve() or not log.is_relative_to(store.home / "jobs"):
                        raise WorkflowError("등록된 실행 로그 경로가 잘못됐습니다.")
                    with log.open("rb") as stream:
                        stream.seek(0, 2)
                        size = stream.tell()
                        stream.seek(max(0, size - 65536))
                        text = stream.read().decode(errors="replace")
                    return self.response({"job_id": job_id, "text": text, "truncated": size > 65536})
                if path.startswith("/api/recommendations/"):
                    from .recommendation_records import show
                    return self.response(show(store.home, path.removeprefix("/api/recommendations/")))
                if path.startswith("/api/tasks/"):
                    task = store.get(path.removeprefix("/api/tasks/"))
                    from .task_observation import observe
                    view = observe(task, store.home, check_skills=not effective_read_only)
                    problem = view["observed_git"].get("error")
                    observation = {"status": "unavailable", "reason": problem} if problem else {"status": "observed"}
                    has_events = store.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone()
                    rows = store.db.execute("SELECT seq,at,kind,data FROM events WHERE task_id=? ORDER BY seq DESC LIMIT 60", (task["id"],)).fetchall() if has_events else []
                    events = [{"seq": r[0], "at": r[1], "kind": r[2], "data": json.loads(r[3])} for r in rows]
                    from .report import build as human_report
                    from .release_status import summarize_release
                    from .recommendation_records import task_summary
                    from . import goals
                    progress = goals.status(task) if goals.state(task) is not None else None
                    from .connections import resume_links
                    from . import task_skills
                    skills = None if effective_read_only or task["status"] == "completed" else task_skills.options(store, task)
                    return self.response({"task": task, "skill_options": skills, "goal_mode": progress, **resume_links(store.home, task["id"]),
                                          "katakuri_goal": progress if goals.kind(task) == "katakuri" else None, **view,
                                          "release_status": summarize_release(task), "report": human_report(task, view),
                                          "recommendation": task_summary(store, task),
                                          "observation": observation,
                                          "events": events, "jobs": [j for j in list_jobs(store) if j["task_id"] == task["id"]]})
                return self.response({"error": "경로 없음"}, 404)
            except WorkflowError as exc:
                self.response({"error": str(exc)}, 400)
            except (OSError, ValueError, sqlite3.Error) as exc:
                self.response({"error": str(exc)}, 500)
            finally:
                if store:
                    store.close()

        def do_POST(self):
            store = None
            try:
                self.origin()
                configuration = self.path in {"/api/native/bookmarks", "/api/native/evidence", "/api/connections/discover", "/api/connections/connect", "/api/connections/disconnect"}
                if (urlparse(self.path).query or (read_only and not observer)
                        or (observer and not configuration)):
                    return self.response({"error": "조회 전용 관제실에서는 작업을 변경하거나 실행할 수 없습니다."}, 403)
                if not secrets.compare_digest(self.headers.get("X-Workflow-Token", ""), token):
                    return self.response({"error": "요청 토큰 오류"}, 403)
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    raise WorkflowError("요청 크기 오류")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise WorkflowError("JSON object가 필요합니다.")
                if self.path == "/api/native/bookmarks":
                    from .bookmarks import change as bookmark_change
                    return self.response(bookmark_change(home,data))
                if self.path == "/api/native/evidence":
                    from .session_evidence import change as evidence_change
                    return self.response(evidence_change(home, data))
                if configuration:
                    from .onboarding import configure
                    result = configure(home, self.path.rsplit("/", 1)[1], data)
                    if not self.path.endswith("/discover"):
                        with discovery_lock:
                            discovery_cache.update(at=0, value=None)
                        with opencode.lock:
                            opencode.cache.clear()
                    return self.response(result)
                if self.path in {"/api/check-advisor/preview", "/api/check-advisor/run"}:
                    from .check_advisor import recommend
                    from .profiles import identifier, strings
                    preview = self.path.endswith("/preview")
                    fields = {"profile", "criteria"} if preview else {"profile", "criteria", "input_digest", "providers"}
                    if set(data) - {"provider", "profile_digest"} != fields or ("provider" in data and data["provider"] not in PROVIDERS):
                        raise WorkflowError("추천 요청 항목을 확인하세요.")
                    profile = identifier(data["profile"])
                    criteria = strings(data["criteria"], "criteria")
                    if preview:
                        return self.response(recommend(home, profile, criteria, provider=data.get("provider"),
                                                       expected_profile_digest=data.get("profile_digest"), preview=True))
                    digest = data["input_digest"]
                    providers = strings(data["providers"], "providers")
                    if not isinstance(digest, str) or len(digest) != 64:
                        raise WorkflowError("먼저 추천 입력 미리보기를 확인하세요.")
                    if not advisor_lock.acquire(blocking=False):
                        return self.response({"error": "다른 검사 추천을 실행 중입니다. 완료 후 다시 시도하세요."}, 409)
                    try:
                        result = recommend(home, profile, criteria, provider=data.get("provider"),
                                           expected_profile_digest=data.get("profile_digest"),
                                           expected_input_digest=digest, expected_providers=providers)
                    finally:
                        advisor_lock.release()
                    return self.response(result)
                if self.path == "/api/recommendations/feedback":
                    from .recommendation_records import feedback
                    from .profiles import identifier, strings
                    return self.response(feedback(home, identifier(data.get("task_id")),
                                                  strings(data.get("expected_groups"), "expected_groups")))
                store = Store(home)
                if self.path == "/api/skills/preview":
                    from . import profiles, task_skills
                    profile = profiles.identifier(data.get("profile"))
                    record = profiles.get(store, profile)
                    if record["digest"] != data.get("profile_digest") or type(data.get("isolate")) is not bool:
                        raise WorkflowError("프로젝트 설정과 작업 폴더를 다시 확인해 주세요.")
                    cfg = record["config"]
                    return self.response(task_skills.preview(
                        store, cfg, data.get("goal"), data.get("criteria"), profile=profile,
                        project=None if data["isolate"] else cfg["project"]))
                if self.path == "/api/skills/add":
                    from . import profiles, task_skills
                    if (set(data) != {"task_id", "revision", "skills", "skill_digest"}
                            or type(data["revision"]) is not int or not isinstance(data["skill_digest"], str)):
                        raise WorkflowError("작업 상세에서 목록을 확인한 뒤 다시 선택해 주세요.")
                    task = task_skills.change(store, profiles.identifier(data["task_id"]), data["skills"],
                                              revision=data["revision"], expected=data["skill_digest"])
                    return self.response({"task": task})
                if self.path == "/api/runner":
                    from . import runner_defaults
                    if set(data) == {"reset"} and data["reset"] is True:
                        result = runner_defaults.update(store)
                    elif (data.get("owner") in PROVIDERS and not set(data) - {"owner", "model", "review_model", "fallback_model", "legacy_profiles", "keep_profiles"}
                          and isinstance(data.get("legacy_profiles", []), list) and isinstance(data.get("keep_profiles", []), list)):
                        result = runner_defaults.update(store, data["owner"], model=data.get("model"),
                                                        review_model=data.get("review_model"), fallback_model=data.get("fallback_model"),
                                                        adopt_legacy=data.get("legacy_profiles", False),
                                                        keep_profiles=data.get("keep_profiles", []))
                    else:
                        raise WorkflowError("기본 실행기, 모델과 전환할 프로필을 확인하세요.")
                    store.db.execute("BEGIN")
                    return self.response({**registration_settings(store), "updated_profiles": result["updated_profiles"]})
                if self.path in {"/api/hold", "/api/unhold"}:
                    from .core import set_hold, clear_hold
                    task_id = data.get("task_id")
                    if not isinstance(task_id, str):
                        raise WorkflowError("task_id가 필요합니다.")
                    if self.path == "/api/hold":
                        reason = data.get("reason")
                        if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
                            raise WorkflowError("보류 이유를 1~2000자로 입력하세요.")
                        task = set_hold(store, task_id, reason.strip())
                    else:
                        task = clear_hold(store, task_id)
                    return self.response({"task": task})
                if self.path in {"/api/goals/input", "/api/goals/budget",
                                 "/api/katakuri-goals/input", "/api/katakuri-goals/budget"}:
                    from . import goals, katakuri_goal
                    from .profiles import identifier, keys
                    legacy = self.path.startswith("/api/katakuri-goals/")
                    engine = katakuri_goal if legacy else goals
                    task_id = identifier(data.get("task_id"))
                    if self.path.endswith("/input"):
                        fields = {"task_id", "criterion", "evidence"}
                        if not legacy:
                            fields.add("extension")
                        keys(data, fields, "목표 근거")
                        options = {"extension": data["extension"]} if "extension" in data else {}
                        result = engine.supply_text(store, task_id, data.get("criterion"), data.get("evidence"), **options)
                    else:
                        keys(data, {"task_id", "max_agent_calls", "max_seconds", "max_reported_tokens", "clear_token_limit"}, "목표 예산")
                        result = engine.budget(store, task_id, data.get("max_agent_calls"), data.get("max_seconds"),
                                               data.get("max_reported_tokens"), data.get("clear_token_limit", False))
                    return self.response({("katakuri_goal" if legacy else "goal_mode"): result})
                if self.path in {"/api/tasks", "/api/goals", "/api/katakuri-goals"}:
                    from .workspaces import create_from_profile
                    from .profiles import identifier, keys, strings
                    task_id = identifier(data.get("id") or new_task_id())
                    profile = identifier(data.get("profile"))
                    goal = data.get("goal")
                    criteria = strings(data.get("criteria", []), "criteria")
                    isolate = data.get("isolate")
                    if not isinstance(goal, str) or not goal.strip() or (not criteria and self.path == "/api/tasks"):
                        raise WorkflowError("목표와 완료 조건이 필요합니다.")
                    if isolate is not None and type(isolate) is not bool:
                        raise WorkflowError("isolate는 boolean입니다.")
                    names = data.get("agent_names", {})
                    if not isinstance(names, dict) or set(names) - {"implement", "review"} or any(
                            not isinstance(name, str) or len(name) > 120 or any(ord(c) < 32 for c in name) for name in names.values()):
                        raise WorkflowError("담당 이름은 역할별 120자 이하의 문자열이어야 합니다.")
                    groups = strings(data["check_groups"], "check_groups") if "check_groups" in data else None
                    rec_id = identifier(data["recommendation_id"]) if "recommendation_id" in data else None
                    if self.path != "/api/tasks":
                        from . import goals, katakuri_goal
                        legacy = self.path == "/api/katakuri-goals"
                        fields = {"id", "profile", "profile_digest", "goal", "criteria", "isolate", "check_groups",
                                  "max_reported_tokens", "agent_names", "recommendation_id", "skills", "skill_digest"}
                        if legacy:
                            fields.update(("instrument", "milestone"))
                        keys(data, fields, "목표 등록")
                        if isolate is False:
                            raise WorkflowError("목표 모드는 별도 작업 트리에서 실행합니다.")
                        engine = katakuri_goal if legacy else goals
                        options = {key: data[key] for key in ("instrument", "milestone") if key in data}
                        task = engine.create(store, task_id, profile, goal, criteria, groups,
                                             data.get("max_reported_tokens"), recommendation_id=rec_id,
                                             expected_profile_digest=data.get("profile_digest"), skills=data.get("skills"),
                                             skill_digest=data.get("skill_digest"), **options)
                    else:
                        # A management client may choose another runner for an ordinary
                        # task, but cannot remove a profile's required review. Goals
                        # continue to use only the registered profile above.
                        if (("owner" in data and data["owner"] not in PROVIDERS)
                                or ("reviewer" in data and data["reviewer"] not in REVIEWERS)):
                            raise WorkflowError("지원하는 구현·검토 실행기를 선택하세요.")
                        task = create_from_profile(store, task_id, profile, goal, criteria, isolate=isolate,
                                                   owner=data.get("owner"), reviewer=data.get("reviewer"),
                                                   expected_profile_digest=data.get("profile_digest"),
                                                   check_groups=groups, recommendation_id=rec_id,
                                                   skills=data.get("skills"), skill_digest=data.get("skill_digest"))
                    names = {role: name.strip() for role, name in names.items() if name.strip()}
                    if names:
                        task["agent_names"] = names
                        store.save(task, "agent_names_assigned", {"names": names})
                        task = store.get(task_id)
                    return self.response({"task": task}, 201)
                if self.path == "/api/queue":
                    task_id = data.get("task_id")
                    if not isinstance(task_id, str):
                        raise WorkflowError("task_id가 필요합니다.")
                    task = store.get(task_id)
                    action = data.get("action", "pipeline")
                    if action == "release" and not task.get("release"):
                        raise WorkflowError("릴리스 대상을 먼저 설정하세요.")
                    return self.response({"job": enqueue(store, task_id, action, data.get("timeout"), data.get("repairs"), data.get("recoveries"))})
                if self.path == "/api/cancel":
                    if not isinstance(data.get("job_id"), str):
                        raise WorkflowError("job_id가 필요합니다.")
                    return self.response({"job": cancel(store, data["job_id"])})
                if self.path in {"/api/stop", "/api/resume"}:
                    if not isinstance(data.get("job_id"), str):
                        raise WorkflowError("job_id가 필요합니다.")
                    operation = stop_job if self.path == "/api/stop" else resume_job
                    return self.response({"job": operation(store, data["job_id"])})
                if self.path == "/api/release-clear":
                    from .release import clear_configuration
                    task_id = data.get("task_id")
                    if not isinstance(task_id, str):
                        raise WorkflowError("task_id가 필요합니다.")
                    return self.response({"task": clear_configuration(store, task_id)})
                return self.response({"error": "경로 없음"}, 404)
            except (WorkflowError, ValueError) as exc:
                self.response({"error": str(exc)}, 400)
            except OSError as exc:
                self.response({"error": str(exc)}, 500)
            finally:
                if store:
                    store.close()
    return Handler


def serve(home, port=8765, *, read_only=False, observer=False):
    home = Path(home).resolve()
    read_only = read_only or observer
    if read_only and not observer:
        Store(home, read_only=True).close()
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (home / "server.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise WorkflowError("대시보드 서버가 이미 실행 중입니다.") from exc
        stop = threading.Event()
        token = secrets.token_urlsafe(32)
        http = ThreadingHTTPServer(("127.0.0.1", port), handler(home, token, read_only=read_only, observer=observer))
        http.daemon_threads = True
        http.timeout = 0.25
        worker_errors = []
        def worker_main():
            try:
                run_daemon(home, stop)
            except BaseException as exc:
                worker_errors.append(str(exc))
                stop.set()
        worker = None
        if not read_only:
            worker = threading.Thread(target=worker_main, name="workflow-queue")
            worker.start()
        meta = {"pid": os.getpid(), "process_identity": identity(os.getpid()),
                "started_at": now(), "url": f"http://127.0.0.1:{http.server_port}",
                "read_only": read_only}
        atomic_write(home / "server.json", encode(meta))
        previous = {}
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous[sig] = signal.signal(sig, lambda *_: stop.set())
        print(meta["url"], flush=True)
        try:
            while not stop.is_set():
                http.handle_request()
        finally:
            stop.set()
            if worker is not None:
                worker.join(timeout=10)
            http.server_close()
            (home / "server.json").unlink(missing_ok=True)
            for sig, callback in previous.items():
                signal.signal(sig, callback)
        if worker_errors:
            raise WorkflowError("큐 데몬 종료: " + worker_errors[0])
