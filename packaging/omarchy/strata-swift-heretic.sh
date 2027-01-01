#!/usr/bin/env bash
# Lanceur de Swift-Heretic 35B (Swift Qwen4 d'UkisAI décensuré par OS-Software, UD-Q4_K_XL) sous Strata, en 512k ou en 262k léger (2026-12-29) :
# même architecture qu'Heretic, donc le lanceur écrit pour lui, avec les fichiers d'experiments/swift-qwen4-strata/preparer-heretic.sh.
# La moitié des experts tient sur la carte, le reste en RAM : `--resident-experts` n'y copie que ce qui manque à la carte.
# Usage : packaging/omarchy/strata-swift-heretic.sh [PORT] [FENETRE]
S="${HERMES_OS_STRATA:-$HOME/.local/share/hermes-os-strata}"
export STRATA_HERETIC_NOM=swift-heretic STRATA_HERETIC_MODELE=swift-heretic-35b STRATA_HERETIC_PACK="$S/packs/swift-heretic-35b-q4kxl"
# La table n-gramme et le projecteur d'images viennent d'Heretic (même empreinte que la table publiée avec Swift-Heretic, 419b9385…).
export STRATA_HERETIC_TABLE="$STRATA_HERETIC_PACK/ple.gguf" STRATA_HERETIC_MMPROJ="$STRATA_HERETIC_PACK/mmproj.gguf"
# Swift est entraîné et mesuré par ses auteurs en « xhigh ».
export STRATA_HERETIC_EFFORT="${STRATA_HERETIC_EFFORT:-xhigh}"
# Quatre mots devinés d'avance : 119 tok/s contre 112 avec trois (31 000 jetons). q4_0 : même rappel, 5/5 à cinq profondeurs.
export STRATA_HERETIC_KV="${STRATA_HERETIC_KV:-q4_0}" STRATA_HERETIC_SPEC="${STRATA_HERETIC_SPEC:-4}"
# 512 Mio de réserve montaient la carte à 15,7 Gio, bureau compris. La réserve de conversations, 3,5 Gio d'office, est ramenée à
# 1 Gio : à 512k, il ne reste déjà que 3,2 Gio de RAM.
# Version légère (2026-12-30), d'office jusqu'à 262k : les experts absents de la carte restent dans le cache de fichiers, que le noyau
# reprend quand un autre en a besoin. 5 Gio de RAM au lieu de 17, 73 à 91 tok/s au lieu de 106. La 512k y passe d'elle-même quand il
# n'y a pas ses 17 Gio et 2,5 de marge : le chat charge sans contrôler la RAM, et le noyau a tué le moteur la nuit du 2026-12-30.
LIBRE_MIO=$(awk '/^MemAvailable/{printf "%d", $2/1024}' /proc/meminfo)
if (( ${2:-524288} <= 262144 || LIBRE_MIO < 19968 )); then
  LEGER="--mmap-experts --vram-reserve-mib 1024 --conversation-cache-mib 512"
  echo "swift-heretic : version légère (fenêtre ${2:-524288}, $LIBRE_MIO Mio de RAM disponibles)" >&2
fi
export STRATA_HERETIC_ARGS="${STRATA_HERETIC_ARGS:-${LEGER:---resident-experts --vram-reserve-mib 1024 --conversation-cache-mib 1024}}"
if [[ -z "${STRATA_HERETIC_MOTEUR:-}" ]]; then
  if [[ -e "$S/actif-swift-heretic" ]]; then export STRATA_HERETIC_MOTEUR="$S/actif-swift-heretic"; else export STRATA_HERETIC_MOTEUR="$S/actif"; fi
fi
exec "$(dirname "$(readlink -f "$0")")/strata-qwen4-heretic.sh" "$@"
