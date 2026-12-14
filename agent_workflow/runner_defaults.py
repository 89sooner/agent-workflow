"""Per-ledger runner preferences. Only new tasks use changed defaults."""
from __future__ import annotations

from contextlib import closing
import copy

from .agents import PROVIDERS, default_reviewer, provider_for
from .core import Store, WorkflowError, create_task


def current(store):
    row = None
    if store and store.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='runner_defaults'"
    ).fetchone():
        row = store.db.execute("SELECT owner, model FROM runner_defaults WHERE id=1").fetchone()
    owner, model = row if row else ("claude", None)
    return {"configured": bool(row), "owner": owner, "reviewer": default_reviewer(owner), "model": model}


def roles(defaults, owner=None, reviewer=None):
    owner = defaults["owner"] if owner is None else owner
    reviewer = default_reviewer(owner) if reviewer is None else reviewer
    if owner == reviewer:
        raise WorkflowError("구현 담당과 다른 검토자를 지정하세요.")
    return owner, reviewer


def models(defaults, owner, reviewer, overrides):
    result = dict(overrides)
    for role, agent in (("implement", owner), ("review", reviewer)):
        if defaults["model"] and provider_for(agent) == defaults["owner"]:
            result.setdefault(role, defaults["model"])
    return result


def reroute(store, execution, previous, owner, reviewer):
    """Do not pass another CLI's model ID or fallback to a new provider."""
    policy = copy.deepcopy(execution)
    defaults = current(store)
    for role, field, agent in (("implement", "owner", owner), ("review", "reviewer", reviewer)):
        if provider_for(previous[field]) == provider_for(agent):
            continue
        for key in ("models", "fallback_models"):
            policy.get(key, {}).pop(role, None)
        if defaults["model"] and provider_for(agent) == defaults["owner"]:
            policy.setdefault("models", {})[role] = defaults["model"]
    return policy


def profile_roles(record, owner, reviewer):
    cfg = record["config"]
    # Existing records have no provenance, so both saved roles are authoritative.
    if reviewer is None and (owner is None or "reviewer" in record.get("runner_overrides", ["reviewer"])):
        reviewer = cfg["reviewer"]
    return roles(cfg, owner, reviewer)


def create_unprofiled(store, task_id, project, goal, criteria, refs, checks, owner, reviewer, scope,
                      *, use_connection=False):
    defaults = current(store)
    if use_connection and defaults["configured"]:
        from .connections import registered_runner_profile
        record = registered_runner_profile(store, project)
        if record:
            cfg = record["config"]
            owner, reviewer = profile_roles(record, owner, reviewer)
            execution = reroute(store, cfg["execution"], cfg, owner, reviewer)
            # A direct create never opts into setup commands or other profile actions.
            options = {k: execution[k] for k in ("models", "fallback_models") if execution.get(k)}
            return create_task(store, task_id, project, goal, criteria, refs, checks, owner, reviewer, scope,
                               {"execution": {"recoveries": 1, **options}})
    owner, reviewer = roles(defaults, owner, reviewer)
    selected = models(defaults, owner, reviewer, {})
    metadata = {"execution": {"recoveries": 1, "models": selected}} if selected else None
    return create_task(store, task_id, project, goal, criteria, refs, checks, owner, reviewer, scope, metadata)


def _legacy_candidate(record):
    # Old versions expanded omitted fields before saving. Even an exact match
    # can be intentional, so never infer consent from the stored values.
    cfg = record["config"]
    execution = cfg.get("execution", {})
    return ("runner_overrides" not in record and cfg.get("owner") == "claude" and cfg.get("reviewer") == "codex"
            and not execution.get("models") and not execution.get("fallback_models"))


def describe(store, records):
    return {"state_home": str(store.home), **current(store),
            "legacy_candidates": [r["name"] for r in records if _legacy_candidate(r)]}


def show(home):
    from .connections import state_home
    from .profiles import list_profiles
    path = state_home(home)
    if not (path / "state.sqlite3").is_file():
        return {"state_home": str(path), **current(None), "legacy_candidates": []}
    with closing(Store(path, read_only=True)) as store:
        store.db.execute("BEGIN")
        return describe(store, list_profiles(store))


def update(store, owner=None, *, model=None, adopt_legacy=False, keep_profiles=()):
    """Keep the effective configs and their recommendation digests in one transaction."""
    from . import profiles
    if owner is not None and owner not in PROVIDERS:
        raise WorkflowError("지원하지 않는 기본 실행기입니다.")
    if model is not None:
        profiles.execution_config({"models": {"implement": model}})
        if owner == "opencode" and ("/" not in model or "" in model.split("/")):
            raise WorkflowError("OpenCode 모델은 provider/model 형식으로 지정하세요.")
    changed = []
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        store.db.execute("""CREATE TABLE IF NOT EXISTS runner_defaults(
            id INTEGER PRIMARY KEY CHECK(id=1), owner TEXT NOT NULL, model TEXT)""")
        if owner is None:
            store.db.execute("DELETE FROM runner_defaults")
        else:
            store.db.execute("INSERT OR REPLACE INTO runner_defaults VALUES(1,?,?)", (owner, model))
        defaults = current(store)
        records = profiles.list_profiles(store)
        candidates = [r["name"] for r in records if _legacy_candidate(r)]
        if isinstance(adopt_legacy, list) and adopt_legacy != candidates:
            raise WorkflowError("전환할 구버전 프로필 목록이 달라졌습니다. 다시 확인하세요.")
        if keep_profiles and (not adopt_legacy or any(name not in candidates for name in keep_profiles)):
            raise WorkflowError("일괄 전환에서 제외할 프로필은 구버전 전환 후보 중에서 지정하세요.")
        for record in records:
            legacy = "runner_overrides" not in record
            if legacy:
                if not adopt_legacy or record["name"] in keep_profiles or not _legacy_candidate(record):
                    continue
                record["runner_overrides"] = []
            cfg = record["config"]
            pinned = record["runner_overrides"]
            try:
                cfg["owner"], cfg["reviewer"] = roles(
                    defaults, cfg["owner"] if "owner" in pinned else None,
                    cfg["reviewer"] if "reviewer" in pinned else None)
            except WorkflowError as exc:
                raise WorkflowError(f"프로필 {record['name']}의 리뷰 실행기와 충돌합니다. {exc}") from exc
            execution = cfg.setdefault("execution", {})
            explicit = {k: v for k, v in execution.get("models", {}).items() if f"models.{k}" in pinned}
            execution["models"] = models(defaults, cfg["owner"], cfg["reviewer"], explicit)
            if legacy or profiles.config_digest(cfg) != record["digest"]:
                profiles.write_record(store, record["name"], cfg, pinned)
                changed.append(record["name"])
        result = describe(store, records)
    return {**result, "updated_profiles": changed}
