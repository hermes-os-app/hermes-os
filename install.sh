#!/usr/bin/env bash
# Hermes OS sur un Linux neuf : les outils d'abord (packaging/linux/outils.sh), l'installeur ensuite. Les options passent à l'installeur.
#   ./install.sh        ./install.sh --dry-run        ./install.sh --yes
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[[ "$(uname -s)" == Linux ]] || { echo "Linux only. On Windows: the installer from the Releases page." >&2; exit 1; }
if [[ "$(id -u)" == 0 ]]; then echo "Run this as your own user, not as root: Hermes OS lives in your session." >&2; exit 1; fi
bash packaging/linux/outils.sh "$@"
OUTILS="${XDG_DATA_HOME:-$HOME/.local/share}/hermes-os/outils"
[[ -x "$OUTILS/node/bin/node" ]] && export PATH="$OUTILS/node/bin:$PATH"
PY=python3; [[ -x "$OUTILS/python/bin/python3" ]] && PY="$OUTILS/python/bin/python3"
"$PY" -m installer install "$@"

# « Installé » se dit quand Hermes OS répond : les premières secondes, l'écran recevait des erreurs (Linux neuf, 2026-12-31).
if systemctl --user is-active --quiet hermes-os-backend.service hermes-os-frontend.service 2>/dev/null; then
  for _ in $(seq 1 60); do
    curl -sf -m 3 http://127.0.0.1:3000/api/v1/installation >/dev/null && { PRET=1; break; }
    sleep 2
  done
  if [[ -n "${PRET:-}" ]]; then
    echo "Hermes OS : http://127.0.0.1:3000"
    # Quelqu'un est devant l'écran : il n'a plus rien à chercher. `--yes` et une session sans bureau n'ouvrent rien.
    if [[ -t 0 && -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" && " $* " != *" --yes "* && " $* " != *" --oui "* ]]; then
      setsid "$HOME/.local/bin/hermes-os-session" </dev/null >/dev/null 2>&1 &
    fi
    exit 0
  fi
  echo "Hermes OS does not answer yet: journalctl --user -u hermes-os-backend.service -n 50" >&2; exit 1
fi
