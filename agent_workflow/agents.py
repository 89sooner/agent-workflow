"""CLI providers and the review-only identities that require a fresh run receipt."""

PROVIDERS = ("codex", "claude", "opencode")
SESSION_PROVIDERS = {"claude-session": "claude", "codex-session": "codex", "opencode-session": "opencode"}
REVIEWERS = (*PROVIDERS, *SESSION_PROVIDERS)
REVIEW_OPTIONS = (*REVIEWERS, "none")


def provider_for(agent):
    return SESSION_PROVIDERS.get(agent, agent)


def default_reviewer(owner):
    # Use a fresh session with the same provider when the CLI supports it.
    return {"opencode": "opencode-session", "codex": "codex-session"}.get(owner, "codex")
