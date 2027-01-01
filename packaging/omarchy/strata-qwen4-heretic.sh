#!/usr/bin/env bash
# Lanceur commun des Qwen4 35B préparés pour `strata-q4exp` de Strata (2026-12-20). Écrit pour Heretic v3, retiré du disque le
# 2026-12-30 ; strata-swift-heretic.sh l'appelle avec ses fichiers, par STRATA_HERETIC_{NOM,MODELE,PACK,TABLE,MMPROJ,MOTEUR}.
# Arguments écrits par Strata lui-même (qwen4_family.gguf_engine_args).
#
# Réglages d'un banc : STRATA_HERETIC_KV (int8), STRATA_HERETIC_MTP (on|off), STRATA_HERETIC_SPEC (3), STRATA_HERETIC_EFFORT (high),
# STRATA_HERETIC_ARGS.   Usage : [PORT] [FENETRE] (8080 et 131072 par défaut)
set -euo pipefail
S="${HERMES_OS_STRATA:-$HOME/.local/share/hermes-os-strata}"
if [[ -e "$S/actif" ]]; then E="$S/actif"; else E="$S/moteur"; fi
E="${STRATA_HERETIC_MOTEUR:-$E}"
if [[ -x "$E/venv/bin/python" ]]; then VENV="$E/venv"; else VENV="$S/venv"; fi
EXE="$E/bin/strata-q4exp"   # le `strata` de bin/ est compilé à la géométrie de Gyro (2560x640) : il refuse ces experts
NOM="${STRATA_HERETIC_NOM:?}"; MODELE="${STRATA_HERETIC_MODELE:?}"
D="${STRATA_HERETIC_PACK:?}"
SH2="${STRATA_HERETIC_TABLE:?}"
PORT="${1:-8080}"; FENETRE="${2:-131072}"
# Images : le Studio joint image de départ et références à ses demandes ; lecteur `strata-vision` sur le processeur (aucune VRAM,
# compilé par build-strata.sh depuis tools/vision des sources), 1024 jetons par image au lieu des 300 que Strata donne au CPU.
VISION="${STRATA_HERETIC_VISION:-cpu}"; VISION_JETONS="${STRATA_HERETIC_VISION_JETONS:-1024}"
MMPROJ="${STRATA_HERETIC_MMPROJ:?}"
KV="${STRATA_HERETIC_KV:-int8}"; MTP="${STRATA_HERETIC_MTP:-on}"; SPEC="${STRATA_HERETIC_SPEC:-3}"
for f in "$EXE" "$D/trunk40.gguf" "$D/pack/index.txt" "$D/expert-profile-40x256.bin" "$SH2"; do
  [[ -e "$f" ]] || { echo "$NOM : absent : $f" >&2; exit 1; }
done
# La couche de brouillon passe par les clés `qwen4_mtp` de la configuration : le serveur la traduit en `--mtp RT --spec K`
# (serve/qwen4_kind.py) et retire toute `--mtp` des arguments ; `"drafting": "off"` la coupe.
VISION_ARG=""; VISION_CLES=""
LECTEUR="$E/bin/strata-vision"; [[ -x "$LECTEUR" ]] || LECTEUR="$S/vision/strata-vision"   # le dernier qui a lu l'image d'essai
if [[ "$VISION" == cpu && -x "$LECTEUR" && -f "$MMPROJ" ]]; then
  VISION_ARG="--vision"
  VISION_CLES="\"vision\": {\"exe\": \"$LECTEUR\", \"mmproj\": \"$MMPROJ\", \"model\": \"$D/trunk40.gguf\", \"gpu\": false, \"max_tokens\": $VISION_JETONS, \"threads\": 8},"
elif [[ "$VISION" == cpu ]]; then
  echo "$NOM : lecteur d'images absent ($LECTEUR ou $MMPROJ) : les images seront ignorées" >&2
fi
MTP_RT=""; MTP_CLES=""; DRAFTING=off
if [[ "$MTP" == on ]]; then DRAFTING=mtp; MTP_CLES="\"qwen4_mtp\": \"$D/mtp-rt-blk40\", \"qwen4_mtp_mode\": \"on\", \"qwen4_mtp_spec\": $SPEC,"; fi
VRAM_GB=$(awk '{printf "%.1f", $1/1073741824}' /sys/class/drm/card*/device/mem_info_vram_total 2>/dev/null | head -1)
RAM_GB=$(awk '/MemTotal/{printf "%.1f", $2/1048576}' /proc/meminfo)
ARGS=$(cd "$E/terminal" && PYTHONPATH="$E/terminal" "$VENV/bin/python" -c '
import json, sys
from strata_control.qwen4_family import gguf_engine_args
d, sh2, mtp, ctx, kv, k, vram, ram = sys.argv[1:9]
a = gguf_engine_args(d + "/trunk40.gguf", sh2, pack=d + "/pack", profile=d + "/expert-profile-40x256.bin",
                     mtp_rt=None, ctx=int(ctx), kv=kv, spec_k=int(k), vram_gb=float(vram or 16), ram_gb=float(ram), backend="hip")
print(json.dumps(a + sys.argv[9:]))'  "$D" "$SH2" "$MTP_RT" "$FENETRE" "$KV" "$SPEC" "$VRAM_GB" "$RAM_GB" ${VISION_ARG:-} ${STRATA_HERETIC_ARGS:-})
ETAT="${XDG_RUNTIME_DIR:-/tmp}/hermes-os-strata"; mkdir -p "$ETAT"
CONFIG="$ETAT/$NOM-$PORT.json"
printf '%s\n' "{
 \"exe\": \"$EXE\",
 \"arch\": \"qwen4exp_q4_lite\",
 \"args\": $ARGS,
 \"cwd\": \"$E/terminal\",
 \"tokenizer\": \"$D/pack/tokenizer\",
 \"model_name\": \"$MODELE\",
 \"aliases\": [\"$MODELE\"],
 \"log\": \"$ETAT/$NOM-$PORT.moteur.log\",
 \"host\": \"127.0.0.1\",
 \"port\": $PORT,
 \"open_browser\": false,
 \"backend\": \"hip\",
 \"drafting\": \"$DRAFTING\",
 $MTP_CLES
 $VISION_CLES
 \"effort\": \"${STRATA_HERETIC_EFFORT:-high}\",
 \"env\": {\"HSA_ENABLE_SDMA\": \"0\", \"STRATA_SPEC_COST\": \"1\"}
}" > "$CONFIG"
export HSA_DISABLE_COREDUMP_ON_EXCEPTION=1   # 15,3 Go de vidage de la carte par plantage (2026-12-29)
export HSA_ENABLE_SDMA=0 STRATA_SPEC_COST=1 PYTHONPATH="$E/terminal"
# Table rocBLAS mesurée sur cette carte (reglage-rocblas.sh) : mêmes calculs que Qwen4 1M (2026-12-24).
if [[ -d "$S/tables-rocblas" ]]; then export STRATA_ROCBLAS_TUNING="${STRATA_ROCBLAS_TUNING:-$S/tables-rocblas}"; fi
SCOPE=()
GESTIONNAIRE="$(systemctl --user is-system-running 2>/dev/null || true)"
if [[ "${HERMES_STRATA_SANS_SCOPE:-0}" != 1 && ( "$GESTIONNAIRE" == running || "$GESTIONNAIRE" == degraded ) ]] \
   && command -v systemd-run >/dev/null; then
  SCOPE=(systemd-run --user --scope --quiet --collect --unit="hermes-os-strata-$NOM-$PORT-$$"
         -p MemorySwapMax=0 -p MemoryZSwapMax=0 -p PartOf=hermes-os-backend.service)
fi
# Reprendre des consignes déjà lues (2026-12-29) : le premier message du chat à Agent-Venus prenait 43 s, presque toutes à relire
# 21 500 jetons identiques. Un moteur plus ancien refuserait l'option : on la cherche avant de la passer.
SLOTS=()
if [[ -n "${HERMES_SLOTS_DISQUE:-}" ]] && grep -q -- '"--slot-save-path"' "$E/terminal/serve/server.py"; then
  SLOTS=(--slot-save-path "$HERMES_SLOTS_DISQUE")
fi
exec "${SCOPE[@]}" "$VENV/bin/python" "$E/terminal/serve/server.py" --engine strata --config "$CONFIG" --port "$PORT" "${SLOTS[@]}"
