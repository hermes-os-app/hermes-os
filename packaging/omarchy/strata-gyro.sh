#!/usr/bin/env bash
# Lanceur de Qwen3.8-Flash-Next Gyro-S pour Hermes OS (2026-11-12) : le moteur Strata à la place de llama-server.
# Appelé par `LlamaServerManager` quand l'entrée du catalogue porte `lanceur:` ; mesures et choix :
# experiments/moe-optimisation/RAPPORT.md, § 3.
#
# Moteur  : Strata v0.2.13.1 (moteur 0.1.59.1), compilé en HIP pour gfx1030 avec le ROCm 7.2.4 du système. Ce n'est pas
#           llama.cpp : aucun llama.cpp officiel ne lit les types TQK6/TQK7, et le fork qui les lit plafonne à 7 tok/s ici.
#           Strata garde sur la carte les experts les plus utilisés (cache par expert, pas par couche).
# Mesuré  : fenêtre 262 144 ; prompt de 1 868 jetons lu à 329 tok/s, génération 33,5 tok/s ; prompt de 126 013 jetons lu à
#           738 tok/s, génération 32,1 tok/s ensuite ; 12,7 Gio sur la carte bureau compris, 17,9 Gio de RAM disponibles.
#           Validé jusqu'à 239 444 jetons de prompt (791 tok/s, sans tête MTP). Rappel à 5 paliers non mesuré.
# Avant   : fork strix-llama.cpp en Vulkan, `--n-cpu-moe 44` : 134 à 151 tok/s en prefill, 6,7 à 7,0 tok/s en génération.
#
# Choix, chacun mesuré seul à 262k (base 203 tok/s en prefill, 27,4 en génération) :
#   --mmap-experts          les experts hors carte restent dans le cache de fichiers. `--resident-experts` va plus vite sur
#                           prompt court (389 / 33,7) mais ne laisse que 3,3 Gio de RAM ; `--resident-budget-gib 10` tombe
#                           à 9,6 tok/s après 126 000 jetons. Écartés.
#   --kv-resident 32768     le KV au-delà de 32 768 cellules vit en RAM : 6 651 experts sur la carte au lieu de 3 886.
#   --prefill auto          275 tok/s au lieu de 203.
#   STRATA_HIP_PROMPT_F16   produits FP16 de rocBLAS, les seuls réglés pour gfx1030 : 228 au lieu de 203. Pas bit à bit.
#   --mtp, --spec 4         tête MTP de Strata (5,2 Go pris au dépôt Qwen, révision épinglée, SHA-256 vérifiés) : 21 → 32
#                           tok/s à 126 000 jetons de profondeur, +10 à 20 % sur prompt court.
#   --pool-workers 5        les cœurs P : 31,5 tok/s contre 30,4 à 13 fils et 27,0 au défaut (9).
#   --vram-reserve-mib 4096 le bureau partage la carte ; à 3072 le moteur monte à 13,6 Gio.
#   sampling min_p 0,05     recommandé par l'auteur des fichiers Gyro (essais de boucle faits avec) ; le reste de
#                           l'échantillonnage (1,0 / 0,95 / 20) est celui que Strata prend dans la fiche du modèle.
#   GPU_PINNED_MIN_XFER_SIZE, HSA_ENABLE_SDMA=0   la doc de Strata (#920) cite ce matériel exact (RX 6800, ROCm 7.2.4,
#                           31 Gio) pour le premier ; le second est celui de Hermes OS depuis les fautes SDMA de novembre.
#
# 2026-11-15, combinaison A (experiments/moe-optimisation/RAPPORT-2026-11-15.md, services chargés, 3 références
# intercalées), accord de l'opérateur : génération +33 % (36,7 contre 27,5), +31 % en profondeur, prefill long +23 %,
# +16 % à 128k ; RAM anonyme -0,7 Gio, carte +2 Gio. Remplace les choix ci-dessus là où ils diffèrent :
#   --kv k8v4               -0,85 Gio de KV épinglé, vitesse inchangée.
#   --vram-reserve-mib 2048 4,3 Gio de VRAM restaient libres : 5 591 → 7 695 experts sur la carte, génération +28 à +34 %.
#   --prefill auto:16384    prefill long +7 %.        --aux-cpus auto   prefill +9 à +20 %.
#   STRATA_ROCBLAS_TUNING   la table gfx1030 du rocBLAS installé (5.2.0.dabb6df2b98-dirty), livrée et jamais chargée : +4 à +10 %.
#   --conversation-cache-mib 3072  sans budget, le cache de conversations prenait jusqu'à 7 Gio de RAM anonyme et évinçait
#                           les experts (prefill -30 % ensuite) ; 3072 garde deux conversations de ~45k jetons (tour de
#                           suivi en 4,5 s au lieu de 41 s), et sa RAM est comptée dans `ram_gb`.
# Écartés ce jour-là : SELECT_SIMT, HC_PERSIST, SH_STREAM, profil d'experts Hermes, DFlash2, fork Strata-gfx1030.
#
# 2026-11-26 (experiments/moe-optimisation/strata-0.2.21-2026-11-26.sh, 3 demandes de chauffe et 5 essais, backend arrêté,
# méthode docs/MODELES.md) :
#   moteur 0.2.13 gardé    à génération égale (37,8 contre 38,4 tok/s), il lit le prompt 55 % plus vite que la v0.2.21
#                           (472 contre 304 tok/s à 2k, 871 contre 587 à 32k) ; même table rocBLAS, même chemin FP16.
#   --pool-workers 8        +8 % de génération sur la v0.2.21 (41,6 contre 38,4 ; 13 fils : 37,6). Le 5 du 2026-11-12 était
#                           mesuré sans chauffe.
#   --coupled-draft         brouillon MTP couplé à l'échantillonnage : +8 % (41,6), rappel intact.
#   Ensemble sur 0.2.13 : 39,4 tok/s (+4 %), prompt 498 tok/s, 31,9 tok/s en profondeur (+10 %) ; rappel 5/5 à 0, 25, 50,
#   75 et 100 % d'un prompt de 205 210 jetons, lu à 903-950 tok/s, génération 22 à 29 tok/s.
#   Écartés : kv-grow (-16 %), lecture anticipée des experts (-25 %), HC_PERSIST (-7 %), réserve 3072 (-6 %), SIMT, MTP en
#   4 bits, spec 6, cache n-gram ×8, 32 fils d'E/S, vocabulaire de brouillon français (+1 à +4 %, bruit).
# La même config sert la fenêtre 131k (FENETRE=131072), repli de la 262k quand la RAM manque.
#
# Ne rien lancer de lourd à côté : le cache de fichiers sert les experts hors carte (environ 17 Gio). Un prompt de
# 126 000 jetons relit environ 150 Go sur le SSD (lectures seules).
#
# Installation : ~/.local/share/hermes-os-strata/{moteur,venv,packs/gyro-s,mtp/rt} (docs/INTEGRATIONS.md).
# Pas de bac à sable ici : `exec` laisse le SIGTERM de Hermes OS atteindre le serveur, qui ferme le moteur avant de sortir
# (2 s mesurées). Le serveur n'ouvre aucune connexion sortante de lui-même ; il ne télécharge une image que si un message
# lui en donne l'URL.
#
# Usage : packaging/omarchy/strata-gyro.sh [PORT] [FENETRE]        (127.0.0.1, 8080 et 262144 par défaut)
set -euo pipefail
S="${HERMES_OS_STRATA:-$HOME/.local/share/hermes-os-strata}"
# Gyro-S **v2** depuis le 2026-11-27 (décision de l'opérateur) : fichier publié le 2026-11-24 (KLD 0,331 au lieu de 0,401,
# sha256 1a8267c2…), mis à la place de la v1 sous le même nom, et son pack (`iq_pack --compat-bf16`) à la place de
# `packs/gyro-s`. Mesuré : 39,3 tok/s à 2k comme la v1, rappel 5/5 à 205k, mais 15 à 23 tok/s à cette profondeur contre
# 22 à 29 (la tête MTP, faite pour la v1, voit moins de brouillons acceptés). La v1 est supprimée.
MODELE="${MODELE:-$HOME/AI/Models/GGUF/Qwen3.8-Flash-Next-Gyro-S-TQ1_0.gguf}"
PACK="${STRATA_GYRO_PACK:-$S/packs/gyro-s}"   # un banc peut prendre un autre pack avec MODELE
PORT="${1:-8080}"; FENETRE="${2:-262144}"
# Gyro a quitté le disque le 2026-12-29 (décision de l'opérateur), et avec lui son moteur 0.2.13, gardé parce qu'il lisait un
# prompt plus vite que ses successeurs (742 contre 574 jetons/s pour la 0.2.35, experiments/gyro-0.2.35). S'il revient, il passe
# par le moteur en service, comme les autres ; STRATA_GYRO=<version> en prend un autre pour un banc.
if [[ -n "${STRATA_GYRO:-}" ]]; then RACINE="$S/moteur-$STRATA_GYRO"; else RACINE="$S/actif"; fi
EXE="$RACINE/bin/strata"; PY="$RACINE/venv/bin/python"; RACINE="$RACINE/terminal"
# Cache de conversations selon la fenêtre (décision de l'opérateur, 2026-11-15). La 262k sert la Factory et les missions :
# une conversation à la fois, que le KV garde vivante, donc rien à gagner au cache, et 2,5 Gio de RAM rendus pour que
# Gyro passe l'admission (23,2 → 20,7 Gio). La 131k garde 3072 Mio pour les alternances ; `chat_long` va sur Tiel.
# Réglages d'un banc, jamais en service (comme STRATA_INKLING_ARGS) : arguments ajoutés, KV remplaçable.
KV="${STRATA_GYRO_KV:-k8v4}"
# Table rocBLAS de cette carte (2026-12-24) : une table ne vaut que pour une version exacte de rocBLAS. La mise à jour de ROCm
# (5.2 → 5.8) avait rendu muette celle que livre Strata, sans erreur. `tables-rocblas/` est mesurée ici, par reglage-rocblas.sh.
TABLES="${STRATA_ROCBLAS_TUNING:-$S/tables-rocblas}"; [[ -d "$TABLES" ]] || TABLES="$RACINE/tools/hip"
EXTRA=""; for x in ${STRATA_GYRO_ARGS:-}; do EXTRA+=", \"$x\""; done
CACHE_CONV="${CACHE_CONV:-$([[ "$FENETRE" -ge 262144 ]] && echo 0 || echo 3072)}"
for f in "$EXE" "$PY" "$PACK/dense.bin" "$S/mtp/rt/experts.bin" "$MODELE"; do
  [[ -e "$f" ]] || { echo "strata-gyro : absent : $f" >&2; exit 1; }
done
ETAT="${XDG_RUNTIME_DIR:-/tmp}/hermes-os-strata"; mkdir -p "$ETAT"
CONFIG="$ETAT/gyro-s-$PORT.json"
printf '%s\n' "{
 \"exe\": \"$EXE\",
 \"args\": [\"--pack\", \"$PACK\", \"--native\", \"$MODELE\", \"--max-context\", \"$FENETRE\",
          \"--mmap-experts\", \"--expert-profile\", \"data/expert-profile.bin\", \"--expert-cache\", \"auto\",
          \"--kv\", \"$KV\", \"--kv-resident\", \"32768\", \"--vram-reserve-mib\", \"2048\", \"--prefill\", \"auto:16384\",
          \"--spec\", \"4\", \"--spec-min-p\", \"0.5\", \"--mtp\", \"$S/mtp/rt\", \"--pool-workers\", \"8\", \"--coupled-draft\", \"--aux-cpus\", \"auto\",
          \"--conversation-cache-mib\", \"$CACHE_CONV\"$EXTRA],
 \"cwd\": \"$RACINE\",
 \"tokenizer\": \"$PACK/tokenizer\",
 \"model_name\": \"qwen3.8-flash-gyro-s\",
 \"log\": \"$ETAT/gyro-s-$PORT.moteur.log\",
 \"host\": \"127.0.0.1\",
 \"port\": $PORT,
 \"sampling\": {\"min_p\": 0.05},
 \"env\": {\"GPU_PINNED_MIN_XFER_SIZE\": \"1048576\", \"STRATA_HIP_PROMPT_F16\": \"1\", \"HSA_ENABLE_SDMA\": \"0\", \"STRATA_ROCBLAS_TUNING\": \"$TABLES\"}
}" > "$CONFIG"
cd "$RACINE"
export GPU_PINNED_MIN_XFER_SIZE=1048576 STRATA_HIP_PROMPT_F16=1 HSA_ENABLE_SDMA=0 STRATA_ROCBLAS_TUNING="$TABLES"
# Jamais dans le swap (2026-11-12) : sous swappiness 150, le noyau poussait 1,8 Gio de la mémoire du moteur dans le zram
# pendant la construction de m3 (7 tok/s au lieu de 33). Un scope systemd à `MemorySwapMax=0` le garde en RAM ; `exec`
# garde le PID que Hermes OS surveille et arrête, et `PartOf` arrête le moteur avec le backend, comme quand il vivait
# dans le cgroup du backend. Sans gestionnaire systemd de l'utilisateur (banc, conteneur) : lancé tel quel.
SCOPE=()
GESTIONNAIRE="$(systemctl --user is-system-running 2>/dev/null || true)"
if [[ "${HERMES_STRATA_SANS_SCOPE:-0}" != 1 && ( "$GESTIONNAIRE" == running || "$GESTIONNAIRE" == degraded ) ]] \
   && command -v systemd-run >/dev/null; then
  SCOPE=(systemd-run --user --scope --quiet --collect --unit="hermes-os-strata-$PORT-$$"
         -p MemorySwapMax=0 -p MemoryZSwapMax=0 -p PartOf=hermes-os-backend.service)
fi
exec "${SCOPE[@]}" "$PY" -m serve.server --engine strata --config "$CONFIG" --port "$PORT"
