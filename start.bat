@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PY_CMD="
where py >nul 2>&1
if %errorlevel%==0 (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
  if !errorlevel!==0 set "PY_CMD=py -3"
)

if "%PY_CMD%"=="" (
  where python >nul 2>&1
  if %errorlevel%==0 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
    if !errorlevel!==0 set "PY_CMD=python"
  )
)

if "%PY_CMD%"=="" (
  echo Erro: Python 3.12 ou superior nao encontrado no PATH.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Criando ambiente virtual .venv...
  %PY_CMD% -m venv .venv
  if errorlevel 1 exit /b 1
)

set "NEED_INSTALL=0"
if not exist ".venv\Scripts\uvicorn.exe" set "NEED_INSTALL=1"

".venv\Scripts\python.exe" -c "import hashlib, pathlib, sys; cur = hashlib.sha256(pathlib.Path('requirements.txt').read_bytes()).hexdigest(); p = pathlib.Path('.venv/.req_sha256'); saved = p.read_text(encoding='ascii').strip() if p.exists() else ''; sys.exit(0 if saved == cur else 1)"
if errorlevel 1 set "NEED_INSTALL=1"

if "%NEED_INSTALL%"=="1" (
  echo Instalando dependencias binarias...
  ".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt
  if errorlevel 1 exit /b 1
  ".venv\Scripts\python.exe" -c "import hashlib, pathlib; pathlib.Path('.venv/.req_sha256').write_text(hashlib.sha256(pathlib.Path('requirements.txt').read_bytes()).hexdigest(), encoding='ascii')"
)

echo Iniciando RadioPlan Local em http://127.0.0.1:8765 ...
start "" /b ".venv\Scripts\python.exe" -m uvicorn radioplan.api:app --host 127.0.0.1 --port 8765

set "READY=0"
for /l %%i in (1,1,40) do (
  ".venv\Scripts\python.exe" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=1)" >nul 2>&1
  if !errorlevel!==0 (
    set "READY=1"
    goto :open_browser
  )
  timeout /t 1 /nobreak >nul
)

:open_browser
if "%READY%"=="1" (
  start "" "http://127.0.0.1:8765"
) else (
  echo Aviso: servidor ainda iniciando. Abra http://127.0.0.1:8765 manualmente.
)
echo RadioPlan Local em execucao. Feche esta janela para encerrar.
pause >nul
