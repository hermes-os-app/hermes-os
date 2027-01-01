#!/usr/bin/env bash
# Lanceur d'Inkling 2 Mini pour Hermes OS (2026-11-25) : `inkling-2-mini.sh PORT FENETRE`, appelé par LlamaServerManager
# quand l'entrée du catalogue porte `lanceur:`. Mesures : experiments/moe-optimisation/RAPPORT-INKLING-2026-11-22.md.
#
# Pourquoi un lanceur et pas le binaire de production : l'architecture `inkling2_loop` n'existe dans llama.cpp qu'à partir
# de b12600, et le correctif des passes bouclées (#32704, sans lui la sortie est fausse) après ; le lien `actif` est en
# v1.0.0 (b12359). Basculer `actif` engage tous les modèles du catalogue : comparaison à faire à part (backend/maj/llamacpp.py).
#
# Modèle  : MoE bouclé, 24 couches stockées, 6 à 17 parcourues trois fois par jeton. Les experts gardés en RAM sont ceux
#           des couches non bouclées (0-5, 18-23) : un expert d'une couche bouclée sur le processeur coûterait trois fois.
# Deux tampons dominent la VRAM, tous deux mesurés :
#   --no-op-offload   sans lui, la lecture du prompt recopie sur la carte les experts gardés en RAM : 8,3 Gio pour
#                     12 couches (les passes bouclées multiplient la copie). Aucun placement ne tient sans.
#   -ub               l'attention complète matérialise sa matrice malgré -fa on : tampon ≈ fenêtre × ub × 196 octets.
#                     La fenêtre se paie en taille de lot, donc en vitesse de lecture du prompt.
# Goulot  : la carte (12 402 nœuds de graphe par jeton). 4 couches d'experts au processeur au lieu de 8 : 24,8 tok/s au lieu
#           de 23,3 ; -t 12 : inchangé. Le drafter DSpark d'Unsloth ne se charge pas (vocabulaire de 201 024 jetons contre
#           200 058 dans tous les fichiers lisibles par llama.cpp amont).
set -euo pipefail
PORT="${1:?port}"; FENETRE="${2:?fenetre}"
BIN="${INKLING_BIN:-$HOME/.local/share/hermes-os-llamacpp/v1.1.0-b12632/build/bin/llama-server}"
MODELE="${INKLING_GGUF:-$HOME/AI/Models/GGUF/Inkling-2-Mini-AD-Q4_K.gguf}"
if (( FENETRE > 65536 )); then
  # 131072 : 12 couches non bouclées au processeur, lots de 64 (Q4 à 8 couches et ub 64 : 15,31 Gio, refusé).
  PLACEMENT='blk\.([0-5]|1[89]|2[0-3])\.ffn_.*_exps\.weight=CPU'; UB=64
else
  # 65536 : 8 couches au processeur, lots de 128 : 23,3 tok/s, prompt lu à 198 tok/s, 13,4 Gio.
  PLACEMENT='blk\.([0-3]|2[0-3])\.ffn_.*_exps\.weight=CPU'; UB=128
fi
exec "$BIN" -m "$MODELE" -c "$FENETRE" -ngl 999 -fa on -ctk q8_0 -ctv q8_0 -ot "$PLACEMENT" --no-op-offload -ub "$UB" \
  -np 1 --cache-ram 2048 --jinja --temp 1.0 --top-p 1.0 --top-k 0 --min-p 0.0 --host 127.0.0.1 --port "$PORT"
