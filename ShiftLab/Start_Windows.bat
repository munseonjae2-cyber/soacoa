@echo off
setlocal
pushd "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>nul
  if errorlevel 1 (
    python -m venv .venv
  ) else (
    py -3 -m venv .venv
  )
  if errorlevel 1 goto fail
)
if not exist ".venv\ready.txt" (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto fail
  echo done > ".venv\ready.txt"
)
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto fail
popd
exit /b
:fail
echo Please check Python 3.11-3.13, network access and README.
pause
popd
exit /b 1
