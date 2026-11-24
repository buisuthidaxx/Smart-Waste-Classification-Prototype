@echo off
REM v2 (http://localhost:8502)
cd /d "%~dp0"
set PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe
if not exist "%PY%" set PY=python
"%PY%" -m pip install -q --disable-pip-version-check -r requirements.txt
"%PY%" -m streamlit run app/app_v2.py --server.port 8502 --browser.gatherUsageStats false
pause
