@echo off
rem Build EncycloMedia for Windows: double-click this file (Python 3.10+ must be installed).
rem The result is dist\EncycloMedia-<version>-Windows.zip
setlocal
cd /d "%~dp0\.."
if not exist .build-venv (
    py -3 -m venv .build-venv 2>nul || python -m venv .build-venv
)
call .build-venv\Scripts\activate.bat || goto :fail
python -m pip install --upgrade pip || goto :fail
python -m pip install flask pillow certifi pyinstaller || goto :fail
python packaging\build.py || goto :fail
echo.
echo Done. Send the zip file in the dist folder.
pause
exit /b 0
:fail
echo.
echo The build failed; see the messages above.
pause
exit /b 1
