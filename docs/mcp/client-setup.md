# MCP 연결

1. Genesis MCP의 설정 → MCP 연결에서 전용 MCP 실행 도구를 준비한다. 시스템 Node나 Python을 설치하거나 PATH를 바꾸지 않는다. 생성용 Python·모델은 별도로 선택 설치한다.
2. 새 연결의 기본 범위인 **모든 프로젝트**는 현재 프로젝트와 앞으로 만드는 프로젝트까지 포함한다. **선택한 프로젝트만**에서 개별 프로젝트를 고를 수 있다. 목록 등록·편집, 생성 시작·취소, 에이전트의 새 프로젝트 만들기는 각각 선택한다. 자료 가져오기는 사용자가 지정한 폴더와 지원되는 형식만 허용한다.
3. 에이전트를 고른 뒤 **연결 만들기**를 누른다. 목록에서 **연결값 복사**를 누르고 같은 PC의 Codex, Claude Desktop 또는 Antigravity 대화창에 붙여넣는다. 기타 로컬 MCP 앱에는 복사한 연결값을 해당 앱의 MCP 설정에 넣는다.
4. Codex에서는 **Codex에 바로 연결**을 눌러 연결을 등록할 수 있다. Genesis가 관리하는 항목만 추가하고 기존 설정을 비공개 백업한다. 등록 후 Codex를 다시 열어 Genesis 도구가 표시되는지 확인한다.
5. 기존 연결을 계속 사용하면서 범위를 넓히려면 **모든 프로젝트 허용**을 누른다. 현재 프로젝트와 나중에 만드는 프로젝트에 같은 기능 권한을 적용한다.
6. **연결 해제**는 새 도구 호출을 차단하고 로컬 연결 파일과 Genesis에서 바로 등록한 Codex 설정을 정리한다. 이미 접수된 생성은 계속된다.

설정은 현재 설치의 전용 Node 절대경로를 command로, 배포된 `mcp/registration/launch.mjs --connection <설치별 연결 파일>`을 args로 만든다. 연결 파일은 설치별 데이터의 보호된 service/connections 안에 저장한다. 실행기는 앱 권한값으로 stdio 세션을 만든다. 에이전트 계정과 요금은 각 클라이언트에서 관리한다. Claude와 Antigravity는 로컬 MCP 설정을 제공하며 실제 클라이언트 연결 검증은 별도로 진행한다.

각 클라이언트에서 지원하는 로컬 연결 방식은 공식 문서에서 확인할 수 있다. [Codex MCP 설정](https://learn.chatgpt.com/docs/extend/mcp?surface=cli), [Claude Desktop MCP 설정](https://code.claude.com/docs/en/desktop), [Antigravity MCP 설정](https://antigravity.google/docs/mcp/).

검증 범위: 공백·한글·작은따옴표 경로의 실제 Node 파일, TOML 파서, 합성 계정 항목이 있는 임시 설정의 등록·삭제·백업·충돌 거부, 실제 SDK stdio 연결과 연결 중 권한 회수, 실제 브라우저의 좁은 창·다크 모드 표시를 확인한다. IPC의 상위 화면 검사와 임의 작업/경로 거부는 실제 핸들러를 호출하는 CPU 이벤트 fixture로 확인하며 네이티브 창 시험으로 보고하지 않는다. 사용자 전역 Codex 설정은 시험하지도 변경하지도 않는다.

TASK-07 통합 시험에서 TASK-06 편집 제공자의 기존 lifecycle `lock/active` 인터페이스 누락을 발견했다. 승인된 편집 제공자 파일 하나에 공식 경로 예외를 적용해 기존 작업 관리자의 잠금과 활성 작업을 그대로 노출했다. 별도 worker나 예약 상태를 만들지 않았다. 실제 service state와 idle shutdown을 다시 확인한다. TASK-06 기존 통과 기록과 이 수정·재검증 기록을 구분한다.
