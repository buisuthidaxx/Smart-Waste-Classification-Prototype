@echo off
REM ดับเบิลคลิกไฟล์นี้เพื่อเปิดหน้าเว็บตรวจเอกสาร (http://localhost:8501)
cd /d "%~dp0"
set PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe
if not exist "%PY%" set PY=python
"%PY%" -m pip install -q --disable-pip-version-check -r requirements.txt
"%PY%" -m streamlit run app\app.py --browser.gatherUsageStats false
pause
