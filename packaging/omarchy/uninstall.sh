#!/usr/bin/env bash
# Removes the Omarchy integration installed by install.sh. Stops and disables
# the Hermes OS units first so uninstall never leaves an owned process behind,
# then removes only the files install.sh itself created (symlinks, unit
# files, desktop entry, environment file, session lock/state) — never touches
# the repository checkout or unrelated systemd --user state.
#
# The list of what to remove comes from targets.sh, shared with install.sh
# (PR #9, 2026-09-27): the previous hand-written copy had missed
# hermes-os-embedding, which uninstall therefore never stopped nor removed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=targets.sh
source "$ROOT/packaging/omarchy/targets.sh"

for unit in "${UNITS[@]}"; do
  user_systemctl disable --now "$unit" 2>/dev/null || true
done

while IFS= read -r path; do
  rm -f "$path"
done < <(integration_paths)

user_systemctl daemon-reload

rm -rf "$ENV_DIR"

echo "Intégration Omarchy de Hermes OS désinstallée."
echo "Le dépôt et son contenu (code, .venv, data/) ne sont pas touchés."
echo "Sauvegardes d'intégration conservées dans $BACKUP_ROOT."
