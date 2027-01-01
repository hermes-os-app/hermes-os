#!/bin/bash
# Installe un APK sur l'émulateur, ouvre son activité de lancement, et dit
# ce qui s'est passé. Usage : verifier-apk.sh /apk/app.apk /sortie
#
# Seule la dernière ligne de stdout compte : un objet JSON que lit
# backend/mission/apk_lance.py. Tout le reste va sur stderr.
#
# « Le processus est vivant N secondes après l'ouverture » n'est pas une
# preuve que le jeu marche, seulement qu'il ne s'est pas fermé. C'est ce
# que mesure ce script, et rien de plus.
set -u
APK="$1"
SORTIE="${2:-/sortie}"
ATTENTE_DEMARRAGE_S="${ATTENTE_DEMARRAGE_S:-240}"
OBSERVATION_S="${OBSERVATION_S:-8}"

resultat() {  # statut, puis paires clé=valeur déjà au format JSON
    python3 - "$@" <<'EOF'
import json, sys
statut, *paires = sys.argv[1:]
d = {"etape": statut}
for p in paires:
    k, v = p.split("=", 1)
    d[k] = json.loads(v)
print(json.dumps(d, ensure_ascii=False))
EOF
}
jstr() { python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()[-4000:]))'; }

PAQUET=$(aapt2 dump badging "$APK" 2>/dev/null | sed -n "s/^package: name='\([^']*\)'.*/\1/p")
if [ -z "$PAQUET" ]; then
    resultat apk_illisible "detail=$(aapt2 dump badging "$APK" 2>&1 | head -5 | jstr)"
    exit 0
fi

emulator -avd verification -no-window -no-audio -no-boot-anim -no-snapshot \
    -gpu swiftshader_indirect -no-metrics -accel on >/tmp/emulateur.log 2>&1 &

adb wait-for-device >&2
debut=$(date +%s)
until [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; do
    if [ $(( $(date +%s) - debut )) -gt "$ATTENTE_DEMARRAGE_S" ]; then
        resultat demarrage_trop_long "detail=$(tail -20 /tmp/emulateur.log | jstr)"
        exit 0
    fi
    sleep 2
done
demarrage=$(( $(date +%s) - debut ))

if ! sortie_install=$(adb install -r "$APK" 2>&1); then
    resultat installation_refusee "paquet=\"$PAQUET\"" "detail=$(echo "$sortie_install" | jstr)"
    exit 0
fi

ACTIVITE=$(adb shell cmd package resolve-activity --brief \
    -a android.intent.action.MAIN -c android.intent.category.LAUNCHER "$PAQUET" \
    | tr -d '\r' | tail -1)
case "$ACTIVITE" in
    */*) ;;
    *) resultat sans_activite "paquet=\"$PAQUET\"" "detail=$(echo "$ACTIVITE" | jstr)"; exit 0 ;;
esac

adb logcat -c
adb shell am start -W -n "$ACTIVITE" >&2
sleep "$OBSERVATION_S"

PID=$(adb shell pidof "$PAQUET" | tr -d '\r')
# Le tampon `crash` ne contient que les exceptions fatales et les morts
# natives : rien d'autre ne s'y écrit, donc rien à filtrer à tort.
PLANTAGE=$(adb logcat -d -b crash | grep -A40 "Process: $PAQUET" | head -60)
mkdir -p "$SORTIE"
adb exec-out screencap -p > "$SORTIE/ecran.png" 2>/dev/null || true
chmod a+rw "$SORTIE"/* 2>/dev/null || true

if [ -n "$PID" ]; then vivant=true; else vivant=false; fi
resultat lancee "paquet=\"$PAQUET\"" "activite=\"$ACTIVITE\"" "vivant=$vivant" \
    "demarrage_s=$demarrage" "observation_s=$OBSERVATION_S" \
    "plantage=$(printf '%s' "$PLANTAGE" | jstr)"
