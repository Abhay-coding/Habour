#!/bin/sh
set -eu
venv=$(mktemp -d)
echo "$venv"
python3 -m venv "$venv"
"$venv/bin/python" -m pip install -q -r requirements.txt pytest
"$venv/bin/python" -m pytest -q -p no:cacheprovider test_server.py test_admin.py test_compute.py
