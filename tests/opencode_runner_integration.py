"""Exercise the installed OpenCode CLI with a local, scripted OpenAI-compatible endpoint."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_workflow import check_advisor_models, profiles, runner_defaults
from agent_workflow.core import Store, git
from agent_workflow.runner import execute
from agent_workflow.workspaces import create_from_profile


class LocalModel(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert "UNSELECTED-NATIVE-MARKER" not in json.dumps(request)
        tools = {t["function"]["name"]: t["function"] for t in request.get("tools", [])}
        self.server.requests.append((request["model"], set(tools), request["messages"]))
        # Exercise a real tool round trip, including v1/v2's different write schemas.
        if len(self.server.requests) == 1:
            field = "filePath" if "filePath" in tools["write"]["parameters"]["properties"] else "path"
            args = {field: str(self.server.target), "content": "42\n"}
            delta = {"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                     "function": {"name": "write", "arguments": json.dumps(args)}}]}
            finish = "tool_calls"
        else:
            answer = {"outcome": "pass" if request["model"] == "review" else "ready",
                      "summary": "Checked answer.txt", "next_action": "verify", "findings": []}
            if request["model"] == "advisor":
                answer = {"groups": ["unit"], "reason": "unit tests"}
            delta, finish = {"content": json.dumps(answer)}, "stop"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for content, reason in [({"role": "assistant", **delta}, None), ({}, finish)]:
            data = {"id": "chatcmpl-local", "object": "chat.completion.chunk", "created": 1700000000,
                    "model": request["model"], "choices": [{"index": 0, "delta": content, "finish_reason": reason}],
                    "usage": {"prompt_tokens": 101, "completion_tokens": 17, "total_tokens": 118,
                              "prompt_tokens_details": {"cached_tokens": 33}}}
            self.wfile.write(b"data: " + json.dumps(data).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


def exercise(server, root):
    server.requests = []
    models = {m: {"name": m, "cost": {"input": 1, "output": 2}} for m in ("implement", "review", "advisor")}
    os.environ["OPENCODE_CONFIG_CONTENT"] = json.dumps({
        "provider": {"local": {"npm": "@ai-sdk/openai-compatible", "name": "Local",
                               "options": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "fixture"},
                               "models": models}},
        "model": "local/advisor", "small_model": "local/advisor",
    })
    project = root / "source"
    project.mkdir()
    git(project, "init", "-q")
    (project / "check.py").write_text("from pathlib import Path\nassert Path('answer.txt').read_text() == '42\\n'\n")
    hidden = project / ".agents/skills/hidden-demo"
    hidden.mkdir(parents=True)
    (hidden / "SKILL.md").write_text("---\nname: hidden-demo\ndescription: UNSELECTED-NATIVE-MARKER\n---\nDo nothing.")
    git(project, "add", ".")
    git(project, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")
    with closing(Store(root / "ledger")) as store:
        profiles.save(store, "local", {
            "project": str(project), "allowed_paths": ["answer.txt"],
            "checks": [[sys.executable, "check.py"]],
            "execution": {"models": {"review": "local/review"}},
        })
        runner_defaults.update(store, "opencode", model="local/implement", review_model="local/review",
                               fallback_model="local/advisor", restrict=True)
        from agent_workflow import cli
        skill = root / "catalog" / "local-demo"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: local-demo\n---\nCheck the ANSWER-SKILL marker.")
        cli.dispatch(cli.parser().parse_args(["--home", str(store.home), "skills", "register", str(skill.parent)]))
        task = create_from_profile(store, "OC", "local", "Write answer.txt", ["Contains 42"], skills=["local-demo"])
        server.target = Path(task["project"]) / "answer.txt"
        outcome = execute(store, task["id"], timeout=45, repairs=0, recoveries=0)
        assert outcome["status"] == "completed" and outcome["verification"]["passed"]
        assert not (project / "answer.txt").exists()
        assert outcome["review"]["independent_run"] != outcome["implementation_run_directory"]
        observations = outcome["usage"]["observations"]
        assert [r["agent"] for r in observations] == ["opencode", "opencode-session"]
        assert len({r["native_session_id"] for r in observations if r["native_session_id"]}) == 2
        assert [r["tokens"]["total_tokens"] for r in observations] == [236, 118]
        assert outcome["usage"]["reported_cost_usd"] > 0
    assert check_advisor_models.ask("opencode", "Choose tests", 45)["groups"] == ["unit"]
    assert [model for model, _, _ in server.requests] == ["implement", "implement", "review", "advisor"]
    for model, tools, messages in server.requests:
        assert "bash" not in tools and "task" not in tools
        assert ("ANSWER-SKILL" in json.dumps(messages)) == (model != "advisor")
        if model == "implement":
            assert {"write", "edit"} <= tools
        else:
            assert not tools.intersection({"write", "edit", "apply_patch", "opencode_worktree_remove"})
        assert ("read" in tools) == (model != "advisor")
        if model == "review":
            assert "Changes since registration" in json.dumps(messages)
            assert "+42" in json.dumps(messages)
        assert "JSON Schema" in json.dumps(messages)
    print("OpenCode runner verified: isolated write, checks, independent review, usage, advisor")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), LocalModel) as model:
        thread = threading.Thread(target=model.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(model, Path(tmp))
        finally:
            model.shutdown()
            thread.join()
