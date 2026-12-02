#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ -f .uvicorn.pid ]; then
  PID=$(cat .uvicorn.pid)
  kill "$PID" 2>/dev/null && echo "[OK] RedTeam Plan detenido (pid $PID)." || echo "[*] Ya estaba parado."
  rm -f .uvicorn.pid
else
  echo "[*] No estaba en marcha (sin .uvicorn.pid)."
fi
