@echo off
setlocal
if not defined SKYDIVE_HOME exit /b 1
set "CONDA_PREFIX=%~dp0.."
set "CONDA_DEFAULT_ENV=skydive"
call "%SKYDIVE_HOME%\skydive-windows.cmd" %*
