# 회사에서 OpenCode로 첫 작업 시작하기

0.5.0부터 기본 모델과 리뷰 모델, 장애 때만 쓸 대체 모델을 한 번에 지정할 수 있어요. [기존 설치를 업데이트하고 백업하는 순서](https://github.com/89sooner/agent-workflow/issues/32)와 [기존 프로젝트 전환 방법](USER_GUIDE.ko.md#runner-defaults)도 함께 확인해 주세요.

0.6.0부터 사내에서 허용한 [로컬 스킬 목록](SKILLS.ko.md)을 원장에 한 번 연결할 수 있어요. 스킬을 연결하지 않은 환경도 그대로 쓸 수 있어요.

## 1. 실행 계정과 모델을 확인해요

회사와 개인 환경은 서로 다른 관리 원장과 계정으로 분리해 주세요. `--home`을 지정하지 않으면 `AGENT_WORKFLOW_HOME`, 그다음 기본 경로를 사용해요. 실행기를 바꿔도 기존 작업과 큐의 설정은 그대로 남아요.

```bash
agent-workflow --version
agent-workflow runner show
agent-workflow profile list
opencode --version
opencode models
```

화면에 표시되는 이름 대신 승인된 `provider/model` ID를 선택해 주세요. 실제 사내 ID와 접속 주소, 인증 정보는 공개 저장소에 올리지 마세요. OpenCode 프로젝트 설정은 자동으로 불러오지 않아요. 실행 계정의 전역 설정이나 `OPENCODE_CONFIG`를 사용해 주세요. 데몬에도 같은 경로와 인증 환경이 필요해요.

## 2. 주 모델과 대체 모델을 정해요

```bash
read -r -p '기본 모델 ID > ' PRIMARY
read -r -p '대체 모델 ID > ' ALTERNATE
agent-workflow runner set opencode --model "$PRIMARY" --fallback-model "$ALTERNATE"
agent-workflow runner show
```

대체 모델을 쓰지 않으면 `--fallback-model`을 빼세요. 리뷰는 기본 모델의 새 읽기 전용 세션으로 진행해요. 별도 모델이 필요하면 같은 명령에 `--review-model "$ALTERNATE"`를 추가해 주세요. 관제실의 **새 작업 등록 → 전역 기본 실행기**에서도 세 모델을 설정할 수 있어요. 저장할 때 생략한 전역 모델 옵션은 초기화돼요.

- 프로젝트에서 직접 정한 역할·모델·대체 목록이 먼저 적용돼요. `execution.fallback_models.review`가 빈 배열이면 해당 리뷰에는 대체 모델을 쓰지 않아요.
- 구버전 후보를 확인한 후 같은 설정 명령에 `--adopt-legacy-defaults`를 추가하면 일괄 전환해요. 예외로 남길 후보마다 `--keep-profile 이름`을 붙이세요.
- 일반 작업과 연속 목표에서 일시적인 서버 오류가 발생하고 파일 변경이 없을 때만 대체 모델로 넘어가요. 시간 초과는 같은 모델로 재시도해요. 복구 횟수와 사용 한도 안에서만 진행해요. 인증·권한·사용량 제한과 잘못된 응답은 멈춰요.
- 이미 작성한 코드가 남으면 검사와 리뷰를 우선해요. 목표 작업에서 어떤 조건을 처리했는지 불분명하면 읽기 전용으로 확인해요. 대체 모델은 해당 작업의 역할에만 유지돼요. 실행 전에는 `run ID --dry-run`의 `next_models`를 확인해 주세요.

### 허용 모델만 쓰려면

아래 설정은 선택 사항이에요. 허용 목록을 정하려면 저장할 모델 옵션을 모두 포함해서 실행해 주세요.

```bash
agent-workflow runner set opencode --model "$PRIMARY" --fallback-model "$ALTERNATE" --restrict
agent-workflow runner show
```

`allowed_models`에는 해당 명령에 명시한 ID만 들어가요. 활성화하면 이 원장의 관리 작업에 독립 리뷰가 필요하고 자동 릴리스는 중단돼요. 구현·리뷰·검사 추천·비교 측정·모델 시험에서 다른 실행기나 미승인 ID를 거절해요. 프로젝트 예외와 이전에 등록한 작업도 실행 시점에 확인해요. 허용되지 않는 기존 작업의 설정은 자동으로 바뀌지 않아요. 같은 명령에 `--restrict`를 다시 지정하면 허용 목록을 교체해요. CLI에서 `agent-workflow runner unrestrict`를 실행하면 제한만 해제해요. 내장 기본값 복원은 별도로 `runner reset`을 실행해요.

이 기능은 워크플로가 요청하는 CLI와 모델 ID를 확인해요. 실제 네트워크 목적지, 공급자 내부 모델 변경, 다른 원장이나 외부 세션, 로컬 준비·검사 프로그램까지 통제하지는 못해요. 사내에서 승인한 공급자 설정과 네트워크 정책을 사용하고 신뢰할 수 있는 명령만 등록해 주세요. 로그와 원장에는 소스 및 명령 출력이 남을 수 있어요.

## 3. 프로젝트를 준비해요

기존 프로필이 있으면 이 단계를 건너뛰세요. 새 프로젝트는 기존 Git 저장소의 루트에서 다음 명령으로 초안을 만들 수 있어요.

```bash
DRAFT=$(mktemp)
agent-workflow profile suggest . > "$DRAFT"
cat "$DRAFT"
```

프로젝트 루트의 알려진 설정 파일을 읽어 검사 명령을 제안해요. 등록하거나 실행하지 않아요. `checks`가 비어 있거나 프로젝트와 맞지 않으면 실제 검사 명령으로 바꾸세요. 준비 명령과 편집 범위도 필요에 따라 추가해 주세요. 실제 검사 내용과 이 작업에서 실행해도 되는 명령인지 확인한 뒤 등록해요.

```bash
agent-workflow profile save office-demo --file "$DRAFT"
agent-workflow profile checks office-demo
```

## 4. 첫 작업을 등록하고 확인해요

아래 예시는 등록한 프로필과 작업에 맞게 바꿔 주세요. 프로필의 기본 격리 모드는 커밋된 HEAD에서 새 작업 폴더를 만들어요.

```bash
TASK=$(agent-workflow create --profile office-demo \
  --goal '빈 입력 처리에 대한 회귀 테스트를 추가해 주세요' \
  --criterion '빈 입력과 정상 입력 모두 기존 요구사항을 만족해요' | jq -er .id)
agent-workflow run "$TASK" --dry-run
agent-workflow doctor --task "$TASK"
```

`doctor --task`는 이 셸의 실행 경로·기준 커밋·필수 검사 실행 파일·기본 한도와 모델 정책을 점검해요. 실제 서비스, 빌드 성공, 인증과 데몬의 환경까지 확인하지는 않아요. 준비 스크립트가 설치할 명령은 미리 없을 수 있어요. `doctor --task "$TASK" --probe`는 선택 사항이에요. OpenCode 전용 설정에서 서로 다른 요청·대체 모델마다 모의 입력을 한 번씩 보내므로 사용량이 발생해요. 실제 프로젝트 파일이나 작업 지시는 보내지 않아요.

```bash
agent-workflow run "$TASK"
agent-workflow report "$TASK"
```

관제실 **작업·실행 관리 → 작업 요약**에서도 볼 수 있어요. 내부 에이전트 대화와 JSON은 기존 형식을 유지해요. **요청 모델**은 호출에 지정한 ID예요. 실제 응답에서 모델을 확인할 수 없으면 **미확인**으로 보여요. 검사 명령 한 개가 테스트 여러 개를 실행할 수도 있어요.

## 리뷰에서 확인하는 내용

변경 전후의 텍스트를 작업 등록 당시와 비교해요. 삭제, 추가, 기존 파일 수정, Git에 올려둔 변경과 현재 작업 폴더의 차이를 별도로 다뤄요. 파일 이동은 삭제와 추가로 나타날 수 있어요. 등록할 때 이미 수정한 텍스트는 필요한 경우 작업 폴더 밖 원장에 접근 권한을 제한해 보관해요. 비교 자료와 검토 결과는 코드 지문과 연결돼요.

파일 128개, 원본 파일당 512 KiB, 한 줄당 4 KiB, 등록 당시 미커밋 자료 합계 2 MiB, 변경 자료 약 96 KiB의 한도가 있어요. 민감한 경로·인증정보 패턴·바이너리·심볼릭 링크·누락된 원본 또는 한도를 넘는 변경은 일부만 보고 통과시키지 않아요. 검토 범위를 나누거나 안전한 작업 폴더에서 다시 등록해 주세요. 민감정보 필터가 모든 비밀을 찾아내는 것은 아니에요.

## 모델 품질을 비교할 때

비교 실험은 실제 호출과 등록한 검사를 실행할 수 있어요. 승인된 시험 프로젝트와 두 개의 서로 다른 로컬 커밋을 사용해 주세요.

- `measure-checks`에서 `--provider opencode --model "$PRIMARY" --reviewer opencode --review-model "$ALTERNATE"`를 지정하면 같은 실행기의 서로 다른 두 모델이 추천한 검사 범위를 비교해요.
- `measure-review`에서 `--reviewer opencode --model "$PRIMARY"`로 구현 보고 공개 여부에 따른 리뷰 결과를 비교해요. 모델을 생략하면 프로젝트 리뷰 설정과 전역값을 차례로 확인해요. 같은 입력을 두 번째 모델로도 측정해 결과를 비교하세요.
- 측정 명령은 기본 공급자가 일반 실행 설정과 다를 수 있어요. 사내 코드는 허용 제한을 먼저 켜고 위 옵션을 명시해 주세요. [측정 절차](USER_GUIDE.ko.md#profiles)를 참고하세요.
