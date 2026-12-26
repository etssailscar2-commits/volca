@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "VENV_DIR=%~dp0.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "REQ_STAMP=%VENV_DIR%\requirements.sha256"

if not exist "%VENV_PY%" (
  where py >nul 2>nul
  if errorlevel 1 (
    where python >nul 2>nul
    if errorlevel 1 goto :error
    python -m venv "%VENV_DIR%"
  ) else (
    py -3 -m venv "%VENV_DIR%"
  )
  if errorlevel 1 goto :error
)

set "REQ_HASH="
for /f "usebackq delims=" %%H in (`powershell -NoProfile -Command "(Get-FileHash -LiteralPath 'requirements.txt' -Algorithm SHA256).Hash" 2^>nul`) do set "REQ_HASH=%%H"
if not defined REQ_HASH goto :error

set "OLD_HASH="
if exist "%REQ_STAMP%" set /p OLD_HASH=<"%REQ_STAMP%"
if /I not "%REQ_HASH%"=="%OLD_HASH%" (
  echo Installation ou mise a jour des dependances dans .venv...
  "%VENV_PY%" -m pip install --disable-pip-version-check --upgrade pip
  if errorlevel 1 goto :error
  "%VENV_PY%" -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 goto :error
  >"%REQ_STAMP%" echo %REQ_HASH%
) else (
  echo Les dependances sont deja a jour.
)
echo.
echo Environnement VOLCA CUT pret. Lancez LANCER_VOLCA_CUT.bat.
pause
endlocal
exit /b 0

:error
echo.
echo Installation impossible. Verifiez Python, PowerShell et la connexion Internet.
pause
endlocal
exit /b 1
