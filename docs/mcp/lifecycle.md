# 단일 서비스와 설치 분리
구현 단계: TASK-02. 실제 검사 결과는 service-result.json 및 code-edit 실행 기록으로 구분한다.

- 제품: Genesis MCP / com.genesis.mcp / 원본 기준 0.2.8, 새 제품 버전 0.1.0.
- 엔진 판별: minimax-h3-16gb 유지. 업데이트 캐시는 GenesisMCPUpdates로 분리하고 기존 Genesis_newPY 업데이트 도우미를 새 실행 경로에서 호출하지 않는다. 전용 도우미의 실제 게시/적용은 TASK-09에서 검증한다.
- 데이터: 기본 LocalAppData의 GenesisMCP/설치해시. 이전 앱의 GENESIS_DATA_ROOT를 그대로 상속하지 않는다.
- 설치별 broker가 Python을 소유하며 큐·음성·음악은 실제 create_app의 같은 작업 관리자를 공유한다. 앱 창을 닫으면 해당 설치에서 진행 중인 작업을 취소하고, Python과 broker가 종료된 뒤 앱도 종료한다.
- 연결 파일은 사용자 전용 디렉터리에 저장한다. 포트는 loopback, 세션 토큰은 로그나 MCP 결과에 넣지 않는다.
- Python 없는 상태에서도 서비스는 상태를 응답한다. 실제 생성 요청은 NEEDS_SETUP이며 성공으로 표시하지 않는다.
- MCP 연결이 끊기거나 세션만 반납되면 이미 접수한 작업·큐·설치를 유지한다. 명시적인 앱 창 종료에서는 진행 중인 설치 다운로드를 취소하고, 파일 적용이 이미 시작됐으면 적용을 마친 뒤 종료한다.
- broker가 중단돼도 Python이 살아 있으면 설치 식별과 인증된 상태 응답을 확인해 다시 연결한다. 다른 프로세스를 종료하거나 새 생성 엔진을 중복 시작하지 않는다.
- Windows stdio는 실제 프로그램 EXE를 복사한 격리된 transport probe로 확인했다. GUI EXE는 정상 종료했지만 리디렉션된 stdout이 비어 있어 MCP 전송으로 사용하지 않는다. 공식 SHA256으로 고정한 전용 Node 24.24.0을 MCP 연결의 실행 파일로 선택한다. 설치는 명시적인 기능 준비에서만 수행하며 시스템 PATH·Node·Python을 변경하지 않는다.
- 전용 Node의 한글 표준 입출력·stderr 분리는 실제 node.exe로 확인한다. 이 단계의 바이트 왕복 검증은 TASK-04의 공식 MCP SDK 연결 시험과 다르다. EXE의 headless 서비스 시작·종료도 별도 검사한다.
- Windows에서 Python은 숨겨진 독립 프로세스 그룹으로 시작한다. 서비스 강제 중단 때문에 공유 콘솔이 닫혀 Python까지 종료되던 실패를 재현한 뒤 분리했으며, 새 서비스는 비공개 기록과 실제 인증 응답으로 같은 PID를 이어받는다.
- headless 서비스와 MCP 진입점은 렌더러·내장 로그인 UI를 로드하기 전에 선택한다. HyperFrames 전용 Node 등 추가 선택 도구는 별도 기능 설치로 다룬다.

CPU 수명 시험은 실제 CacheAwareJobs에 작은 PNG 작성 제공자만 주입한다. GPU 모델을 실행하거나 실제 이미지/영상 생성 성능을 측정한 결과로 보고하지 않는다. 프로그램 소스·계산 엔진·공통 Python 원본은 유지한다.

검증 이력: TASK-02 첫 공식 범위 검사는 다른 작업의 Genesis_Hyperframes 생성 파일·ZIP과 원본 Graphify 조회 캐시 변경을 감지해 동작 시험을 실행하지 않았다. 이후 격리된 수명 시험에서 EXE 전송 한계, 강제 종료 때 exitCode가 null인 시험 관찰 오류, Windows 콘솔 공유 문제를 각각 확인했다. 실패를 성공으로 덮어쓰지 않으며 공식 통과 여부는 code-edit 기록을 따른다.

