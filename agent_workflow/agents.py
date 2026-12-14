"""CLI providers and the review-only identities that require a fresh run receipt."""

PROVIDERS = ("codex", "claude", "opencode")
SESSION_PROVIDERS = {"codex-session": "codex", "opencode-session": "opencode"}
REVIEWERS = (*PROVIDERS, *SESSION_PROVIDERS)
REVIEW_OPTIONS = (*REVIEWERS, "none")


def provider_for(agent):
    return SESSION_PROVIDERS.get(agent, agent)


def default_reviewer(owner):
    # An OpenCode-only setup must not send the project to another CLI by default.
    return "opencode-session" if owner == "opencode" else "codex"
