# MCP 연결

1. Genesis MCP의 설정 → MCP 연결에서 전용 MCP 실행 도구를 준비한다. 시스템 Node나 Python을 설치하거나 PATH를 바꾸지 않는다. 생성용 Python·모델은 별도로 선택 설치한다.
2. 허용 프로젝트·기능을 고른다. 기본 권한은 조회다. 목록 등록·편집, 생성 시작·취소, 새 프로젝트 만들기는 사용자가 선택한다. 자료 가져오기는 사용자가 지정한 폴더와 지원되는 형식만 허용한다.
3. 연결 권한 만들기를 누르고 사용할 클라이언트를 선택한다. Codex는 TOML, Claude와 Antigravity는 `mcpServers` JSON, 기타 클라이언트는 `command`와 `args`를 복사한다. 복사한 설정을 클라이언트의 로컬 MCP 설정에 넣는다. 설정에는 계정 API 키나 앱 연결 권한값이 들어가지 않는다.
4. 앱의 Codex 설정에 등록을 누르는 경우에만 Codex config.toml을 변경한다. 우리 서버 이름의 BEGIN/END 블록만 추가하고 기존 내용을 비공개 백업한다. 다른 MCP·모델·계정 설정을 바꾸지 않는다. 사용자가 우리 블록을 직접 고친 경우 자동 삭제하지 않는다.
5. 사용 중인 클라이언트의 MCP 목록에서 Genesis 도구를 확인한다. Codex CLI는 `codex mcp list`, 터미널 화면은 `/mcp`를 사용한다. 앱의 권한 확인은 Genesis 서비스에 접근할 수 있는지 확인한다.
6. 권한 회수는 기존 연결의 다음 호출부터 차단한다. 이미 접수된 생성은 계속된다. 연결 해제는 권한 회수 후 우리 Codex 등록과 로컬 연결 파일을 제거한다. 명시적 작업 취소와 연결 종료를 혼동하지 않는다.

설정은 현재 설치의 전용 Node 절대경로를 command로, 배포된 `mcp/registration/launch.mjs --connection <설치별 연결 파일>`을 args로 만든다. 연결 파일은 설치별 데이터의 보호된 service/connections 안에 저장한다. 실행기는 앱 권한값으로 stdio 세션을 만든다. 에이전트 계정과 요금은 각 클라이언트에서 관리한다. Claude와 Antigravity는 로컬 MCP 설정을 제공하며 실제 클라이언트 연결 검증은 별도로 진행한다.

공식 확인: [Codex MCP 설정](https://learn.chatgpt.com/docs/extend/mcp?surface=cli), [설정 참조](https://learn.chatgpt.com/docs/config-file/config-reference). `command`, `args`, `cwd`, `startup_timeout_sec`, `tool_timeout_sec`의 현재 형식을 확인했다. 사용 중인 로컬 CLI는 0.178.0-alpha.5다. 제품은 사용자 선택 전 전역 설정을 자동 수정하지 않는다.

검증 범위: 공백·한글·작은따옴표 경로의 실제 Node 파일, TOML 파서, 합성 계정 항목이 있는 임시 설정의 등록·삭제·백업·충돌 거부, 실제 SDK stdio 연결과 연결 중 권한 회수, 실제 브라우저의 좁은 창·다크 모드 표시를 확인한다. IPC의 상위 화면 검사와 임의 작업/경로 거부는 실제 핸들러를 호출하는 CPU 이벤트 fixture로 확인하며 네이티브 창 시험으로 보고하지 않는다. 사용자 전역 Codex 설정은 시험하지도 변경하지도 않는다.

TASK-07 통합 시험에서 TASK-06 편집 제공자의 기존 lifecycle `lock/active` 인터페이스 누락을 발견했다. 승인된 편집 제공자 파일 하나에 공식 경로 예외를 적용해 기존 작업 관리자의 잠금과 활성 작업을 그대로 노출했다. 별도 worker나 예약 상태를 만들지 않았다. 실제 service state와 idle shutdown을 다시 확인한다. TASK-06 기존 통과 기록과 이 수정·재검증 기록을 구분한다.
