# Genesis MCP 배포 경계

[자동 업데이트 공개 배포 절차](../RELEASING.md)에서 배포 인증 확인과 게시 명령을 확인합니다.

기존 Genesis·MiniGene·Genesis_newPY 저장소에 게시하는 자동 배포 작업은 이 복제본에서 제거했습니다. 원본 저장소의 작업과 배포 자산은 변경하지 않습니다.

프로그램 설치기와 업데이트는 `pronisskor/Genesis_MCP`의 프로그램 릴리스에 게시합니다. 선택 설치 구성은 `components-0.1.0` 릴리스에서 받습니다.

로컬 빌드: `pnpm install --frozen-lockfile`, `pnpm mcp:package`. 공개 전에는 별도 구성 파일의 실제 URL·SHA256 및 새 채널에서 설치 후 자동 업데이트까지 검증해야 합니다. 로컬 fixture의 성공을 공개 채널 검증으로 기록하지 않습니다.
