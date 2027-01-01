#!/bin/sh
# Construit l'image du terminal de l'agent avec la chaîne Android.
# Le réseau ne sert qu'ici ; le terminal, lui, reste hors ligne.
set -e
cd "$(dirname "$0")"
# `rtk` condense la sortie des commandes (plugin `rtk-rewrite` de l'agent, qui
# réécrit chaque commande `terminal` en `rtk <cmd>`) : le binaire doit exister
# dans le conteneur, sans quoi toute commande sort en 127. Binaire statique de
# l'hôte, copié ici le temps de la construction (ignoré par git).
RTK="$(command -v rtk || true)"
[ -n "$RTK" ] || { echo "rtk introuvable sur l'hote : installez-le avant de construire" >&2; exit 1; }
cp "$RTK" ./rtk
trap 'rm -f ./rtk' EXIT
docker build -t hermes-os/terminal-android:1 .
