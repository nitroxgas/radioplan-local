#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Erro: Python 3.12+ não encontrado." >&2
  exit 1
fi

"$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || {
  echo "Erro: é necessário Python 3.12 ou superior." >&2
  exit 1
}

if [ ! -x ".venv/bin/python" ]; then
  echo "Criando ambiente virtual .venv..."
  "$PYTHON_BIN" -m venv .venv
fi

REQ_HASH_FILE=".venv/.requirements.sha256"
CUR_HASH="$(sha256sum requirements.txt | awk '{print $1}')"
if [ ! -f "$REQ_HASH_FILE" ] || [ "$(cat "$REQ_HASH_FILE")" != "$CUR_HASH" ]; then
  echo "Instalando dependências binárias..."
  .venv/bin/pip install --only-binary=:all: -r requirements.txt
  printf '%s' "$CUR_HASH" > "$REQ_HASH_FILE"
fi

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8765}"
OPEN_BROWSER="${OPEN_BROWSER:-1}"
if [ "$HOST" = "0.0.0.0" ] || [ "$HOST" = "::" ]; then
  CHECK_HOST="127.0.0.1"
else
  CHECK_HOST="$HOST"
fi
if [ -n "${RADIOPLAN_DATA_DIR:-}" ]; then
  export RADIOPLAN_DATA_DIR
fi

echo "Iniciando RadioPlan Local em http://${HOST}:${PORT} ..."
.venv/bin/uvicorn radioplan.api:app --host "$HOST" --port "$PORT" &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT INT TERM

for _ in $(seq 1 40); do
  if .venv/bin/python -c "import urllib.request; urllib.request.urlopen('http://${CHECK_HOST}:${PORT}/api/health', timeout=1)" >/dev/null 2>&1; then
    break
  fi
  sleep 0.25
done

if [ "$OPEN_BROWSER" = "1" ] && command -v xdg-open >/dev/null 2>&1; then
  xdg-open "http://${CHECK_HOST}:${PORT}" >/dev/null 2>&1 || true
fi

wait "$SERVER_PID"
