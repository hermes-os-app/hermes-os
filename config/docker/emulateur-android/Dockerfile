# Un téléphone Android sans écran, pour lancer l'APK qu'une mission livre
# (2026-10-08).
#
# Mission Pong : `pong.apk` compilait, s'installait, et se fermait à
# l'ouverture — la vue du jeu était construite avant que l'activité n'ait
# son contexte. Le build ne dit rien de ça ; seul un lancement le voit.
#
# Image à part du terminal de l'agent : l'émulateur et son image système
# pèsent plusieurs gigaoctets dont l'agent n'a pas l'usage, et c'est
# Hermes OS, pas l'agent, qui juge le livrable (CLAUDE.md : un artefact se
# vérifie sur le disque — ici, sur un appareil).
#
# Lancée sans réseau, avec /dev/kvm : sans accélération, le démarrage
# dépasse plusieurs minutes et la mesure ne serait plus praticable.
#
# Construire : config/docker/emulateur-android/construire.sh
FROM hermes-os/terminal-android:1

ENV ANDROID_AVD_HOME=/opt/avd
ENV PATH=$PATH:$ANDROID_HOME/emulator

# Ce que l'émulateur charge même sans fenêtre (rendu logiciel, audio coupé).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libpulse0 libnss3 libxcomposite1 libxcursor1 libxdamage1 libxi6 \
      libxtst6 libxrandr2 libgl1 libegl1 libasound2t64 libxkbfile1 \
      libxkbcommon0 libdbus-1-3 libbsd0 \
 && rm -rf /var/lib/apt/lists/*

ARG IMAGE_SYSTEME="system-images;android-35;default;x86_64"
RUN sdkmanager "emulator" "$IMAGE_SYSTEME" > /dev/null \
 && mkdir -p $ANDROID_AVD_HOME \
 && echo no | avdmanager create avd -n verification -k "$IMAGE_SYSTEME" -d pixel_6 > /dev/null

COPY verifier-apk.sh /opt/verifier-apk.sh
RUN chmod a+rx /opt/verifier-apk.sh
ENTRYPOINT ["/opt/verifier-apk.sh"]
