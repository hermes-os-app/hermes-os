#!/usr/bin/env bash
# Crée le venv isolé de GLiNER2.5-Decide (torch CPU + gliner2), séparé de
# .venv, et télécharge le modèle s'il manque (~1,9 Go). Le service tourne
# ensuite hors ligne sur la copie locale (DECIDE_MODEL_DIR).
set -euo pipefail

VENV="${HERMES_DECIDE_VENV:-$HOME/.local/share/hermes-os/gliner-venv}"
PY="${HERMES_DECIDE_BASE_PYTHON:-python3}"
MODELE="${DECIDE_MODEL_DIR:-$HOME/AI/Models/GLiNER2.5-Decide}"

"$PY" -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip
# L'index CPU d'abord : sinon pip tire la roue CUDA de torch (plusieurs Go)
# pour une machine AMD où elle ne servirait jamais.
"$VENV/bin/pip" install torch --index-url https://download.pytorch.org/whl/cpu
# gliner2 2.0.0 n'en déclare pas toutes : transformers et peft manquaient
# à l'import (mesuré le 2026-10-02).
"$VENV/bin/pip" install gliner2 transformers sentencepiece peft
if [[ ! -f "$MODELE/model.safetensors" ]]; then
  mkdir -p "$MODELE/encoder_config"
  for f in README.md config.json encoder_config/config.json special_tokens_map.json \
           tokenizer.json tokenizer_config.json model.safetensors; do
    curl -sSL --fail -o "$MODELE/$f" \
      "https://huggingface.co/fastino/GLiNER2.5-Decide/resolve/main/$f?download=true"
  done
fi
echo "GLiNER2.5-Decide installé dans $VENV (modèle : $MODELE)"
echo "Activer : systemctl --user enable --now hermes-os-decide.service"
