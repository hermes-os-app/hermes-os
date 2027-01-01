# Construire un APK dans ce terminal

Ce terminal **n'a pas de réseau**. (*Amendé le 2026-10-23* : c'est le socle fermé ; depuis le 2026-10-21 le réglage `sortie_reseau: filtree` peut ouvrir une sortie filtrée par proxy, mais la construction reste hors ligne : `--offline`, versions ci-dessous seulement.) Tout ce qu'il faut est déjà là :

- JDK 21 (`JAVA_HOME`, code compilé en cible Java 17), SDK Android (`ANDROID_HOME=/opt/android-sdk`) :
  plateforme `android-35`, `build-tools 35.0.0`.
- Gradle 8.10.2 (`gradle` sur le PATH) et un cache (`GRADLE_USER_HOME`)
  préchauffé pour : AGP 8.7.3, Kotlin 2.0.21 (+ plugin compose),
  AndroidX core-ktx 1.15.0, appcompat 1.7.0, material 1.12.0,
  constraintlayout 2.2.0, activity-compose 1.9.3, lifecycle-runtime-ktx
  2.8.7, Compose BOM 2024.12.01 (ui, ui-graphics, foundation, material3).

Le plus sûr : **copier `/opt/android-modele`** (settings, build, wrapper
déjà réglés), changer `namespace`/`applicationId` et écrire le code. Toute
autre version ou bibliothèque échouera hors ligne.

    cp -r /opt/android-modele/. ./mon-appli && cd mon-appli
    ./gradlew assembleDebug --offline --no-daemon
    # → app/build/outputs/apk/debug/app-debug.apk (signé avec la clé de debug,
    #   installable sur un téléphone en autorisant les sources inconnues)
