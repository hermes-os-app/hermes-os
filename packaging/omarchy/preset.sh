#!/usr/bin/env bash
# Applique un préréglage d'installation (§9.3 Lot E, item 30).
#
#   preset.sh <nom> [--dry-run]
#
# Jusqu'ici, install.sh finissait sur trois lignes « pour activer X :
# systemctl --user enable --now … » : choisir ce qui tourne demandait de
# savoir ce que chaque résident fait. Un préréglage nomme un usage
# (presets.conf) et décide pour lui — puis le dit, et l'écrit dans
# l'environnement (HERMES_PRESET) pour que le diagnostic sache qu'un
# résident éteint l'a été exprès.
#
# --dry-run : dit ce qui serait fait, ne touche à rien.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=targets.sh
source "$ROOT/packaging/omarchy/targets.sh"
PRESETS="$ROOT/packaging/omarchy/presets.conf"

nom="${1:-}"
a_blanc=0
[[ "${2:-}" == "--dry-run" ]] && a_blanc=1

connus="$(grep -E '^[a-z_-]+=' "$PRESETS" | cut -d= -f1 | tr '\n' ' ')"
ligne="$(grep -E "^${nom}=" "$PRESETS" || true)"
if [[ -z "$nom" || -z "$ligne" ]]; then
  echo "Préréglage inconnu : '${nom}'. Connus : ${connus}" >&2
  exit 2
fi
voulus=" ${ligne#*=} "
# Les résidents qu'un préréglage gouverne : la réunion de toutes les lignes.
gouvernes="$(grep -E '^[a-z_-]+=' "$PRESETS" | cut -d= -f2 | tr ' ' '\n' | sort -u | grep -v '^$')"

faire() {
  if (( a_blanc )); then
    echo "[à blanc] $*"
  else
    "$@"
  fi
}

echo "Préréglage : $nom"
for unite in $gouvernes; do
  if [[ "$voulus" == *" $unite "* ]]; then
    if [[ "$unite" == "hermes-os-laya.service" \
          && ! -x "${HERMES_LAYA_VENV:-$HOME/.local/share/hermes-os/laya-venv}/bin/python" ]]; then
      faire "$ROOT/packaging/omarchy/install-laya.sh"
    fi
    if [[ "$unite" == "hermes-os-decide.socket" \
          && ! -x "${HERMES_DECIDE_VENV:-$HOME/.local/share/hermes-os/gliner-venv}/bin/python" ]]; then
      faire "$ROOT/packaging/omarchy/install-decide.sh"
    fi
    faire user_systemctl enable "$unite"
  else
    faire user_systemctl disable --now "$unite"
    # Une socket éteinte ne réveille plus son service ; celui qui tourne encore s'arrête aussi.
    [[ "$unite" == *.socket ]] && faire user_systemctl stop "${unite%.socket}.service"
  fi
done

ENV_FILE="$ENV_DIR/environment"
if (( a_blanc )); then
  echo "[à blanc] HERMES_PRESET=$nom dans $ENV_FILE"
elif [[ -f "$ENV_FILE" ]]; then
  if grep -q '^HERMES_PRESET=' "$ENV_FILE"; then
    sed -i "s|^HERMES_PRESET=.*|HERMES_PRESET=$nom|" "$ENV_FILE"
  else
    printf 'HERMES_PRESET=%s\n' "$nom" >> "$ENV_FILE"
  fi
fi
echo "Les résidents activés démarrent à la prochaine ouverture de Hermes OS."
