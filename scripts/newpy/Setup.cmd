@echo off
setlocal
set /p "MODEL_ROOT=Model folder: "
set /p "H3_MODEL_ROOT=H3 model folder (Enter = same): "
set /p "SPEECH_ROOT=VoxCPM2 folder (Enter = app default): "
if not defined H3_MODEL_ROOT set "H3_MODEL_ROOT=%MODEL_ROOT%"
if defined SPEECH_ROOT (
  "%~dp0app\resources\runtime\python.exe" -I -B "%~dp0scripts\configure.py" --installation "%~dp0." --model-root "%MODEL_ROOT%" --h3-model-root "%H3_MODEL_ROOT%" --speech-root "%SPEECH_ROOT%"
) else (
  "%~dp0app\resources\runtime\python.exe" -I -B "%~dp0scripts\configure.py" --installation "%~dp0." --model-root "%MODEL_ROOT%" --h3-model-root "%H3_MODEL_ROOT%"
)
if errorlevel 1 pause
endlocal
