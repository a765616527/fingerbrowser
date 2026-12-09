#!/usr/bin/env bash
# One-step start on Linux / macOS: creates .venv, installs dependencies,
# and opens the management UI (first run asks where to keep data and the kernel).
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
if [ ! -f .venv/.deps-installed ] || [ requirements.txt -nt .venv/.deps-installed ]; then
  .venv/bin/python -m pip install -q --upgrade pip
  .venv/bin/python -m pip install -q -r requirements.txt
  touch .venv/.deps-installed
fi
exec .venv/bin/python -m fbrowser "$@"
