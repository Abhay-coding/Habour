#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
venv=$(mktemp -d)
echo "$venv"
python3 -m venv "$venv"
"$venv/bin/python" -m pip install -q -r requirements.txt pytest
"$venv/bin/python" -m pytest -q -p no:cacheprovider tests
