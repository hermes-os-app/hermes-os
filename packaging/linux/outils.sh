#!/usr/bin/env bash
# Les outils dont Hermes OS a besoin, posés avant lui (demande de l'opérateur, 2026-12-31). Un Ubuntu neuf n'a ni git, ni Node, ni Docker, et
# l'installeur s'arrêtait à chacun. La liste s'affiche, puis `sudo` demande le mot de passe lui-même : Hermes OS ne le voit jamais.
#
#   bash packaging/linux/outils.sh [--a-blanc|--dry-run] [--oui|--yes]
#
# Python ou Node qui ne conviennent pas : la version officielle, vérifiée par son empreinte, dans le dossier de Hermes OS. Le système n'est pas touché.
set -uo pipefail

A_BLANC=0; OUI=0
for mot in "$@"; do case "$mot" in --a-blanc|--dry-run) A_BLANC=1;; --oui|--yes) OUI=1;; esac; done

OUTILS="${XDG_DATA_HOME:-$HOME/.local/share}/hermes-os/outils"
UV=0.14.0; NODE=24.24.0; PYTHON=3.13
case "$(uname -m)" in
  x86_64)  UV_ARCHIVE=uv-x86_64-unknown-linux-musl;  UV_SHA=faea6f7a44be208b108a0356a889cad02491e558920276c8622cf8c9d2caca08
           NODE_ARCHIVE=node-v$NODE-linux-x64;       NODE_SHA=dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937;;
  aarch64) UV_ARCHIVE=uv-aarch64-unknown-linux-musl; UV_SHA=b2e6fd5c9810c7a510850c23d53b673c46c38cbdf88c20c20a4e2f2fcc6c699c
           NODE_ARCHIVE=node-v$NODE-linux-arm64;     NODE_SHA=b6f6681e3560e4d61ffbcd6686e25640624276f4b6b28015647bbeee0fb9a5a8;;
  *)       UV_ARCHIVE=""; NODE_ARCHIVE="";;
esac

# Le français si la machine est en français, l'anglais sinon : la règle de installer/langue.py.
dire() {
  local lue="${HERMES_LANGUE:-${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}}"
  case "$lue" in fr*) printf '%s\n' "$1";; *) printf '%s\n' "$2";; esac
}
a() { command -v "$1" >/dev/null 2>&1; }

for GESTION in pacman apt-get dnf zypper ""; do [[ -z "$GESTION" ]] || a "$GESTION" && break; done

# Le nom de chaque outil, dans l'ordre pacman, apt, dnf, zypper.
paquet() {
  local noms
  case "$1" in
    git)      noms="git git git git";;
    curl)     noms="curl curl curl curl";;
    certificats) noms="ca-certificates ca-certificates ca-certificates ca-certificates";;
    python)   noms="python python3 python3 python3";;
    venv)     noms="python python3-venv python3 python3";;
    node)     noms="nodejs,npm nodejs,npm nodejs,nodejs-npm nodejs-default,npm-default";;
    docker)   noms="docker,acl docker.io,acl moby-engine,acl docker,acl";;  # acl : le droit immédiat posé plus bas
    vulkan)   local marque=intel; [[ "$CARTES" == *0x1002* ]] && marque=radeon
              noms="vulkan-icd-loader,vulkan-$marque mesa-vulkan-drivers,libvulkan1 mesa-vulkan-drivers,vulkan-loader libvulkan_$marque,libvulkan1";;
    noms-des-cartes) noms="hwdata pci.ids hwdata hwdata";;
    openmp)   noms="gcc-libs libgomp1 libgomp libgomp1";;
    ffmpeg)   noms="ffmpeg ffmpeg ffmpeg-free ffmpeg";;
    bwrap)    noms="bubblewrap bubblewrap bubblewrap bubblewrap";;
    gpg)      noms="gnupg gnupg gnupg2 gpg2";;
    notify-send) noms="libnotify libnotify-bin libnotify libnotify-tools";;
    xdg-open) noms="xdg-utils xdg-utils xdg-utils xdg-utils";;
    rg)       noms="ripgrep ripgrep ripgrep ripgrep";;
  esac
  set -- $noms
  case "$GESTION" in pacman) echo "${1//,/ }";; apt-get) echo "${2//,/ }";; dnf) echo "${3//,/ }";; zypper) echo "${4//,/ }";; esac
}

CARTES="${HERMES_CARTES:-$(cat /sys/class/drm/card*/device/vendor 2>/dev/null | sort -u | tr '\n' ' ')}"  # la variable : pour essayer une carte qu'on n'a pas
# De 3.12 à 3.14, relevé le 2026-12-31 sur les listes livrées : en 3.11 (Debian 12) la voix et Decide ne s'installent pas, en 3.15 (Fedora) rien.
version_ok() { "$1" -c 'import sys; sys.exit(not (3, 12) <= sys.version_info < (3, 15))' 2>/dev/null; }
venv_ok()    { "$1" -c 'import ensurepip' 2>/dev/null; }
node_ok()    { a node && a npm && node -e 'const [M,m]=process.versions.node.split(".").map(Number);process.exit(M>=20||(M==19&&m>=8)||(M==18&&m>=18)?0:1)' 2>/dev/null; }
bibliotheque() { [[ "$(ldconfig -p 2>/dev/null || /sbin/ldconfig -p 2>/dev/null)" == *"$1"* ]]; }
docker_ok()  { a docker && docker info >/dev/null 2>&1; }

# Ce que Hermes OS a déjà pris pour lui, une fois précédente.
[[ -x "$OUTILS/node/bin/node" ]] && PATH="$OUTILS/node/bin:$PATH"
PY=python3; [[ -x "$OUTILS/python/bin/python3" ]] && PY="$OUTILS/python/bin/python3"

# ── Ce qui manque : l'indispensable, puis ce qui sert à une partie ────────
INDISPENSABLES=(); UTILES=(); LIGNES=()
manque() {  # manque <I|U> <outil> <français> <anglais>
  if [[ "$1" == I ]]; then INDISPENSABLES+=("$2"); else UTILES+=("$2"); fi
  LIGNES+=("$(dire "  $(paquet "$2") : $3" "  $(paquet "$2"): $4")")
}
releve() {
  INDISPENSABLES=(); UTILES=(); LIGNES=()
  a git  || manque I git  "recevoir Hermes Agent et les mises à jour" "to receive Hermes Agent and the updates"
  a curl || manque I curl "télécharger Hermes Agent" "to download Hermes Agent"
  [[ -e /etc/ssl/certs/ca-certificates.crt || -e /etc/pki/tls/certs/ca-bundle.crt || -e /etc/ssl/ca-bundle.pem ]] ||
    manque I certificats "vérifier l'identité des sites" "to check the identity of websites"
  if ! a "$PY"; then manque I python "faire tourner Hermes OS" "to run Hermes OS"; [[ "$GESTION" == apt-get ]] && manque I venv "isoler ses bibliothèques" "to isolate its libraries"
  elif version_ok "$PY" && ! venv_ok "$PY"; then manque I venv "isoler les bibliothèques de Hermes OS" "to isolate the Hermes OS libraries"; fi
  a node && a npm || manque I node "construire et servir l'écran" "to build and serve the interface"
  bibliotheque libgomp.so.1 || manque U openmp "faire calculer les modèles par le processeur" "to run models on the processor"
  if [[ "$CARTES" == *0x1002* || "$CARTES" == *0x8086* ]] && ! compgen -G "/usr/share/vulkan/icd.d/*.json" >/dev/null; then
    manque U vulkan "faire calculer les modèles par la carte graphique" "to run models on the graphics card"; fi
  [[ -e /usr/share/hwdata/pci.ids || -e /usr/share/misc/pci.ids ]] || manque U noms-des-cartes "reconnaître la carte graphique" "to recognise the graphics card"
  a docker || manque U docker "laisser l'agent travailler sans toucher à ton PC" "to let the agent work without touching your PC"
  a bwrap  || manque U bwrap "isoler les programmes essayés" "to isolate the programs being tried"
  a ffmpeg || manque U ffmpeg "le son et la vidéo" "sound and video"
  a rg     || manque U rg "chercher vite dans les fichiers" "to search files quickly"
  a gpg    || manque U gpg "chiffrer les sauvegardes" "to encrypt the backups"
  a notify-send || manque U notify-send "les notifications" "notifications"
  a xdg-open || manque U xdg-open "ouvrir un dossier ou une page" "to open a folder or a page"
}

racine() {  # une commande en administrateur ; `sudo` demande lui-même le mot de passe
  dire "  \$ ${EN_RACINE[*]} $*" "  \$ ${EN_RACINE[*]} $*"
  [[ $A_BLANC == 1 ]] || "${EN_RACINE[@]}" "$@"
}
poser() {
  case "$GESTION" in
    pacman)  racine pacman -S --needed --noconfirm "$@";;
    apt-get) racine env DEBIAN_FRONTEND=noninteractive apt-get install -y "$@";;
    dnf)     racine dnf install -y "$@";;
    zypper)  racine zypper --non-interactive install "$@";;
  esac
}
recevoir() {  # recevoir <adresse> <empreinte> <dossier neuf> : rien n'est mis en place avant la vérification
  local temp; mkdir -p "$OUTILS"; temp="$(mktemp -d "$OUTILS/recu-XXXXXX")" || return 1
  if curl -fL --retry 4 --retry-delay 3 -sS -o "$temp/a.tar.gz" "$1" && echo "$2  $temp/a.tar.gz" | sha256sum -c --quiet - &&
     mkdir "$temp/neuf" && tar -xzf "$temp/a.tar.gz" -C "$temp/neuf" --strip-components=1; then
    rm -rf "$3"; mv "$temp/neuf" "$3"; rm -rf "$temp"; return 0
  fi
  rm -rf "$temp"; return 1
}

# Le pilote NVIDIA : posé seulement là où la distribution a son propre outil pour le choisir (Ubuntu et ses dérivées). Ailleurs il faut un dépôt
# tiers ou un module pour ce noyau-là, et une erreur laisse un PC sans écran : on donne la page de la distribution.
nvidia_sans_pilote() { [[ "$CARTES" == *0x10de* ]] && ! a nvidia-smi; }
PILOTE=0; if nvidia_sans_pilote && [[ "$GESTION" == apt-get ]] && { a ubuntu-drivers || apt-cache show ubuntu-drivers-common >/dev/null 2>&1; }; then PILOTE=1; fi
# Le Studio sur Radeon ouvre /dev/kfd ; Ubuntu et Debian le réservent au groupe « render ». ROCm lui-même est dans son PyTorch.
RADEON=0; if [[ "$CARTES" == *0x1002* && -e /dev/kfd && ! -w /dev/kfd ]] && getent group render >/dev/null; then RADEON=1; fi

releve
if [[ "$(id -u)" == 0 ]]; then EN_RACINE=(env); elif a sudo; then EN_RACINE=(sudo); else EN_RACINE=(); fi
FIN=0; PRIS=0
DOCKER_A_REGLER=0; [[ " ${UTILES[*]} " == *" docker "* ]] || docker_ok || [[ -n "${DOCKER_HOST:-}" ]] || DOCKER_A_REGLER=1

if (( ${#LIGNES[@]} )); then
  dire "Il manque ces outils sur ce PC :" "These tools are missing on this PC:"
  printf '%s\n' "${LIGNES[@]}"
fi
if (( DOCKER_A_REGLER )); then dire "Docker est là, mais arrêté ou interdit à ton compte." "Docker is there, but stopped or not allowed for your account."; fi
if (( PILOTE )); then dire "Ta carte NVIDIA n'a pas son pilote : Ubuntu choisira le bon, puis il faudra redémarrer." "Your NVIDIA card has no driver: Ubuntu will pick the right one, then a restart is needed."; fi
if (( RADEON )); then dire "Ta carte Radeon est interdite à ton compte (création d'images)." "Your Radeon card is not allowed for your account (image creation)."; fi

if (( ${#LIGNES[@]} || DOCKER_A_REGLER || PILOTE || RADEON )); then
  if [[ -z "$GESTION" || ${#EN_RACINE[@]} == 0 ]]; then
    dire "Ce système n'a ni gestionnaire de paquets connu, ni sudo : installe-les à la main, puis relance." \
         "This system has no known package manager or no sudo: install them by hand, then run this again."
  else
    if (( A_BLANC || OUI )); then reponse=o
    elif { : </dev/tty; } 2>/dev/null; then
      dire "Ton mot de passe est demandé par le système, Hermes OS ne le voit pas. Employer Docker donne à ton compte des droits d'administrateur sur ce PC." \
           "The system asks for your password, Hermes OS never sees it. Using Docker gives your account administrator rights on this PC."
      read -r -p "$(dire "Les installer maintenant ? [O/n] " "Install them now? [Y/n] ")" reponse </dev/tty
    else reponse=n; fi
    case "${reponse,,}" in ""|o|oui|y|yes) PRIS=1;; esac
  fi
fi

if (( PRIS )); then
  [[ "$GESTION" != apt-get || ( ${#LIGNES[@]} == 0 && $PILOTE == 0 ) ]] || racine apt-get update -q
  tous=(); for o in "${INDISPENSABLES[@]}" "${UTILES[@]}"; do read -ra p <<<"$(paquet "$o")"; tous+=("${p[@]}"); done
  # D'un coup, sinon un par un : un paquet absent de cette distribution ne prive pas des autres.
  if (( ${#tous[@]} )) && ! poser "${tous[@]}"; then
    for o in "${INDISPENSABLES[@]}" "${UTILES[@]}"; do read -ra p <<<"$(paquet "$o")"; poser "${p[@]}"; done
  fi
  if [[ $DOCKER_A_REGLER == 1 || " ${UTILES[*]} " == *" docker "* ]] && { (( A_BLANC )) || { a docker && ! docker_ok; }; }; then
    [[ ! -d /run/systemd/system ]] || racine systemctl enable --now docker
    racine usermod -aG docker "$(id -un)"
    # Le groupe ne vaut qu'à la prochaine session. Ce droit-ci vaut tout de suite, et disparaît au redémarrage du PC, quand le groupe a pris le relais.
    if [[ -S /var/run/docker.sock ]] && a setfacl; then racine setfacl -m "u:$(id -un):rw" /var/run/docker.sock; fi
  fi
  if (( RADEON )); then racine usermod -aG render,video "$(id -un)"; ! a setfacl || racine setfacl -m "u:$(id -un):rw" /dev/kfd; fi
  if (( PILOTE )); then
    a ubuntu-drivers || poser ubuntu-drivers-common
    racine ubuntu-drivers install && dire "Pilote NVIDIA posé : redémarre le PC pour que la carte serve." "NVIDIA driver installed: restart the PC to use the card."
  fi
fi

if (( ! A_BLANC )); then
  hash -r
  # ── Ceux de la distribution ne conviennent pas : la version officielle, pour Hermes OS seul ──
  if [[ -n "$UV_ARCHIVE" ]] && a curl && { ! a "$PY" || ! version_ok "$PY"; }; then
    dire "Python $PYTHON, pour Hermes OS seul (celui du système ne convient pas)…" "Python $PYTHON, for Hermes OS only (the system one does not suit)…"
    if recevoir "https://github.com/astral-sh/uv/releases/download/$UV/$UV_ARCHIVE.tar.gz" "$UV_SHA" "$OUTILS/uv" &&
       UV_PYTHON_INSTALL_DIR="$OUTILS/pythons" "$OUTILS/uv/uv" python install --no-bin "$PYTHON" >&2 &&
       trouve="$(UV_PYTHON_INSTALL_DIR="$OUTILS/pythons" "$OUTILS/uv/uv" python find --managed-python "$PYTHON")"; then
      ln -sfn "$(dirname "$(dirname "$(readlink -f "$trouve")")")" "$OUTILS/python"; PY="$OUTILS/python/bin/python3"
    fi
  fi
  if [[ -n "$NODE_ARCHIVE" ]] && a curl && ! node_ok; then
    dire "Node.js $NODE, pour Hermes OS seul (celui du système est trop ancien)…" "Node.js $NODE, for Hermes OS only (the system one is too old)…"
    recevoir "https://nodejs.org/dist/v$NODE/$NODE_ARCHIVE.tar.gz" "$NODE_SHA" "$OUTILS/node" && PATH="$OUTILS/node/bin:$PATH"
    hash -r
  fi
  # ── Le constat final, relu sur la machine ──
  releve
  a "$PY" && version_ok "$PY" && venv_ok "$PY" || FIN=1
  node_ok || FIN=1
  (( ${#INDISPENSABLES[@]} == 0 )) || FIN=1
  if (( FIN )); then dire "Il manque encore un outil indispensable :" "A required tool is still missing:"; printf '%s\n' "${LIGNES[@]}"
  elif (( ${#LIGNES[@]} )); then
    dire "Hermes OS peut s'installer. Il manquera, pour une partie de ce qu'il fait :" "Hermes OS can be installed. Still missing, for part of what it does:"; printf '%s\n' "${LIGNES[@]}"
  else dire "Tous les outils sont là." "All the tools are there."; fi
  a docker && ! docker_ok && dire "Docker répondra à ton compte après un redémarrage du PC." "Docker will answer to your account after restarting the PC."
  if nvidia_sans_pilote; then
    case "$GESTION" in
      apt-get) aide="https://wiki.debian.org/NvidiaGraphicsDrivers";; dnf) aide="https://rpmfusion.org/Howto/NVIDIA";;
      pacman) aide="https://wiki.archlinux.org/title/NVIDIA";; *) aide="https://en.opensuse.org/SDB:NVIDIA_drivers";;
    esac
    dire "Carte NVIDIA sans son pilote : Hermes OS marchera sur le processeur, lentement. La marche à suivre pour ton système : $aide" \
         "NVIDIA card without its driver: Hermes OS will run on the processor, slowly. How to install it on your system: $aide"; fi
fi
exit $FIN
