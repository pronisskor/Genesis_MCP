# 기능별 MCP 사용 안내 — 0.1.19

실제 작업을 맡길 때는 [에이전트용 단일 설명서](../../MCP_AGENT_GUIDE.md)를 함께 전달합니다. 외부 영상의 일반 컷 편집은 HyperFrames(`genesis_edit`) 경로를 사용하며, 아래 기존 `cut` 경로와 구분합니다.

## 연결과 실행 준비

1. **설정 → 일반 → MCP 연결 허용**을 켠다. Codex 설정 폴더가 있으면 자동 등록한다. 다른 클라이언트의 등록 방법은 [연결 안내](client-setup.md)를 따른다.
2. `genesis_status {}`로 실행 서비스와 기능별 준비 상태를 읽는다. `backend_ready`가 될 때까지 기다린다. 시작 대기와 모델 미설치를 구분한다.
3. `genesis_projects`의 `list` 또는 `create`로 프로젝트 ID를 얻는다. 스위치를 켜면 앞으로 만드는 프로젝트를 포함해 모든 프로젝트와 기능을 사용할 수 있다.
4. `genesis_status.permissions.asset_roots`에서 허용 폴더 이름과 `root_id`를 읽고 `genesis_assets.import`로 해당 폴더 안의 상대 경로를 가져온다. 반환된 자료 ID를 사용한다. 새 자료는 앱 데이터의 `MCP/materials` 폴더에 둔다. 기존 연결값·인증키는 유지한다. 임의 절대 경로를 생성 요청에 넣지 않는다.
5. 요청 키는 작업마다 정하고 같은 작업을 다시 조회·재접수할 때 유지한다. `accepted=true`는 접수이며 완료가 아니다. `genesis_job.get`의 `completed`와 `genesis_results`의 저장 결과를 확인한다.

## 11개 도구

| 도구 | 사용할 수 있는 동작 |
|---|---|
| `genesis_status` | 연결·앱 버전·기능 준비·설치 가능 여부·허용 폴더 ID와 작업 권한 |
| `genesis_projects` | 허용 프로젝트 목록·상세·새 프로젝트 생성 |
| `genesis_assets` | 자료 목록·미리보기·허용 폴더에서 사진/음성/영상/자막 가져오기. 사진 표식은 `h3_reference_tag=CHAR/BG/PROP` |
| `genesis_draft` | 영상·이미지 초안 읽기·수정 |
| `genesis_queue` | 목록 조회·등록·연속 씬 등록·수정·순서 변경·시작·정지·선택 제거·다른 프로젝트에 복사 |
| `genesis_submit` | 영상·이미지·음성·노래·업스케일·기존 컷 편집 접수. 해당 기능이 준비된 경우 실행 |
| `genesis_job` | 작업 조회·명시적 취소. 연결 종료나 MCP 대기 취소와 구분 |
| `genesis_results` | 저장 결과 목록·상세·지원 결과의 썸네일. 기본 24개 단위 조회 |
| `genesis_video_action` | 같은 프로젝트의 H3 결과 다시 만들기 입력 복원·목록 추가·이어서 만들기 |
| `genesis_edit` | HyperFrames 편집안 생성·읽기·버전 수정·검증·미리보기·렌더 |
| `genesis_setup` | 기능별 설치 명세·진행 상태·허용된 기능 설치·설치 취소 |

`genesis_video_action.remake`는 입력을 복원한다. 새 생성은 `genesis_submit`이나 목록 시작으로 별도 접수한다. 다른 프로젝트에 목록을 복사할 때는 원본과 대상 프로젝트 권한이 모두 필요하다.

## 기능별 호출 순서

| 기능 | 호출 순서 | 필요한 준비 |
|---|---|---|
| H3 영상 | 사진 가져오기 → `genesis_submit(kind=video)` → `genesis_job.get(kind=video)` → 저장 결과 | `features.video.ready` |
| 이미지 | `genesis_submit(kind=image)` → 작업 조회 → 저장 결과 | `features.image.ready` |
| 음성 | `genesis_submit(kind=voice)` → 작업 조회 → `genesis_results.list(kind=voice)` | `features.voice.ready`. 기존 목소리를 쓸 때 같은 프로젝트의 `voice_id` 사용 |
| 노래 | `genesis_submit(kind=music)` → 작업 조회 → 저장 결과 | `features.music.ready`. 새 노래 설명과 필요하면 가사를 제공. 길이 10~120초 |
| HyperFrames 편집 | 영상/음성/자막 가져오기 → `genesis_edit.create` → `get/update` → `validate/preview` → `render` → `genesis_job.get(kind=editing)` → 결과 | `features.editing.ready`. 수정 시 현재 `expected_revision`과 새 `plan.revision` 사용 |
| 업스케일 | 자료 가져오기 → `genesis_submit(kind=upscale)` → 작업·결과 조회 | `features.upscale.ready`. H3 생성 안의 2배 확대 단계와 별도 기능 |
| 기존 컷 편집 | 영상 가져오기 → `genesis_submit(kind=cut, request.operation=analyze)` → 분석 작업 조회 → 반환된 분석/편집 ID로 `render` 접수 → 결과 | `features.cut.ready`. HyperFrames 수동 편집과 별도 엔진 |

연속 H3 씬은 [이어 만들기 안내](client-setup.md#h3-영상-여러-씬-이어-만들기)의 `add_sequence → start → list`를 사용한다. 사진 번호와 앞 씬 끝 프레임 삽입은 앱이 처리한다.

### 사진 종류 지정 예시

```json
{"action":"import","project_id":"PROJECT_ID","request_key":"background-import-1","kind":"image","root_id":"folder-1","relative_path":"장소/서재.png","h3_reference_tag":"BG"}
```

`PROJECT_ID`와 `folder-1`은 실제 조회한 값으로 바꾼다. `CHAR`는 캐릭터+의상, `BG`는 배경, `PROP`는 소품의 크기 설정을 사용한다. 표식은 프로젝트에 저장한 사본의 표시 이름에 붙이며 원본은 변경하지 않는다. 종류를 생략한 기존 요청도 그대로 사용할 수 있다.

## 설치 상태와 현재 제한

프로그램을 설치했다고 모델이 전부 설치되지는 않는다. `ready=false`이면 `setup.available`, `setup.reason`과 `genesis_setup.manifest`를 확인한다. 설치 권한과 `setup_features`는 사용자가 앱에서 따로 허용한다. 원치 않는 모델을 자동으로 받지 않는다.

0.1.19 공개 설치기는 영상·이미지·음성·노래·HyperFrames 선택 설치를 제공한다. **독립 업스케일·기존 컷 편집·자동 한국어 음성 인식은 검증된 Windows 선택 설치 구성이 아직 없으므로 준비 완료로 표시하지 않는다.** 이미 별도로 검증·연결된 실행환경이 있는 경우 그 준비 상태를 따른다. 편집 자막은 SRT/VTT/Whisper JSON을 가져올 수 있다.

## 오류를 받았을 때

| 코드 | 다음 동작 |
|---|---|
| `BACKEND_STARTING` | 기다린 뒤 `genesis_status` 재조회. 실행환경 중복 설치 금지 |
| `BACKEND_START_FAILED` | 앱을 다시 열어 실행 서비스 상태 확인 |
| `NEEDS_SETUP` | 선택한 기능의 준비와 설치 가능 여부 확인 |
| `PERMISSION_DENIED` | 앱의 프로젝트·기능·작업 권한 확인. 도구 인자로 권한을 늘릴 수 없음 |
| `BUSY` | 다른 작업 저장·정리 후 같은 키로 다시 접수 |
| `REQUEST_INTERRUPTED` | 기존 작업 ID로 조회하거나 같은 키·같은 입력으로 접수 기록 확인. 새 키로 중복 생성 금지 |
| `REQUEST_CONFLICT` | 같은 키에 다른 입력을 보냈음. 원래 입력과 요청 기록 확인 |
| `REVISION_CONFLICT` | 최신 편집안을 읽고 현재 버전을 기준으로 다시 수정 |
| `SERVICE_DRAINING` | 업데이트·설치 적용이 끝난 뒤 다시 연결 |

## 이번 점검의 검증 범위

공식 SDK stdio로 11개 도구 등록, 실제 앱 관리자에서 등록·목록·재요청·저장·취소·권한 회수·서비스 재시작을 검사한다. 연결 복구는 같은 SDK 연결을 유지한 상태에서 재현한다. H3 영상(3초, 기존 540p 프리셋, 6+1단계), 노래(10초)와 음성, HyperFrames는 실제 기존 모델/도구로 생성과 저장을 검사했다. H3 계산·모델·스텝·확대 설정과 노래 생성 그래프는 변경하지 않았다. 같은 조건의 전후 속도 비교는 수행하지 않았다. 이미지 계산은 모델이 없는 검사 PC에서 CPU fixture로 전송·등록·저장 경로를 검사하므로 GPU 화질 검증으로 간주하지 않는다. Windows 선택 설치가 미제공인 기능은 실제 실행 성공으로 보고하지 않는다. Claude Desktop·Antigravity 실제 앱과 다른 컴퓨터의 접속은 이 PC의 SDK 검사와 구분한다.

검사 스크립트는 `tests/mcp/protocol`, `tests/mcp/adapters`, `tests/mcp/e2e`, `tests/mcp/capability`에 있다. 실제 엔진 검사는 기존 파일의 명시적 경로를 담은 로컬 `paths.json`을 인자로 받는다. 모델·Python·엔진 전체를 복사하지 않는다. 로컬 경로와 시험 결과는 `build/mcp-capability-audit`에 저장하고 공개 소스에 넣지 않는다.
