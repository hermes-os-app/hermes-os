#!/usr/bin/env bash
# Installe l'environnement du décortiqueur de vidéos du Studio (tools/decortiqueur), à part du .venv de Hermes OS.
set -euo pipefail
V="${HOME}/.local/share/decortiqueur-venv"
ICI="$(cd "$(dirname "$0")/../.." && pwd)"
python3 -m venv "$V"
"$V/bin/pip" install -q --index-url https://download.pytorch.org/whl/cpu torch torchvision
"$V/bin/pip" install -q -r "$ICI/tools/decortiqueur/requirements.txt"
echo "décortiqueur prêt : $V"
