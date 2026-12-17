@echo off
setlocal
if exist "%~dp0app\Genesis.exe" (
  start "" /D "%~dp0app" "%~dp0app\Genesis.exe"
) else (
  echo Genesis MCP Setup.exe로 먼저 설치해 주세요.
  pause
)
endlocal
