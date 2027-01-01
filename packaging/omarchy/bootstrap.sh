#!/usr/bin/env bash
# From a fresh clone to a running Hermes OS (PR #9, 2026-09-27).
#
#   git clone <dépôt> && cd <dépôt> && ./packaging/omarchy/bootstrap.sh [--preset standard]
#
# Depuis le 2026-12-23, un simple alias de `python3 -m installer installer` : les étapes (prérequis, .venv, dépendances,
# build, intégration, diagnostic) vivaient ici en double du paquet `installer`, qui fait aussi Windows, la réparation et
# la mise à jour. Le nom reste parce que la documentation et les machines déjà installées l'emploient.
#
# `--oui` : ce script n'a jamais posé de question, et il est appelé par d'autres. Il ne vaut pas pour les modèles, que
# l'installeur ne télécharge qu'après un accord donné fichier par fichier.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
command -v python3 >/dev/null || { echo "Prérequis absent : python3 (pacman -S python)." >&2; exit 1; }
exec python3 -m installer installer --oui "$@"
