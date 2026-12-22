# Genesis MCP 설치와 구성 파일

Genesis_newPY 0.2.8을 바탕으로 만든 독립 버전입니다. 기존 Genesis_newPY와 Genesis_Hyperframes 설치본, 프로젝트, 모델 및 업데이트 채널을 공유해 덮어쓰지 않습니다.

설치 EXE에는 Windows 프로그램 실행 파일과 코드가 들어갑니다. 설치 화면에서 드라이브와 폴더를 선택합니다. 기본 위치는 `%LOCALAPPDATA%/Programs/GenesisMCP`입니다. 새 설치의 실행 파일은 선택한 폴더의 `app`, Python·Node.js·모델·프로젝트는 그 아래 `data`에 저장합니다. 기존 설치는 기존 자료 경로를 계속 사용합니다.

설치 후에는 Genesis 메인 화면이 열립니다. 필요한 기능의 탭에서 다운로드 및 설치를 누르면 해당 기능의 파일을 받습니다. 기본 실행환경은 CPython 3.13.18과 앱 제어용 라이브러리입니다. MCP 연결 화면에서 도구를 준비하면 Node.js 24.24.0을 설치합니다. 영상·이미지·음성·노래는 공통 Python에 PyTorch 2.10.0+cu130과 필요한 라이브러리를 추가합니다. 설치 완료 후에는 준비 기록을 사용합니다. 공통 환경 교체는 진행 중인 작업이 끝난 뒤 적용합니다.

비디오 생성 탭은 MiniMax H3를 사용합니다. 새 프로젝트에서도 H3 모델이 없으면 준비 안내를 표시합니다. 이전 LTX 영상은 프로젝트에서 계속 재생할 수 있습니다. 이전 LTX 생성 대기 항목을 다시 사용하려면 목록에서 열어 H3 설정을 확인하고 저장하세요.

GPU 기능은 Windows에 설치된 호환 NVIDIA 그래픽 드라이버를 사용합니다. PyTorch 휠에서 받는 CUDA 실행 라이브러리와 그래픽 드라이버는 별개이며, 이 설치기는 시스템 드라이버를 변경하지 않습니다.

선택 설치 명세는 `scripts/mcp/distribution/catalog.json`입니다. 각 다운로드의 정확한 URL·버전·용량·SHA256·상위 라이선스 링크를 고정합니다. 큰 라이브러리는 PyPI/PyTorch, 모델은 고정된 Hugging Face 커밋에서 받습니다. CPython 3.13.18 Windows SDK는 이전에 검증한 Genesis SDK의 출처·핵심 파일 해시를 보존한 별도 소형 구성입니다. python.org에 없는 Windows 배포 파일을 있다고 가정하지 않습니다.

PyAV 18.1.0 Windows 휠은 오디오 사용자 채널 배열의 이중 해제 문제로 상위 배포에서 철회됐습니다. 새 설치 명세만 18.1.1로 고정합니다. 기존 Genesis_newPY 환경은 변경하지 않습니다. 기존 패키지의 등록된 Python·설정 파일을 RECORD와 비교한 검사에서는 추가 호환 패치가 발견되지 않았습니다. 별도 H3/TTS 패키지와 공통 사용자 코드는 기존 검증 바이트를 별도 구성으로 보존합니다.

HyperFrames는 0.10.46, Chromium은 158.0.8127.107, FFmpeg/FFprobe는 9.0.1입니다. 공식 고정 Node·브라우저와 잠긴 npm 의존성·라이선스를 포함한 도구 구성을 선택 설치합니다. GPU용 Torch를 편집 때문에 자동 설치하지 않습니다. Windows에서 검증되지 않은 업스케일·기존 컷 엔진·자동 한국어 ASR은 설치 가능하다고 표시하지 않습니다. SRT/VTT/Whisper JSON 자막 가져오기는 지원합니다.

다운로드 중 취소하면 부분 파일을 남겨 재시도에 사용합니다. 일시적인 연결 끊김·응답 지연·서버 오류는 파일별 최대 3번까지 이어받으며, 사용자 취소나 해시 불일치는 자동 재시도하지 않습니다. 크기와 SHA256을 확인한 파일만 적용합니다. 공간 부족, 서버 오류, 해시 불일치는 완료로 처리하지 않습니다. 임시 환경을 검증한 뒤 생성이 없는 시점에 현재 환경을 교체합니다. 중단 기록·이전 환경을 보존하고 다음 시작에서 복구합니다. 모델은 검증 후 최종 위치로 옮겨 다운로드 캐시와 이중 저장하지 않습니다.

Windows에 처음 설치할 때는 [Genesis MCP 릴리스 목록](https://github.com/pronisskor/Genesis_MCP/releases)에서 설치 EXE가 첨부된 버전을 받습니다. 기존 앱은 시작할 때 최신 업데이트를 확인합니다. 기능별 설치에 필요한 프로그램 구성 파일은 [선택 설치 구성 릴리스](https://github.com/pronisskor/Genesis_MCP/releases/tag/components-0.1.0)에 있습니다.

개발 빌드는 Node 개발 도구와 `pnpm install --frozen-lockfile`, 고정 Electron 41.0.2가 필요합니다. `pnpm mcp:package`로 프로그램 EXE를 만듭니다. Windows 기본 .NET Framework의 C# 컴파일러와 압축 도구를 사용합니다. Python은 프로그램 EXE 빌드에 필요하지 않습니다. 유지관리자가 선택 설치 구성 파일을 다시 만드는 경우에는 보존된 SDK 입력과 출처를 별도로 확보해야 합니다.
