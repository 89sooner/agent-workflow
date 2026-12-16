# 작업에 맞는 스킬을 골라 쓰기

0.6.0부터 사용할 수 있어요. 표시된 이름과 안내 문구는 선택한 실행기에 전달될 수 있어요. 회사와 개인 환경에서 각각 승인된 저장소와 [원장](OFFICE.ko.md)을 사용해 주세요. 스킬을 등록하지 않으면 기존 작업 방식이 유지돼요.

## 처음 한 번 연결하기

```bash
agent-workflow --version
agent-workflow skills register "$HOME/skills/custom" --mode suggest
agent-workflow skills doctor
agent-workflow skills list
```

경로는 신뢰하는 로컬 사본으로 바꿔 주세요. 한 원장에 목록 하나를 등록해요. 다른 경로로 다시 등록하면 기존 설정을 교체해요. 회사에서는 처음부터 `--allow api-review --allow edge-tests`처럼 승인한 이름만 등록할 수 있어요. 생략하면 현재 사용 가능한 이름 전체를 허용해요. `skills allow api-review edge-tests`는 목록 전체를 교체해요. 새로 발견한 이름이 자동으로 허용되지는 않아요.

## 추천받고 작업에 붙이기

**새 작업 등록 → 목표와 완료 조건 → 이 작업에 쓸 스킬**에서 추천 근거를 보고 선택해요. **작업 상세 → 스킬 추가**는 대기열에 없고 실행 중이거나 보류된 상태가 아닌 작업에서 사용할 수 있어요. 기존 검사와 승인 결과를 초기화해요. 작업 파일과 필수 검사는 그대로 남아요.

아래는 예시 이름을 쓰는 등록된 프로필에서 실행해요. `start`는 연결한 프로젝트의 등록 원장을 사용해요. `create --profile`, `start`, `goal create`, `katakuri-goal create`에서 `--skill`을 반복하거나 이번에만 `--no-skills`를 지정할 수 있어요. 한 작업에는 최대 8개까지 적용해요.

```bash
agent-workflow skills suggest --profile service --goal '주문 API 호환성 확인' --criterion '경계값 검증'
agent-workflow create ORDER-1 --profile service --goal '주문 API 호환성 확인' --criterion '경계값 검증' --skill api-review
agent-workflow skills suggest --task ORDER-1
agent-workflow skills add ORDER-1 edge-tests
agent-workflow brief ORDER-1
agent-workflow run ORDER-1
agent-workflow report ORDER-1
```

프로필의 `skills.allow`는 원장의 허용 범위를 좁혀요. 작업에서 직접 고른 이름이 프로젝트의 `defaults`보다 우선해요. 프로필이 있는 작업에서는 프로필의 `mode`가 원장 설정보다 우선해요. 원장의 `off`는 모든 프로필에서 스킬 사용을 중지해요. 프로필 없이 직접 생성하는 작업은 원장 설정만 사용해요.

| 모드 | 동작 |
|---|---|
| `off` | 사용을 중지해요. 스킬이 고정된 작업은 재개 전에 설정을 확인해야 해요. |
| `manual` | 직접 지정한 이름과 프로젝트 기본값만 적용해요. |
| `suggest` | 기본 모드예요. 추천 후보를 최대 4개 보여 줘요. 직접 선택하거나 기본값을 지정해야 적용해요. |
| `auto` | 기본값이 없을 때 목표나 완료 조건에 맞는 `auto: true` 후보를 최대 3개 적용해요. 파일 확장자 일치만으로는 자동 적용하지 않아요. |

`agent-workflow skills set-mode manual`로 모드를 바꿀 수 있어요. 추천에는 목표, 완료 조건, 현재 Git 변경 파일의 확장자, 같은 원장에서 해당 프로필과 버전에 남긴 평가를 사용해요. 새 격리 폴더에는 원본의 미커밋 변경이 들어가지 않아요. 모델 호출이나 외부 전송은 필요 없어요.

## 프로젝트에 검사 연결하기

프로필 JSON에 아래 예시를 합쳐 주세요. 지금 쓰는 기본 검사, 권한, 모델 설정은 유지하고, 검사 경로와 스킬 이름은 실제 값으로 바꿔요. `agent-workflow profile save service --file ./profile.json`으로 저장해요.

```json
{
  "skills": {
    "mode": "suggest",
    "allow": ["api-review", "edge-tests"],
    "defaults": ["api-review"],
    "checks": {"edge-tests": "edge"}
  },
  "check_groups": {
    "edge": [["python3", "-I", "-B", "/opt/approved/check_edges.py"]]
  }
}
```

연결된 묶음은 해당 스킬로 선택해요. 검사 추천기에서는 별도로 추천하지 않아요. 기본 검사에 이미 들어 있는 명령은 항상 실행해요. 등록한 명령은 신뢰할 수 있는 경로만 사용하고 계획서 등 결과에 영향을 주는 자료는 프로필의 `refs` 또는 `check_inputs`에 등록해요. 스킬 폴더와 작업 저장소를 따로 두세요. 명령은 기존 검사와 같은 권한으로 실행돼요.

선택한 스킬의 짧은 지침은 구현·리뷰 역할의 프롬프트에만 추가돼요. 검사 묶음이 없으면 지침만 전달해요. OpenCode의 네이티브 스킬 권한은 계속 차단해요. 원장의 판정은 실제 검사 종료 코드와 지정된 검토자의 결과를 따릅니다.

## 변경 감지와 반영

```bash
agent-workflow skills scan
agent-workflow skills scan --apply
agent-workflow skills doctor
agent-workflow skills refresh ORDER-1
```

- `scan`은 마지막으로 승인한 버전과 로컬 사본을 비교해요. `scan --apply` 또는 `sync`는 로컬 변경을 승인해요. `sync --pull`은 먼저 깨끗한 Git main에서 origin/main으로 fast-forward하고 승인해요. 원격을 신뢰하고 변경을 확인한 경우에만 사용하세요.
- 등록 시 `--follow`를 추가하면 기존에 허용한 이름의 로컬 변경이 새 작업에 반영돼요. 자동 다운로드는 하지 않아요. 회사에서 검토를 거친 업데이트만 쓰려면 기본 설정을 유지해 주세요.
- 이미 선택한 버전이 바뀌면 진행 중이던 작업의 실행과 완료를 막아요. 변경 내용을 확인한 뒤 `skills refresh ID`로 버전을 갱신하고 다시 검사·리뷰해요. 삭제된 스킬은 이전 버전을 복원하거나 새 작업을 만들어 주세요. 완료 기록은 유지해요.

## 추천 품질 확인

```bash
agent-workflow skills feedback ORDER-1 --expected api-review --expected edge-tests
agent-workflow skills stats
```

필요했던 이름 전체를 기록해요. 필요 없었다면 `--none`을 써요. 한 작업을 다시 평가하면 이전 평가를 교체해요. 누락·과잉 추천과 선택 수, 마지막 검사 영수증의 명령별 통과 수를 구분해요. 완료 후 명시적으로 확인한 조합은 같은 프로필·버전의 관련 후보 간 동점에만 반영해요. 권한이나 검사 요건은 바뀌지 않아요.

## 목록 제공자용 규약

터미널에서는 짧은 안내가 나와요. `agent-workflow --json skills list`로 스크립트 경로와 버전, 필요한 도구를 포함한 전체 목록을 받을 수 있어요. 파이프로 넘길 때도 JSON을 유지해요.

등록 경로 바로 아래에 `이름/SKILL.md`를 두고 YAML 첫머리의 `name`을 폴더와 맞춰요. 이름은 소문자로 시작하며 영문 소문자·숫자·하이픈·밑줄을 쓸 수 있어요. 본문이 1,800자를 넘으면 `workflow.json`에 요약 지침이 필요해요. 경로에 심볼릭 링크를 두지 마세요. 계약 버전이 달라지면 등록이 중단돼요.

```json
{
  "version": 1,
  "skills": {
    "api-review": {"title": "API 검토", "match": ["호환성", "openapi"], "guide": "Check response compatibility."},
    "edge-tests": {"title": "경계값", "match": ["경계값", ".py"], "guide": "Check zero and invalid inputs.", "tools": ["python3"], "auto": false}
  }
}
```

`tools`는 PATH에서 확인할 실행 파일 이름이에요. `reserved: true`는 선택을 막아요. `uses`에 직접 사용하는 다른 스킬 이름을 나열하면 해당 버전도 함께 확인해요. `SKILL.md`, 설정, 각 스킬의 `scripts/`, 공통 `workflow_check.py`를 SHA-256으로 확인해요. 목록에서 실행 명령을 받지 않아요.

검사 실행기가 원하면 `WORKFLOW_EVIDENCE_DIR/skill-result.json`에 아래 형식으로 8KiB 이하의 진단을 남길 수 있어요. 실제 종료 코드가 판정 기준이에요. `missing`은 normal, failure, boundary, retry, partial, concurrency만 허용해요. 원문 로그는 별도 증거로 남기고 숫자와 분류만 요약해요.

```json
{"schema":"workflow-skill/1","affected":3,"test_candidates":2,"gaps":1,"warnings":0,"missing":["boundary"]}
```

이 저장소의 공용 패키지 원본은 `skills/agent-workflow/`예요. 제공자는 패키지 변경을 비교해 검토용 PR로 가져오고, 자체 CI에서 실제 목록과 이 CLI의 호환성을 검사할 수 있어요. 선택적으로 GitHub `repository_dispatch`에 `skill_catalog_changed` 이벤트 하나만 보내면 이 저장소가 공개 예제로 호환성 검사를 다시 실행해요. 경로·이름·커밋·내용은 보내지 마세요. 공개 작업은 전송한 저장소의 코드를 가져오지 않아요.
