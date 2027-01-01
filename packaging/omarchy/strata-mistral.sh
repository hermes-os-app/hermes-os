#!/usr/bin/env bash
# Lanceur de Mistral 5 Nano (NemoChonk 95B-A7B) sous Strata pour Hermes OS (2026-12-26) : `strata-mistral.sh PORT FENETRE`.
#
# Moteur  : `strata-nemochonk`, c'est-à-dire `ncx`, compilé sans réseau pour gfx1030 depuis `engine/src/nemochonk/hip` (0.2.41).
# Fichier : pack Compact de strata-engine (38,2 Go) ; experts sur la carte, puis en RAM, le reste lu sur le disque.
# Pas de brouillon DMTP-5 : Strata ne le prend pas en charge sur RDNA 2. Images lues par le processeur (1,62 Gio de RAM).
#
# Usage : strata-mistral.sh [PORT] [FENETRE]        (127.0.0.1, 8080 et 262144 par défaut)
set -euo pipefail
S="${HERMES_OS_STRATA:-$HOME/.local/share/hermes-os-strata}"
if [[ -e "$S/actif" ]]; then E_DEFAUT="$S/actif"; else E_DEFAUT="$S/moteur"; fi
E="${STRATA_MISTRAL_MOTEUR:-$E_DEFAUT}"
if [[ -x "$E/venv/bin/python" ]]; then V_DEFAUT="$E/venv"; else V_DEFAUT="$S/venv"; fi
VENV="${STRATA_MISTRAL_VENV:-$V_DEFAUT}"
EXE="${STRATA_MISTRAL_EXE:-$E/bin/strata-nemochonk}"
P="$S/packs/mistral-5-nano"
PACK="${STRATA_MISTRAL_PACK:-$P/NemoChonk-Nano-95B-A7B-Compact.strata}"
VISION="$P/NemoChonk-Nano-95B-A7B-Vision.strata"
PORT="${1:-8080}"; FENETRE="${2:-262144}"
# Le serveur efface tout `--vram-gib` / `--ram-gib` passé en argument et refait son calcul : seules ces deux réserves comptent.
# 1 900 Mio : 14,3 Gio nets visés, la place du bureau comprise dans la marge d'admission ; 4 Gio de RAM laissés au reste.
# Cache q8_0 : à 262k il rend 0,94 Gio aux experts, rappel 4/4 à 45k et 153k jetons (2026-12-26).
RESERVE="${STRATA_MISTRAL_RESERVE:-1900}"; GARDE="${STRATA_MISTRAL_GARDE:-4}"; EFFORT="${STRATA_MISTRAL_EFFORT:-high}"
for f in "$EXE" "$VENV/bin/python" "$PACK" "$VISION" "$P/tokenizer/tokenizer.json"; do
  [[ -e "$f" ]] || { echo "strata-mistral : absent : $f" >&2; exit 1; }
done
ETAT="${XDG_RUNTIME_DIR:-/tmp}/hermes-os-strata"; mkdir -p "$ETAT"
CONFIG="$ETAT/mistral-$PORT.json"
# Strata 0.2.45 (2026-12-29) range le cache en RAM et brouillonne d'office. Le premier fait écrire la carte hors de sa mémoire dès
# 31 000 jetons (« memory access fault », deux fois sur deux) ; le second coûte 20 % d'écriture, sans fichier de brouillon à lire.
# Coupés : 440 jetons/s lus et 39 écrits à 130 000 jetons, contre 331 et 33 sous la 0.2.41, qui ne connaît pas ces options.
PRUDENCE=()
if grep -q -- '"--kv-resident"' "$E/terminal/serve/nemochonk_kind.py" 2>/dev/null; then PRUDENCE=(--kv-resident 0 --spec 0); fi
ARGS=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1:]))' --model "$PACK" --ctx "$FENETRE" --vision "$VISION" --vision-mode cpu --kv "${STRATA_MISTRAL_KV:-q8_0}" "${PRUDENCE[@]}" \
  ${STRATA_MISTRAL_ARGS:-})
printf '%s\n' "{
 \"exe\": \"$EXE\",
 \"arch\": \"nemochonk\",
 \"args\": $ARGS,
 \"cwd\": \"$E/terminal\",
 \"tokenizer\": \"$P/tokenizer\",
 \"model_name\": \"nemochonk-compact\",
 \"aliases\": [\"mistral-5-nano-compact-262k\"],
 \"log\": \"$ETAT/mistral-$PORT.moteur.log\",
 \"host\": \"127.0.0.1\",
 \"port\": $PORT,
 \"open_browser\": false,
 \"backend\": \"hip\",
 \"vram_reserve_mib\": $RESERVE,
 \"nemochonk_vision\": \"$VISION\",
 \"nemochonk_vision_device\": \"cpu\",
 \"nemochonk_vision_ram_gib\": 1.62,
 \"reasoning_effort\": \"$EFFORT\",
 \"sampling\": {\"temperature\": 1.0, \"top_p\": 1.0, \"min_p\": 0.005},
 \"env\": {\"HSA_ENABLE_SDMA\": \"0\", \"STRATA_RAM_KEEP_GIB\": \"$GARDE\"}
}" > "$CONFIG"
export HSA_DISABLE_COREDUMP_ON_EXCEPTION=1   # 15,3 Go de vidage de la carte par plantage (2026-12-29)
export HSA_ENABLE_SDMA=0 PYTHONPATH="$E/terminal"
# Hors du swap, et arrêté avec le backend, comme Gyro (strata-gyro.sh).
SCOPE=()
GESTIONNAIRE="$(systemctl --user is-system-running 2>/dev/null || true)"
if [[ "${HERMES_STRATA_SANS_SCOPE:-0}" != 1 && ( "$GESTIONNAIRE" == running || "$GESTIONNAIRE" == degraded ) ]] \
   && command -v systemd-run >/dev/null; then
  SCOPE=(systemd-run --user --scope --quiet --collect --unit="hermes-os-strata-mistral-$PORT-$$"
         -p MemorySwapMax=0 -p MemoryZSwapMax=0 -p PartOf=hermes-os-backend.service)
fi
exec "${SCOPE[@]}" "$VENV/bin/python" "$E/terminal/serve/server.py" --engine strata --config "$CONFIG" --port "$PORT"
