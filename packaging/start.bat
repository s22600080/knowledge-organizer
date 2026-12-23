@echo off
chcp 65001 >nul
title Knowledge Organizer
cd /d "%~dp0"
if not exist "packaging\launch.py" goto unzip
if not defined KO_HOME set "KO_HOME=%LOCALAPPDATA%\KnowledgeOrganizer"
set "KO_VENV=%KO_HOME%\runtime"
set "KO_PY=%KO_VENV%\Scripts\python.exe"
if not exist "%KO_HOME%" mkdir "%KO_HOME%"
fc /b packaging\requirements.lock "%KO_VENV%\installed.lock" >nul 2>nul
if not errorlevel 1 goto run
type packaging\first-run.txt
packaging\uv.exe venv --clear --python 3.12 "%KO_VENV%"
if errorlevel 1 goto fail
packaging\uv.exe pip install --python "%KO_PY%" --no-index --find-links packaging\wheels -r packaging\requirements.lock
if errorlevel 1 goto fail
copy /y packaging\requirements.lock "%KO_VENV%\installed.lock" >nul
:run
"%KO_PY%" packaging\launch.py
if errorlevel 1 goto fail
goto end
:unzip
echo Please extract the zip file first, then run start.bat again.
goto wait
:fail
type packaging\failed.txt
:wait
if not "%KO_NO_BROWSER%"=="1" pause
exit /b 1
:end
