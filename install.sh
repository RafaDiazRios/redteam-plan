#!/usr/bin/env bash
# RedTeam Plan - instalador (Kali/Debian)
set -e
cd "$(dirname "$0")"

echo "=== RedTeam Plan - Instalador (Kali/Debian) ==="

command -v python3 >/dev/null || { echo "[!] Falta Python 3.9+ (apt install python3 python3-venv)"; exit 1; }
echo "[*] $(python3 --version 2>&1)"

if [ ! -x ".venv/bin/python" ]; then
  echo "[*] Creando entorno virtual .venv ..."
  python3 -m venv .venv
fi
echo "[*] Instalando dependencias del backend ..."
".venv/bin/python" -m pip install -q --disable-pip-version-check -r backend/requirements.txt
echo "[OK] Dependencias del backend."

# Motor RAPTOR (explotacion agentic, gadievron/raptor) - opcional, recomendado
if [ -f "third_party/raptor/raptor.py" ]; then
  echo "[OK] Motor RAPTOR presente (third_party/raptor)."
elif command -v git >/dev/null 2>&1; then
  echo "[*] Descargando motor RAPTOR (third_party/raptor) ..."
  git clone --depth 1 https://github.com/gadievron/raptor third_party/raptor >/dev/null 2>&1 \
    && echo "[OK] RAPTOR: modo agentic listo (la explotacion completa necesita el CLI claude y clave)." \
    || echo "[i] No se pudo clonar RAPTOR: la prueba de explotacion indicara como activarlo."
else
  echo "[i] Sin git: RAPTOR se activara cuando clones third_party/raptor."
fi

if [ ! -f "frontend/build/index.html" ]; then
  if command -v npm >/dev/null 2>&1; then
    echo "[*] frontend/build no existe: compilando la interfaz ..."
    (cd frontend && npm install --no-audit --no-fund && npm run build)
  else
    echo "[!] Falta frontend/build y no hay Node: usa el release, que ya lo incluye."
    exit 1
  fi
else
  echo "[OK] Interfaz incluida (frontend/build)."
fi

# Fin de linea Windows -> Unix (por si el zip vino de Windows)
sed -i "s/\r$//" run_desktop.sh stop_desktop.sh 2>/dev/null || true
chmod +x run_desktop.sh stop_desktop.sh

mkdir -p ~/.local/share/applications
cat > ~/.local/share/applications/redteam-plan.desktop <<EOF
[Desktop Entry]
Type=Application
Name=RedTeam Plan
Comment=Planes red team, artefactos y ejecucion (100% local)
Exec="$(pwd)/run_desktop.sh"
Path=$(pwd)
Icon=security-high
Terminal=true
Categories=Network;Security;
EOF

if [ -d "$HOME/Desktop" ]; then
  cp ~/.local/share/applications/redteam-plan.desktop "$HOME/Desktop/redteam-plan.desktop"
  chmod +x "$HOME/Desktop/redteam-plan.desktop" 2>/dev/null || true
  gio set "$HOME/Desktop/redteam-plan.desktop" metadata::trusted true 2>/dev/null || true
fi

echo "[OK] Instalado. Busca 'RedTeam Plan' en el menu/escritorio, o ejecuta ./run_desktop.sh"
