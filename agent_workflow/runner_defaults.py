"""Per-ledger runner preferences. Only new tasks use changed defaults."""
from __future__ import annotations

from contextlib import closing
import copy
import json

from .agents import PROVIDERS, default_reviewer, provider_for
from .core import Store, WorkflowError, create_task


def current(store):
    row = None
    if store and store.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='runner_defaults'"
    ).fetchone():
        row = store.db.execute("SELECT owner, model FROM runner_defaults WHERE id=1").fetchone()
    owner, model = row if row else ("claude", None)
    options = {"review_model": None, "fallback_model": None, "allowed_models": []}
    if row and store.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runner_options'").fetchone():
        saved = store.db.execute("SELECT data FROM runner_options WHERE id=1").fetchone()
        if saved:
            options.update(json.loads(saved[0]))
    return {"configured": bool(row), "owner": owner, "reviewer": default_reviewer(owner), "model": model, **options}


def check_model(defaults, agent, model):
    allowed = defaults.get("allowed_models")
    if allowed and (provider_for(agent) != "opencode" or model not in allowed):
        raise WorkflowError("이 원장에서는 허용한 OpenCode 모델만 쓸 수 있어요. runner show에서 모델 ID를 확인해 주세요.")


def checked_id(model):
    from .profiles import execution_config
    execution_config({"models": {"implement": model}})
    if "/" not in model or "" in model.split("/"):
        raise WorkflowError("OpenCode 모델은 provider/model 형식으로 지정하세요.")
    return model


def auxiliary_model(defaults, config, role):
    key = "owner" if role == "implement" else "reviewer"
    if provider_for(config[key]) == "opencode":
        selected = config.get("execution", {}).get("models", {}).get(role)
        if selected:
            return selected
    if defaults["owner"] == "opencode":
        return _default(defaults, role)
    return None


def check_call(home, provider, model):
    # Long-running experiments or two-provider recommendations may span a policy change.
    with closing(Store(home, read_only=True)) as reader:
        check_model(current(reader), provider, model)


def next_models(task):
    models = task.get("execution", {}).get("models", {})
    routes = task.get("model_routes") or {}
    return {role: routes.get(role) or models.get(role) for role in ("implement", "review")
            if role != "review" or task.get("reviewer") != "none"}


def check_task(store, task):
    defaults = current(store)
    if not defaults["allowed_models"]:
        return
    if task["reviewer"] == "none":
        raise WorkflowError("이 원장에서는 독립 리뷰가 필요해요. 검토자를 지정해 주세요.")
    execution = task.get("execution", {})
    for role, key in (("implement", "owner"), ("review", "reviewer")):
        check_model(defaults, task[key], execution.get("models", {}).get(role))
        check_model(defaults, task[key], next_models(task)[role])
        for model in execution.get("fallback_models", {}).get(role, []):
            check_model(defaults, task[key], model)


def unrestrict(store):
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        old = current(store)
        if old["allowed_models"]:
            store.db.execute("UPDATE runner_options SET data=? WHERE id=1", (json.dumps({
                "fallback_model": old["fallback_model"], "review_model": old["review_model"], "allowed_models": []}),))
    return current(store)


def _default(defaults, role):
    return (defaults.get("review_model") if role == "review" else None) or defaults["model"]


def fallbacks(defaults, owner, reviewer, overrides, selected):
    result = copy.deepcopy(overrides)
    fallback = defaults.get("fallback_model")
    for role, agent in (("implement", owner), ("review", reviewer)):
        if fallback and provider_for(agent) == defaults["owner"] and fallback != selected.get(role):
            result.setdefault(role, [fallback])
    return result


def roles(defaults, owner=None, reviewer=None):
    owner = defaults["owner"] if owner is None else owner
    reviewer = default_reviewer(owner) if reviewer is None else reviewer
    if owner == reviewer:
        raise WorkflowError("구현 담당과 다른 검토자를 지정하세요.")
    return owner, reviewer


def models(defaults, owner, reviewer, overrides):
    result = dict(overrides)
    for role, agent in (("implement", owner), ("review", reviewer)):
        if _default(defaults, role) and provider_for(agent) == defaults["owner"]:
            result.setdefault(role, _default(defaults, role))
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
        if _default(defaults, role) and provider_for(agent) == defaults["owner"]:
            policy.setdefault("models", {})[role] = _default(defaults, role)
            alternate = defaults.get("fallback_model")
            if alternate and alternate != policy["models"][role]:
                policy.setdefault("fallback_models", {})[role] = [alternate]
    return policy


def profile_roles(record, owner, reviewer):
    cfg = record["config"]
    # Existing records have no provenance, so both saved roles are authoritative.
    if reviewer is None and (owner is None or "reviewer" in record.get("runner_overrides", ["reviewer"])):
        reviewer = cfg["reviewer"]
    return roles(cfg, owner, reviewer)


def create_unprofiled(store, task_id, project, goal, criteria, refs, checks, owner, reviewer, scope,
                      *, use_connection=False, skills=None):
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
                               {"execution": {"recoveries": 1, **options}}, skills=skills)
    owner, reviewer = roles(defaults, owner, reviewer)
    selected = models(defaults, owner, reviewer, {})
    alternatives = fallbacks(defaults, owner, reviewer, {}, selected)
    metadata = {"execution": {"recoveries": 1, "models": selected, "fallback_models": alternatives}} if selected else None
    return create_task(store, task_id, project, goal, criteria, refs, checks, owner, reviewer, scope, metadata, skills=skills)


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


def update(store, owner=None, *, model=None, review_model=None, fallback_model=None, restrict=False,
           adopt_legacy=False, keep_profiles=()):
    """Keep the effective configs and their recommendation digests in one transaction."""
    from . import profiles
    if owner is not None and owner not in PROVIDERS:
        raise WorkflowError("지원하지 않는 기본 실행기입니다.")
    if (restrict or fallback_model is not None or review_model is not None) and (owner != "opencode" or not model):
        raise WorkflowError("리뷰·대체 모델과 사용 제한을 설정하려면 OpenCode 기본 모델을 먼저 지정해 주세요.")
    requested = [item for item in (model, review_model, fallback_model) if item is not None]
    for item in requested:
        if owner == "opencode":
            checked_id(item)
        else:
            profiles.execution_config({"models": {"implement": item}})
    if fallback_model and fallback_model == model:
        raise WorkflowError("대체 모델은 기본 모델과 다른 ID를 선택해 주세요.")
    changed = []
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        previous = current(store)
        allowed = list(dict.fromkeys(requested)) if restrict else previous["allowed_models"]
        if allowed and (owner != "opencode" or not model or any(item not in allowed for item in requested)):
            raise WorkflowError("허용 모델 목록을 확인해 주세요. 제한 변경은 CLI에서만 할 수 있어요.")
        store.db.execute("CREATE TABLE IF NOT EXISTS runner_options(id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)")
        options = {"review_model": review_model, "fallback_model": fallback_model, "allowed_models": allowed}
        store.db.execute("INSERT OR REPLACE INTO runner_options VALUES(1,?)", (json.dumps(options),))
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
            pinned_before = list(pinned)
            try:
                cfg["owner"], cfg["reviewer"] = roles(
                    defaults, cfg["owner"] if "owner" in pinned else None,
                    cfg["reviewer"] if "reviewer" in pinned else None)
            except WorkflowError as exc:
                raise WorkflowError(f"프로필 {record['name']}의 리뷰 실행기와 충돌합니다. {exc}") from exc
            execution = cfg.setdefault("execution", {})
            explicit = {k: v for k, v in execution.get("models", {}).items() if f"models.{k}" in pinned}
            execution["models"] = models(defaults, cfg["owner"], cfg["reviewer"], explicit)
            # Profiles saved before inherited fallbacks existed always owned those values.
            for role in execution.get("fallback_models", {}):
                marker = "fallback_models." + role
                if marker not in pinned and not previous["fallback_model"]:
                    pinned.append(marker)
            explicit_fallbacks = {k: v for k, v in execution.get("fallback_models", {}).items()
                                  if f"fallback_models.{k}" in pinned}
            execution["fallback_models"] = fallbacks(defaults, cfg["owner"], cfg["reviewer"], explicit_fallbacks,
                                                      execution["models"])
            if legacy or pinned != pinned_before or profiles.config_digest(cfg) != record["digest"]:
                profiles.write_record(store, record["name"], cfg, pinned)
                changed.append(record["name"])
        result = describe(store, records)
    return {**result, "updated_profiles": changed}
