#!/usr/bin/env bash
cd "$(dirname "$0")"
PY=python3
[ -x ".venv/bin/python" ] && PY=.venv/bin/python
if [ ! -f "frontend/build/index.html" ]; then
  echo "[!] Falta frontend/build: ejecuta antes:  bash install.sh"
  exit 1
fi
if (exec 3<>/dev/tcp/127.0.0.1/8000) 2>/dev/null; then
  exec 3<&- 3>&-
  echo "[*] Ya esta en marcha: abriendo navegador..."
  xdg-open http://127.0.0.1:8000 >/dev/null 2>&1 || true
  exit 0
fi
nohup "$PY" -m uvicorn main:app --host 127.0.0.1 --port 8000 --app-dir backend > /tmp/redteam-plan.log 2>&1 &
echo $! > .uvicorn.pid
sleep 3
xdg-open http://127.0.0.1:8000 >/dev/null 2>&1 || true
echo "[OK] En marcha (pid $(cat .uvicorn.pid), log /tmp/redteam-plan.log). Parar: ./stop_desktop.sh"
