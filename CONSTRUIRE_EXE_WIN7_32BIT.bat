@echo off
setlocal
cd /d "%~dp0"
echo VOLCA CUT - Compilation Windows 7 SP1 32 bits
python -c "import struct,sys; assert struct.calcsize('P')*8 == 32, 'Python doit etre en 32 bits'; print(sys.version)"
if errorlevel 1 goto erreur
python -m pip install --upgrade "pip<25"
if errorlevel 1 goto erreur
python -m pip install -r requirements-win7-x86.txt
if errorlevel 1 goto erreur
python -m PyInstaller --clean --noconfirm VOLCA_CUT_WIN7_X86.spec
if errorlevel 1 goto erreur
echo.
echo EXE cree : dist\VOLCA_CUT.exe
goto fin
:erreur
echo ECHEC : verifier Python 3.8.10 32 bits et la connexion Internet.
pause
exit /b 1
:fin
pause
