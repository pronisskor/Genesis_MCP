# Genesis MCP — 에이전트용 사용 설명서

**Genesis MCP 0.1.19 기준입니다.** Codex·Claude·Antigravity 등 같은 PC의 로컬 MCP 클라이언트에 전달하는 문서입니다. PC마다 앱에서 만든 연결값을 사용합니다. 다른 PC의 실행 경로나 인증키를 그대로 쓰지 않습니다.

**설명서를 읽는 것과 MCP 서버를 연결하는 것은 별개입니다.** 0.1.19를 처음 설치하거나 이전 버전에서 업데이트하면 연결은 꺼져 있습니다. 사용자가 **설정 → 일반 → MCP 연결 허용**을 한 번 켜면 기존에 제한된 연결도 모든 프로젝트와 기능에 접근할 수 있습니다. 0.1.18까지는 해당 PC의 Genesis에서 연결을 만들고 클라이언트에 등록합니다. 등록 뒤 실제 `genesis_status` 호출이 성공해야 연결 확인을 마친 것입니다. 이미 정상 등록된 연결은 다시 만들지 않습니다.

## 1. 사용자가 에이전트에게 전달할 문장

```text
첨부한 MCP_AGENT_GUIDE.md를 읽고 Genesis MCP로 작업해.
먼저 연결 버전·허용 프로젝트·자료 폴더·기능 준비 상태를 실제 도구로 확인해.
대기 목록 등록이나 생성은 이 문서의 MCP 도구로 진행하고,
프로젝트 파일·DB를 직접 고치거나 genesis_queue.py로 우회 등록하지 마.
장면의 세부 연출과 필요한 컷 구성은 네가 설계해.
등록 완료·생성 파일 저장 완료·영상 내용 검수를 구분해서 보고해.
```

이 문서는 에이전트에게 한 번 첨부하거나 내용을 전달해야 합니다. **MCP 연결만으로 이 파일이나 별도의 연출 스킬이 자동 로드된다고 가정하지 마세요.** 실제 사용할 수 있는 도구 목록과 입력 스키마가 우선입니다.

### 도구가 안 보일 때 — 모델 설치보다 먼저 확인

“현재 대화에 Genesis 도구가 없다”는 것은 음악·영상 모델 미설치와 다른 단계입니다. 없는 도구로 설치를 시도하거나, 단순히 사용자에게 같은 버튼을 다시 누르라고 반복하지 않습니다.

1. 호스트에 실제 도구 검색 기능이 있다면 `genesis_status`·`genesis_setup`을 검색합니다. 처음 보이는 도구 목록에 없다는 이유만으로 미등록을 단정하지 않습니다. 지원하지 않는 검색 도구를 만들어 호출하지도 않습니다.
2. **Codex 로컬 셸을 사용할 수 있으면** `codex mcp list`로 그 PC·사용자의 등록 목록을 확인합니다. 이 명령은 등록 확인이며 현재 대화에 도구가 로드됐다는 증거는 아닙니다. CLI가 없거나 실행할 수 없으면 그 사실을 구분해서 보고합니다.
3. Genesis 항목이 있으면 활성 여부와 등록된 `command`, 실행기, `--connection` 파일의 존재를 확인합니다. `CODEX_HOME`을 따로 쓰는지, 프로젝트 설정에서 비활성화하거나 도구를 제한하는지도 확인합니다. 계정 키·환경 변수·연결 파일의 비밀값을 출력하지 않습니다.
4. **등록 없음**, **MCP 실행 도구 없음**, **연결 파일 없음**, **서버 시작 실패**, **현재 대화에만 미노출**을 구분합니다. 경로나 실행기가 없다고 음악 모델 전체를 다시 설치하지 않습니다. 권한 파일을 직접 만들거나 인증값을 다른 PC에서 가져오지 않습니다.
5. 등록이 없으면 해당 PC의 Genesis에서 MCP 연결 허용이 켜져 있는지 확인합니다. 기존 등록과 파일은 정상인데 대화에만 도구가 없으면 클라이언트의 서버 재연결 또는 클라이언트 재실행 후 다시 확인합니다. 에이전트가 현재 대화에 도구를 임의로 추가할 수 있다고 약속하지 않습니다.
6. 도구가 나타난 뒤 `genesis_status`를 실제 호출하고, 그다음에만 음악 등 해당 기능의 `ready`와 설치 상태를 확인합니다. 여기까지 확인하기 전에는 연결 복구나 시험곡 생성을 완료했다고 보고하지 않습니다.

등록 확인 명령의 공식 기준: [Codex MCP 설정과 조회](https://learn.chatgpt.com/docs/extend/mcp?surface=cli). ChatGPT·Claude·Antigravity의 연결 등록은 각 호스트의 MCP 설정을 사용하며 Codex 등록과 동일하다고 가정하지 않습니다.

## 2. 연결 직후 확인

1. 실제 도구 목록에서 `genesis_status` 등 `genesis_` 도구를 찾습니다. 클라이언트가 붙인 서버 접두어는 설치마다 다르므로 고정하지 않습니다.
2. `genesis_status {}`를 호출합니다. 다음 값을 확인합니다.

| 값 | 판단 |
|---|---|
| `version` | 실행 중인 앱 버전. 이 문서의 새 입력은 0.1.18 이상에서 사용합니다. 구버전이면 사용자에게 앱 업데이트를 안내합니다. |
| `backend_ready` | 앱 실행 서비스 준비 여부. `BACKEND_STARTING`이면 기다렸다가 재조회합니다. |
| `features.<기능>.ready` | 해당 기능을 실제로 실행할 준비가 되었는지 확인합니다. 도구가 보이는 것만으로 준비 완료가 아닙니다. |
| `permissions.project_scope`·`projects` | 허용 프로젝트. `all`은 앞으로 만드는 프로젝트도 포함합니다. |
| `permissions.rights`·`features` | 조회·등록·생성·취소·편집 등 허용 동작과 기능입니다. |
| `permissions.asset_roots` | 사용자가 허용한 자료 폴더의 이름과 `root_id`입니다. |
| `permissions.allow_create`·`setup_features` | 새 프로젝트 생성과 기능 설치의 허용 범위입니다. |

3. 앱 업데이트 뒤 예전 도구 정보가 남아 있거나 연결이 실패하면 클라이언트의 Genesis 연결을 한 번 다시 연결하거나 클라이언트를 다시 엽니다. **정상인 연결키를 새로 만들 필요는 없습니다.**
4. 0.1.19부터는 **설정 → 일반 → MCP 연결 허용** 하나로 모든 프로젝트와 기능을 허용합니다. Codex 설정 폴더가 있으면 자동 등록됩니다. 다른 클라이언트는 앱 데이터의 `service/mcp-client.json`을 사용합니다. 새 자료는 `MCP/materials` 폴더에 두며 기존 허용 폴더도 유지됩니다. 끄면 모든 연결의 후속 요청이 차단되고 이미 접수된 작업은 계속됩니다.
5. 앱 창이 닫혀 있는지만 보고 사용 불가라고 판단하지 않습니다. 실제 MCP 상태를 조회합니다. 연결이 실패해도 파일 직접 등록으로 대신하지 않습니다.

아래 JSON은 `tool`과 `arguments`로 호출을 표시한 **설명용 형식**입니다. 실제 클라이언트에서는 해당 도구에 `arguments` 내용만 전달합니다. `PROJECT_ID`, `JOB_ID`, `EDIT_ID`, `RESULT_ID`, 예시의 `folder-1`과 자료 ID는 반드시 실제 조회·응답 값으로 바꿉니다. `request_key`는 영문·숫자 및 `_.:-`로 구성하며 같은 작업의 재조회·재시도에는 같은 키와 같은 입력을 유지합니다.

```json
{"tool":"genesis_status","arguments":{}}
```

```json
{"tool":"genesis_projects","arguments":{"action":"list","limit":24}}
```

동일 제목의 프로젝트가 여러 개일 수 있으므로 ID와 내용을 대조합니다. 페이지가 더 있으면 반환된 `next_offset`으로 이어 조회합니다. 없는 프로젝트를 새로 만들 때는 `allow_create`와 등록 권한이 있어야 합니다.

```json
{"tool":"genesis_projects","arguments":{"action":"create","request_key":"project-001","name":"작품 제목"}}
```

## 3. 사진·음성·영상 가져오기

먼저 `genesis_assets.list`로 이미 등록된 자료를 확인합니다. 필요할 때만 허용 폴더의 파일을 가져옵니다. 경로는 **허용 폴더 안의 상대 경로**입니다. 임의 절대 경로나 `..` 경로는 사용하지 않습니다.

```json
{"tool":"genesis_assets","arguments":{"action":"list","project_id":"PROJECT_ID","limit":24}}
```

```json
{"tool":"genesis_assets","arguments":{"action":"import","project_id":"PROJECT_ID","request_key":"photo-character-001","kind":"image","root_id":"folder-1","relative_path":"인물/주인공.png","h3_reference_tag":"CHAR"}}
```

| 자료 용도 | 입력과 사용할 반환값 |
|---|---|
| 캐릭터+의상 사진 | `kind=image`, `h3_reference_tag=CHAR`. 반환된 `asset_id`(예: `input:0`) 사용 |
| 배경 사진 | `kind=image`, `h3_reference_tag=BG` |
| 소품 사진 | `kind=image`, `h3_reference_tag=PROP` |
| H3 참조 음성 | `kind=audio`, `purpose=h3_reference`. 반환된 **`h3_audio_reference_id`**를 영상 요청의 `h3_audio_reference_ids`에 넣음 |
| 음성 복제용 참조 | `kind=audio`, `purpose=voice_reference`. 반환된 **`voice_id`** 사용 |
| 편집용 외부 영상 | `kind=video`, `purpose=editing`. 반환된 `asset_id`(예: `media:…`) 사용 |
| 편집용 음성·음악 | `kind=audio`, `purpose=editing`. 반환된 `asset_id` 사용 |
| 편집용 자막 | `kind=subtitle`, `purpose=editing`. SRT/VTT/Whisper JSON 지원 |

사진 표식은 프로젝트에 저장하는 사본에 반영됩니다. 종류별 자동 크기와 고급 설정을 사용하며 원본 파일은 바꾸지 않습니다. 사용자의 크기 설정·레퍼런스 순서를 임의로 바꾸지 않습니다. 사진 내용 확인이 필요하면 `genesis_assets.get`으로 미리보기를 받습니다.

```json
{"tool":"genesis_assets","arguments":{"action":"get","project_id":"PROJECT_ID","asset_id":"input:0"}}
```

```json
{"tool":"genesis_assets","arguments":{"action":"import","project_id":"PROJECT_ID","request_key":"video-import-001","kind":"video","purpose":"editing","root_id":"folder-1","relative_path":"원본/촬영영상.mp4"}}
```

## 4. 영상 한 편 생성 또는 대기 목록 등록

사용자가 앱에서 설정해 둔 초안은 `genesis_draft.get`으로 읽을 수 있습니다. `update`는 초안 저장이며 **대기 목록 등록이나 생성 시작이 아닙니다.** 기존 대기 항목의 변경은 별도로 `genesis_queue.update`를 사용합니다.

```json
{"tool":"genesis_draft","arguments":{"action":"get","project_id":"PROJECT_ID","kind":"video"}}
```

```json
{"tool":"genesis_draft","arguments":{"action":"update","project_id":"PROJECT_ID","request_key":"draft-c01-v1","kind":"video","request":{"model_id":"minimax-h3","prompt":"The adult character in <Picture 1> looks toward the doorway.","reference_image_paths":["input:0"],"duration_seconds":5}}}
```

수정할 때는 실제로 읽은 초안에 필요한 변경값을 합쳐 전달합니다. 위 예시에 없는 기존 설정을 임의로 버리거나 기본값으로 덮지 않습니다.

아래 5초·720p·6+1은 입력 형식 예시입니다. 실제 작업에서는 사용자 설정과 장면 길이를 사용합니다. 시험용으로 줄인 계산 횟수를 본 작업에 그대로 적용하지 않습니다. 사진 순서와 프롬프트의 `<Picture N>`을 일치시킵니다. 일반 H3 생성의 현재 실행 경로는 최소 3초이며, 연속 생성은 아래 별도 조건을 따릅니다.

**바로 생성:**

```json
{"tool":"genesis_submit","arguments":{"project_id":"PROJECT_ID","request_key":"video-c01-v1","kind":"video","request":{"model_id":"minimax-h3","prompt":"Use the adult character in <Picture 1>. The character turns toward the doorway and stops.","reference_image_paths":["input:0"],"duration_seconds":5,"resolution":{"preset":"720p","ratio":"16:9"},"upscale_factor":2,"h3_first_pass_steps":6,"h3_refine_steps":1}}}
```

**등록만 요청받은 경우:** 생성하지 않고 `genesis_queue.add`로 저장한 뒤 목록을 확인합니다.

```json
{"tool":"genesis_queue","arguments":{"action":"add","project_id":"PROJECT_ID","request_key":"queue-c01-v1","entry":{"kind":"video","title":"C01 — 문을 바라보는 인물","request":{"model_id":"minimax-h3","prompt":"Use the adult character in <Picture 1>. The character turns toward the doorway and stops.","reference_image_paths":["input:0"],"duration_seconds":5,"resolution":{"preset":"720p","ratio":"16:9"},"h3_first_pass_steps":6,"h3_refine_steps":1}}}}
```

```json
{"tool":"genesis_queue","arguments":{"action":"list","project_id":"PROJECT_ID","limit":24}}
```

`queue.list`는 프롬프트 **요약과 글자 수**를 반환합니다. 목록 조회만으로 프롬프트 전문을 다시 읽어 대조했다고 보고하지 않습니다. 등록할 전문과 입력값을 작업 기록에 유지하고, 생성 뒤에는 `genesis_results.get`의 `generation_input`을 확인할 수 있습니다.

생성 시작까지 요청받았을 때만 목록을 시작합니다. **기존 대기 항목도 함께 실행될 수 있으므로 전체 목록과 순서를 먼저 확인합니다.**

```json
{"tool":"genesis_queue","arguments":{"action":"start","project_id":"PROJECT_ID","request_key":"queue-run-001"}}
```

대기 항목 수정은 `update`의 `item_id`와 `entry`를 사용합니다. 사용자 변경값을 명시적으로 전달하고 저장 목록에서 길이·단계·사진 순서를 다시 확인합니다. 다른 프로젝트 복사는 양쪽 프로젝트 권한이 필요합니다.

```json
{"tool":"genesis_queue","arguments":{"action":"copy","project_id":"PROJECT_ID","target_project_id":"TARGET_PROJECT_ID","position":"back","request_key":"copy-queue-001"}}
```

## 5. 여러 씬 자동 이어 만들기

`genesis_queue.add_sequence`에 **씬 2~24개**를 순서대로 넣은 뒤 `start`를 한 번 호출합니다. 일반 독립 컷을 무조건 이어 만들기로 바꾸지는 않습니다.

- 첫 씬은 사진 1~9장, 이어지는 씬은 직접 첨부 사진 최대 8장입니다. 이어지는 씬은 5초 이상입니다.
- **등록할 때 `<Picture 1>`을 비워 두지 않습니다.** 각 씬에 직접 첨부한 사진을 1번부터 참조합니다.
- 생성 시 앱이 앞 씬의 저장된 마지막 프레임을 다음 씬의 1번에 넣고, 직접 첨부 사진과 프롬프트 번호를 한 칸씩 옮깁니다.
- 전달 사진은 그 씬의 **배경 사진 크기 설정**을 사용합니다. 해상도·확대 배율은 앞 씬을 따르며, 길이·계산 단계·시드·첨부 음성은 씬별 등록값을 사용합니다.
- 씬별 MP4가 각각 저장됩니다. 하나의 최종 영상으로 연결하려면 HyperFrames 편집을 별도로 합니다.

```json
{"tool":"genesis_queue","arguments":{"action":"add_sequence","project_id":"PROJECT_ID","request_key":"sequence-001","scenes":[{"title":"C01 — 출발","request":{"prompt":"The character in <Picture 1> walks toward the doorway.","reference_image_paths":["input:0"],"duration_seconds":5}},{"title":"C02 — 반응","request":{"prompt":"The character in <Picture 1> turns back toward the room.","reference_image_paths":["input:0"],"duration_seconds":5}}]}}
```

등록 후 `queue.list`로 연결 관계와 순서를 확인하고 시작합니다. 한 씬이 실패하면 다음 씬은 대기합니다. 실패 원인과 입력을 고친 뒤 **새 실행 요청 키**로 `start`하면 완료한 씬을 건너뛰고 진행합니다. 같은 입력의 통신 재시도와 실패 수정 후 새 실행은 구분합니다.

## 6. 이미지·음성·노래 생성

모두 `genesis_submit → genesis_job.get → genesis_results.list/get` 순서입니다. 해당 기능의 `ready`를 먼저 확인합니다. 음성과 노래는 현재 `genesis_queue.add`의 지원 종류가 아니므로 그 도구에 억지로 넣지 않습니다.

```json
{"tool":"genesis_submit","arguments":{"project_id":"PROJECT_ID","request_key":"image-001","kind":"image","request":{"prompt":"An empty sunlit study with a wooden desk.","width":1024,"height":1024}}}
```

```json
{"tool":"genesis_submit","arguments":{"project_id":"PROJECT_ID","request_key":"speech-001","kind":"voice","request":{"mode":"speech","text":"오늘 이야기를 시작하겠습니다.","gender":"female","age":"40s","style_preset":"calm"}}}
```

기존 목소리·참조 음성을 쓰면 같은 프로젝트에 속한 실제 `voice_id`를 지정합니다. 임의 ID를 만들거나 다른 프로젝트의 음성을 그대로 참조하지 않습니다.

```json
{"tool":"genesis_submit","arguments":{"project_id":"PROJECT_ID","request_key":"music-001","kind":"music","request":{"caption":"An original quiet instrumental with warm piano and soft ambient textures.","instrumental":true,"duration_seconds":10,"language":"unknown"}}}
```

노래 길이 입력 범위는 10~120초입니다. 기존 곡을 재현하라는 예시가 아니라 새 음악 설명의 입력 예시입니다.

## 7. 외부 영상도 HyperFrames로 편집

**이미 생성한 영상이 아니어도 됩니다.** `genesis_assets.import(kind=video, purpose=editing)`로 가져오고, 반환된 자료 ID를 사용합니다. 새 영상 생성 모델을 실행할 필요는 없지만 HyperFrames 실행 도구가 준비돼 있어야 합니다.

1. 자료 가져오기 또는 기존 자료 조회.
2. `genesis_edit.create`로 편집안 생성.
3. 반환된 `plan`과 현재 `revision` 확인.
4. 필요한 구간·순서·자막·음성을 수정하고 `update`.
5. `validate`, 필요 시 `preview`.
6. `render` 후 `genesis_job.get(kind=editing)`과 저장 결과 확인.

아래 `media:111…`은 예시입니다. **실제로 반환된 자료 ID**로 바꿉니다.

```json
{"tool":"genesis_edit","arguments":{"action":"create","project_id":"PROJECT_ID","request_key":"edit-create-001","asset_ids":["media:11111111111111111111111111111111"],"name":"편집본"}}
```

```json
{"tool":"genesis_edit","arguments":{"action":"get","project_id":"PROJECT_ID","edit_id":"EDIT_ID"}}
```

예를 들어 **6초 이상인 원본**의 0~2초와 4~6초만 연결하려면, 반환된 전체 편집안의 구간을 아래처럼 수정합니다. 다른 구간이나 자막이 이미 있으면 필요한 부분을 유지합니다. `in/out`은 원본 시간, `timeline_start`는 편집 결과에서 시작할 시간입니다.

```json
{"tool":"genesis_edit","arguments":{"action":"update","project_id":"PROJECT_ID","request_key":"edit-update-002","edit_id":"EDIT_ID","expected_revision":1,"plan":{"schema_version":1,"project_id":"PROJECT_ID","revision":2,"intent":"중간 2초를 제외하고 두 구간 연결","viewport":{"width":1280,"height":720},"fps":24,"clips":[{"id":"clip-0","asset_id":"media:11111111111111111111111111111111","in":0,"out":2,"timeline_start":0,"volume":1,"layout":"contain"},{"id":"clip-1","asset_id":"media:11111111111111111111111111111111","in":4,"out":6,"timeline_start":2,"volume":1,"layout":"contain"}],"captions":[],"music":[],"output":{"name":"편집본","format":"mp4"}}}}
```

`expected_revision`에는 실제 현재 버전을, `plan.revision`에는 그 다음 버전을 넣습니다. `REVISION_CONFLICT`이면 최신 편집안을 다시 읽고 수정합니다. 원본 길이를 넘는 구간이나 편집 길이를 넘는 자막은 허용되지 않습니다.

```json
{"tool":"genesis_edit","arguments":{"action":"validate","project_id":"PROJECT_ID","edit_id":"EDIT_ID","revision":2}}
```

```json
{"tool":"genesis_edit","arguments":{"action":"preview","project_id":"PROJECT_ID","edit_id":"EDIT_ID","revision":2}}
```

```json
{"tool":"genesis_edit","arguments":{"action":"render","project_id":"PROJECT_ID","request_key":"edit-render-002","edit_id":"EDIT_ID","revision":2}}
```

MCP `preview`는 대표 이미지와 미리보기 정보입니다. 앱의 재생 미리보기와 구분하고, 대표 이미지 한 장만 보고 편집 전체 재생이나 액션 동작을 확인했다고 하지 않습니다. 임의 HTML·JavaScript를 편집 요청에 넣지 않습니다.

## 8. 작업·저장 결과 확인과 취소

```json
{"tool":"genesis_job","arguments":{"action":"get","project_id":"PROJECT_ID","kind":"video","job_id":"JOB_ID"}}
```

음성은 `kind=voice`, 노래는 `music`, HyperFrames 출력은 **`editing`**으로 조회합니다. 접수 응답의 `accepted=true`는 완료가 아닙니다. `completed`가 된 뒤 저장 결과와 요청한 기능·프로젝트가 맞는지 확인합니다.

```json
{"tool":"genesis_results","arguments":{"action":"list","project_id":"PROJECT_ID","kind":"all","limit":24}}
```

```json
{"tool":"genesis_results","arguments":{"action":"get","project_id":"PROJECT_ID","result_id":"RESULT_ID"}}
```

```json
{"tool":"genesis_results","arguments":{"action":"thumbnail","project_id":"PROJECT_ID","result_id":"RESULT_ID","max_edge":512}}
```

생성 중 명시적으로 중지할 때만 아래를 사용합니다. MCP 연결 종료·응답 대기 취소는 이미 접수된 작업을 중지하지 않습니다.

```json
{"tool":"genesis_job","arguments":{"action":"cancel","project_id":"PROJECT_ID","request_key":"cancel-job-001","kind":"video","job_id":"JOB_ID"}}
```

```json
{"tool":"genesis_queue","arguments":{"action":"stop","project_id":"PROJECT_ID","request_key":"stop-queue-001"}}
```

같은 H3 결과를 다시 만들 때 `genesis_video_action.remake`는 **입력 복원**입니다. 이 호출 자체가 새 생성을 시작하지는 않습니다. 반환된 입력을 확인·수정한 뒤 새 생성이나 대기 목록 등록을 요청합니다.

```json
{"tool":"genesis_video_action","arguments":{"action":"remake","project_id":"PROJECT_ID","request_key":"remake-input-001","result_id":"RESULT_ID"}}
```

## 9. 기능 설치·업데이트·오류 대응

```json
{"tool":"genesis_setup","arguments":{"action":"manifest","feature":"hyperframes"}}
```

```json
{"tool":"genesis_setup","arguments":{"action":"status","feature":"hyperframes"}}
```

`manifest`의 설치 가능 여부·사유·최대 다운로드 크기를 확인합니다. 설치는 사용자가 선택하고 허용한 기능만 진행합니다. `permissions.setup_features`와 설치 권한이 없으면 사용자에게 해당 기능만 안내합니다. 전체 모델을 한꺼번에 설치하지 않습니다.

```json
{"tool":"genesis_setup","arguments":{"action":"install","feature":"hyperframes","request_key":"setup-editing-001"}}
```

```json
{"tool":"genesis_setup","arguments":{"action":"cancel","feature":"hyperframes","request_key":"cancel-setup-editing-001"}}
```

| 오류 | 다음 행동 |
|---|---|
| `BACKEND_STARTING` | 기다린 뒤 상태 재조회. 모델 설치 오류로 오해하지 않음 |
| `BACKEND_START_FAILED` | 앱 실행 서비스 시작 실패로 보고하고 로그 확인을 안내 |
| `NEEDS_SETUP` | 필요한 기능의 설치 명세·준비 상태 확인 |
| `PERMISSION_DENIED` | 부족한 권한을 구체적으로 안내. 직접 파일 등록으로 우회하지 않음 |
| `REQUEST_INTERRUPTED` | 기존 작업 ID 또는 같은 키·같은 입력으로 접수 기록 확인. 새 키로 중복 제출하지 않음 |
| `REQUEST_CONFLICT` | 같은 키에 다른 입력을 보냈는지 확인. 같은 작업인지 새 수정 작업인지 구분 |
| `BUSY` | 실제 진행 중인 작업을 확인하고 기다림. 임의로 종료하지 않음 |
| `REVISION_CONFLICT` | 최신 편집안 재조회 후 수정 |
| `SERVICE_DRAINING` | 설치·업데이트 적용이 끝난 뒤 다시 연결 |

프로그램 업데이트는 **앱 정보 → 업데이트 확인 → 사용자가 업데이트 클릭** 순서입니다. MCP 연결이나 앱 시작만으로 업데이트를 다운로드·적용하는 방식이 아닙니다.

## 10. 현재 범위와 완료 보고

- **일반 영상 편집의 기본 경로는 HyperFrames(`genesis_edit`)입니다.** 기존 `kind=cut`는 음성 분석 기반의 별도 구형 경로이므로 일반 자르기·연결 작업에 사용하지 않습니다.
- 0.1.19부터 화면의 편집 탭은 HyperFrames를 사용합니다. 기존 `cut` 호출은 해당 기능의 준비 상태를 먼저 확인합니다.
- 독립 업스케일·기존 컷 편집·자동 한국어 음성 인식의 검증된 Windows 선택 설치 구성은 현재 미제공입니다. H3 생성 안의 확대 단계와 독립 업스케일 탭은 구분합니다. `ready=false`인 기능을 사용 가능하다고 보고하지 않습니다.
- Singularity 모델 선택 기능과 자동 연출·동작 합격 판정 기능은 아직 추가하지 않았습니다. 모델을 바꾸었다거나 영상 검수를 자동으로 통과했다고 가정하지 않습니다.
- 사용자가 장면의 목표를 주면 동작·구도·컷 구성을 에이전트가 설계합니다. 불필요한 세부 동작 지시를 사용자에게 되묻지 않습니다. 확정된 이야기·인물·대사는 보존하고 필요한 정보가 실제로 빠졌을 때만 묻습니다.
- **등록 완료 / 파일 저장 완료 / 내용 검수 완료**를 구분합니다. 영상 재생·분석 수단이 실제로 있을 때 동작·대사·연속성을 확인합니다. 대표 이미지밖에 확인하지 못했으면 동작 검수는 미완료로 적습니다. 같은 실패를 이유 없이 반복 생성하지 않습니다.
- MCP 도구가 아니라 `genesis_queue.py`, 로컬 JSON/DB 직접 쓰기, 비공개 백엔드 직접 호출로 등록했다면 **MCP 작업으로 보고할 수 없습니다.** 이것은 이 문서의 작업 방식이며, 앱 밖의 직접 수정을 기술적으로 전부 차단했다는 보안 보장은 아닙니다.

최종 보고에는 **실제로 호출한 도구, 프로젝트·항목·작업·결과 ID, 저장 상태, 내용 검수 여부, 남은 문제** 중 필요한 내용을 짧게 적습니다. 계정·인증키·연결 파일 내용을 보고서에 넣지 않습니다.

별도로 검증·연결된 환경에서 **`features.upscale.ready=true`인 경우에만** 독립 업스케일을 다음 형식으로 접수할 수 있습니다. 아래 예제가 있다는 이유로 미준비 환경에서 실행하거나 임의 실행환경을 설치하지 않습니다.

```json
{"tool":"genesis_submit","arguments":{"project_id":"PROJECT_ID","request_key":"upscale-001","kind":"upscale","request":{"source_id":"media:11111111111111111111111111111111","operation":"video","sizing":"scale","scale":2,"keep_aspect":true,"quality":"high"}}}
```

## 11. 도구 빠른 찾기

| 도구 | 주요 동작 |
|---|---|
| `genesis_status` | 연결·버전·권한·기능 준비 상태 |
| `genesis_projects` | `list/get/create` |
| `genesis_assets` | `list/get/import` |
| `genesis_draft` | 영상·이미지 `get/update` |
| `genesis_queue` | `list/add/update/add_sequence/reorder/start/stop/remove/copy` |
| `genesis_submit` | 준비된 영상·이미지·음성·노래 등의 직접 접수 |
| `genesis_job` | `get/cancel` |
| `genesis_results` | `list/get/thumbnail` |
| `genesis_video_action` | H3 `remake/queue/continue`. 연속 씬 자동 생성은 5절을 우선 사용 |
| `genesis_edit` | HyperFrames `create/get/update/validate/preview/render` |
| `genesis_setup` | `manifest/status/install/cancel` |
