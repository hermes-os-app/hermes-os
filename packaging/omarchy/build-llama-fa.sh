#!/usr/bin/env bash
# Rebuilds llama-server with GGML_CUDA_FA_ALL_QUANTS (2026-09-28).
#
# The system llama-cpp package lacks the option: any mixed KV pair
# (q4_0/f16, the 27B's) runs attention on the CPU without an error —
# 4.9 tok/s instead of 23.5 measured on the same commit. The rebuilt binary
# used to exist only in one machine's .env; this makes it reproducible.
#
#   ./packaging/omarchy/build-llama-fa.sh            # ~25 min on 18 threads
#   LLAMA_FA_DIR=/ailleurs ./packaging/omarchy/build-llama-fa.sh
#
# Same commit as the package the measurements were taken against (build
# 10809) — a different commit would be a different measurement. Needs ROCm
# under /opt/rocm and git/cmake. Prints the LLAMACPP_BINARY line for .env;
# does not edit .env itself.
set -euo pipefail

COMMIT="${LLAMA_FA_COMMIT:-5266f24da7}"
DIR="${LLAMA_FA_DIR:-$HOME/.local/share/hermes-os/llama.cpp-fa}"
GPU="${AMDGPU_TARGETS:-gfx1030}"   # RX 6800
JOBS="${JOBS:-$(nproc)}"

for outil in git cmake /opt/rocm/bin/amdclang++; do
  command -v "$outil" >/dev/null || { echo "Prérequis absent : $outil" >&2; exit 1; }
done

if [[ ! -d "$DIR/.git" ]]; then
  git clone --filter=blob:none https://github.com/ggml-org/llama.cpp "$DIR"
fi
git -C "$DIR" fetch --quiet origin
git -C "$DIR" checkout --quiet -- ggml/src/ggml-cuda/mmq.cu   # notre correctif d'une passe précédente
git -C "$DIR" checkout --quiet --detach "$COMMIT"

# Lecture d'un prompt par rocBLAS (2026-12-24, experiments/muse-glimmer-2026-12) : 264 -> 324 tok/s sur Muse Glimmer.
# Inerte sans HERMES_LECTURE_GEMM, que le catalogue pose modèle par modèle (`lecture_gemm:`). Si une version future de
# llama.cpp ne l'accepte plus, on compile sans : le modèle lit moins vite, rien ne casse.
CORRECTIF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/llama-lecture-gemm.patch"
if git -C "$DIR" apply --check "$CORRECTIF" 2>/dev/null; then
  git -C "$DIR" apply "$CORRECTIF"
else
  echo "Correctif de lecture non applicable à $COMMIT : compilation sans lui." >&2
fi

# Vulkan en plus de HIP, dans le même binaire (2026-11-12, experiments/moe-optimisation) : sur cette RX 6800, un MoE qui
# tient entier sur la carte décode 18 à 27 % plus vite en Vulkan (LFM2.5-24B 135 → 171 tok/s), un MoE qui déborde reste
# plus rapide en HIP. Le catalogue choisit par modèle (`device: Vulkan0`). Les en-têtes Vulkan et SPIR-V ne sont pas
# installés par pacman ici : LLAMA_FA_VULKAN_PREFIX désigne un préfixe qui les porte (Khronos, en-têtes seuls). Sans lui,
# le binaire est HIP seul, comme avant.
VULKAN=()
if [[ -n "${LLAMA_FA_VULKAN_PREFIX:-}" ]]; then
  [[ -d "$LLAMA_FA_VULKAN_PREFIX/include/vulkan" ]] || { echo "En-têtes Vulkan absents de $LLAMA_FA_VULKAN_PREFIX" >&2; exit 1; }
  VULKAN=(-DGGML_VULKAN=ON "-DCMAKE_PREFIX_PATH=/opt/rocm;$LLAMA_FA_VULKAN_PREFIX"
          "-DVulkan_INCLUDE_DIR=$LLAMA_FA_VULKAN_PREFIX/include" -DVulkan_LIBRARY=/usr/lib/libvulkan.so)
fi

HIPCXX=/opt/rocm/llvm/bin/clang HIP_PATH=/opt/rocm cmake -S "$DIR" -B "$DIR/build" \
  -DGGML_HIP=ON -DAMDGPU_TARGETS="$GPU" -DGGML_CUDA_FA_ALL_QUANTS=ON \
  -DGGML_HIP_GRAPHS=ON -DGGML_HIP_NO_VMM=ON -DGGML_NATIVE=ON \
  -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF "${VULKAN[@]}" \
  -DCMAKE_C_COMPILER=/opt/rocm/bin/amdclang -DCMAKE_CXX_COMPILER=/opt/rocm/bin/amdclang++
cmake --build "$DIR/build" -j "$JOBS" --target llama-server llama-bench

BIN="$DIR/build/bin/llama-server"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# Checked, not assumed: the symbol table says whether the mixed kernels exist.
if [[ -x "$ROOT/.venv/bin/python" ]]; then
  (cd "$ROOT" && LLAMACPP_BINARY="$BIN" .venv/bin/python -m backend.runtime.llamacpp_binary)
fi
echo
echo "À mettre dans $ROOT/.env :"
echo "LLAMACPP_BINARY=$BIN"
