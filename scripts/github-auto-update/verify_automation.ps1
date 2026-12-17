$ErrorActionPreference = 'Stop'
# Scope long-path support to child Git commands in this deep isolated checkout.
$env:GIT_CONFIG_COUNT = '1'
$env:GIT_CONFIG_KEY_0 = 'core.longpaths'
$env:GIT_CONFIG_VALUE_0 = 'true'
& (Join-Path $env:LOCALAPPDATA 'Programs/Python/Python311/python.exe') -X utf8 -B scripts/github-auto-update/verify_automation.py
exit $LASTEXITCODE
