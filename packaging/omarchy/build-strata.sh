#!/usr/bin/env bash
# Compiler une release de Strata pour la RX 6800 (HIP gfx1030), appelé par backend/maj/strata.py (2026-12-11).
#
#   STRATA_SRC=<sources au tag> STRATA_OUT=<moteur-vX.Y.Z> [JOBS=N] build-strata.sh
#
# Huit programmes, rangés dans $STRATA_OUT/bin :
#   strata          Qwen3.8-Flash-Next et Qwen3.6                géométrie par défaut, préremplissage MMQ
#   strata-device   la sonde de la carte du serveur
#   strata-inkling  Inkling 2 Mini
#   strata-q4exp    Qwen4-35B-A3B, fichiers UD GGUF              géométrie q4_lite
#   strata-q4-lite  Qwen4-35B-A3B, fichiers .strata              hôte autonome, jusqu'à la 0.2.44
#   strata-nemochonk  Mistral 5 Nano                             préremplissage et décodage sur la carte
#   strata-glimmer  Muse-Glimmer, pour le comparer à llama.cpp   rien ne le sert encore
#   strata-vision   le lecteur d'images de Qwen4 Heretic         processeur seul, aucune VRAM
# Options reprises de tools/packaging/build_hip_linux.sh de Strata. Mesuré le 2026-12-11 sur la v0.2.29 : 7 min 30.
# Le ROCm du système (/opt/rocm), pas les roues TheRock de l'installeur : c'est lui que servent les autres moteurs.
set -euo pipefail
: "${STRATA_SRC:?STRATA_SRC=dossier des sources}" "${STRATA_OUT:?STRATA_OUT=dossier de sortie}"
ARCH="${STRATA_ARCH:-gfx1030}"; JOBS="${JOBS:-10}"
export CCACHE_DISABLE=1
H=(-G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_HIP_COMPILER=/opt/rocm/llvm/bin/clang++ -DCMAKE_PREFIX_PATH=/opt/rocm)
B="$STRATA_SRC/engine"
etape() { echo "[strata] $*"; }

etape "1/6 moteur principal"
cmake -S "$B" -B "$B/build-hip" "${H[@]}" -DSTRATA_ENABLE_HIP=ON -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_PREFILL_MMQ=ON \
  -DCMAKE_HIP_ARCHITECTURES="$ARCH" -DSTRATA_BUILD_TESTS=OFF -DGGML_CCACHE=OFF -DSTRATA_BUILD_INKLING2=ON
cmake --build "$B/build-hip" -j "$JOBS" --target strata strata-device
etape "2/6 Inkling"
cmake --build "$B/build-hip" -j "$JOBS" --target strata-inkling
etape "3/6 Qwen4 (q4_lite)"
cmake -S "$B" -B "$B/build-q4" "${H[@]}" -DSTRATA_ENABLE_HIP=ON -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_BUILD_TESTS=OFF \
  -DCMAKE_HIP_ARCHITECTURES="$ARCH" -DSTRATA_GEOMETRY=q4_lite -DGGML_CCACHE=OFF
cmake --build "$B/build-q4" -j "$JOBS" --target strata
etape "4/6 hôte q4-lite"
# La 0.2.45 garde ce dossier pour ses calculs mais n'a plus de programme à part : `strata-q4exp` lit aussi les `.strata`.
if [[ -f "$B/src/q4lite/CMakeLists.txt" ]]; then
  cmake -S "$B/src/q4lite" -B "$B/build-q4lite" "${H[@]}" -DQ4LITE_HIP=ON -DQ4LITE_HIP_ARCH="$ARCH" -DQ4LITE_VENDORED_ZSTD=ON \
    -DCMAKE_CXX_FLAGS=-DSTRATA_GGUF_MAIN_DISABLED=1
  cmake --build "$B/build-q4lite" -j "$JOBS" --target strata-q4-lite
fi
# Mistral suit le moteur actif, mais son programme avait été compilé à la main : une mise à jour l'aurait laissé sans moteur
# (vu le 2026-12-28, avant la 0.2.44).
etape "Mistral 5 Nano"
cmake -S "$B/src/nemochonk/hip" -B "$B/build-nemochonk-hip" "${H[@]}" -DNC_HIP_ARCH="$ARCH"
cmake --build "$B/build-nemochonk-hip" -j "$JOBS" --target strata-nemochonk
etape "Muse-Glimmer"
if ! { cmake -S "$B/src/glimmer" -B "$B/build-glimmer" "${H[@]}" -DSTRATA_ENABLE_HIP=ON -DCMAKE_HIP_ARCHITECTURES="$ARCH" \
         -DSTRATA_GLIMMER_AVX2=OFF && cmake --build "$B/build-glimmer" -j "$JOBS" --target strata-glimmer; }; then
  etape "Glimmer non compilé : aucun modèle servi n'en dépend"
fi
# Compilé à la main jusqu'au 2026-12-24 : chaque mise à jour l'effaçait, et Heretic perdait la vue sans un message.
etape "5/6 lecteur d'images"
# Un échec ici n'arrête rien : la mise à jour reprend alors le dernier lecteur qui marchait (backend/maj/strata.py).
if ! { cmake -S "$STRATA_SRC/terminal/tools/vision" -B "$B/build-vision" -G Ninja -DCMAKE_BUILD_TYPE=Release -DSTRATA_PORTABLE=OFF \
         -DSTRATA_VISION_METAL=OFF && cmake --build "$B/build-vision" -j "$JOBS" --target strata-vision; }; then
  etape "lecteur d'images non compilé : le précédent sera repris"
fi
etape "6/6 installation"
mkdir -p "$STRATA_OUT/bin"
if [[ -x "$B/build-vision/bin/strata-vision" ]]; then cp "$B/build-vision/bin/strata-vision" "$STRATA_OUT/bin/"; fi
cp "$B/build-hip/strata" "$B/build-hip/strata-device" "$B/build-hip/src/inkling2/strata-inkling" "$STRATA_OUT/bin/"
cp "$B/build-q4/strata" "$STRATA_OUT/bin/strata-q4exp"
cp "$B/build-nemochonk-hip/strata-nemochonk" "$STRATA_OUT/bin/"
if [[ -x "$B/build-glimmer/strata-glimmer" ]]; then cp "$B/build-glimmer/strata-glimmer" "$STRATA_OUT/bin/"; fi
if [[ -f "$B/build-q4lite/strata-q4-lite" ]]; then cp "$B/build-q4lite/strata-q4-lite" "$STRATA_OUT/bin/"; fi
rm -rf "$STRATA_OUT/terminal"; cp -a "$STRATA_SRC/terminal" "$STRATA_OUT/terminal"
# Sans les sources du moteur à côté, terminal/ cherche sa bibliothèque GGUF dans son propre third_party
# (tools/_paths.py). Oubliée jusqu'au 2026-12-23 : Qwen4 s'arrêtait au lancement sur « gguf-py was not found ».
mkdir -p "$STRATA_OUT/terminal/third_party"
cp -a "$B/third_party/strata-gguf-py" "$STRATA_OUT/terminal/third_party/"
[[ -d "$STRATA_OUT/terminal/third_party/strata-gguf-py/gguf" ]] || { echo "[strata] bibliothèque GGUF absente" >&2; exit 1; }
etape "fini"
