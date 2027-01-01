#!/bin/sh
# Construit le téléphone de vérification. Dérive de l'image du terminal
# Android (config/docker/android/construire.sh) : la construire d'abord.
set -e
cd "$(dirname "$0")"
exec docker build -t hermes-os/emulateur-android:1 .
