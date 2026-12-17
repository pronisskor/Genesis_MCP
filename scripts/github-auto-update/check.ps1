$ErrorActionPreference = 'Stop'
$env:PYTHONDONTWRITEBYTECODE = '1'
python -B scripts/github-auto-update/check.py
exit $LASTEXITCODE
