#!/usr/bin/env bash
# Lanceur d'Inkling 2 Mini sous Strata pour Hermes OS (2026-11-25) : `strata-inkling.sh PORT FENETRE`, appelé par
# LlamaServerManager quand l'entrée du catalogue porte `lanceur:`. Mesures : experiments/moe-optimisation/RAPPORT-INKLING-2026-11-22.md.
#
# Moteur  : `strata-inkling` 0.1.67 de l'installation unique de Strata v0.2.21 (`hermes-os-strata/moteur`, compilée en
#           HIP pour gfx1030 par ~/AI/Apps/llama.cpp-essais/compiler-strata-0.2.21.sh, bwrap sans réseau).
# Fichier : pack natif SQ-20 de strata-engine (19,35 Go, KLD 0 contre la référence, « near-lossless »), vision BF16 sans
#           perte (0,64 Go), drafter DSpark intégré au pack (le moteur le garde seulement s'il mesure +10 %).
#
# Nom servi : le tag du catalogue est déclaré en alias (#297). Sans lui, le serveur refusait la demande du backend (HTTP 404,
# « currently serving 'inkling-2-mini-sq-15' ») : un nom qui commence par `inkling` est pris pour un autre modèle Strata.
#
# Échantillonnage : température 1,0, celle de la carte du modèle. Sans elle, une requête qui ne nomme rien partait en glouton
# (température 0) et peut boucler : Strata #7092, corrigé dans leur serveur en v0.2.22 seulement.
#
# Usage : packaging/omarchy/strata-inkling.sh [PORT] [FENETRE]        (127.0.0.1, 8080 et 65536 par défaut)
set -euo pipefail
S="${HERMES_OS_STRATA:-$HOME/.local/share/hermes-os-strata}"
# Le moteur servi : le lien `actif` que bascule la mise à jour du Cockpit (backend/maj/strata.py, 2026-12-11), sinon
# `moteur/`, l'installation d'avant. Son Python est dans son dossier (`venv/`) ; `moteur/` garde le sien à côté.
# STRATA_INKLING_MOTEUR / _VENV : l'essai comparatif de la mise à jour et les bancs.
if [[ -e "$S/actif" ]]; then E_DEFAUT="$S/actif"; else E_DEFAUT="$S/moteur"; fi
E="${STRATA_INKLING_MOTEUR:-$E_DEFAUT}"
if [[ -x "$E/venv/bin/python" ]]; then V_DEFAUT="$E/venv"; else V_DEFAUT="$S/venv"; fi
VENV="${STRATA_INKLING_VENV:-$V_DEFAUT}"
EXE="${STRATA_INKLING_EXE:-$E/bin/strata-inkling}"
P="$S/packs/inkling-2-mini"
# Pack SQ-15 (2026-11-26) : celui que Strata prévoit pour 16 Gio de carte (KLD 0,009). 31,9 tok/s à 9,5 Gio d'experts contre
# 19,5 pour le SQ-20, qui en laissait une part au processeur (experiments/moe-optimisation/strata-0.2.21-2026-11-26.sh).
PACK="${STRATA_INKLING_PACK:-$S/packs/inkling-2-mini-sq15/Inkling-2-Mini-SQ-15.strata}"
PORT="${1:-8080}"; FENETRE="${2:-65536}"
# Experts plafonnés à 10,8 Gio : 37,9 tok/s, pic carte 14,55 Gio, sous la marge d'admission (sans plafond : 15,28, au-dessus).
# Un plantage (« Memory access fault ») vu une fois à 10,5 Gio sur un prompt de 32k, jamais à 10,8 ni à 9,5 : onze prompts
# longs sans incident à 10,8 (2026-11-27), au catalogue depuis. À 10,8 le moteur ramène seul ses blocs de prompt à 512 ; `--chunk 1024` n'y change rien.
EXTRA="${STRATA_INKLING_ARGS:---vram-experts-gb 10.8}"   # un banc le remplace ; ce plafond est le réglage servi
for f in "$EXE" "$VENV/bin/python" "$PACK" "$P/Inkling-2-Mini-Vision.strata" "$P/tokenizer"; do
  [[ -e "$f" ]] || { echo "strata-inkling : absent : $f" >&2; exit 1; }
done
ETAT="${XDG_RUNTIME_DIR:-/tmp}/hermes-os-strata"; mkdir -p "$ETAT"
CONFIG="$ETAT/inkling-$PORT.json"
ARGS=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1:]))' --native "$PACK" --vision "$P/Inkling-2-Mini-Vision.strata" \
  --max-context "$FENETRE" $EXTRA)
printf '%s\n' "{
 \"exe\": \"$EXE\",
 \"arch\": \"inkling2_loop\",
 \"args\": $ARGS,
 \"cwd\": \"$E/terminal\",
 \"tokenizer\": \"$P/tokenizer\",
 \"model_name\": \"inkling-2-mini-sq-15\",
 \"aliases\": [\"inkling-2-mini-sq15-262k\"],
 \"log\": \"$ETAT/inkling-$PORT.moteur.log\",
 \"host\": \"127.0.0.1\",
 \"port\": $PORT,
 \"open_browser\": false,
 \"sampling\": {\"temperature\": 1.0},
 \"env\": {\"HSA_ENABLE_SDMA\": \"0\"}
}" > "$CONFIG"
export HSA_ENABLE_SDMA=0 PYTHONPATH="$E/terminal"
# Hors du swap, et arrêté avec le backend, comme Gyro (strata-gyro.sh).
SCOPE=()
GESTIONNAIRE="$(systemctl --user is-system-running 2>/dev/null || true)"
if [[ "${HERMES_STRATA_SANS_SCOPE:-0}" != 1 && ( "$GESTIONNAIRE" == running || "$GESTIONNAIRE" == degraded ) ]] \
   && command -v systemd-run >/dev/null; then
  SCOPE=(systemd-run --user --scope --quiet --collect --unit="hermes-os-strata-inkling-$PORT-$$"
         -p MemorySwapMax=0 -p MemoryZSwapMax=0 -p PartOf=hermes-os-backend.service)
fi
exec "${SCOPE[@]}" "$VENV/bin/python" "$E/terminal/serve/server.py" --engine strata --config "$CONFIG" --port "$PORT"
