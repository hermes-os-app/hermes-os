#!/usr/bin/env bash
# Applique ou vérifie le patch qui fait lire à Omakoe l'état vocal de
# Hermes OS (omarchy/omakoe/README.md). Idempotent : un patch déjà présent
# n'est pas réappliqué.
set -euo pipefail
PLUGIN="${OMAKOE_DIR:-$HOME/.config/omarchy/plugins/io.github.ok.omakoe}"
PATCH="$(cd -- "$(dirname -- "$0")/.." && pwd)/omarchy/omakoe/0001-read-hermes-os-voice-feed.patch"

[ -d "$PLUGIN/.git" ] || { echo "Omakoe absent : $PLUGIN" >&2; exit 1; }
applique() { grep -q "hermes-os/voice-hud.json" "$PLUGIN/VoxtypeBridge.qml"; }

case "${1:-check}" in
  apply)
    if applique; then echo "déjà appliqué"; exit 0; fi
    git -C "$PLUGIN" switch -c hermes-os 2>/dev/null || git -C "$PLUGIN" switch hermes-os
    git -C "$PLUGIN" am --3way "$PATCH"
    echo "appliqué — lancer : omarchy restart shell"
    ;;
  check)
    if applique; then echo "patch : présent ($(git -C "$PLUGIN" rev-parse --abbrev-ref HEAD))"
    else echo "patch : absent — scripts/omakoe-hermes.sh apply" >&2; exit 1; fi
    node "$PLUGIN/tests/model-tests.js"
    ;;
  *) echo "usage : $0 apply|check" >&2; exit 2 ;;
esac
