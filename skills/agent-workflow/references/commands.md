# CLI reference for agents

## Identify the ledger before registration

```bash
agent-workflow pickup --compact
agent-workflow pickup --compact --goal '사용자가 확인할 결과'
agent-workflow --home LEDGER resume-view TASK_ID
```

Use the first lookup for a general continuation. Use the second for an exact goal.
Read `guidance` and inspect the matching task. Never interpret a lookup as an execution request.
See the [pickup decision table](https://github.com/89sooner/agent-workflow/blob/main/docs/USER_GUIDE.ko.md#pickup).

## Prepare or compare a managed task

```bash
agent-workflow pickup --compact --prepare-only
agent-workflow --home LEDGER resume-view TASK_ID --prepare-only
agent-workflow --home LEDGER resume-view TASK_ID --worklog /path/to/worklog.md
```

Preparation keeps the returned lookup read-only. Stop after summarizing the evidence.
Combine both flags on `resume-view` to compare a worklog during preparation.
Read `worklog_comparison.status`, `different_fields` and the current packet.
`ledger_next_action` is the deferred action when preparation or a discrepancy takes priority.
`handoff TASK_ID` writes a local draft. `finalize TASK_ID` also exports it when
`exports.directory` is configured. Neither command belongs in preparation.

For a requested measurement, start with `pickup --measure`. At the first correct
action, record confirmed feedback with e.g. `resume-time finish --first-action incorrect --reexplanations 1`
if the initial choice needed correction. Omit the rating when unknown.

## Register a new task

Omit the ID to generate one for `create`, `goal create`, or `katakuri-goal create`.
Use an explicit ID when one exists in the work package.
Save the returned `resume` command and `dashboard_path`.
Use the project, criteria, and checks from the request.

```bash
agent-workflow create WP-074 --project /path/to/project \
  --goal '사용자가 확인할 결과' \
  --criterion '필수 동작과 검증 범위' \
  --ref docs/40_delivery/work_packages.md \
  --check 'python3 -m unittest discover -s tests' \
  --owner claude --reviewer codex
```

`--check` and `--criterion` can repeat. Checks run as argv with no shell; use a
repository script for pipelines or environment setup. Check commands execute
with the caller's privileges, so only register commands within the user's scope.
There must be at least one meaningful passing check to finish. A task can be
registered before its checks are known and receive them using `check-add`.

```bash
agent-workflow show WP-074
agent-workflow brief WP-074
agent-workflow checkpoint WP-074 --summary '실제 변경과 확인 결과' --next '다음 행동'
agent-workflow check WP-074 --timeout 300
agent-workflow brief WP-074 --role review
agent-workflow review-import WP-074 --file /tmp/review.json --reviewer codex --fingerprint SHA256
agent-workflow finish WP-074
agent-workflow handoff WP-074
```

Review JSON:

```json
{
  "outcome": "pass",
  "summary": "독립 검토자가 실제로 확인한 범위",
  "next_action": "등록된 검사 결과 확인 후 마감",
  "findings": []
}
```

Use `changes_requested` with blocking findings or `blocked` when the review is
incomplete. Never import this example as actual review evidence.

```bash
agent-workflow run WP-074 --dry-run
agent-workflow run WP-074 --timeout 900 --repairs 1
agent-workflow assign WP-074 --owner codex --reviewer claude
```

`run` is a foreground, finite process. `daemon start` plus `queue ID` runs it in
the background and exposes the local dashboard. A WSL shutdown ends the daemon;
start it again to process retained queued work. Interrupted jobs are not retried.
Both agents need their own working login and quota. Each process has a timeout;
task execution settings add invocation and cumulative-command-time limits. These
are not a guaranteed provider billing cap. Task refs are file paths, not whole files
automatically uploaded in the prompt; the selected agent may read them as needed.

State: `${AGENT_WORKFLOW_HOME:-~/.local/state/agent-workflow}`. Keep it outside
the target project. Logs can contain source code or command output. They are
local private files; do not publish them without reviewing their contents.

Full export is not performed. Semantic resume uses the latest checkpoint and
current source, not a native Codex/Claude session ID. Existing native sessions
are not silently resumed or killed.

## Explicit skill requests

```bash
agent-workflow patterns --source HISTORY.jsonl --since 2026-10-01 --until 2026-10-31
```

Repeat `--source` to limit the scan to specific Codex or Claude histories.
Dates include both endpoints in UTC. For each provider, read `skills` by name.
Use `calls` for distinct requesting inputs, `sessions` for distinct sessions,
`dollar_calls` and `slash_calls` for notation, and `monthly_calls` and
`monthly_sessions` for trends. A session crossing a month boundary counts
once overall and once in each month with a request.

`skill_pairs_sessions` counts sessions requesting both skills in any order.
The fixed allowlist covers 25 public names. Leading `/name` commands and
leading `$name` requests, including `Use $name`, are counted. Treat the totals
as explicit requests. Execution, success and automatic selection are unobserved.
The legacy `commands` and `command_pairs_sessions` have a separate scope.

## Release and queue

After the user has selected the actual target:

```bash
agent-workflow release-config WP-074 --repo OWNER/REPO --remote origin \
  --base main --branch workflow/wp-074 --path src --path tests \
  --deploy 'python3 scripts/deploy.py' --health 'python3 scripts/health.py'
agent-workflow pipeline WP-074 --dry-run
agent-workflow daemon start --port 8776
agent-workflow queue WP-074
agent-workflow jobs
agent-workflow daemon status
```

Release commands are argv, never implicit shell strings. The scripts execute from
the exact merged checkout with WORKFLOW_REVISION and WORKFLOW_TASK_ID. Deployment
is not proven by a command's text report: health must confirm the expected version.
Without release-config, a pipeline stops after local completion. Use `release ID`
to continue a configured release without rerunning implementation. Set --allow-no-ci
only for a repository intentionally lacking CI; normal CI failure blocks merge.
`--mode local` supports a local bare Git remote for test releases, not a GitHub PR.
Git identity must already be configured in the project for automatic commit/merge.

## Check recommendations

```bash
report_dir=$(mktemp -d)
agent-workflow recommend-checks PROJECT --criterion '화면에서 변경한 값을 표시한다' --preview
agent-workflow recommend-checks PROJECT --criterion '화면에서 변경한 값을 표시한다' --provider codex --reviewer claude > "$report_dir/check-report.json"
agent-workflow evaluate-checks "$report_dir/check-report.json" --expected-group dashboard
```

Use a private output path outside the working tree. `--reviewer none` requests one model.
Use `--record` to save complete, group-only receipts. Link the returned ID with `create --recommendation ID`.
For an existing profile connection use `start --recommendation ID`. The task ledger revalidates the bounded input.
Record actual human labels with `recommendation feedback TASK --expected-group GROUP` or `--expected-none`.
Read `recommendation report --profile PROJECT` to compare measured outcomes and check times.
Auto routing uses prior comparable labels when the cohort is large enough. Inspect `routing_decision` for the decision.
An incomplete second pass returns exit 3. See the [cases](https://github.com/89sooner/agent-workflow/blob/main/docs/USE_CASES.ko.md) for evaluation and selection.

## Project profiles and v0.3 operations

See [the current usage guide](https://github.com/89sooner/agent-workflow/blob/main/docs/AUTOMATION_V0.3.ko.md) for the JSON schema,
managed document blocks, service/browser fixtures, export boundaries, and model policies.

```bash
agent-workflow profile save PROJECT --file workflow.profile.json
agent-workflow profile checks PROJECT
# For profiles with a named check group:
agent-workflow profile checks PROJECT --check-group dashboard
agent-workflow create UI-WP --profile PROJECT --check-group dashboard --goal '화면 수정' --criterion '브라우저 검사 통과'
agent-workflow release-status UI-WP
agent-workflow create TASK_ID --profile PROJECT --goal '실제 목표' --criterion '실제 완료 조건'
agent-workflow prepare TASK_ID
agent-workflow run TASK_ID --recoveries 1
agent-workflow execution-config TASK_ID --file execution.json
agent-workflow stop JOB_ID
agent-workflow resume JOB_ID
agent-workflow finalize TASK_ID
agent-workflow cleanup TASK_ID
agent-workflow notifications
agent-workflow service-install --port 8776
```

`service-install` only prepares files without `--enable`. With enable, systemd is
used when available; otherwise a managed Bash login block starts the daemon.
This does not configure Windows login or WSL boot itself.

```bash
agent-workflow depends TASK_B --on TASK_A --require merged
agent-workflow batch create APPROVED_SET --task TASK_A --task TASK_B --max-jobs 2 --max-seconds 3600
agent-workflow batch start APPROVED_SET
agent-workflow batch show APPROVED_SET
agent-workflow batch pause APPROVED_SET
agent-workflow release-clear TASK_ID
```

Batch pause stops future scheduling; already queued/running jobs use stop separately.
Batch limits persist across restarts. A release can only be cleared before it starts.
GitHub Enterprise requires an explicit matching `release-config --hostname HOST`.

## Optional local skills (0.6+)

```bash
agent-workflow skills list
agent-workflow skills doctor
agent-workflow skills suggest --profile PROFILE --goal 'GOAL' --criterion 'ACCEPTANCE'
agent-workflow start 'GOAL' --criterion 'ACCEPTANCE' --skill NAME
agent-workflow skills add TASK_ID NAME
agent-workflow skills scan
agent-workflow skills stats
```

Use the target ledger. Selection accepts repeated `--skill` or `--no-skills`.
The user controls registration, allowlists, version approval and expected feedback.
A changed selection invalidates old verification and approval.
