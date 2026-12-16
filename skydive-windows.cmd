@echo off
setlocal
if /i not "%CONDA_DEFAULT_ENV%"=="skydive" (
  echo Run conda activate skydive first.
  exit /b 1
)
set "APP=%~dp0clients\windows\desktop\desktop.py"
if /i "%~1"=="--smoke" (
  "%CONDA_PREFIX%\python.exe" -I -B -X utf8 "%APP%" --smoke
  exit /b
)
start "" "%CONDA_PREFIX%\pythonw.exe" -I -B -X utf8 "%APP%"
