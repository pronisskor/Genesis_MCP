# Genesis MCP 자동 업데이트 공개 배포

배포는 Genesis MCP 저장소 루트에서 [정식 배포 스크립트](scripts/mcp/distribution/publish.py)로 진행합니다. 대상은 [pronisskor/Genesis_MCP](https://github.com/pronisskor/Genesis_MCP)입니다.

## 1. 배포 인증 확인

```powershell
python scripts/mcp/distribution/publish.py check-auth
```

`RELEASE_AUTH_OK pronisskor/Genesis_MCP`가 나오면 다음 단계로 진행합니다. Windows에서 `python` 대신 `py -3`이나 준비된 Python 실행 파일을 사용해도 됩니다.

이 명령은 실제 배포와 같은 방식으로 인증을 확인합니다. `GH_TOKEN` 또는 `GITHUB_TOKEN`을 먼저 확인하고, 없으면 Windows Git 자격 증명 관리자에서 `pronisskor` 계정과 `Genesis_MCP.git` 저장소에 연결된 인증을 찾습니다. 이 명령이 인증 실패를 반환할 때 배포 계정의 로그인을 확인합니다. 사용자가 앱에서 공개 업데이트를 받는 과정은 GitHub 계정 인증 없이 작동합니다.

## 2. 검증한 프로그램 ZIP 게시

1. 배포할 버전의 소스를 GitHub의 `main`에 반영합니다. 빌드가 필요하면 Windows에서 `pnpm install --frozen-lockfile` 후 `pnpm mcp:package`를 실행합니다. 같은 빌드를 다시 배포할 때는 기존 출력 폴더를 사용합니다.
2. `BUILD.json`이 들어 있는 출력 폴더에 변경사항을 담은 `RELEASE_NOTES.md`를 둡니다. 로컬 설치본에서 업데이트가 내려받기, 적용, 재시작까지 되고 프로젝트가 보존되는지 확인합니다.
3. 아래 예시의 출력 폴더와 커밋을 검증한 빌드에 맞춥니다. 명령은 지정한 커밋이 GitHub `main`의 현재 커밋과 일치하는지 확인합니다.

```powershell
$releaseDir = 'build/mcp-public-0114'
$releaseCommit = git rev-parse HEAD
python scripts/mcp/distribution/publish.py update --output $releaseDir --commit $releaseCommit
```

`update`는 프로그램 ZIP, `mcp-program-update.json`, `SHA256SUMS.txt`를 게시합니다. 스크립트가 먼저 릴리스 초안에 업로드해 파일 해시를 대조한 뒤 최신 공개 릴리스로 게시합니다. 이어서 실제 공개 다운로드와 최신 업데이트 피드를 확인하고 빌드 폴더의 `PUBLIC.json`에 결과를 기록합니다.

신규 설치용 EXE도 함께 공개할 때는 같은 인수로 `program` 명령을 사용합니다.

## 3. 공개 업데이트 확인

- [최신 공개 릴리스](https://github.com/pronisskor/Genesis_MCP/releases/latest)에서 배포 버전과 업데이트 파일을 확인합니다. 게시 후 공개 확인에서 연결 오류가 나면 **같은 빌드와 같은 명령**으로 다시 실행합니다. 스크립트는 이미 올라간 파일의 SHA256을 대조하고 공개 확인을 이어갑니다.
- 이전 버전의 테스트 설치본을 열어 GitHub 공개 채널에서 업데이트 ZIP을 받는지 확인합니다. 앱을 닫았다 다시 열어 새 버전이 실행되고 기존 프로젝트가 유지되는지 확인합니다. 0.1.14 공개 때 0.1.12 설치본으로 이 절차를 확인했습니다.
