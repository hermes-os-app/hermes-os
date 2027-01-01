#!/usr/bin/env bash
# Crée le venv isolé de Laya (torch CPU + laya) — ~1,2 Go, séparé de .venv.
# Le point de contrôle lui-même n'est pas téléchargé ici : Laya tourne hors
# ligne sur la copie locale (LAYA_MODEL_DIR, ~/AI/Models/Laya par défaut).
set -euo pipefail

VENV="${HERMES_LAYA_VENV:-$HOME/.local/share/hermes-os/laya-venv}"
PY="${HERMES_LAYA_BASE_PYTHON:-python3}"

"$PY" -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip
# L'index CPU d'abord : sinon pip tire la roue CUDA de torch (plusieurs Go)
# pour une machine AMD où elle ne servirait jamais.
"$VENV/bin/pip" install torch --index-url https://download.pytorch.org/whl/cpu
"$VENV/bin/pip" install laya
echo "Laya installé dans $VENV"
echo "Activer : systemctl --user enable --now hermes-os-laya.service"
