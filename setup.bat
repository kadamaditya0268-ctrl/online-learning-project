@echo off
cd /d "%~dp0"
python -m venv .venv || py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pytest -q
echo.
echo Setup OK. Run:  .venv\Scripts\python app.py   (or press F5 in VS Code)
