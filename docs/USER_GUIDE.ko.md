# Agent Workflow 사용·운영 매뉴얼

[문서 찾기](README.md) · [실전 사용 사례](USE_CASES.ko.md) · [CLI 명령 찾기](#commands)

작업하던 Git 폴더에서 `agent-workflow pickup`을 실행하면 마지막 메모와 다음 행동을 확인할 수 있다. 아래에서 오늘 필요한 절차로 이동한다.

| 하려는 일 | 시작할 곳 |
|---|---|
| 처음 설치하고 로컬 데모 확인 | [설치와 첫 확인](#setup) |
| Katakuri에 최종 목표를 맡기거나 같은 목표 재개 | [목표 등록](KATAKURI_GOAL.ko.md#web) · [근거 제출과 예산 조정](KATAKURI_GOAL.ko.md#resume) |
| 작업 ID 없이 이어서 진행할 항목 찾기 | [작업 찾기와 자동 ID](#pickup) |
| 오늘 작업을 닫고 다른 에이전트로 이어가기 | [등록 없는 세션](#sessions) |
| 모델 제한, 대체 모델, 실행 점검, 한국어 보고 | [사내 OpenCode 시작하기](OFFICE.ko.md) |
| 회사 전체 프로젝트의 기본 실행기 지정 | [전역 기본 실행기와 프로젝트별 예외](#runner-defaults) |
| OpenCode로 구현과 리뷰 실행 | [OpenCode 실행기](#opencode-runner) |
| 어떤 검사를 붙일지 결정하고 작업 등록 | [프로필과 추천](#profiles) |
| 대화형으로 진행하거나 두 에이전트에게 맡기기 | [구현·검사·리뷰](#execution) |
| 여러 작업을 순서대로 처리하거나 중단한 실행 복구 | [큐·보류·배치](#queue) |
| 프로젝트·세션을 한 화면에서 보기 | [관제실과 연결](#observe) |
| 로컬 완료와 배포 확인을 구별하고 재개 | [릴리스](#release) |
| 오류·누락된 기록을 진단하거나 새 설치로 이전 | [운영·복구](#ops) |
| 기억나는 명령 이름으로 동작 찾기 | [CLI 찾아보기](#commands) |

<a id="setup"></a>

## 1. 설치와 첫 확인

Linux 또는 WSL의 Python 3.11 이상과 Git이 필요하다. Python 코어는 표준 라이브러리를 사용한다. 일반 관리 화면과 관제실의 빌드 자산은 패키지에 들어 있다. 모델을 호출할 때는 선택한 Codex·Claude·OpenCode CLI와 로그인, 사용 가능량이 필요하다. GitHub 릴리스에는 해당 원격의 Git 접근과 인증된 `gh`가 필요하다. 브라우저 수용 검사에는 Node.js, Playwright, Chromium을 준비한다.

소스에서 설치할 때는 **agent-workflow 저장소 루트**에서 실행한다.

```bash
python3 install.py
export PATH="$HOME/.local/bin:$PATH"
agent-workflow --version
agent-workflow doctor
agent-workflow --help
```

설치기는 `~/.local/bin/agent-workflow`를 소스의 실행 파일에 연결한다. 이미 존재하는 `.codex`, `.claude`, `.claude-soonho`, `.claude-alex`, `.config/opencode` 폴더에는 공용 스킬을 연결한다. 같은 이름의 다른 대상과 충돌하면 경로를 출력하고 중단한다. 이 방식은 연결한 소스 디렉터리를 계속 사용한다. 별도 Python 환경에서는 빌드한 wheel을 설치하거나 저장소 루트에서 `python3 -m agent_workflow --help`로 CLI를 시험할 수 있다. `doctor`의 `available`은 실행 파일을 찾았다는 의미다. 계정 인증·한도·모델 응답은 실제 호출에서 확인한다.

**처음부터 끝까지 시험하기.** 아래 예시는 새 임시 상태 폴더에 Git 저장소, 로컬 bare 원격, 시범 사이트를 만든다. 모델 로그인이나 GitHub 계정이 없어도 된다. 명령은 같은 셸에서 순서대로 실행한다.

```bash
trial_state=$(mktemp -d)
agent-workflow --home "$trial_state" demo-setup
agent-workflow --home "$trial_state" release-status DEMO-RELEASE
agent-workflow --home "$trial_state" release DEMO-RELEASE
agent-workflow --home "$trial_state" release-status DEMO-RELEASE
```

첫 조회에서 `local_completion=succeeded`, `merge=not_attempted`를 확인한다. 릴리스가 끝나면 `merge=succeeded`, `deployment=applied`, `health=succeeded`를 확인한다. 모든 Git·배포 효과가 해당 시범 폴더에 남는다. 일반 프로젝트는 상태 폴더 **밖에 있는 커밋된 Git 저장소**를 사용한다.

### 경로와 식별자

| 항목 | 의미와 위치 |
|---|---|
| 프로젝트 | 대상 Git 작업 트리. `--project`는 작업 내용을 읽거나 검사할 위치다. 격리 작업은 생성된 worktree 경로를 사용한다. |
| 상태 홈 또는 원장 | `--home PATH` → `AGENT_WORKFLOW_HOME` → `~/.local/state/agent-workflow` 순으로 정한다. 전역 옵션인 `--home`은 하위 명령 **앞**에 둔다. 홈이 다르면 같은 작업 ID도 다른 작업이다. |
| 작업 ID | 목표·완료 조건·검사·리뷰를 묶는 원장의 ID. `create`, `goal create`, `katakuri-goal create`에서 생략하면 자동 생성한다. `start`도 자동 생성한다. |
| 실행 ID | `queue`가 반환하는 `id`. `jobs`에서 찾고 `stop`, `cancel`, `resume`에 전달한다. 작업 하나에 재시도 이력이 여러 개일 수 있다. |
| 추천 ID | `recommend-checks --record`가 완료된 추천에 발급하는 `REC-…` 값. 추천 원장 안에서 작업에 연결한다. |
| 측정 ID | `pickup --measure` 또는 `resume-time start/start-close`가 생성하는 `tm-…` 값. 같은 상태 홈에서 확인·중단한다. |
| 프로젝트 프로필 | 상태 홈에 저장된 신뢰할 수 있는 설정. 저장소의 JSON은 `profile save`로 등록한 뒤 사용한다. |
| 호스트 세션 ID | Claude Code·Codex·OpenCode가 생성한다. 세션 메타데이터 조회와 원래 도구로 복귀할 때 사용한다. |

<a id="sessions"></a>

## 2. 등록 없는 세션과 사용 이력

```bash
agent-workflow close-session --summary '모바일 검색 결과 정렬을 수정하고 관련 테스트를 통과했다.' \
  --next '좁은 화면에서 정렬 버튼의 접근성 이름을 확인한다.'
agent-workflow pickup
```

Git 저장소 또는 하위 디렉터리에서 실행한다. 다른 위치에 있으면 두 명령에 `--project /경로/저장소`를 붙인다. 공용 스킬을 사용하는 세션에서는 “세션 마감하고 다음 작업을 남겨줘”, “지난 작업 이어서 진행해”로 요청할 수 있다.

- **마감**은 작업 트리와 브랜치별로 요약, 다음 행동, 당시 HEAD와 변경 경로를 저장한다. `worklog`는 세션 메모(`현황.md`), `resume`은 재개 메모(`재개용.md`)의 경로다. 같은 상태·문구로 바로 재시도하면 기존 메모를 재사용한다.
- **외부 메모 사본**은 `close-session`에 `--worklog-dir`과 기존 폴더를 지정하면 된다. 대상 파일시스템은 하드 링크를 지원해야 한다. 사용자 편집과 충돌하면 기존 사본을 보존한다. 내보내기 실패 시 오류에 표시된 로컬 메모에서 복구한다.
- **재개**는 마지막 메모의 존재 여부 `found`, 현재 Git 상태, 기존 `agent-context` 인계 색인·요약·할 일 문서, 최근 등록 작업을 보여준다. 메모의 경로 상태 비교는 이름과 Git 상태 코드를 사용한다. 내용 차이는 `git diff`로 읽는다. 이에 비해 등록 작업의 검사 증거는 파일 내용과 참조 문서도 비교한다. [검증 결과 해석](#execution)
- 이 경량 메모에는 직접 입력한 요약과 다음 행동이 들어간다. 호스트의 전체 대화 내보내기나 기존 프로젝트의 인계 패키지가 필요한 경우 해당 도구의 절차도 사용한다.

<a id="pickup"></a>

### 작업 ID 없이 찾기

작업하던 Git 폴더에서 실행한다. 첫 명령은 작업과 프로필을 찾는다. 둘째 명령은 목표 원문이 정확히 일치하는 항목만 찾는다.

```bash
agent-workflow pickup --compact
agent-workflow pickup --compact --goal '모바일에서 검사 결과 보기'
```

`guidance.action`을 먼저 읽는다. 명령이 있으면 `guidance.command`로 해당 원장의 현재 정보를 확인한다.
명령은 조회만 수행한다. 등록·모델 호출·큐 실행은 별도 동작이다.

| 값 | 다음 행동 |
|---|---|
| `inspect_task` | 같은 작업 트리와 브랜치의 미완료 후보가 한 건이다. 요청한 목표가 맞으면 재개 정보를 읽는다. |
| `inspect_worktree` | 원본에서 만든 격리 작업 폴더에 미완료 후보가 있다. 반환한 `project`와 그 작업의 검증 근거를 확인한다. |
| `inspect_execution` | 이미 큐에 있거나 실행 기록이 남아 있다. `queued`는 실행 대기, `running`은 컨트롤러 생존 확인, `unknown`은 생존 미확인이다. 중복 실행 전에 작업 상세와 대기열을 확인한다. |
| `choose_task` | 원장·목표·작업 경로를 대조한다. 최근 시각만으로 대상을 고르지 않는다. |
| `check_ledgers` | `unavailable_ledgers`의 연결 정보를 확인한다. 누락된 원장에 같은 작업이 있을 수 있다. |
| `read_note` | 현재 브랜치의 마지막 인계 메모와 실제 변경을 대조한다. |
| `inspect_history` | 완료 이력을 확인한다. 추가 구현·검증이 필요하면 새 작업으로 등록한다. |
| `no_match` | 목표를 바꾸어 표현했다면 `--goal` 없이 다시 찾는다. 새 작업은 `profiles`와 `registration`에서 저장된 설정을 확인한다. |

`registered_tasks`는 현재 폴더·브랜치에서 미완료 우선으로 최대 5건을 보여준다.
`related_worktrees`는 이 원본에서 만든 별도 작업 폴더를 최대 5건 보여준다.
기본은 미완료만, 목표 원문으로 찾으면 같은 목표의 완료 이력도 포함한다.
각각 `more_registered_tasks`, `more_related_worktrees`가 참이면 다른 기록도 있다.
동일 ID가 여러 원장에 있으면 항상 `ledger`와 ID를 함께 사용한다.

`--compact`는 전체 코드 지문과 검증 근거를 계산하지 않는다. 지문 대조에는 일반 `pickup` 또는
`resume-view ID`를 사용한다. `--classic`은 기존 최신순 형식이다. 측정할 때는 `--compact`를 빼고
`--measure`를 사용한다. 격리 작업의 근거는 그 폴더에서 다시 관측한다.

### 관제실과 다음 세션에서 같은 작업 이어가기

관제실에서 작업을 선택하고 **작업·실행 관리**를 연다. **재개 조회 명령 복사**로 원장과 ID가 포함된 명령을 전달할 수 있다. 현재 목표, 다음 행동, 남은 조건, 유효한 근거,
확인할 사항과 허용 범위가 표시된다. 조건을 누르면 원래 계약으로 이동하고, 근거를 펼치면 같은 원장의 영수증을 읽을 수 있다.

다음 모델 세션은 작업 폴더에서 `agent-workflow pickup`을 실행하고 요청한 목표에 해당하는
`registered_tasks[].resume_packet`을 읽는다. 작업 ID를 알면 아래 명령으로 그 작업만 조회한다.
여러 원장에 같은 ID가 있을 때는 패킷의 `ledger`와 `task_id`를 함께 사용한다.
`task_key`는 이 조합을 재개 정보와 인계 파일, 자동 생성 일지에서 대조할 때 쓰는 값이다.
같은 `WP-001`이라도 원장이 다르면 키가 다르다. 원장을 옮겼거나 키가 다르면 먼저 원본을 확인한다.

```bash
agent-workflow --home /path/to/ledger resume-view TASK-ID
agent-workflow --home /path/to/ledger show TASK-ID
```

기본 `resume-view`는 관제실과 같은 JSON을 반환한다. `valid_evidence[].source`는 `show`의 `task` 안에 있는
원본 위치다. 예를 들어 `/verification/results/0`은 해당 작업의 첫 검사 실행이다. 코드·참조·검사 입력이
달라진 성공 기록은 원장 이력에 남고, 재개 정보에는 다시 확인할 조건이 표시된다. PR·배포 근거에는 확인 당시의
리비전이 표시된다. `brief ID`와 자동 실행기의 모델 입력에도 같은 재개 정보가 들어간다.

`handoff/state.json`과 `handoff/resume.txt`는 생성 시점의 사본이다. 파일을 받은 세션은
`resume-view`를 다시 조회한다. 등록 작업의 현재 다음 행동은 패킷의 `next_action`에 있고,
`close-session`으로 작성한 메모의 `next_action`은 작성 당시 제안이다.

**같은 작업을 여러 곳에 적을 때** 승인한 WP에는 요구사항과 검증 근거의 위치를 남긴다.
진행 상태와 완료 판단은 선택한 원장에서 관리한다. `finalize`가 내보낸 일지는 설정한 시간대의
작업 생성일을 사용하므로 다음 날에도 기존 내보내기 경로를 먼저 확인한다. 자동 생성 파일은
직접 수정하지 않는다. 인계 요청이 있으면 이 작업을 가리키고 결정 이유와 남은 위험을 보탠다.
공유 범위 밖의 경로와 비공개 원장 내용은 생략한다.

### 재개 준비와 작업일지 대조

사용자가 준비만 요청하면 첫 명령으로 후보를 찾고, 목표·원장·작업 트리가 일치할 때 반환된 조회 명령을 쓴다.
이미 원장과 ID를 안다면 두 번째 예시처럼 정식 작업일지 한 파일을 함께 대조할 수 있다.

```bash
agent-workflow pickup --prepare-only
agent-workflow --home /path/to/ledger resume-view WP-001 --prepare-only --worklog /path/to/worklog.md
```

`pickup --prepare-only`는 `--compact`를 포함한다. `--classic`, `--measure`와 함께 쓸 수 없다.
후속 `resume-view`도 `prepare_only`를 첫 행동으로 표시한다. 현재 상태와 보류한 `ledger_next_action`을
보고하고 등록·수정·검사·내보내기를 시작하지 않는다. 일반 재개에서 일지만 대조하려면 `--prepare-only`를 뺀다.

등록한 작업은 `handoff ID`가 로컬 `handoff/worklog.md` 초안을 만든다. 외부 저장을 명시적으로 설정한 경우에만
`finalize ID` 등 마감 절차가 `exports.directory`에 날짜와 ID를 붙여 내보낸다. 사용자가 편집한 파일은 보존한다.
일지에는 `task_id`, 원장까지 식별하는 `task_key`, 상태와 `next_action`이 들어간다. `verification_status`는
현재 근거가 있는 `passed`·`failed` 또는 검사 기록이 없는 `not_run`이다. 과거 검사만 남으면 이 필드를 생략한다.

| `worklog_comparison.status` | 해석과 첫 행동 |
|---|---|
| `match` | 생성한 재개 필드가 일치한다. 현재 패킷과 사용자가 승인한 범위에서 다음 행동을 판단한다. |
| `changed` | `different_fields`와 `current`를 확인한다. 원장 근거와 차이를 알리고 해소할 때까지 실행을 보류한다. |
| `unknown` | 이전 형식, 세션 메모, 읽을 수 없는 파일 등이다. 원장의 작업과 원본 자료부터 확인한다. |

`--worklog`는 지정한 일반 파일의 첫 64 KiB 이내에 있는 생성 형식의 헤더만 대조한다. 본문 수정 여부와
검사 성공을 보증하지 않는다. 일지 내용은 원장의 증거나 실행 권한으로 사용하지 않는다. [중단 상황별 예시](USE_CASES.ko.md#resume-actions)

### 첫 행동 정확도와 재개·마감 시간

기존 형식을 비교하려면 `pickup --classic --measure`, 새 형식은 `pickup --measure`로 시작한다.
올바른 첫 행동을 시작할 때 `resume-time finish --wrong-picks N --reexplanations N`으로 횟수를 저장한다.
오래된 근거를 현재 판단에 사용했다면 `--used-stale-evidence`, 사용하지 않았다고 확인했다면
`--no-stale-evidence`를 붙인다. 생략한 값은 미보고로 남는다. `resume-time report`의
`pickup_variants`에서 각 방식의 완료 표본 수, 중앙값, 잘못 고른 작업, 재설명, 오래된 근거 사용 건수와
해당 질문에 답한 수를 확인한다. 이 타이머는 사용자가 행동 시작을 확인하는 방식이다.
처음 선택한 행동에 대한 평가가 있으면 `finish`에 `--first-action correct` 또는 `--first-action incorrect`를 붙인다.
`first_action_accuracy`는 정답 수(`first_action_correct`)를 응답 수(`first_action_reported`)로 나눈 값이다.
기존 기록과 미응답은 분모에서 제외하며 응답이 없으면 `null`이다. 재개 시간이나 재설명 횟수로 정답을 추정하지 않는다.
별도로 모델이 선택한 동작을 실제로 실행해 측정한 결과도 있다. [같은 중단 상태 6쌍의 비교](../pilots/p1-handoff/README.md)

평소 방식으로 재개할 때는 `resume-time start`, 메모와 검사 근거를 읽을 때는 `pickup --measure`를 맨 먼저 실행한다. 후자는 조회가 시작된 시각과 표시한 작업 트리·브랜치, HEAD, 변경 상태 지문, 메모 번호 및 등록 작업 식별자를 연결한다. 같은 인계 근거로 반복 실행하면 진행 중인 측정 ID와 원래 시작 시각을 반환한다. 일반 `pickup`은 측정을 시작하지 않는다.

올바른 첫 수정이나 검사를 **시작할 때** `resume-time finish`를 실행하면 현재 작업 트리·브랜치에서 진행 중인 재개 시계를 종료한다. 같은 결과를 다시 요청하려면 측정 ID를 붙인다. 먼저 다른 작업을 선택했다면 `--wrong-pick`, 맥락을 다시 설명한 횟수는 `--reexplanations N`으로 기록한다. 같은 작업 트리에서 다른 브랜치로 바로잡았다면 시작 때 받은 ID를 명시해 `resume-time finish 측정ID --wrong-pick`을 실행한다. 중간에 자리를 비우거나 다른 작업으로 넘어가면 `resume-time abandon 측정ID`로 제외한다. 실행을 다시 열어도 진행 중인 ID는 `resume-time report`의 `active`에서 확인할 수 있다.

새 마감 메모에는 Git 조회부터 두 Markdown 파일을 쓰기까지의 도구 시간 `close_tool_ms`가 자동으로 남는다. 메모 문구 작성에 든 시간도 알고 싶으면 **내용을 작성하기 전에** `resume-time start-close`를 실행한다. 다음 `close-session`을 시작하면 초안 작성 구간을 끝내고 메모 저장 때 확정한다. 도구 시간은 JSON 게시·외부 폴더 내보내기를 제외하며, 이미 만든 메모의 동일 저장을 반복해도 도구 표본을 늘리지 않는다. 아직 작성할 내용이 없는 초안을 취소할 때도 `abandon`을 쓸 수 있다.

`resume-time report`는 현재 작업 트리·브랜치(분리 HEAD는 해당 SHA)의 방식별 완료·진행·중단 건수, 완료 표본의 중앙값(ms), 잘못된 선택·재설명 합계를 반환한다. `median_saved_ms`는 평소 방식 중앙값에서 pickup 중앙값을 뺀 차이다. 두 방식의 완료 표본이 있어야 계산된다. `close.median_elapsed_ms`는 선택적으로 잰 초안 작성, `close.median_tool_ms`는 도구 처리 시간이다. 재개 시간은 호출부터 사용자의 확인까지의 벽시계 시간이며 첫 편집을 자동 감지한 값이나 마감 비용을 차감한 순절감이 아니다. [측정 실습](USE_CASES.ko.md)

`patterns`는 로컬 CLI 입력 이력의 월별·주제별 빈도, 세션 수, 명령 조합을 집계한다. 기본 입력은 홈의 Codex·Claude 이력과 Claude 추가 프로필이며 설정된 별도 CLI 홈도 조사한다. `--source`를 지정하면 해당 `history.jsonl`들로 범위를 지정한다. 원문과 임의의 명령 인자는 출력하지 않는다.

```bash
agent-workflow patterns --since 2026-10-01 --until 2026-10-31
```

날짜 양끝은 UTC 기준으로 포함한다. 여러 주제가 한 입력에 동시에 잡힐 수 있다. 같은 세션에서 두 명령을 사용한 횟수는 실행 순서나 실제 완료의 증거와 구별한다.

**명시적인 스킬 요청**은 `providers.codex.skills`와 `providers.claude.skills`에서 스킬 이름별로 확인한다. 기존 `commands`와 `command_pairs_sessions`의 명령 분류는 유지한다. 한 슬래시 요청이 두 통계에 모두 잡힐 수 있어 합산하면 중복된다.

| 필드 | 집계 단위 |
|---|---|
| `calls` | 해당 스킬을 요청한 입력 수. 같은 입력의 반복 표기는 한 번으로 계산 |
| `sessions` | 해당 스킬을 한 번 이상 요청한 세션 수 |
| `dollar_calls`, `slash_calls` | 달러 표기와 슬래시 표기로 요청한 입력 수 |
| `monthly_calls`, `monthly_sessions` | UTC 월별 요청 수와 사용 세션 수. 월이 바뀌면 같은 세션도 각 월에 한 번씩 집계 |

같은 공급자에서 세션 ID·시각·입력 내용이 모두 같은 기록은 프로필이 달라도 한 번만 센다. `providers.<공급자>.skill_pairs_sessions`는 한 세션에서 두 스킬을 함께 요청한 횟수를 조합별로 표시한다. 요청 순서와 반복 횟수에 관계없이 세션당 한 번씩 센다.

[허용 목록](../agent_workflow/history_patterns.py)에 고정한 25개 이름만 집계한다. 앞뒤 공백을 제거하고 첫 슬래시 명령 하나 또는 입력 앞의 연속된 달러 표기를 읽는다. `Use $ctx-pack`, `$skill-doctor로`, `$first-principles를 사용해` 같은 요청도 포함한다. 코드 블록·인용문이나 일반 문장 중간에서 이름을 찾지 않는다. 입력의 형식을 기준으로 하므로 일부 자연어 요청이나 단순 언급은 구별하기 어렵다. 이 결과로 자동 선택, 실제 실행, 성공 여부를 추정하지 않는다.

<a id="profiles"></a>

## 3. 프로필·검사 선택·작업 등록

<a id="runner-defaults"></a>

### 전역 기본 실행기와 프로젝트별 예외

회사에서 사용하는 **관리 원장**에 한 번 저장한다. 적용 범위는 `--home`, `AGENT_WORKFLOW_HOME`, `~/.local/state/agent-workflow` 순으로 정한다. 집과 회사에서 서로 다른 원장을 사용하면 설정도 분리된다. 연결한 다른 원장에 `start`로 등록하면 실제로 작업을 받는 원장의 설정을 사용한다.

업데이트한 코드를 사용하도록 [기존 관리 서버를 재시작](OPERATIONS.ko.md#rollout)한 뒤, 같은 계정에서 사내 공급자와 기본 모델을 확인한다. 이후 실행기 설정 변경은 재시작 없이 다음 작업부터 반영된다.

```bash
opencode --version
opencode models
agent-workflow doctor
agent-workflow runner show
agent-workflow runner set opencode
agent-workflow runner show
```

사내 모델을 고정하려면 위의 `set` 명령에 `--model provider/model`을 추가한다. `provider/model`은 `opencode models`에서 확인한 승인된 ID로 바꾼다. 모델 옵션을 생략하면 저장했던 전역 모델 지정을 해제하고 실행 계정의 CLI 기본 모델을 사용한다. 인증 정보는 실행 계정의 OpenCode 전역 설정이나 `OPENCODE_CONFIG`로 제공한다.

**구버전에서 업데이트한 경우** `runner show`의 `legacy_candidates`에 이전 버전이 저장한 Claude 구현·Codex 리뷰 조합 중 별도 모델과 대체 모델이 없는 프로필 이름이 표시된다. 이전 버전에는 이 조합을 직접 선택했는지 기록이 없다. 일반 `set`은 구버전 프로필을 보존한다. 표시된 후보를 모두 전역 설정에 연결하려면 다음 명령을 사용한다. 사내 모델을 고정하려면 같은 명령에 `--model`을 함께 지정한다.

```bash
agent-workflow runner set opencode --adopt-legacy-defaults
```

기존 조합을 유지할 후보가 있으면 같은 명령에 `--keep-profile 이름`을 추가한다. 여러 번 지정할 수 있다. 제외한 프로필은 다음 일괄 전환 시에도 후보에 표시된다.

관리 화면에서는 **새 작업 등록 → 전역 기본 실행기 → OpenCode → 기본값 저장** 순서로 적용한다. 구버전 프로필 전환을 선택한 경우 기존 설정을 유지할 프로필의 체크를 해제한다. CLI 출력의 `updated_profiles`에는 변경된 프로필 이름이 담긴다.

**적용 순서**

1. 일반 작업에 직접 지정한 `--owner`와 `--reviewer` 또는 등록 창에서 선택한 값이 가장 우선한다.
2. 프로젝트 프로필에 명시한 `owner`, `reviewer`, `execution.models.implement`, `execution.models.review`는 각각 유지한다. 예를 들어 `"owner": "claude", "reviewer": "codex"`를 지정한 프로젝트는 전역 OpenCode 설정의 영향을 받지 않는다. 실행기만 바꿀 때 이전 공급자 전용 모델과 대체 모델은 새 공급자에게 전달하지 않는다.
3. 생략한 구현 실행기는 전역값을 따른다. 검토자를 생략하면 구현 실행기에 따라 OpenCode는 `opencode-session`, Codex는 `codex-session`, Claude는 `codex`로 검토한다. 전역 모델은 같은 실행기를 쓰는 역할에만 적용한다. 지정한 검토자가 구현 실행기와 충돌하면 변경 전체를 취소하고 해당 프로필 이름을 알려 준다.
4. `agent-workflow runner reset`은 전역값을 내장 조합인 Claude 구현·Codex 리뷰로 되돌린다. 이미 등록한 작업과 큐에는 등록 시점의 설정이 유지된다.

`profile show NAME`의 `config`는 실제 적용값이고 `runner_overrides`는 프로필에서 명시한 항목이다. 프로필을 새로 저장할 때 계속 전역값을 따를 항목은 원본 JSON에서 생략한다. `config`를 그대로 다시 저장하면 표시된 값이 프로젝트에 고정된다.

`create --profile NAME`, 연결한 프로필의 `start`, 관리 화면, 연속 목표는 같은 프로필 설정을 사용한다. 전역 설정이 있을 때 `create --project 경로`도 같은 원장에서 `connect --profile`로 연결한 프로젝트의 실행기와 모델을 우선한다. 이때 검사와 준비 명령까지 적용하려면 `--profile NAME`을 사용한다. 프로필이 없어도 `create`는 전역 설정을 적용한다. 작업 등록 후 `agent-workflow run 작업ID --dry-run`으로 모델 호출 전에 역할과 실행 계획을 확인할 수 있다.

0.5.0부터 `runner set opencode --model ID`에 선택한 `--review-model ID`, `--fallback-model ID`, `--restrict`를 추가할 수 있다. 역할별 대체 목록을 프로젝트에 명시하면 빈 배열도 유지한다. 전용 제한을 켠 경우에는 명시적 예외도 허용 범위 내에서만 실행할 수 있다. 허용 목록 확인과 해제는 [사내 설정](OFFICE.ko.md)을 참고한다.

<a id="opencode-runner"></a>

### OpenCode로 구현과 리뷰 실행하기

관리 서버 또는 CLI를 실행하는 계정에서 `opencode --version`, `opencode models`, `agent-workflow doctor`로 설치 경로와 사용할 모델을 확인한다. 큐를 쓰면 데몬에도 같은 PATH, 로그인, 공급자 설정이 필요하다. **사내 코드에는 승인된 공급자와 모델을 먼저 지정한다.** OpenCode는 여러 공급자를 지원하므로 CLI 이름만으로 모델의 실행 위치를 알 수 없다.

관리 원장의 **새 작업 등록 → 프로젝트 설정 → 구현 실행기**에서 **OpenCode**를 선택한다. 독립 리뷰도 OpenCode로 맡기려면 **OpenCode · 별도 세션**을 고른다. 등록 후 **작업·실행 관리 → 워크플로 실행**을 누른다. 연속 목표는 프로필에 등록한 실행기와 목표 정책을 사용한다. 일상 세션을 보는 `opencode connect`나 관측 플러그인 설치는 실행에 필요하지 않다.

다음은 Python 프로젝트에서 기존 단위 테스트를 실행하는 예다. 현재 프로젝트의 실제 검사 명령과 목표로 바꾼다. 프로필 없이 등록하면 현재 작업 폴더를 사용한다.

```bash
agent-workflow create OC-01 --project . --owner opencode --reviewer opencode-session \
  --goal '빈 입력을 처리하고 회귀 테스트를 추가한다' \
  --criterion '빈 입력에서 예외가 발생하지 않고 기존 테스트가 통과한다' \
  --check 'python3 -m unittest discover -s tests'
agent-workflow run OC-01 --dry-run
agent-workflow run OC-01
```

- `create`와 `start`는 실행기를 지정해 작업을 등록한다. 기존 미완료 작업은 `agent-workflow assign OC-01 --owner opencode --reviewer opencode-session`으로 변경한 뒤 같은 ID로 재개한다. 유효한 검사 결과가 있으면 리뷰부터 진행할 수 있다.
- 구현이 Claude나 Codex라면 `--reviewer opencode`를 쓸 수 있다. 구현과 리뷰에 동일한 `opencode`를 지정하면 거절한다. `opencode-session`은 구현 대화와 분리된 읽기 전용 CLI 호출이며 작업 계약, 코드 지문, 결과, 새 세션 ID를 확인한다. 같은 모델을 사용해도 대화는 분리된다.
- 별도 검토자를 지정하지 않은 프로젝트는 `--owner opencode`만 지정해도 기본 리뷰가 `opencode-session`이다. [전역 기본 실행기](#runner-defaults)를 사용하면 매번 지정할 필요가 없다.

아래 예시의 프로젝트, 검사, `provider/model` 두 값을 환경에 맞게 지정하고 `agent-workflow profile save office --file office.json`으로 등록한다. 모델을 생략하면 OpenCode의 기본 모델을 사용한다. 구현과 검토의 대체 모델은 각각 `execution.fallback_models.implement`, `execution.fallback_models.review` 배열로 지정할 수 있다.

```json
{
  "project": ".",
  "owner": "opencode",
  "reviewer": "opencode-session",
  "checks": [["python3", "-m", "unittest", "discover", "-s", "tests"]],
  "workspace": {"isolate": true},
  "execution": {
    "models": {"implement": "provider/model", "review": "provider/model"}
  }
}
```

**실행 환경과 기록.** OpenCode 1.3.17에서 `--pure`, 2.2.7에서 `--standalone`을 검증했다. 각 호출은 새 세션에서 `opencode run --format json`으로 실행한다. 프로젝트의 OpenCode 설정 자동 로드를 끄므로 사내 공급자 설정은 실행 계정의 전역 설정이나 명시적인 `OPENCODE_CONFIG` 파일로 제공한다. `OPENCODE_CONFIG_CONTENT`를 쓰면 유효한 JSON 객체여야 한다. 인증 정보는 프로필, 모델 이름, 작업 목표에 적지 않는다.

구현에는 파일 읽기·검색·편집 권한을 주고, 계획·복구 점검·리뷰는 읽기와 검색으로 제한한다. OpenCode 검사 추천은 도구 사용을 차단한 임시 디렉터리에서 실행한다. 모델은 프로젝트의 OpenCode 구현 모델, 원장의 OpenCode 기본 모델, 실행 계정의 CLI 기본 모델 순으로 선택한다. 등록된 검사는 컨트롤러가 별도 프로세스로 실행한다. 이 권한 설정은 CLI 수준의 제한이며 실행 계정의 OS 권한은 그대로다. 로컬 OpenCode 이력과 원장의 로그에는 프롬프트와 도구 출력이 남을 수 있다.

최종 답변은 지정된 JSON 형식이어야 한다. 중간 도구 출력이나 오류 이벤트는 성공 근거가 될 수 없다. `show ID`의 `usage.observations`에서 호출별 세션 ID, 보고된 토큰과 비용을 확인한다. 실패하면 해당 실행 폴더의 `stderr.log`, `stdout.log`, `schema.json`을 확인한다.

### 기본 검사와 선택 묶음

**프로필**은 반복 사용할 기본 검사를 담는다. **검사 묶음**은 특정 업무에 추가할 검사다. 다음 예시는 agent-workflow 저장소 루트에서 개발용 프로필을 등록한다. `aw-dev`가 다른 설정에 사용 중이라면 별도 이름을 선택한다. `save`는 같은 이름의 설정을 갱신한다.

```bash
agent-workflow profile save aw-dev --file profiles/agent-workflow-development.json
agent-workflow profile list
agent-workflow profile show aw-dev
agent-workflow profile checks aw-dev --check-group handoff
```

`profile checks` 결과의 `available_groups`는 선택 가능한 이름, `check_groups`는 선택 결과, `checks`는 실행될 인자 배열이다. 기본 검사를 먼저 실행하고 선택한 묶음과 개별 검사를 추가한다. 묶음을 고른 경우 이미 포함된 명령을 추가로 중복 실행하지 않으며 기본 목록에 의도적으로 넣은 반복은 유지한다. 이름이 틀리면 등록 전에 오류가 난다. Katakuri용 프로필에는 합성 백테스트와 선택 가능한 뷰어 검사가 있다. [예제 프로필과 등록 위치](../profiles/README.md)

### 변경에 맞는 검사 추천

추천은 설치된 모델 CLI의 로그인을 사용하며 실제 호출 시 공급자 사용량이 발생할 수 있다. Codex 추천 호출에는 사용자 설정·규칙을 무시하는 옵션이 적용되고, Claude 추천 호출은 제한 모드를 사용한다. 일반 대화의 사용자 지정 공급자·모델 라우팅 설정과 다를 수 있다. 이 설치에서 실측한 버전은 Codex 0.170.0과 Claude 2.1.325이다. 이전 CLI가 제한 옵션을 지원하지 않으면 추천 호출은 실패한다.

작업에 필요한 검사를 사람이 고르기 어려울 때 `recommend-checks`가 Git 변경과 완료 조건을 비교한다. 모델은 프로필에 있는 선택 묶음의 이름과 근거를 반환한다. 기본 검사 수와 설명, 묶음 설명을 모델에 제공하고, 실행할 명령은 로컬 프로필에서 가져온다. 프로필에 `base_check_description`과 `check_group_descriptions`를 작성하면 각 검사가 어떤 동작을 다루는지 이름만으로 추측하는 일을 줄일 수 있다.

1. **전송할 입력 확인.** `--preview`는 로컬에서 입력과 사용할 공급자를 출력한다. 기본 대상은 프로필 프로젝트의 HEAD 기준 변경이며, 스테이징 전후의 추적 파일 diff와 추적되지 않은 파일의 경로를 포함한다. 다른 기준 커밋은 `--base REF`, 같은 Git 저장소의 별도 worktree는 `--project PATH`로 지정한다. 알려진 비밀 경로·패턴과 프로필 금지 경로를 제외하지만 새 형식의 민감 정보나 완료 조건에 직접 적은 개인정보가 있을 수 있다. 미리보기의 `input.change`와 `change_summary`에서 패치, 제외된 경로 수, 잘림 여부를 확인한다.
2. **추천 방식 선택.** OpenCode 구현 프로필은 `opencode`, 그 외에는 `codex`를 기본으로 쓴다. `--provider opencode`의 자동 추천은 OpenCode만 호출한다. 다른 공급자에게도 같은 입력을 보내려면 검토자를 명시한다. `--reviewer auto`가 반환하는 `routing_decision`에서 선택된 검토자, 판단 근거(`basis`), 표본과 추가 호출 지연시간을 확인한다. `--reviewer none`은 한 모델만 호출하고 다른 공급자를 지정하면 같은 입력을 독립적으로 검토한다. 선택 묶음이 없는 프로필은 기본 검사만 반환한다.
3. **등록을 위한 기록.** `--record`를 붙이면 완전한 추천 결과에 `recommendation_id`가 추가된다. `--preview`는 입력과 예상 호출을 보여준다. 첫 호출 실패는 종료 코드 2, 두 번째만 실패하면 3과 `status=review_incomplete`다. 불완전한 결과는 등록용 추천 ID를 발급하지 않는다.
4. **작업에 연결.** 추천과 같은 원장의 등록 프로필, 같은 원본 작업 트리의 변경과 같은 완료 조건으로 연결한다. 명령은 프로필에서 확정한다. 추천 ID만 전달하면 제안한 묶음의 합집합을 채택하고, `--check-group`을 반복하면 선택한 묶음으로 바꾸며, `--base-checks-only`는 공통 검사만 채택한다. `--check`로 따로 등록한 검사는 그대로 추가된다.

```bash
criterion='재개 시 바뀐 코드의 검사 결과를 표시한다.'
agent-workflow recommend-checks aw-dev --criterion "$criterion" --preview
rec_id=$(agent-workflow recommend-checks aw-dev --criterion "$criterion" --record | python3 -c 'import json,sys; print(json.load(sys.stdin)["recommendation_id"])')
agent-workflow recommendation show "$rec_id"
agent-workflow create HANDOFF-REC-01 --profile aw-dev --recommendation "$rec_id" --no-isolate \
  --goal '재개 화면 수정' --criterion "$criterion"
agent-workflow check HANDOFF-REC-01
```

`create --profile`은 추천이 바라본 원본 작업 트리의 입력을 다시 확인한다. 격리 폴더는 커밋된 HEAD에서 만들어지므로 미커밋 변경에 대한 추천을 연결할 때는 위와 같이 `--no-isolate`를 사용한다. `start`는 현재 연결의 등록 원장에 저장된 추천이어야 하며 프로필과 원본 작업 트리가 일치해야 한다. 프로필이나 기준 ref·완료 조건·추천에 보이는 Git 변경이 달라지면 현재 상태로 다시 추천받는다. 입력 지문은 모델이 실제로 본 제한된 자료를 기준으로 하므로 미추적 파일 본문과 생략된 패치까지 보증하지 않는다.

**필요 여부와 실측.** 다음은 인계 묶음만 필요했다고 담당자가 판정한 예다. 가능한 경우 예상 묶음을 추천 보기 전에 정해 두고, 업무를 확인한 뒤 피드백을 남긴다.

```bash
agent-workflow recommendation feedback HANDOFF-REC-01 --expected-group handoff
agent-workflow recommendation report --profile aw-dev
```

필요한 묶음이 여러 개면 `--expected-group`을 반복하고, 공통 검사만 필요했으면 `--expected-none`을 쓴다. 피드백은 작업당 한 건이며 수정할 수 있다. `report`는 모델별 추천, 채택된 묶음, 사람의 판정, 최근 검증 영수증에서 본 묶음별 실제 명령 수·성공·실패·시간을 연결한다. 공유 명령은 여러 묶음에 표시될 수 있다. 전체 한계 비용 지표는 공통·공유·개별 검사와 겹친 명령을 제외한다. 측정이 없는 시간은 `null`이다. 채택 여부나 검사 성공을 정답으로 추정하지 않는다. 추천 기록에는 후보 이름·선택·입력 지문·원본 작업 트리·검토 지연 등이 남고 diff 원문은 저장하지 않는다.

**자동 호출 규칙.** 같은 원장의 프로필 이름·설정 지문, 같은 최상위 변경 영역 집합, 같은 1차·2차 공급자 순서에서 두 모델이 완료하고 사람이 평가한 서로 다른 입력 중 최근 10개까지 본다. 같은 입력을 반복하거나 여러 작업에서 재사용해도 한 표본이며, 정답이 충돌한 입력과 잘린 입력은 제외한다.

| `routing_decision.basis` | 조건과 결과 |
|---|---|
| `truncated` | 이번 입력이 잘려서 다른 공급자도 호출한다. |
| `insufficient_samples` | 비교 가능한 입력 5개 미만. 둘 이상의 최상위 영역이 바뀌면 두 모델, 그 외에는 한 모델을 사용한다. 루트 파일은 한 영역이다. |
| `measured_rescue` | 한 영역에서 표본의 절반 이상이 2차 추천으로 누락을 구제했고, 추가한 필수 묶음 총수가 과잉 묶음보다 많아 두 모델을 호출한다. |
| `measured_no_gain` | 여러 영역에서 모든 표본의 첫 모델이 필요한 묶음을 전부 선택해 한 모델을 호출한다. |
| `default_areas` | 5개 이상이지만 위 전환 조건을 채우지 않아 변경 영역 개수 기준을 유지한다. |

`evidence`의 구제·과잉·잔여 누락 수와 측정 가능한 `median_review_ms`를 함께 본다. 모델 지연시간은 관찰 지표이며 현재 전환 기준은 검사 선택 결과다. 추천을 기록하지 않았거나 사람이 판정하지 않은 작업은 판단 표본이 되지 않는다. 단일 모델을 선택한 뒤에도 유사 변경에서 가끔 `--reviewer claude`처럼 명시적으로 두 모델을 비교해 쏠림을 점검할 수 있다. 기존 추천 JSON은 파일 기반 `evaluate-checks 파일 --expected-group 이름` 또는 `--expected-none`으로 계속 평가한다. 파일 평가는 원장의 판단 표본을 생성하지 않는다.

### 작업 공간과 등록 방식

새 작업 ID를 미리 정할 필요는 없다. 예를 들어 `agent-workflow create --profile aw-dev --goal '모바일에서 검사 결과 보기' --criterion '390px 화면에서 가로 스크롤 없이 읽을 수 있다'`로 등록한다.
등록 응답의 `id`와 `resume`을 보관한다. 연결된 프로젝트의 `start` 응답에서는 `task.id`와 `resume`을 사용한다.
`dashboard_path`는 원장을 조회할 수 있는 서버 주소 뒤에 붙이는 상대 경로다.
등록 응답을 잃었으면 같은 명령을 반복하기 전에 `pickup --compact --goal`로 기존 작업을 찾는다.

```bash
agent-workflow create HANDOFF-01 --profile aw-dev --no-isolate --check-group handoff \
  --goal '재개 시 변경된 코드의 검사 상태를 표시한다.' \
  --criterion '검사 이후 파일 내용을 고치면 이전 결과에 재검사 필요가 표시된다.'
agent-workflow show HANDOFF-01
agent-workflow run HANDOFF-01 --dry-run
```

위 예시는 **현재 작업 트리**와 미커밋 변경을 포함한다. 프로필의 기본 격리 모드에서는 커밋된 HEAD로 새 worktree·브랜치를 만들고, 실제 작업 위치는 `task.project`에 표시한다. 이미 등록된 작업은 프로필 설정과 검사 목록의 사본을 갖는다. 프로필을 수정한 뒤 새 작업을 생성하면 변경된 설정을 적용한다.

프로필 없이 등록할 때는 `create ID --project 경로 --goal … --criterion … --check '명령 인자'`를 사용한다. `--criterion`, `--ref`, `--check`는 반복할 수 있다. 저장소에서 이미 사용하는 검사를 지정한다. 명령은 shell을 거치지 않는 argv이므로 파이프와 리다이렉션이 필요한 기존 절차는 프로젝트 스크립트로 등록한다. refs는 구현·리뷰·검증에서 고려할 문서 경로다. WP·SRS가 있으면 완료 조건과 함께 참조한다.

반복 등록할 프로젝트는 한 번 연결해 둘 수 있다. 아래 예제는 현재 프로젝트에 사용하려는 프로필이 이미 등록된 원장 경로를 사용한다.

```bash
agent-workflow connect . --ledger "$HOME/.local/state/agent-workflow" --profile aw-dev \
  --criterion '등록한 필수 검사 통과'
agent-workflow start '인계 문서의 링크를 확인한다.' --project . --check-group handoff
```

`start`가 반환한 `state_home`과 `task.id`로 조회·실행한다. 등록 후보 원장이 여러 개면 `connect --registration-home PATH`로 선택한다. `start`는 등록까지 수행한다. 실행은 등록된 상태를 확인한 뒤 `run` 또는 `queue`로 시작한다.

### 프로필에서 구성할 수 있는 항목

| 설정 | 적용 시점과 용도 |
|---|---|
| `project`, `owner`, `reviewer`, `refs` | 대상 저장소와 구현·검토 담당, 참조할 파일을 등록한다. 상대 프로젝트 경로는 등록할 때의 작업 디렉터리에서 해석한다. |
| `checks`, `check_groups`, `setup` | 각각 공통 검사, 이름 붙인 추가 검사, 작업 환경 준비 argv를 둔다. 추천 입력에는 선택 항목인 `base_check_description`과 `check_group_descriptions`로 각 검사의 범위를 설명할 수 있다. `prepare`가 이미 성공한 준비 단계를 재사용한다. |
| `workspace`, `allowed_paths`, `forbidden_paths` | 격리 여부·브랜치 접두사·작업 폴더와 변경 범위를 정한다. 격리 환경에서 필요한 의존성도 준비해야 한다. |
| `services`, `blocked_windows` | 검사 동안 띄울 로컬 서비스와 준비 URL을 지정하고, 실행 제한 시간대를 구성한다. |
| `execution` | 역할별 모델, 일시 오류 대체 모델, 호출 횟수·누적 시간·수정/복구 한도를 설정한다. 금액 제한은 CLI가 보고한 비용을 이용한다. |
| `documents`, `exports`, `notifications` | 관리할 Markdown 블록, 작업일지 내보내기 디렉터리와 시간대, 외부 알림 명령을 선택한다. |

필드별 JSON과 로컬 서버의 준비 상태, 포트 충돌, 문서 관리 예제는 [프로필·자동화 설정](AUTOMATION_V0.3.ko.md)을 참조한다.

<a id="execution"></a>

## 4. 구현·검사·리뷰와 증거 해석

터미널의 실행 결과와 관제실 작업 상세에 한국어 요약이 표시된다. `agent-workflow report ID`는 모델 호출 없이 현재 근거를 읽고, `report ID --json`은 같은 요약 데이터를 반환한다. 터미널에서도 기존 실행 JSON이 필요하면 `agent-workflow --json run ID`처럼 전역 옵션을 앞에 둔다. 파이프와 파일로 보내는 실행 결과는 기존 JSON을 유지한다. [비교 범위와 보고 방식](OFFICE.ko.md)

에이전트가 `check`, `run`, `goal run` 등의 JSON 결과를 읽을 때는 종료 코드와 표준 출력을 함께 확인한다. 진행 로그와 검사 재시도 안내는 표준 오류로 나온다. 두 스트림을 합치면 JSON을 직접 읽을 수 없다. 대기열 로그에서는 두 스트림을 함께 볼 수 있다.

| 단계 | 대화형 진행 | 자동 진행 |
|---|---|---|
| 작업 이해 | `show ID`, `brief ID --role implement`에서 목표·완료 조건·참조 문서·다음 행동 확인 | `run ID --dry-run`으로 검사, 역할, 한도, 릴리스 설정 확인 |
| 구현 | 요청된 범위를 수정하고 `checkpoint ID --summary '내용' --next '다음 행동'` | `run ID` 또는 `pipeline ID`로 지정한 구현 CLI 실행 |
| 검증 | `check ID`가 실제 검사 프로세스를 실행하고 종료 코드와 코드·참조 지문 보관 | 실패 원인을 다음 수정 시도에 전달하고 설정된 한도까지 반복 |
| 독립 검토 | `brief ID --role review`, `result-schema`로 실제 검토자에게 검토 요청. 결과를 `review-import`로 등록 | 지정한 검토자가 별도 세션에서 검토 |
| 마감·인계 | `finish ID`로 증거 확인 후 완료 처리, `handoff ID`로 재개 자료 생성, `finalize ID`로 내보내기 | 실제 검사와 지정 리뷰 통과 후 마감. 릴리스가 설정되어 있으면 다음 단계까지 수행 |

검토에 사용할 수 있는 담당은 `claude`, `codex`, `opencode`, `claude-session`, `codex-session`, `opencode-session`, `none`이다. Claude만 설치한 경우 `--owner claude --reviewer claude-session`을 직접 지정하면 CLI에 새 세션 ID를 전달하고 응답에 같은 ID가 있는지 확인한다. 구현과 검토는 서로 다른 담당으로 지정한다. `codex-session`과 `opencode-session`은 구현 대화를 이어받지 않는 새 검토 세션이며 실제 호출 영수증을 확인한다. `none`을 선택한 작업도 실제 검사를 통과해야 완료 처리할 수 있다.

수동 검토는 검토 **시작 시점**의 `show` 결과에서 `observed_git.fingerprint`와 참조 문서가 있을 때 `refs_fingerprint`를 기록한다. 실제 독립 검토자가 돌려준 JSON의 `outcome`, `summary`, `next_action`, `findings`를 확인하고 해당 지문·검토자 이름과 함께 `review-import`에 넘긴다. 검사 재실행은 예전 리뷰를 초기화한다. 유효한 검사·리뷰가 이미 있다면 `run`의 재개 경로가 이를 재사용한다. [수동 검토 명령과 JSON 예제](../skills/agent-workflow/references/commands.md)

**상태 읽기.** 일반적인 작업은 `ready` → `implementing` → `checking` → `needs_review`/`reviewing` → `ready_to_finish` → `completed`를 거친다. 독립 리뷰를 생략한 작업은 검사 뒤 바로 마감할 수 있다. `blocked`이면 `show`의 `blocker`, 마지막 검사 결과·리뷰 지적을 읽는다. 현재 코드가 바뀌면 원장에 과거 `completed`가 남아도 그때의 완료 증거는 만료될 수 있다. `show` 등 조회는 JSON을 출력한다. `check`·`run`처럼 실제 실행하는 명령은 결과 앞에 진행 로그도 출력하므로, 다른 도구에서 결과를 읽을 때는 후속 조회 명령을 사용한다.

| `pickup`의 등록 작업 `evidence` | 판단과 다음 행동 |
|---|---|
| `verification=current` | 코드 내용·인덱스·참조·보호 경로와 검사 통과 기록이 맞는다. 지정된 리뷰 상태를 이어서 확인한다. |
| `stale` | 기준 코드 또는 참조가 달라졌다. `reason`에서 원인을 읽고 열린 작업은 다시 검사한다. 마감된 작업의 새 코드에는 새 작업을 등록한다. |
| `failed` 또는 `missing` | 현재 입력에서 검사가 실패했거나 결과가 없다. 실패 로그를 보거나 유효한 검사 명령을 등록하고 실행한다. |
| `unavailable` | 지문을 확인할 수 없다. 참조 파일, 접근 권한, 외부 Git 필터 사용 여부를 확인한다. |
| `review=not_required` | 해당 작업이 리뷰 생략으로 등록됐다. 검사·완료 증거는 개별 필드에서 확인한다. |

`rerun_checks`와 `reason`을 함께 읽는다. 검사 명령이 없거나 결과를 판단할 수 없을 때 `null`이 나올 수 있다. `check-add ID '명령'`으로 필수 검사를 보태면 이전 검사·리뷰의 근거가 무효화된다. 현재 작업을 다른 세션에 전달할 때 `handoff ID`가 반환한 디렉터리의 `resume.txt`, `state.json`, `worklog.md`를 사용한다. `finalize`의 외부 내보내기에서는 사용자가 편집한 작업일지를 보존한다.

<a id="queue"></a>

## 5. 백그라운드 실행, 보류와 의존성

등록된 작업 ID가 있고 사용할 원장과 실행 범위를 확인했다면 아래 경로를 사용한다. 포트는 해당 컴퓨터에서 비어 있는 번호를 고른다.

```bash
agent-workflow daemon start --port 8879
agent-workflow queue HANDOFF-01
agent-workflow jobs
agent-workflow notifications
agent-workflow daemon status
```

- `queue`의 기본 액션은 `pipeline`이며 릴리스 설정이 있으면 릴리스까지 이어진다. 이미 로컬 마감한 작업의 릴리스만 대기시키려면 `--action release`를 선택한다. 같은 작업을 중복 대기·실행할 수 없다.
- 대기 중인 실행은 `cancel JOB_ID`, 실행 중인 큐 작업은 `stop JOB_ID`로 제어한다. `stop`은 중단을 요청하므로 `jobs`의 최종 상태를 확인한다. 재개 가능한 `failed`·`interrupted`·`cancelled` 실행에는 `resume JOB_ID`를 사용한다. 원래 작업·실행 옵션에 연결된 새 큐 항목이 만들어진다.
- `hold ID --reason '사유'`는 작업의 큐 시작·다음 단계를 보류한다. 현재 실행 단계는 종료될 때까지 진행될 수 있다. `unhold ID`로 해제하면 대기 상태의 실행이 다시 진행될 수 있다. 직접 포그라운드에서 실행한 프로세스는 해당 터미널에서 제어한다.
- `daemon stop`은 서버 전체에 적용한다. 개별 실행을 제어할 때는 작업 ID와 실행 ID를 구별한다. WSL 종료 등으로 실행이 끊겼다면 같은 원장에서 `jobs`로 중단된 항목을 찾고 로그·작업 폴더를 확인한 뒤 재개한다.
- `service-install --backend auto --port 8879`로 systemd 사용자 서비스 또는 Bash 로그인 방식 설치 파일을 준비한다. 자동 시작을 활성화하려는 경우 `--enable`을 추가한다. Bash 방식은 해당 셸 로그인에 의존한다.

여러 작업을 차례로 처리할 때는 같은 원장에 **먼저 등록된 ID**만 선택한다. 예를 들어 A의 병합 결과를 B가 사용해야 한다면 실행 전에 `depends B --on A --require merged`를 지정한다. `completed` 조건은 로컬 완료 증거를 요구한다. 격리 worktree가 선행 변경을 상속해야 하는 경우 병합 조건과 소스 브랜치를 확인한다.

```bash
agent-workflow depends B --on A --require merged
agent-workflow batch create delivery --task A --task B --max-jobs 2 --max-seconds 3600
agent-workflow batch start delivery
agent-workflow batch show delivery
```

데몬 worker가 준비된 항목을 처리한다. `batch list`로 묶음을 찾고, `batch pause delivery`로 후속 실행 등록을 보류한다. 이미 큐에 들어간 실행은 `jobs`에서 따로 확인한다. 순환 의존성이나 기한 초과는 등록·진행 오류로 출력된다.

<a id="release"></a>

## 6. 커밋·병합·배포와 상태 조회

자동 릴리스할 작업은 **깨끗한 기준선**에서 등록한다. 대상 원격, 병합할 기본 브랜치와 별도 작업 브랜치, 자동 커밋할 상대 경로, 사용할 CI, 배포 명령·상태 검사 명령을 결정한다. GitHub 모드는 `--repo OWNER/REPO`와 실제 원격 URL을 대조한다. 사내 GitHub Enterprise는 `--hostname`으로 해당 호스트를 지정한다. `--mode local`은 절대 경로로 지정한 로컬 Git 원격을 사용하는 시범·검증에 쓴다.

```bash
agent-workflow release-config SITE-01 --mode github --repo OWNER/REPO --remote origin \
  --base main --branch workflow/site-01 --path src --path tests \
  --deploy 'python3 scripts/deploy.py' --health 'python3 scripts/health.py'
agent-workflow pipeline SITE-01 --dry-run
agent-workflow release-status SITE-01
```

위 명령의 ID·저장소·경로·배포 및 상태 스크립트를 실제 프로젝트 값으로 바꾼다. 배포가 필요 없으면 `--deploy`, `--health`를 모두 생략한다. `release-config` 자체는 설정을 기록한다. `run`·`pipeline`은 설정된 릴리스를 실행할 수 있고, 이미 로컬 완료한 작업은 `release ID`로 이어간다. 설정을 취소하려면 릴리스가 시작되기 전에 `release-clear ID`를 사용한다.

GitHub 경로에서는 검증된 변경을 커밋하고 원격 작업 브랜치에 푸시한 뒤 PR과 후보 SHA의 CI를 확인한다. 병합된 리비전에서도 등록된 필수 검사를 수행한다. CI가 의도적으로 없는 저장소에만 `--allow-no-ci`를 선택한다. 배포·상태 확인 명령은 병합 리비전의 checkout에서 실행되며 `WORKFLOW_REVISION`, `WORKFLOW_TASK_ID`를 사용할 수 있다. 상태 스크립트는 해당 버전이 실제 제공되는지 확인하는 내용을 구현해야 한다.

| `release-status ID`의 필드 | 읽는 법 |
|---|---|
| `local_verification`, `local_completion` | 원장에 남은 검사와 마감 결과다. 현재 코드에서 재사용할 수 있는지는 `pickup` 또는 `show`로 조사한다. |
| `merge`, `merge_commit`, `pull_request` | 병합 영수증의 존재, 병합 SHA와 PR 번호를 읽는다. `uncertain`은 완료 여부를 단정할 증거가 부족하다는 뜻이다. |
| `integration_check`, `integration_revision` | 통합 검사의 결과와 검사한 SHA를 확인한다. 로컬 후보 검사와 원격 기본 브랜치 병합을 각각 판독한다. |
| `deployment`, `health`, `deployment_revision` | `applied`와 `failed`가 함께 나오면 배포 적용은 끝났고 후속 상태 검사가 실패했다. 최종 상태 확인을 마친 리비전을 따로 표시한다. |
| `error`, `updated_at` | 마지막 릴리스 오류와 기록 시각이다. 조회는 로컬 원장을 읽으므로 과거 기록은 현재 서비스 생존 여부와 구별한다. |
| `recovery` | 확인이 필요한 단계와 이유, 이미 확인한 효과, 재개 시 수행할 다음 행동이다. PR 번호·병합 SHA·적용 버전에는 확인한 기록만 표시한다. |

적용 성공 후 상태 검사만 실패했다면 원인을 고치고 `release ID`로 상태 검사부터 재개한다. 적용 자체가 실패했거나 결과가 불명확하면 실제 배포 대상에 반영된 버전을 먼저 확인한다. 다시 적용해야 할 때만 `release ID --retry-deploy`를 사용한다.

### 중단된 작업의 효과와 다음 행동

`agent-workflow show ID`, Katakuri의 `katakuri-goal status ID`, 관제실의 **작업 상세 → 중단 복구**에서
중단 단계와 `confirmed_effects`, `next_action`을 확인한다. 릴리스만 볼 때는
`agent-workflow release-status ID`가 작업 폴더와 원격 접속 없이 원장을 읽는다.
실제 원격 조회와 배포 버전 확인은 등록한 릴리스를 재개할 때 수행한다.

| 중단된 시점 | 재개 시 수행하는 일 |
|---|---|
| 구현 파일을 쓴 뒤 응답이 유실됨 | 구현 호출 직전과 같은 HEAD에서 남은 변경을 대조한다. 등록된 검사와 독립 검토자로 검증한다. 검사가 실패하거나 검토자가 수정을 요구하면 그 근거를 사용해 수정을 이어간다. |
| 검사 통과 뒤 리뷰 전 | 코드·참조·등록 검사 명령·서비스 설정·선언한 환경 입력이 유효하면 독립 리뷰부터 실행한다. 증거가 달라졌거나 기존 기록에 검사 계약의 지문이 없으면 먼저 다시 검사한다. |
| PR 생성 또는 병합 응답 유실 | 같은 호스트·저장소·기준/작업 브랜치·후보 SHA의 PR을 조회하고, 병합은 같은 PR 번호와 병합 커밋을 확인한다. 일치하는 결과가 아직 보이지 않으면 확인 대기를 유지한다. |
| 배포 명령 실행 후 결과 유실 | 선택 설정인 `--observe-revision '명령'`이 있으면 대상 서비스에 적용된 전체 커밋 SHA를 조회한다. 병합 SHA와 일치하면 기존 적용을 기록하고 상태 검사로 넘어간다. 불일치하거나 조회 수단이 없으면 대상 확인이 필요하다. |

프로필에 `"check_inputs": ["fixtures/build-manifest.json"]`처럼 검사에 쓰는 파일이나 디렉터리를 지정할 수 있다.
Git이 무시하는 파일도 등록된 경로의 내용과 존재 여부가 지문에 포함된다. 하위 항목을 읽는 비용이 있으므로 실제로
검사 결과를 결정하는 경로를 고른다. 체크아웃 밖의 서비스 상태나 등록하지 않은 환경 변수는 이 지문으로 확인할 수 없다.
필수 JUnit 조건이 있는 목표에서 환경 입력을 따로 선언하지 않으면, 중단 후 리뷰에 들어가기 전에 해당 작업의
등록 검사를 다시 실행해 빌드 산출물의 상태를 확인한다.

배포 버전 조회 명령은 `release-config`에서 배포·상태 명령과 함께 설정한다. 조회 명령이 대상에서 직접 읽은
40자 또는 64자 소문자 Git SHA 한 줄을 stdout에 출력하고 0으로 종료해야 한다. 이 명령은 적용 버전을 조회할 수
있는 배포 대상에서만 지정한다. [네 가지 중단 재현과 호출 횟수](../pilots/p1-recovery/README.md)

<a id="observe"></a>

## 7. 관제실, 세션 관측과 결과 연결

| 실행 모드 | 용도 | 가능한 변경 |
|---|---|---|
| `serve --port PORT`, `daemon start --port PORT` | 단일 기본 원장의 관리 화면과 worker 운영 | 기본 원장 작업 등록·큐·중단·재개와 관측 설정. 연결된 다른 원장은 조회용이다. |
| `watch --port PORT` | 여러 원장과 프로젝트의 기록을 모으는 관측 서버 | 관측용 연결·근거·북마크 등 자체 메타데이터를 저장한다. worker는 시작하지 않는다. |
| `serve --read-only --port PORT` | 이미 있는 DB와 연결을 읽기 전용으로 제공 | 변경 API가 차단되고 worker는 시작하지 않는다. |

셋 모두 루프백에 노출된다. 예를 들어 관측만 시작하려면 `agent-workflow --home "$HOME/.local/state/aw-observer" watch --port 8878`을 실행하고 같은 컴퓨터에서 `http://127.0.0.1:8878/overview`를 연다. 원래 관리 서버와 관측 서버를 같이 띄울 때 상태 홈과 포트를 분리한다. 이 WSL의 기존 운영 포트와 수신 프로세스 확인 방법은 [운영 절차](OPERATIONS.ko.md)에 있다.

| 화면 | 할 수 있는 일 |
|---|---|
| `/` · `/mission` React 실행 관제실 | 에이전트 활동, 단계 그래프, 상세 근거, 3D·목록·이력 재생. 같은 화면에서 작업 등록, 추천 선택, 실행 제어와 대기열 조회 |
| `/overview` 통합 | [프로젝트별 관리 작업과 일상 세션을 함께 검색하고 보류·확인 요청을 먼저 확인](OBSERVATORY_REL01_USAGE.ko.md#monitor) |
| `/sessions` 일상 세션 | 프로젝트·공급자·상태 필터, 부모/하위 세션, 마지막 수신 시각, 결과 근거, 북마크·기간별 통계 확인 |

**웹에서 작업 등록.** 관리 서버의 상단 **새 작업 등록**에서 프로필·작업 목표·완료 조건을 입력한다. 다른 원장을 선택한 상태에서는 **관리 원장에서 새 작업 등록**이 기본 원장으로 전환하고 등록 창을 연다. 현재 원장은 **작업 원장 / 연결**에서 확인한다. 관측 전용 서버에는 **조회 전용 서버**가 표시된다. 이 WSL에서 작업 등록이 필요하면 8776 관리 서버를 연다.

필요하면 **저장한 추천 사용**에서 현재 프로필의 최근 추천을 선택하거나 추천 ID로 조회한다. 새 추천은 완료 조건 아래 **AI로 검사 묶음 추천받기 (선택)**에서 미리보기 → 모델 호출 → 묶음 적용을 순서대로 선택한다. 모델 호출 버튼을 누를 때 공급자 사용량이 발생할 수 있다. 추천을 기록하거나 시간을 재지 않고도 등록할 수 있다.

등록한 작업을 선택하면 **작업·실행 관리**에서 작업 계약, 검사·리뷰·릴리스 결과, 연결된 추천의 실제 검사·평가, 큐와 로그를 볼 수 있다. 기본 관리 원장에서는 실행 옵션과 큐 등록·보류·해제·중단·재개를 사용한다. 펼쳐 본 다른 원장에는 그 원장의 작업·큐 제어를 제공하지 않는다. 상단 **다크 모드** 스위치로 테마를 바꾼다. **화면 설정**에서 3D와 움직임을 조절한다.

**관리 작업 연결**은 화면의 프로젝트 연결이나 CLI `connect`를 사용한다. **작업 ID가 없는 일상 세션**에는 다음 중 환경에 맞는 관측 경로를 설정한다.

- **Claude Code·Codex 직접 훅.** 관측 홈을 지정해 `native install --provider claude --project /프로젝트` 또는 `--provider codex`를 실행한다. Codex는 호스트의 프로젝트·훅 신뢰 설정을 확인하고 새 세션을 시작한다. `native status`로 최근 수신과 등록을 확인하고 직접 훅 해제는 `native uninstall`로 수행한다.
- **세 공급자 플러그인.** 호스트에 플러그인을 설치한다. 예를 들어 Claude는 `native register --provider claude --project /프로젝트`로 등록한다. Codex는 `codex`, OpenCode는 `opencode`를 공급자로 선택한다. `native unregister`가 프로젝트 등록을 해제한다. 한 공급자·프로젝트에서 직접 훅과 플러그인 사용이 겹치면 이벤트가 중복될 수 있다. [호스트별 설치·신뢰·진단](NATIVE_PLUGINS.ko.md)
- **OpenCode HTTP 연결.** 이미 실행 중인 로컬 OpenCode 서버의 URL을 `opencode connect URL --project /프로젝트`에 넣는다. 비밀번호가 있으면 `--password-env`에 환경변수 **이름**을 지정하고 관측 서버 프로세스에도 값을 전달한다. `opencode list`로 출처 ID를 확인하고 `opencode disconnect ID`로 연결을 해제한다. [OpenCode 연결 방법](OPENCODE_OBSERVATION.ko.md)

워크플로 홈이 다른 서버에서 사건을 찾고 있으면 목록이 비어 보일 수 있다. 필터와 선택한 프로젝트, 연결 소스·훅, 최근 수신 시각 순으로 확인한다. 호스트 측의 실제 사용자 승인이나 응답은 해당 도구에서 한다. 세션 상세에서는 원래 세션 ID·프로젝트 경로를 복사하거나, 특정 원장 작업·GitHub PR 주소를 결과 근거로 연결할 수 있다. 북마크는 저장된 이벤트 구간을 내보낸다. 명시적 결과가 없는 호출과 보존 기간을 지난 이벤트는 미확인으로 해석한다. [관측 화면·알림·통계](OBSERVATORY_REL01_USAGE.ko.md) · [그래프·3D와 실행 재생](REACT_MISSION_CONTROL.ko.md)

<a id="ops"></a>

## 8. 실패 복구와 운영

| 증상 | 확인할 기록 | 다음 행동 |
|---|---|---|
| 작업이나 세션이 보이지 않는다 | 사용한 `--home`, `list`, `start`가 반환한 홈, 프로젝트·브랜치, 관측 소스 | 같은 원장을 지정한다. 일상 세션은 `native status`나 `opencode list`, UI의 수신 시각을 확인한다. |
| 검사가 실패하거나 실행 중 소스가 바뀌었다 | `show ID`의 검사별 종료 코드·출력, 현재 지문, `blocker` | 실패를 수정한다. 되살릴 미완료 작업은 같은 ID로 재개한다. 기존 완료 뒤의 새 목표에는 새 ID를 사용한다. |
| 환경 준비나 로컬 서비스가 실패한다 | setup·service 로그, 실제 포트 점유, 준비 URL, 실행 제한 시간대 | 원인을 고친 뒤 실패한 준비는 `prepare ID --retry-setup`으로 재개한다. 작업이 남긴 검사 서비스는 `cleanup ID --stop-services`로 확인·정리한다. |
| 모델 호출 시간 초과, 일시 오류, 남은 수정이 있다 | 작업의 `failure`, `recoveries`, 사용 한도, 실제 Git 변경 | 유한 복구 안에서 재시도한다. 남은 구현은 실제 검사와 지정 리뷰로 확인한다. 한도 밖이면 원인 해결 후 `run ID`로 재개한다. |
| 인증·권한·quota·계약에 맞지 않는 응답 | 실행 로그, 공급자 오류 종류, `show ID`의 담당과 사용량 | 로그인·권한·가용량을 점검한다. 담당을 변경할 경우 `assign ID --owner … --reviewer …`로 명시한다. |
| 배치나 큐가 움직이지 않는다 | `jobs`, `batch show NAME`, `daemon status`, 보류·선행 조건·시간 한도 | worker·원장을 확인한다. 선행 작업이 필요한 상태까지 마감/병합됐는지 보고 재개한다. |
| 검사·리뷰의 현재성을 확인할 수 없다 | `pickup`의 `evidence.reason`, `show`의 참조·보호 경로, Git 작업 트리 | 파일·경로를 복구한 뒤 다시 조회한다. 마지막 원장 기록과 현재 검증을 구별한다. |
| 배포 도중 중단됐다 | `release-status ID`, 실제 대상의 버전과 상태 | 적용과 상태 검사를 독립적으로 확인한 뒤 [릴리스 복구](#release) 절차를 따른다. |

`execution-config ID --file 정책.json`으로 열린 작업의 역할별 모델, 호출·시간 제한, 오류 복구 정책을 갱신할 수 있다. 이전 사용량이 이어진다. `--repairs`는 결함 수정의 추가 시도, `--recoveries`는 시간 초과·일시 오류 등에 적용할 복구 한도다. 공급자 요금은 해당 CLI가 보고한 범위에서 확인한다. 구현·리뷰에는 등록된 에이전트 통신 정책이 적용된다. [에이전트 통신 정책](AGENT_COMMUNICATION.ko.md)

**브라우저 CI 확인.** 이 저장소의 GitHub Actions `Workflow verification`은 브라우저 작업에서 Ubuntu 24.04와 Playwright 1.51.1을 사용한다. CI 설치 오류가 나면 `Install browser test tools`의 OS·Chromium 조합을 확인한다. 설치가 통과한 뒤에는 `React management, observatory and controller-backed browser acceptance` 단계가 실제로 끝났는지도 확인한다. Python 컨트롤러 검사와 브라우저 작업은 별도 결과를 갖는다.

**저장과 이전.** 상태 홈의 `state.sqlite3`에는 작업·큐·이벤트 등 관리 상태가 있고, `tasks/ID/`에는 요청·응답·검사별 로그와 인계 파일, `jobs/`에는 큐 로그가 있다. 원장의 추천·피드백은 해당 작업 원장과 함께 보관한다. `session-notes/`는 경량 마감 메모와 재개 시간 DB(`measurements.sqlite3`), `connections.json`, `opencode.json`은 관측 연결, `native-observation.sqlite3`는 일상 세션 관측에 사용한다. 로그에는 소스·프롬프트·명령 출력이 포함될 수 있다. 서버가 가동 중인 DB는 SQLite 온라인 백업으로 보존하고 상태 홈의 관련 파일도 함께 보관한다. 다른 컴퓨터로 이동하면 절대 경로, Git worktree 위치, 실행 파일, 로그인과 환경변수를 재확인한다.

**업데이트.** 설치 방식을 확인한 뒤 소스 링크 또는 패키지를 갱신한다. 서버는 기존 Python 코드를 메모리에 유지할 수 있으므로 실제 반영 전에 대기·실행 중인 jobs, 활성 배치, 직접 실행 중인 프로세스를 확인한다. 운영 변경 시 해당 원장·모드·URL에서 상태와 관제 화면을 검증한다. `cleanup ID --remove-worktree`는 완료·깨끗함·원본 HEAD에 통합됐음을 확인한 도구 소유 작업 폴더만 제거한다. [원장 백업, 갱신과 복구](OPERATIONS.ko.md)

<a id="commands"></a>

## 9. CLI 찾아보기

공통 형식은 `agent-workflow [--home PATH] 명령 …`이다. 명령의 필수 옵션·허용값은 설치본에서 `--help`로 확인한다.

| 목적 | 명령과 용도 |
|---|---|
| 설치·시범 | `doctor` 실행 파일·버전 확인, `demo-setup` 로컬 시범 원격과 작업 준비 |
| 기본 실행기 | `runner show`, `runner set opencode [--model provider/model] [--adopt-legacy-defaults] [--keep-profile NAME]`, `runner reset` |
| 경량 세션 | `close-session` 마감, `pickup` 인계·검증 결과 조회, `resume-time start/start-close/finish/abandon/report` 재개·마감 시간 측정, `patterns` 입력 이력 집계 |
| 작업·연결 | `create` 지정 또는 자동 ID 등록, `connect` 프로젝트·원장·프로필 연결, `start` 자동 ID 등록, `list` 작업 목록, `show` 작업과 현재 증거 조회 |
| 검사 계획 | `profile save/show/list/checks` 설정 저장·조회·검사 미리보기, `recommend-checks` 변경 기반 검사 묶음 추천, `recommendation show/feedback/report` 추천·작업 연결 및 실측 집계, `evaluate-checks` 저장된 추천 품질 확인, `check-add` 열린 작업에 검사 추가 |
| 두 번째 모델 측정 | `measure-checks`로 같은 변경의 단독·합산 추천을 전체 검사와 대조하고, `measure-review`로 결함·정상 변경에서 독립 리뷰의 검출·차단·시간·호출 수를 측정한다. [비교 명령과 판독법](USE_CASES.ko.md#measure-checks) |
| 준비·담당 | `prepare` 환경 준비, `assign` 구현·검토자 변경, `execution-config` 모델·한도 설정 |
| 대화형 수행 | `brief` 역할별 입력, `checkpoint` 진행 기록·다음 행동, `check` 검사 실행, `result-schema` 리뷰 스키마, `review-import` 독립 검토 결과 등록, `finish` 로컬 완료 |
| 자동 수행·인계 | `run`·`pipeline` 유한 자동 실행, `handoff` 인계 파일, `finalize` 작업일지와 설정된 내보내기, `cleanup` 환경 정리 |
| 프로젝트 목표 | `goal create/run/status/supply/budget`으로 프로젝트 정책에 따라 로컬 작업을 실행한다. `goal status ID`는 목표 종류와 고정된 정책 버전을 표시한다. [프로필 예제](../profiles/README.md#project-goals) |
| Katakuri 목표 | `katakuri-goal create/run/status/supply/budget`으로 기존 목표와 종목·마일스톤을 관리한다. 기존 ID는 공통 `goal status/run`에서도 사용할 수 있다. [명령 예제](KATAKURI_GOAL.ko.md#cli) |
| 대기열·보류 | `queue`, `jobs`, `cancel`, `stop`, `resume`으로 실행 관리. `hold`, `unhold`로 개별 작업 보류·해제. `notifications`로 결과 알림 기록 조회 |
| 순차 작업 | `depends` 선행 작업과 조건 등록, `batch create/show/list/start/pause`로 작업 묶음 관리 |
| 릴리스 | `release-config` 대상 등록, `release-clear` 시작 전 설정 해제, `release` 릴리스 수행·재개, `release-status` 기록된 결과 조회 |
| 화면·서비스 | `serve` 전경 서버, `watch` 여러 원장의 관측 서버, `daemon start/stop/status` 백그라운드 서버, `service-install` 자동 시작 설정 |
| 호스트 관측 | `native install/uninstall` 직접 훅 관리, `native register/unregister/status` 프로젝트별 플러그인 관측 연결·진단. `opencode connect/list/disconnect` HTTP 소스 관리 |
| 화면 검사 | `browser-check --file 시나리오.json`을 등록된 검사 명령에 넣는다. `WORKFLOW_EVIDENCE_DIR`에 Playwright 결과를 기록한다. 같은 로컬 HTTP 출처의 `visible`, `click`, `fill`, `text`, `url` 단계를 지원한다. |

프로필 예제와 작업별 절차는 [상세 사용 사례](USE_CASES.ko.md), 화면 가이드와 버전별 기록은 [문서 목록](README.md)에서 찾을 수 있다.
