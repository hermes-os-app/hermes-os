# Terminal de l'agent, avec de quoi produire un APK hors ligne (2026-10-07).
#
# Le terminal tourne sans réseau (`docker_network: false`, profil gouverné).
# Un build Android télécharge d'ordinaire son SDK, sa distribution Gradle et
# ses dépendances Maven : ici tout est chargé **à la construction de
# l'image**, puis `--offline` suffit. Dérivée de l'image précédente, elle
# garde Python et Node : les autres missions n'y perdent rien.
#
# Construire : config/docker/android/construire.sh
# Une appli qui voudrait une bibliothèque absente du modèle préchauffé :
# l'ajouter à modele/app/build.gradle.kts et reconstruire.
FROM nikolaik/python-nodejs:python3.11-nodejs20

ENV ANDROID_HOME=/opt/android-sdk \
    ANDROID_SDK_ROOT=/opt/android-sdk \
    GRADLE_USER_HOME=/opt/gradle-home \
    JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64
ENV PATH=$PATH:/opt/gradle/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/build-tools/35.0.0

RUN apt-get update \
 && apt-get install -y --no-install-recommends openjdk-21-jdk-headless unzip \
 && rm -rf /var/lib/apt/lists/*

ARG OUTILS=commandlinetools-linux-11076708_latest.zip
RUN mkdir -p $ANDROID_HOME/cmdline-tools \
 && curl -fsSL https://dl.google.com/android/repository/$OUTILS -o /tmp/outils.zip \
 && unzip -q /tmp/outils.zip -d $ANDROID_HOME/cmdline-tools \
 && mv $ANDROID_HOME/cmdline-tools/cmdline-tools $ANDROID_HOME/cmdline-tools/latest \
 && rm /tmp/outils.zip \
 && (yes || true) | sdkmanager --licenses > /dev/null \
 && sdkmanager "platform-tools" "platforms;android-35" "build-tools;35.0.0" > /dev/null

ARG GRADLE=8.10.2
RUN curl -fsSL https://services.gradle.org/distributions/gradle-$GRADLE-bin.zip -o /tmp/gradle.zip \
 && unzip -q /tmp/gradle.zip -d /opt && mv /opt/gradle-$GRADLE /opt/gradle && rm /tmp/gradle.zip

# Le modèle préchauffé : compilé une fois ici, il remplit le cache Gradle
# de tout ce qu'une appli Kotlin + AndroidX + Compose demande. Le wrapper
# y est aussi, pour qu'un `./gradlew` écrit par l'agent trouve sa
# distribution sans réseau.
COPY modele /opt/android-modele
RUN cd /opt/android-modele \
 && gradle wrapper --gradle-version $GRADLE --no-daemon -q \
 && ./gradlew assembleDebug --no-daemon -q \
 && ./gradlew clean --no-daemon -q \
 && chmod -R a+rwX $GRADLE_USER_HOME /opt/android-modele

# Lu par l'agent : ce que l'image offre et comment s'en servir hors ligne.
COPY LISEZMOI-ANDROID.md /opt/android-modele/LISEZMOI-ANDROID.md

# Outils de développement courants que l'agent cherche d'abord (2026-10-21) :
# `rg`, `jq`, `zip`, `xxd`, `tree`, `rsync` manquaient (`command not found`
# dans le test de bout en bout), et sans identité git un `git commit` dans le
# conteneur échoue. En dernière couche : le cache Docker garde tout le reste.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ripgrep jq zip xxd tree rsync \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system user.name "Hermes Agent" \
 && git config --system user.email "agent@hermes-os.local" \
 && git config --system --add safe.directory '*'

# Outils que les skills de l'agent appellent (2026-10-21, relevé sur
# `~/.hermes/skills` : pdf, docx, xlsx, powerpoint, youtube-content, songsee,
# manim/ascii-video, postgres, codebase-inspection). Sans réseau direct, un
# `apt` ou un `pip` d'appoint dans la session échoue ou ralentit chaque tour :
# autant les embarquer. Volontairement absents : LibreOffice et les navigateurs
# Playwright (plusieurs centaines de Mo, le web est fermé de toute façon), gh/
# gws/himalaya (leurs identifiants ne se montent pas dans le conteneur).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ffmpeg pandoc poppler-utils tesseract-ocr tesseract-ocr-fra tesseract-ocr-eng \
      postgresql-client shellcheck less \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir \
      pypdf pdfplumber reportlab python-docx openpyxl python-pptx pillow \
      requests httpx beautifulsoup4 pyyaml pytest pygount

# `rtk` (2026-10-21) : le plugin `rtk-rewrite` de l'agent réécrit chaque
# commande du terminal en `rtk <cmd>`, mais l'image ne l'avait pas — `rtk:
# command not found`, exit 127, à chaque commande du test de bout en bout.
# Binaire statique copié par `construire.sh`.
COPY rtk /usr/local/bin/rtk
