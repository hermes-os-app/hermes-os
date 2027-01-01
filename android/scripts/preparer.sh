#!/usr/bin/env bash
# Ce que le dépôt ne porte pas : la bibliothèque sherpa-onnx et les modèles du mot d'éveil (75 Mo).
set -euo pipefail
ici="$(cd "$(dirname "$0")/.." && pwd)"
cache="${HERMES_ANDROID:-$HOME/.local/share/hermes-android}/dl"
version=2.0.1
mkdir -p "$cache" "$ici/app/libs" "$ici/app/src/main/assets/eveil"
[ -f "$cache/sherpa.aar" ] || curl -fL -o "$cache/sherpa.aar" \
  "https://github.com/k2-fsa/sherpa-onnx/releases/download/v$version/sherpa-onnx-$version.aar"
cp "$cache/sherpa.aar" "$ici/app/libs/sherpa-onnx.aar"
fr=sherpa-onnx-streaming-zipformer-fr-kroko-2025-08-06
[ -d "$cache/fr/$fr" ] || { mkdir -p "$cache/fr"; curl -fL "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$fr.tar.bz2" | tar xj -C "$cache/fr"; }
[ -f "$cache/fr/silero_vad.onnx" ] || curl -fL -o "$cache/fr/silero_vad.onnx" \
  https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx
cp "$cache/fr/$fr"/{encoder.onnx,decoder.onnx,joiner.onnx,tokens.txt} "$cache/fr/silero_vad.onnx" "$ici/app/src/main/assets/eveil/"

# Tailscale dans l'application (`android/lien`) : Go, le NDK et gomobile, puis une bibliothèque refaite quand sa source change.
outils="${HERMES_ANDROID:-$HOME/.local/share/hermes-android}"
go_v=1.27.5 ndk_v=27.2.12479018
prendre() { # adresse, fichier, empreinte, outil (Google ne publie que des SHA-1)
  curl -fL -o "$2" "$1" && echo "$3  $2" | "$4" -c --quiet
}
[ -x "$outils/go/bin/go" ] || { prendre "https://go.dev/dl/go$go_v.linux-amd64.tar.gz" "$cache/go.tgz" 174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91 sha256sum; tar xzf "$cache/go.tgz" -C "$outils"; rm "$cache/go.tgz"; }
[ -d "$outils/sdk/ndk/$ndk_v" ] || { prendre https://dl.google.com/android/repository/android-ndk-r27c-linux.zip "$cache/ndk.zip" 090e8083a715fdb1a3e402d0763c388abb03fb4e sha1sum
  mkdir -p "$outils/sdk/ndk"; unzip -q "$cache/ndk.zip" -d "$outils/sdk/ndk"; mv "$outils/sdk/ndk/android-ndk-r27c" "$outils/sdk/ndk/$ndk_v"; rm "$cache/ndk.zip"; }
aar="$ici/app/libs/lien.aar"
if [ ! -f "$aar" ] || [ "$ici/lien/lien.go" -nt "$aar" ] || [ "$ici/lien/go.mod" -nt "$aar" ]; then
  export GOPATH="$outils/gopath" GOTOOLCHAIN=local GOFLAGS=-modcacherw JAVA_HOME="$outils/jdk" ANDROID_HOME="$outils/sdk" ANDROID_NDK_HOME="$outils/sdk/ndk/$ndk_v"
  export PATH="$outils/go/bin:$outils/gopath/bin:$outils/jdk/bin:$PATH"
  cd "$ici/lien"
  go install golang.org/x/mobile/cmd/gomobile golang.org/x/mobile/cmd/gobind
  gomobile bind -target=android/arm64,android/amd64 -androidapi 29 -javapkg os.hermes -trimpath -ldflags="-s -w -checklinkname=0" -o "$aar" .
fi
