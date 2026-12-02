#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
echo; echo "Setup OK. Run:  .venv/bin/python app.py   (or press F5 in VS Code)"