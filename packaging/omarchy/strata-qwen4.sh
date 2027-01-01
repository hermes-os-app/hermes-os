#!/usr/bin/env bash
# Lanceur de Qwen4-35B-A3B Compact pour Hermes OS (2026-12-11) : le moteur `strata-q4-lite` de Strata v0.2.26+.
#
# Modèle  : Qwen4-35B-A3B (Qwen, Apache 2.0), MoE 35 Md / 3 actifs, 40 couches (une attention complète sur quatre, trois GDN
#           entre), 256 experts top-8, table PLE n-grammes, fenêtre native 1 048 576. Build « Compact » de Strata
#           (`.strata` v1.2, 11,49 Go), celui que sa règle donne à une carte de 12 à 16 Go ; table PLE Q4 (11,52 Go) : la Q8
#           demanderait ~30 Gio de RAM. Fichiers vérifiés par SHA-256 dans packs/qwen4-35b-a3b/SHA256SUMS.
# Moteur  : `strata-q4-lite` du moteur servi (lien `actif` de backend/maj/strata.py), compilé HIP gfx1030. Strata classe la
#           RX 6000 « compilée, jamais essayée » : les réglages ci-dessous sont ceux mesurés ici (experiments/qwen4-strata/).
# Ligne de commande écrite par Strata lui-même (qwen4_family.engine_args, v0.2.29) ; la couche MTP passe par la clé
# `qwen4_mtp` de la configuration, que le serveur traduit en `--mtp FICHIER --spec K`.
#
# Usage : packaging/omarchy/strata-qwen4.sh [PORT] [FENETRE]        (8080 et 131072 par défaut)
# Réglages d'un banc, jamais en service : STRATA_QWEN4_KV (int8), STRATA_QWEN4_MTP (on|off), STRATA_QWEN4_SPEC (2),
# STRATA_QWEN4_ARGS (arguments ajoutés), STRATA_QWEN4_EFFORT (effort de réflexion du gabarit).
set -euo pipefail
S="${HERMES_OS_STRATA:-$HOME/.local/share/hermes-os-strata}"
if [[ -e "$S/actif" ]]; then E_DEFAUT="$S/actif"; else E_DEFAUT="$S/moteur"; fi
E="${STRATA_QWEN4_MOTEUR:-$E_DEFAUT}"
if [[ -x "$E/venv/bin/python" ]]; then VENV="$E/venv"; else VENV="$S/venv"; fi
EXE="$E/bin/strata-q4-lite"
[[ -e "$EXE" ]] || EXE="$E/bin/strata-q4exp"   # retiré de Strata en 0.2.45 : le moteur commun lit aussi les `.strata`
P="$S/packs/qwen4-35b-a3b"
PORT="${1:-8080}"; FENETRE="${2:-131072}"
# Le catalogue ne passe que le port et la fenêtre : le format du KV suit donc la fenêtre. int8 est mesuré jusqu'à 524k ;
# au-delà, seul q4_0 a tenu (1 041 906 jetons, rappel 5/5, carte 15,21 Gio ; experiments/qwen4-strata, 2026-12-12).
if [[ "$FENETRE" -gt 524288 ]]; then KV_DEFAUT=q4_0; else KV_DEFAUT=int8; fi
KV="${STRATA_QWEN4_KV:-$KV_DEFAUT}"
MTP="${STRATA_QWEN4_MTP:-on}"; SPEC="${STRATA_QWEN4_SPEC:-2}"
EFFORT="${STRATA_QWEN4_EFFORT:-high}"
for f in "$EXE" "$VENV/bin/python" "$P/Qwen4-35B-A3B-Compact.strata" "$P/Qwen4-35B-A3B-PLE-Q4.gguf" "$P/tokenizer/vocab.json"; do
  [[ -e "$f" ]] || { echo "strata-qwen4 : absent : $f" >&2; exit 1; }
done
ETAT="${XDG_RUNTIME_DIR:-/tmp}/hermes-os-strata"; mkdir -p "$ETAT"
CONFIG="$ETAT/qwen4-$PORT.json"
ARGS=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1:]))' --model "$P/Qwen4-35B-A3B-Compact.strata" \
  --ple-gguf "$P/Qwen4-35B-A3B-PLE-Q4.gguf" --max-ctx "$FENETRE" --kv "$KV" ${STRATA_QWEN4_ARGS:-})
MTP_CLES=""
[[ "$MTP" == on ]] && MTP_CLES="\"qwen4_mtp\": \"$P/Qwen4-35B-A3B-MTP.strata\", \"qwen4_mtp_mode\": \"on\", \"qwen4_mtp_spec\": $SPEC,"
printf '%s\n' "{
 \"exe\": \"$EXE\",
 \"arch\": \"qwen4exp_q4_lite\",
 \"args\": $ARGS,
 \"cwd\": \"$E/terminal\",
 \"tokenizer\": \"$P/tokenizer\",
 \"model_name\": \"qwen4-35b-a3b-compact\",
 \"aliases\": [\"qwen4-35b-a3b-compact\"],
 \"log\": \"$ETAT/qwen4-$PORT.moteur.log\",
 \"host\": \"127.0.0.1\",
 \"port\": $PORT,
 \"open_browser\": false,
 \"backend\": \"hip\",
 \"drafting\": \"off\",
 $MTP_CLES
 \"effort\": \"$EFFORT\",
 \"env\": {\"HSA_ENABLE_SDMA\": \"0\"}
}" > "$CONFIG"
export HSA_DISABLE_COREDUMP_ON_EXCEPTION=1   # 15,3 Go de vidage de la carte par plantage (2026-12-29)
export HSA_ENABLE_SDMA=0 PYTHONPATH="$E/terminal"
# Table rocBLAS mesurée sur cette carte (reglage-rocblas.sh) : lecture +20 % sur 350 jetons, +4 % sur 6 000 (2026-12-24).
if [[ -d "$S/tables-rocblas" ]]; then export STRATA_ROCBLAS_TUNING="${STRATA_ROCBLAS_TUNING:-$S/tables-rocblas}"; fi
# Au-delà de ~260k, la 0.2.35 garde le cache en RAM de son propre chef (« KV streaming ») et le démarrage se bloque sur
# cette carte : 12 fois sur 12 à 524k et 1M, 0 sur 5 une fois ce mode coupé (2026-12-23). Le cache tient sur la carte.
export STRATA_KV_AUTO_RESIDENT="${STRATA_KV_AUTO_RESIDENT:-0}"
# Depuis la 0.2.35, Strata convertit ce modèle pour son moteur principal au premier démarrage (~70 s, 6 Go à côté du
# pack), puis cherche ce moteur dans son dossier de téléchargements (`component:…`), absent d'une installation compilée
# ici : le serveur sortait en code 5 à chaque chargement (constaté le 2026-12-23). La conversion est donc faite avant, et
# le moteur nommé est celui qui lit ce format, le même que pour heretic.
if [[ -x "$E/bin/strata-q4exp" ]] && grep -q -- '--move-to-main' "$E/terminal/setup.py" 2>/dev/null; then
  "$VENV/bin/python" "$E/terminal/setup.py" --move-to-main "$CONFIG" >&2
  # Strata ne reconnaît sa propre conversion qu'à un programme nommé `strata`, et coupait sinon la couche de brouillon
  # (« a file is missing », 66 tok/s) ; ici ce nom est pris par le moteur de Gyro, compilé pour une autre géométrie.
  mkdir -p "$E/bin/q4exp" && ln -sfn ../strata-q4exp "$E/bin/q4exp/strata"
  sed -i "s|\"component:strata-q4[a-z-]*\"|\"$E/bin/q4exp/strata\"|" "$CONFIG"
  [[ "$MTP" == on ]] && sed -i "s|\"drafting\": \"off\"|\"drafting\": \"${STRATA_QWEN4_DRAFTING:-mtp}\"|" "$CONFIG"
  # Cette conversion réécrit les arguments et perdait ceux ajoutés ici, sans un mot : un essai de cache réduit a été
  # jugé sans effet le 2026-12-24 alors que le moteur ne l'avait jamais reçu. Ils sont donc posés après elle.
  # Place laissée au bureau. Sans elle le moteur prenait 15,16 Gio et la carte montait à 15,9 sur 15,98 : une page WebGL
  # suffisait à faire déborder 1,5 Gio en RAM, et le débit tombait à 23 tok/s. À 1700 Mio il prend 14,23 Gio et garde
  # 68 tok/s, la même page ouverte (2026-12-24, demande de l'opérateur : 1 Go pour le bureau).
  # La 0.2.41 compte elle-même 256 Mio de plus pour ce qu'elle alloue après les experts : 1450 y laisse la même place
  # (carte à 14,76 Gio dans les deux cas).
  if [[ "$(cat "$E/VERSION" 2>/dev/null)" =~ v0\.2\.(2[0-9]|3[0-9]|40)[^0-9] ]]; then RESERVE=1700; else RESERVE=1450; fi
  AJOUTS="--vram-reserve-mib ${STRATA_QWEN4_RESERVE:-$RESERVE} ${STRATA_QWEN4_ARGS:-}"
  python3 - "$CONFIG" $AJOUTS <<'PY'
import json, sys
f, ajouts = sys.argv[1], sys.argv[2:]
c = json.load(open(f)); a = c["args"]; i = 0
while i < len(ajouts):
    paire = ajouts[i:i + 2] if i + 1 < len(ajouts) and not ajouts[i + 1].startswith("--") else ajouts[i:i + 1]
    if paire[0] in a:
        j = a.index(paire[0]); del a[j:j + len(paire)]
    a += paire; i += len(paire)
json.dump(c, open(f, "w"), indent=1)
PY
fi
# La 0.2.41 garde une seconde copie des matrices denses (1 275 Mio) pour le décodage. Sur 16 Gio elle chassait les deux tiers
# des experts de la carte : 50 tok/s au lieu de 75 (2026-12-24). Sans elle, la lecture reste deux fois plus rapide qu'en 0.2.35.
export STRATA_Q8_PACKED="${STRATA_Q8_PACKED:-0}"
# Hors du swap, et arrêté avec le backend, comme Gyro et Inkling.
SCOPE=()
GESTIONNAIRE="$(systemctl --user is-system-running 2>/dev/null || true)"
if [[ "${HERMES_STRATA_SANS_SCOPE:-0}" != 1 && ( "$GESTIONNAIRE" == running || "$GESTIONNAIRE" == degraded ) ]] \
   && command -v systemd-run >/dev/null; then
  SCOPE=(systemd-run --user --scope --quiet --collect --unit="hermes-os-strata-qwen4-$PORT-$$"
         -p MemorySwapMax=0 -p MemoryZSwapMax=0 -p PartOf=hermes-os-backend.service)
fi
# Reprendre un contexte déjà lu (2026-12-26). Une version qui ne connaît pas l'option refuserait de démarrer : on la cherche.
SLOTS=()
if [[ -n "${HERMES_SLOTS_DISQUE:-}" ]] && grep -q -- '"--slot-save-path"' "$E/terminal/serve/server.py" 2>/dev/null; then
  SLOTS=(--slot-save-path "$HERMES_SLOTS_DISQUE")
fi
exec "${SCOPE[@]}" "$VENV/bin/python" "$E/terminal/serve/server.py" --engine strata --config "$CONFIG" --port "$PORT" "${SLOTS[@]}"
