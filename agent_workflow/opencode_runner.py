"""Local OpenCode CLI protocol. Never connect to an observer or resume its sessions."""
from __future__ import annotations

import json
import os
import re
import subprocess

from .core import WorkflowError


AGENT = "agent-workflow"
MAX_EVENT = 4_000_000


class RunError(ValueError):
    """OpenCode can report a failed request in the event stream even on exit 0."""


def command(executable, model=None):
    # 1.x runs in-process. 2.x otherwise uses a shared service which can have
    # different credentials, permissions and a lifetime beyond the job timeout.
    executable = os.path.abspath(executable)
    try:
        version = subprocess.run([executable, "--version"], stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=10, cwd="/tmp")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorkflowError("OpenCode CLI 버전을 확인하지 못했습니다.") from exc
    match = re.search(r"\b(?:v)?([12])\.\d+\.\d+", version.stdout)
    if version.returncode or not match:
        raise WorkflowError("OpenCode 1.x 또는 2.x CLI 버전을 확인하세요.")
    mode = "--standalone" if match[1] == "2" else "--pure"
    args = [executable, "run", "--format", "json", "--agent", AGENT, "--title", AGENT, mode]
    if model:
        args.extend(["--model", model])
    return args


def environment(role):
    # Keep the operator's providers, login and default model. Never write inline
    # settings (which may contain credentials) into argv, receipts or project files.
    try:
        config = json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT") or "{}")
        if not isinstance(config, dict):
            raise ValueError
    except (ValueError, RecursionError) as exc:
        raise WorkflowError("OPENCODE_CONFIG_CONTENT에는 JSON 객체가 필요합니다.") from exc
    permission = {"*": "deny", "external_directory": "deny", "skill": "deny"}
    if role in ("implement", "review"):
        permission.update(read={"*": "allow", "*.env": "deny", "*.env.*": "deny"},
                          glob="allow", grep="allow")
    if role == "implement":
        # OpenCode gates write, edit and apply_patch under the edit permission.
        # v2 also applies "edit" to worktree removal. Its directory resource
        # is "." for this checkout or an absolute/parent path for another one.
        permission["edit"] = {"*": "allow", ".": "deny", "..": "deny", "../*": "deny",
                              "/*": "deny", ".git": "deny", ".git/*": "deny",
                              "*.env": "deny", "*.env.*": "deny"}
    config.update(share="disabled", permission=permission,
                  agent={AGENT: {"mode": "primary", "permission": permission}})
    return {
        "OPENCODE_CONFIG_CONTENT": json.dumps(config),
        "OPENCODE_PERMISSION": json.dumps(permission),
        "OPENCODE_AUTO_SHARE": "false",
        "OPENCODE_DISABLE_AUTOUPDATE": "true",
        "OPENCODE_DISABLE_PROJECT_CONFIG": "true",
        "OPENCODE_CONFIG_PROJECT_DISABLE": "true",
    }


def with_schema(prompt, schema):
    # --format json selects JSONL events, not a structured model response.
    return (prompt + "\nReturn only one JSON object as your final answer, without Markdown or commentary. "
            "The JSON Schema is:\n" + json.dumps(schema, ensure_ascii=False))


def events(path):
    with path.open("rb") as stream:
        for _ in range(100_000):
            line = stream.readline(MAX_EVENT + 1)
            if not line:
                return
            if len(line) > MAX_EVENT:
                raise ValueError("oversized OpenCode event")
            if not line.strip():
                continue
            item = json.loads(line)
            if not isinstance(item, dict) or not isinstance(item.get("type"), str):
                raise ValueError("invalid OpenCode event")
            yield item
    raise ValueError("too many OpenCode events")


def result(path, *, limit=MAX_EVENT):
    # Only the final, completed assistant step can supply a verdict. Tool output,
    # reasoning, earlier steps and a JSON-looking prefix before an error cannot.
    chunks = []
    size = 0
    finished = False
    step = False
    session = None
    for event in events(path):
        kind = event["type"]
        if kind == "error":
            raise RunError
        sid = event.get("sessionID")
        if sid is not None:
            if not isinstance(sid, str) or not sid or len(sid) > 128 or not sid.isprintable():
                raise ValueError("invalid OpenCode session")
            session = session or sid
            if session != sid:
                raise ValueError("mixed OpenCode sessions")
        if kind == "step_start":
            chunks = []
            size = 0
            finished = False
            step = True
        elif kind == "text":
            part = event.get("part")
            if not step or not isinstance(part, dict) or not isinstance(part.get("text"), str):
                raise ValueError("invalid OpenCode text")
            size += len(part["text"].encode())
            if size > limit:
                raise ValueError("oversized OpenCode result")
            chunks.append(part["text"])
        elif kind == "step_finish":
            part = event.get("part")
            if not step or not isinstance(part, dict):
                raise ValueError("invalid OpenCode step")
            step = False
            finished = part.get("reason") == "stop"
            if not finished:
                chunks = []
        elif kind == "tool_use":
            chunks = []
            finished = False
    if not finished or not chunks:
        raise ValueError("missing completed OpenCode answer")
    text = "".join(chunks).strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*)\n```", text, re.DOTALL)
    return json.loads(fenced[1] if fenced else text)
