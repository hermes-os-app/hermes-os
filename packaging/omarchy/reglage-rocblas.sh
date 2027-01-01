#!/usr/bin/env bash
# Mesure sur cette carte la table rocBLAS que lisent les lanceurs Strata (Gyro, Qwen4, heretic) : ~8 minutes, carte libre.
#
# Pourquoi : sur gfx1030, rocBLAS choisit mal son programme pour beaucoup de petits blocs (jusqu'à 17 fois plus lent que le
# meilleur). Strata livre des tables qui corrigent ce choix, mais chacune ne vaut que pour UNE version exacte de rocBLAS :
# la mise à jour de ROCm vers 10.2 (rocBLAS 5.8.0) a rendu muette celle de Gyro, sans erreur visible (2026-12-24).
# À REFAIRE après chaque mise à jour du paquet `rocblas`, même à numéro de version inchangé (les indices changent).
#
# Usage : packaging/omarchy/reglage-rocblas.sh
set -euo pipefail
S="${HERMES_OS_STRATA:-$HOME/.local/share/hermes-os-strata}"; D="$S/tables-rocblas"; ROCM="${ROCM_PATH:-/opt/rocm}"
SRC="$(readlink -f "$S/actif")/terminal/tools/hip/tune_rocblas.cpp"
[[ -f "$SRC" ]] || { echo "reglage-rocblas : absent : $SRC" >&2; exit 1; }
RESERVE=/tmp/hermes-carte.json
[[ -e "$RESERVE" ]] && { echo "carte réservée : $(cat "$RESERVE")" >&2; exit 1; }
echo "{\"pid\": $$, \"travail\": \"table rocBLAS de la carte\"}" > "$RESERVE"
T="$(mktemp -d)"; trap 'rm -rf "$T"; rm -f "$RESERVE"' EXIT
mkdir -p "$D"
g++ -O2 -std=c++17 -D__HIP_PLATFORM_AMD__ -I"$ROCM/include" "$SRC" -L"$ROCM/lib" -lamdhip64 -lrocblas -Wl,-rpath,"$ROCM/lib" -o "$T/tune"
# Les formes de Gyro (par défaut dans l'outil), puis les deux seules qui gagnent à 16384 (la passe complète à 16384 n'avait rien rendu en 4 minutes),
# puis celles de Qwen4-35B, absentes de l'outil : relevées avec STRATA_ROCBLAS_VERBOSE=1.
"$T/tune" --tokens 256,512,1024,2048,4096,8192 --tuning-out "$T/table.txt" | grep -E '^best' || true
CAS=(--case 16384,6144,2560,6144 --case 16384,2560,6144,2560)
for f in 2048,2048,2048 8192,256,8192 512,2048,512 256,8192,256 8192,2048,8192 4,8192,4 4096,2048,4096 32,2048,64 \
         256,2048,256 2048,512,2048 2048,4096,2048 1,2048,1 128,2048,128; do
  for t in 256 512 1024 2048 4096; do CAS+=(--case "$t,$f"); done
done
"$T/tune" "${CAS[@]}" --tuning-out "$T/suite.txt" | grep -E '^best' || true
grep '^f16o' "$T/suite.txt" >> "$T/table.txt"
# Le nom attendu par le moteur vient de l'en-tête : « STRATA_ROCBLAS_TUNING_V1 <carte> <version> », points finaux retirés.
read -r _ CARTE VERSION < <(grep '^STRATA_ROCBLAS_TUNING_V1' "$T/table.txt")
CIBLE="$D/$CARTE-rocblas-$(sed 's/\.*$//' <<<"$VERSION").txt"
mv "$T/table.txt" "$CIBLE"; echo "table posée : $CIBLE ($(grep -c '^f16o' "$CIBLE") lignes)"
