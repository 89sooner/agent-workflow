# 개발 환경과 검증

[문서 찾기](README.md) · [설치와 첫 실행](USER_GUIDE.ko.md#setup) · [운영 반영](OPERATIONS.ko.md#rollout)

명령은 agent-workflow 저장소 루트에서 실행합니다. Python 컨트롤러와 SQLite 원장은 표준 라이브러리를 사용합니다. React 화면을 수정할 때는 Node.js 22와 npm도 준비합니다.

| 바꾼 부분 | 확인할 동작 | 명령 |
|---|---|---|
| 작업 후보·에이전트 인계 | 원장 충돌·격리 폴더·대기열·자동 ID | `PYTHONPATH=.:tests python3 -m unittest test_agent_entry test_session_notes test_resume_surfaces` |
| OpenCode 실행기 | CLI 배정, 세션 분리, 목표별 응답 검증, 오류·사용량 | `PYTHONPATH=.:tests python3 -m unittest test_opencode_runner` |
| Python 실행기·큐·릴리스·HTTP | 임시 Git 저장소와 원장의 회귀 테스트 | `python3 -m unittest discover -s tests -v` |
| React 관제실 | 타입, 화면 상태와 생성된 자산의 일치 | 아래 빌드 명령 |
| 목표 등록·추천·큐·보류·재개 | 실제 HTTP 서버와 Chromium의 관리 화면 | `python3 tests/ui_integration.py` |
| 실행 그래프·작업자·이력 | 브라우저와 임시 SQLite 원장 | `python3 tests/mission_integration.py` |
| 통합 관제실·일상 세션 | 상태·필터·이력·3D 설정·데이터 쓰기 여부 | `python3 tests/native_integration.py`, `npm run test:projects:browser`, `npm run test:activity:browser` |
| 프로젝트 첫 연결·OpenCode 관측 | 연결 폼과 세션 표시 | `python3 tests/onboarding_integration.py`, `python3 tests/opencode_integration.py` |

```bash
npm ci --no-audit --no-fund
npm run typecheck
npm run test:mission
npm run build
npm run check:mission
```

화면 소스는 `frontend/mission/`, 서버가 제공하는 번들은 `agent_workflow/static/`에 있습니다. 빌드한 `mission.js`, `mission-chunk.js`, `mission-Room.js`, `mission.css`를 한 세트로 관리하세요. 3D 모듈은 공간을 표시할 때만 불러옵니다. 새 파일을 추가하면 서버의 정적 파일 허용 목록과 CI 패키지 검사도 갱신하세요. 브라우저 통합 시험에는 Playwright와 해당 버전의 Chromium이 필요합니다. `WORKFLOW_PLAYWRIGHT_PATH`로 설치한 Playwright 모듈 경로를 지정할 수 있습니다. [CI 환경과 실제 실행 순서](../.github/workflows/ci.yml)

CI의 `bash tests/opencode_ci.sh /절대경로/opencode 버전`은 OpenCode 1.3.17과 2.2.7을 각각 시험합니다. 로컬 모의 모델이 실제 CLI에 파일 쓰기를 요청하고, 컨트롤러가 검사와 별도 세션 리뷰를 수행합니다. 이어서 별도 데이터 폴더에서 관측 서버와 Chromium을 시험합니다. 모델 계정이 필요 없습니다.

실제 모델의 로그인과 구조화 응답까지 확인하려면 `python3 tests/live_smoke.py --owner claude --reviewer codex --timeout 180` 또는 `python3 tests/live_smoke.py --owner opencode --reviewer opencode-session --profile`을 실행합니다. 이 검사는 계정 사용량을 소비하고 로컬 `artifacts/live-*`에 시범 저장소와 결과를 남깁니다.
