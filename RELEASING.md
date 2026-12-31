# Genesis MCP 프로그램 업데이트 공개 배포

현재 사용자 지시에 따라 **0.1.16부터** 앱 정보에서 **업데이트 확인 → 업데이트 클릭**으로 진행합니다. 시작 시 자동 다운로드와 다음 실행 시 자동 적용은 하지 않습니다. 업데이트 ZIP과 공개 채널은 그대로 사용하며, 기존 공개 0.1.15의 자동 적용 방식과 구분해 검증합니다.

배포는 Genesis MCP 저장소 루트에서 [정식 배포 스크립트](scripts/mcp/distribution/publish.py)로 진행합니다. 대상은 [pronisskor/Genesis_MCP](https://github.com/pronisskor/Genesis_MCP)입니다.

## 1. 배포 인증 확인

```powershell
python scripts/mcp/distribution/publish.py check-auth
```

`RELEASE_AUTH_OK pronisskor/Genesis_MCP`가 나오면 다음 단계로 진행합니다. Windows에서 `python` 대신 `py -3`이나 준비된 Python 실행 파일을 사용해도 됩니다.

이 명령은 실제 배포와 같은 방식으로 인증을 확인합니다. `GH_TOKEN` 또는 `GITHUB_TOKEN`을 먼저 확인하고, 없으면 Windows Git 자격 증명 관리자에서 `pronisskor` 계정과 `Genesis_MCP.git` 저장소에 연결된 인증을 찾습니다. 이 명령이 인증 실패를 반환할 때 배포 계정의 로그인을 확인합니다. 사용자가 앱에서 공개 업데이트를 받는 과정은 GitHub 계정 인증 없이 작동합니다.

## 2. MCP 사용 안내 점검

1. [최신 공개 릴리스](https://github.com/pronisskor/Genesis_MCP/releases/latest)를 기준으로 이번 버전의 MCP 연결, 권한, 도구 이름, 입력값, 호출 순서와 결과 확인 방법을 비교합니다.
2. 바뀐 사용 절차는 [MCP 연결·사용 안내](docs/mcp/client-setup.md)와 데스크탑 Codex용 복사 예시에 반영합니다. 적용 버전과 기존 이용자가 바꿔야 할 설정이나 호출을 같이 적고, 배포할 소스에 포함합니다.
3. 빌드 폴더의 `RELEASE_NOTES.md`에 아래 항목을 넣습니다. 변경이 있으면 새 절차를 구체적으로 적고, 기존 사용 방법이 그대로라면 예시 문구를 사용합니다.

```markdown
## MCP 사용 변경

- 사용 방법 변경 없음.
```

새 프로그램 릴리스에서 이 항목이 비어 있으면 배포 스크립트가 게시 전에 중단합니다. 게시할 때 해당 버전의 MCP 사용 안내 링크를 릴리스 노트에 추가합니다.

## 3. 검증한 프로그램 ZIP 게시

1. 배포할 버전의 소스를 GitHub의 `main`에 반영합니다. 빌드가 필요하면 Windows에서 `pnpm install --frozen-lockfile` 후 `pnpm mcp:package`를 실행합니다. 같은 빌드를 다시 배포할 때는 기존 출력 폴더를 사용합니다.
2. `BUILD.json`이 들어 있는 출력 폴더에 프로그램 변경사항과 MCP 사용 변경을 담은 `RELEASE_NOTES.md`를 둡니다. 수동 정책 설치본을 열거나 업데이트 유무만 확인할 때 ZIP이 내려받아지지 않는지, **업데이트를 클릭한 뒤에만** 다운로드·적용·재시작이 되고 프로젝트가 보존되는지 확인합니다. 기존 다운로드가 있어도 재실행만으로 적용되지 않는지 확인합니다.
3. 아래 예시의 출력 폴더와 커밋을 검증한 빌드에 맞춥니다. 명령은 지정한 커밋이 GitHub `main`의 현재 커밋과 일치하는지 확인합니다.

```powershell
$releaseDir = 'build/mcp-public-0114'
$releaseCommit = git rev-parse HEAD
python scripts/mcp/distribution/publish.py update --output $releaseDir --commit $releaseCommit
```

`update`는 프로그램 ZIP, `mcp-program-update.json`, `SHA256SUMS.txt`를 게시합니다. 스크립트가 먼저 릴리스 초안에 업로드해 파일 해시를 대조한 뒤 최신 공개 릴리스로 게시합니다. 이어서 실제 공개 다운로드와 최신 업데이트 피드를 확인하고 빌드 폴더의 `PUBLIC.json`에 결과를 기록합니다.

신규 설치용 EXE도 함께 공개할 때는 같은 인수로 `program` 명령을 사용합니다.

## 4. 공개 업데이트 확인

- 실제 구버전 설치 EXE에서 새 공개 파일로 이동하는 검증은 `node tests/mcp/packaging/public-update.cjs build/mcp-public-0118 build/mcp-public-0117`처럼 새 버전·이전 버전 출력 폴더 순서로 실행합니다. 이전 EXE의 실제 코드를 열어 앱 정보의 확인·업데이트 버튼을 사용하고, 실제 프로젝트·연결 권한·인증키 보존, 재시작 후 기존 MCP 연결과 사진 가져오기를 확인합니다. 결과는 새 출력 폴더의 `PUBLIC_UPDATE_VERIFIED.json`에 저장합니다. 게시 전에는 끝에 `--local-feed`를 붙여 같은 빌드를 로컬 피드로 검증할 수 있으며 이 결과는 `MCP_UPDATE_LOCAL_VERIFIED.json`으로 구분합니다.

- 새 정책의 실제 Windows 앱 검증은 `node tests/mcp/packaging/manual-windows.cjs build/mcp-public-0116`을 기준으로 빌드 폴더를 바꿔 실행합니다. 시작과 확인 버튼에서 ZIP을 받지 않는지, 재실행 뒤에도 클릭을 기다리는지와 명시적인 업데이트 클릭 후 교체·재시작·데이터 보존을 확인합니다. 이전 버전 표시는 fixture이므로 실제 구버전에서 공개 최신 파일로 이동하는 시험과 구분합니다.

- [최신 공개 릴리스](https://github.com/pronisskor/Genesis_MCP/releases/latest)에서 버전, 업데이트 파일, **MCP 사용 변경**과 해당 버전의 사용 안내 링크를 확인합니다. 게시 후 공개 확인에서 연결 오류가 나면 **같은 빌드와 같은 명령**으로 다시 실행합니다. 스크립트는 이미 올라간 파일의 SHA256을 대조하고 공개 확인을 이어갑니다.
- 수동 정책의 테스트 설치본에서는 앱 정보의 확인과 업데이트 버튼을 순서대로 눌러 GitHub 공개 파일을 받고 적용하는지 확인합니다. 기존 프로젝트와 완료 영상이 유지되는지 확인합니다. 0.1.15까지의 이전 설치본은 기존 자동 방식으로 동작하므로, 새 정책 설치 후 다음 업데이트가 클릭을 기다리는지를 별도로 확인합니다.
