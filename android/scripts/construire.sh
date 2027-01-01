#!/usr/bin/env bash
# Construit l'APK signé et le dépose là où `/mobile/jarvis.apk` le sert, avec la fiche que l'application compare à la sienne.
set -euo pipefail
ici="$(cd "$(dirname "$0")/.." && pwd)"
outils="${HERMES_ANDROID:-$HOME/.local/share/hermes-android}"
depot="${1:-$ici/../mobile}"
"$ici/scripts/preparer.sh"
cd "$ici"
JAVA_HOME="$outils/jdk" ANDROID_HOME="$outils/sdk" "$outils/gradle-8.10.2/bin/gradle" --no-daemon -q assembleRelease --console=plain
apk=app/build/outputs/apk/release/app-release.apk
# La fiche se remplace en dernier : elle n'annonce jamais un fichier qui n'est pas encore là.
cp "$apk" "$depot/.jarvis.apk" && mv "$depot/.jarvis.apk" "$depot/jarvis.apk"
python3 - "$apk" app/build/outputs/apk/release/output-metadata.json "$depot/jarvis.json" <<'P'
import hashlib, json, os, sys
apk, fiche, sortie = sys.argv[1:]
e = json.load(open(fiche))["elements"][0]
with open(sortie + ".tmp", "w") as f:
    json.dump({"version": e["versionCode"], "nom": e["versionName"], "octets": os.path.getsize(apk), "sha256": hashlib.sha256(open(apk, "rb").read()).hexdigest()}, f)
os.replace(sortie + ".tmp", sortie)
P
cat "$depot/jarvis.json"
