#!/usr/bin/env bash
# One-command launcher: project-local venv, pinned deps, DB init, config check, server.
# Usage: ./run.sh [--check] [--port N]
set -euo pipefail
cd "$(dirname "$0")"

CHECK=0
DEV=0
PORT_ARG=()
while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK=1 ;;
    --dev) DEV=1 ;;
    --port)
      [ $# -ge 2 ] || { echo "run.sh: --port needs a value" >&2; exit 2; }
      PORT_ARG=(--port "$2"); shift ;;
    -h|--help)
      echo "Usage: ./run.sh [--check] [--dev] [--port N]"
      echo "  --dev     also install dev dependencies (pytest) from requirements-dev.lock"
      echo "  --check   validate config and database, print the result and exit"
      echo "  --port N  listen on port N instead of 8104"
      exit 0 ;;
    *) echo "run.sh: unknown option $1" >&2; exit 2 ;;
  esac
  shift
done

VENV=.venv
LOCK=requirements.lock
STAMP="$VENV/.lock.sha"

if command -v uv >/dev/null 2>&1; then USE_UV=1; else USE_UV=0; fi

if [ ! -x "$VENV/bin/python" ]; then
  echo "[run.sh] creating $VENV"
  if [ "$USE_UV" = 1 ]; then uv venv -q "$VENV"; else python3 -m venv "$VENV"; fi
fi

install_lock() { # $1 = lock file, $2 = stamp file
  local sha; sha="$(shasum -a 256 "$1" | cut -d' ' -f1)"
  if [ ! -f "$2" ] || [ "$(cat "$2")" != "$sha" ]; then
    echo "[run.sh] installing pinned dependencies from $1"
    if [ "$USE_UV" = 1 ]; then
      uv pip install -q --python "$VENV/bin/python" -r "$1"
    else
      "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check -r "$1"
    fi
    echo "$sha" > "$2"
  fi
}
install_lock "$LOCK" "$STAMP"
if [ "$DEV" = 1 ]; then install_lock requirements-dev.lock "$VENV/.dev-lock.sha"; fi

mkdir -p data
if [ "$CHECK" = 1 ]; then
  exec "$VENV/bin/python" -m app.main --check ${PORT_ARG[@]+"${PORT_ARG[@]}"}
fi
"$VENV/bin/python" -m app.main --check ${PORT_ARG[@]+"${PORT_ARG[@]}"} >/dev/null || {
  "$VENV/bin/python" -m app.main --check ${PORT_ARG[@]+"${PORT_ARG[@]}"}; exit 1; }
echo "[run.sh] starting Global Intelligence Terminal (Ctrl-C to stop)"
exec "$VENV/bin/python" -m app.main ${PORT_ARG[@]+"${PORT_ARG[@]}"}
