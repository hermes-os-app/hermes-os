"""L'installeur en anglais : traduit au moment d'afficher, comme l'interface (`frontend/src/langues/en.json`).

Le code garde ses phrases en français. Un visiteur de la page GitHub anglaise tapait la première commande et ne lisait que du
français (essai dans un Linux neuf, 2026-12-31). `test_installeur_anglais.py` refuse une phrase sans sa traduction."""
from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Optional


def langue() -> str:
    """`HERMES_LANGUE` d'abord, puis la machine : le français si elle est en français, l'anglais sinon.

    « Aucune langue » (`C.UTF-8`) compte pour l'anglais : c'est ce qu'annoncent un Ubuntu minimal, WSL et les serveurs (2026-12-31)."""
    voulue = os.environ.get("HERMES_LANGUE", "").lower()
    if voulue in ("fr", "en"):
        return voulue
    if os.name == "nt":
        import ctypes

        return "fr" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x0C else "en"  # type: ignore[attr-defined]
    lue = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
    return "fr" if lue.lower().startswith("fr") else "en"


#: La phrase française, puis l'anglaise. `{}` vaut n'importe quel texte, traduit à son tour, et garde son rang.
ANGLAIS: dict[str, str] = {
    # ── Aide de la ligne de commande
    "Installe et entretient Hermes OS.": "Installs and maintains Hermes OS.",
    "commande": "command",
    "dire ce que la machine a et ce qui lui manque, sans rien changer": "say what this machine has and what it lacks, without changing anything",
    "tout préparer, de .venv aux services de session": "set everything up, from .venv to the session services",
    "refaire l'environnement, les dépendances, le cockpit et les services, sans toucher aux réglages":
        "rebuild the environment, dependencies, cockpit and services, without touching your settings",
    "proposer les modèles mesurés pour cette machine": "suggest the models measured for this machine",
    "avancer jusqu'à la dernière version publiée": "move to the latest published version",
    "retirer les services ; les données restent, sauf demande": "remove the services; your data stays unless you ask",
    "montrer ce qui serait fait, ne rien faire": "show what would be done, do nothing",
    "ne pas demander confirmation (jamais pour un modèle ni des données)": "do not ask for confirmation (never applies to a model or to data)",
    "lancer Hermes OS avec la session (défaut)": "start Hermes OS with your session (default)",
    "ne pas le lancer avec la session": "do not start it with your session",
    "préréglage de services (Linux, packaging/omarchy/presets.conf)": "service preset (Linux, packaging/omarchy/presets.conf)",
    "sortie pour un script": "output for a script",
    "proposer chaque fichier manquant, un par un": "offer each missing file, one by one",
    "supprimer aussi les données et les modèles, après confirmation": "also delete data and models, after confirmation",
    # ── Déroulé
    "→ {}": "→ {}",
    "la machine": "this machine",
    "environnement Python": "Python environment",
    "services et lanceurs": "services and launchers",
    "ce qui changerait": "what would change",
    "mise à jour": "update",
    "suppression définitive": "permanent deletion",
    "réglages": "settings",
    "modèles": "models",
    "diagnostic": "diagnostics",
    "à installer d'abord : {}. Puis relancer la même commande.": "install these first: {}. Then run the same command again.",
    "Rien n'a été fait.": "Nothing was done.",
    "Rien n'a été changé.": "Nothing was changed.",
    "À blanc : rien n'a été changé.": "Dry run: nothing was changed.",
    "à blanc : {}": "dry run: {}",
    "à blanc, question posée : {}": "dry run, question asked: {}",
    "Installer Hermes OS ici ?": "Install Hermes OS here?",
    "Il restera dans ce dossier, ne l'efface pas et ne le déplace pas ensuite : {}": "It will stay in this folder, so do not delete or move it afterwards: {}",
    "pas de terminal pour répondre : ajouter --oui": "no terminal to answer from: add --yes",
    "Ils se choisissent dans Hermes OS, sur sa page d'accueil : il propose ceux qui vont à ce PC.":
        "You choose them in Hermes OS, on its home page: it offers the ones that suit this PC.",
    "Hermes OS marche. Le reste se règle dans Hermes OS, sur sa page d'accueil.": "Hermes OS works. The rest is set up in Hermes OS, on its home page.",
    "Installé. Hermes OS est dans le menu des applications : sa page d'accueil propose la suite, Hermes Agent compris.":
        "Installed. Hermes OS is in your applications menu: its home page offers the next steps, Hermes Agent included.",
    "Installé. Ouvre Hermes OS : sa page d'accueil propose la suite, Hermes Agent compris.":
        "Installed. Open Hermes OS: its home page offers the next steps, Hermes Agent included.",
    "Installé. Le diagnostic ci-dessus dit ce qui manque encore, avec quoi faire.": "Installed. The diagnostics above say what is still missing and what to do.",
    "Prêt. Hermes OS est dans le menu des applications.": "Ready. Hermes OS is in your applications menu.",
    "Prêt : http://127.0.0.1:3000 à la prochaine session.": "Ready: http://127.0.0.1:3000 from your next session.",
    "Hermes OS n'est pas installé ici : python -m installer installer": "Hermes OS is not installed here: python -m installer install",
    "installé par le .exe : ouvrir Hermes OS, Système, Mises à jour": "installed by the .exe: open Hermes OS, System, Updates",
    "cette copie n'est pas un dépôt git : télécharger la nouvelle version, puis python -m installer reparer":
        "this copy is not a git repository: download the new version, then python -m installer repair",
    "mise à jour impossible en l'état, raison ci-dessus": "cannot update as things stand, reason above",
    "Appliquer cette mise à jour ?": "Apply this update?",
    "mise à jour annulée, l'ancienne version est remise en place": "update cancelled, the previous version is back in place",
    "Retirer les services et lanceurs de Hermes OS ?": "Remove the Hermes OS services and launchers?",
    "désinstallation incomplète": "uninstall incomplete",
    "Vos données et vos modèles sont conservés dans {}. Pour les supprimer aussi : --supprimer-donnees":
        "Your data and models are kept in {}. To delete them too: --delete-data",
    "Écrire « supprimer » pour confirmer :": "Type \"delete\" to confirm:",
    "Données conservées.": "Data kept.",
    "Arrêté : {}": "Stopped: {}",
    "Interrompu. Relancer la même commande reprend où elle en était.": "Interrupted. Run the same command again to pick up where it left off.",
    # ── Étapes
    ".venv est un lien vers un autre environnement : laissé tel quel": ".venv is a link to another environment: left as is",
    "dépendances Python déjà à jour": "Python dependencies already up to date",
    "pip ne se met pas à jour (réseau ?)": "pip does not update (network?)",
    "dépendances Python non installées": "Python dependencies not installed",
    "création de .venv impossible": "could not create .venv",
    "dépendances du frontend déjà à jour": "frontend dependencies already up to date",
    "dépendances du frontend non installées": "frontend dependencies not installed",
    "construction du cockpit en échec": "the cockpit build failed",
    "cockpit déjà construit": "cockpit already built",
    "intégration à la session en échec": "session integration failed",
    "version à installer illisible": "cannot read the version to install",
    "{} n'est pas un dossier propre à Hermes OS : à supprimer à la main après vérification":
        "{} is not a folder of Hermes OS alone: check it, then delete it by hand",
    "{} ne ressemble pas aux données de Hermes OS : à supprimer à la main après vérification":
        "{} does not look like Hermes OS data: check it, then delete it by hand",
    "à blanc, supprimerait": "dry run, would delete",
    "à blanc, supprimerait : {}": "dry run, would delete: {}",
    "supprimé": "deleted",
    "supprimé : {}": "deleted: {}",
    "installer depuis {}": "install from {}",
    # ── Vérifications
    "OK      {} : {}": "OK      {}: {}",
    "ALERTE  {} : {}": "WARNING {}: {}",
    "MANQUE  {} : {}": "MISSING {}: {}",
    "ENSUITE {} : {}": "NEXT    {}: {}",
    "Matériel": "Hardware",
    "Moteur": "Engine",
    "Disque": "Disk",
    "introuvable": "not found",
    "ne se lance pas": "does not start",
    "module venv incomplet": "incomplete venv module",
    "{}, il faut {} ou plus": "{}, {} or later is needed",
    "{}, il faut {} ou plus (le paquet de la distribution peut être trop ancien : https://nodejs.org/)":
        "{}, {} or later is needed (your distribution's package may be too old: https://nodejs.org/)",
    "systemd, services de l'utilisateur": "systemd, user services",
    "tâches planifiées de l'utilisateur, à l'ouverture de session": "user scheduled tasks, at logon",
    "{} n'est pas pris en charge : ni systemd ni tâches planifiées": "{} is not supported: neither systemd nor scheduled tasks",
    "systemd ne tourne pas : rien ne lancerait Hermes OS (WSL : `systemd=true` dans /etc/wsl.conf)":
        "systemd is not running: nothing would start Hermes OS (WSL: `systemd=true` in /etc/wsl.conf)",
    "{} Gio libres, {} nécessaires hors modèles": "{} GiB free, {} needed without the models",
    "machine non prise en charge": "unsupported machine",
    "aucune carte graphique utilisable : modèles sur le processeur, donc peu de rôles servis":
        "no usable graphics card: models run on the processor, so few roles are served",
    "{}, mémoire illisible : aucun modèle ne sera admis sur la carte": "{}, memory unreadable: no model will be allowed on the card",
    "{}, {} Gio de VRAM": "{}, {} GiB of VRAM",
    "carte AMD": "AMD card",
    "carte NVIDIA": "NVIDIA card",
    "aucun llama-server trouvé": "no llama-server found",
    "aucun ne convient ({}) : pas d'inférence locale": "none is suitable ({}): no local inference",
    "Hermes OS pose le sien avec ton premier modèle": "Hermes OS installs its own with your first model",
    "Hermes OS le propose avec le modèle principal": "Hermes OS offers it with the main model",
    "{} n'utilise que le processeur alors qu'une carte est là": "{} only uses the processor although a card is present",
    "{} marche, mais ralentit les modèles à cache compressé": "{} works, but slows down models with a compressed cache",
    # ── Moteur
    "binaire introuvable": "binary not found",
    "fichier non exécutable": "file is not executable",
    "le binaire ne se lance pas (`--version` en échec : bibliothèque manquante ?)": "the binary does not start (`--version` fails: missing library?)",
    "sans objet": "not applicable",
    "processeur seul": "processor only",
    "aucune carte à servir": "no card to serve",
    "aucun appareil": "no device",
    "compilé sans {}, ou pilote absent : il annonce {}": "built without {}, or driver missing: it reports {}",
    "annonce {} ({} Mio), pas la carte détectée ({} Mio)": "reports {} ({} MiB), not the detected card ({} MiB)",
    "{}, avec {}": "{}, with {}",
    "télécharger llama.cpp (https://github.com/ggml-org/llama.cpp/releases, archive {}) et l'extraire dans %LOCALAPPDATA%\\HermesOS\\llama.cpp":
        "download llama.cpp (https://github.com/ggml-org/llama.cpp/releases, archive {}) and extract it to %LOCALAPPDATA%\\HermesOS\\llama.cpp",
    # ── Modèles
    "Palier {} — modèles dans {}": "Tier {} — models in {}",
    "{} Go": "{} GB",
    "{} Gio": "{} GiB",
    "présent": "present",
    "à fournir, source non trouvée": "to be supplied by you, source not found",
    "{}, pour {}": "{}, for {}",
    "licence {} (usage commercial : {}) {}": "licence {} (commercial use: {}) {}",
    "oui": "yes",
    "non": "no",
    "conditions": "with conditions",
    "à vérifier": "to be checked",
    "non trouvée": "not found",
    "À calibrer sur cette machine, aucun modèle mesuré n'y tient : {}": "To be calibrated on this machine, no measured model fits: {}",
    "{} fichier(s) absents, {} Gio. Rien n'est téléchargé. Pour choisir : python -m installer modeles --telecharger":
        "{} missing file(s), {} GiB. Nothing is downloaded. To choose: python -m installer models --download",
    "Télécharger {} ({} Gio) depuis huggingface.co/{} et accepter sa licence ({}) ?": "Download {} ({} GiB) from huggingface.co/{} and accept its licence ({})?",
    "laissé : {}": "skipped: {}",
    "reçu et vérifié ({}) : {}": "received and checked ({}): {}",
    "taille et empreinte": "size and checksum",
    "taille seulement": "size only",
    "échec : {}": "failed: {}",
    "{} sort du dossier des modèles": "{} is outside the models folder",
    "pas assez de place dans {} : {} Gio à recevoir": "not enough space in {}: {} GiB to receive",
    "{} : {} octets reçus, {} attendus. Relancer reprend où il s'est arrêté.": "{}: {} bytes received, {} expected. Run it again to resume.",
    "{} : empreinte différente de celle relevée, fichier supprimé": "{}: checksum differs from the recorded one, file deleted",
    # ── Diagnostic : colonnes
    "ALERTE": "WARNING",
    "ÉCHEC": "FAILED",
    "binaire": "binary",
    "moteur": "engine",
    "modèle": "model",
    "fenêtre": "window",
    "sauvegarde": "backup",
    "essais": "tests",
    "atelier": "workshop",
    "voix": "voice",
    "conteneur": "container",
    "carte": "card",
    "copie": "copy",
    "restauration": "restore",
    "synthese": "speech",
    "Voix": "Voice",
    "Voix, {}": "Voice, {}",
    "table rocBLAS": "rocBLAS table",
    "ticker tiers": "third-party ticker",
    "tests lents": "slow tests",
    "essai de nuit": "night test",
    "service {}": "{} service",
    # ── Diagnostic : phrases
    "{} — {}": "{} — {}",
    "API et cockpit": "API and cockpit",
    "interface": "interface",
    "recherche mémoire (sinon /memory/search en 500)": "memory search (otherwise /memory/search returns 500)",
    "routage Decide (sinon règles de repli)": "Decide routing (otherwise fallback rules)",
    "souvenirs tirés du chat (sinon aucun)": "memories taken from the chat (otherwise none)",
    "recherche dans la mémoire": "memory search",
    "souvenirs tirés du chat": "memories taken from the chat",
    "routage des demandes": "request routing",
    "ancien routage, remplacé par Decide": "old routing, replaced by Decide",
    "Garde, Services et machine, Sauvegardes": "Guard, Services and machine, Backups",
    "Garde, Services, « État de l'installation »": "Guard, Services, \"Install status\"",
    "voir Garde, Services et machine, Essais de la semaine": "see Guard, Services and machine, Tests of the week",
    "rejouer depuis Garde, Services et machine": "run again from Guard, Services and machine",
    "{} — {}, ne démarrera pas avec la session : aucune routine d'ici là": "{} — {}, will not start with your session: no routine runs until then",
    "{} — {}, démarrage avec la session refusé": "{} — {}, start with the session turned off",
    "{} — {}, activé avec la session mais arrêté": "{} — {}, enabled with the session but stopped",
    "packaging/omarchy/install.sh --demarrage": "packaging/omarchy/install.sh --demarrage",
    "packaging/omarchy/build-llama-fa.sh, puis LLAMACPP_BINARY dans .env": "packaging/omarchy/build-llama-fa.sh, then LLAMACPP_BINARY in .env",
    "journalctl --user -u {} -n 50, puis systemctl --user start {}": "journalctl --user -u {} -n 50, then systemctl --user start {}",
    "{} présent ({})": "{} present ({})",
    "{} présent": "{} present",
    "fichier absent : {} ({})": "missing file: {} ({})",
    "{} ; le service est éteint, mais il ne pourrait pas démarrer": "{}; the service is off, but it could not start",
    "{} ; désactivé, sans préréglage qui le dise voulu": "{}; disabled, and no preset says it is meant to be",
    "éteint par le préréglage « {} » — {}": "turned off by the \"{}\" preset — {}",
    "interpréteur {}": "interpreter {}",
    "image {}": "image {}",
    "aucun : seul Hermes OS passe les routines": "none: only Hermes OS runs the routines",
    "{} processus : {}": "{} process(es): {}",
    "l'arrêter : ses routines tourneraient hors bail, hors approbation": "stop it: its routines would run without a reservation and without approval",
    "{} Gio occupés sur {}": "{} GiB used out of {}",
    "voir {}": "see {}",
    "{} en échec": "{} failed",
    "rocBLAS {} a été installé après la dernière mesure : Gyro et Qwen4 lisent plus lentement":
        "rocBLAS {} was installed after the last measurement: Gyro and Qwen4 read more slowly",
    "mesurée pour rocBLAS {}": "measured for rocBLAS {}",
    "packaging/omarchy/reglage-rocblas.sh (~8 min, carte libre)": "packaging/omarchy/reglage-rocblas.sh (~8 min, with the card free)",
    "Rapport pour le support : {}": "Support report: {}",
    "Masqué (secrets, identité, chemins personnels). À relire avant envoi.": "Hidden: secrets, identity, personal paths. Read it before sending.",
    "Configuration lue dans le dépôt en service : {}": "Configuration read from the repository in service: {}",
    "{} OK, {} alerte{}, {} échec{}": "{} OK, {} warning{}, {} failure{}",
    "sans carte, l'attention tourne sur le processeur de toute façon": "without a card, attention runs on the processor anyway",
    "KV mixte sur GPU ({})": "mixed KV on the GPU ({})",
    "inconnu : {}": "unknown: {}",
    "aucun modèle installé pour l'instant : le cockpit marche, pas les réponses locales": "no model installed yet: the cockpit works, local answers do not",
    "modèles de la voix non installés ; ils demandent plus de 8 Go de carte": "voice models not installed; they need a card with more than 8 GB",
    "facultatif : python -m installer modeles --telecharger": "optional: python -m installer models --download",
    "python -m installer modeles --telecharger": "python -m installer models --download",
    "{} : conservé": "{}: kept",
    "{}, trop récent : il faut une version avant {}": "{}, too recent: a version before {} is needed",
    "à installer d'abord : {}. « ./install.sh » s'en charge.": "install these first: {}. \"./install.sh\" does it for you.",
    "{} : le chat seulement": "{}: chat only",
    "installation légère : {} rôles attendent le modèle principal": "light installation: {} roles are waiting for the main model",
    "{} : ne répond pas": "{}: no answer",
    "menu Démarrer, Hermes OS, « Hermes OS »": "Start menu, Hermes OS, \"Hermes OS\"",
    "le serveur": "the server",
    "le cockpit": "the cockpit",
    "absent : {}": "missing: {}",
    "installer Hermes Agent sous ~/.hermes/hermes-agent": "install Hermes Agent in ~/.hermes/hermes-agent",
    "Docker ne répond pas : l'agent ne peut ni écrire ni exécuter": "Docker does not answer: the agent can neither write nor run anything",
    "image {} absente : l'agent ne peut ni écrire ni exécuter": "image {} missing: the agent can neither write nor run anything",
    "voir la roadmap commerciale": "see the roadmap",
    "aucune carte graphique : processeur seul": "no graphics card: processor only",
    "python -m backend.runtime.paliers dit ce qui tient": "python -m backend.runtime.paliers says what fits",
    "compteur GPU illisible : l'admission refusera": "GPU counter unreadable: models will be refused",
    "NVIDIA : nvidia-smi doit répondre ; AMD : /sys/class/drm/card*/device/mem_info_vram_*":
        "NVIDIA: nvidia-smi must answer; AMD: /sys/class/drm/card*/device/mem_info_vram_*",
    "aucune copie faite par Hermes OS": "no backup made by Hermes OS",
    "choisir un disque dans {}": "choose a disk in {}",
    "dernière tentative en échec : {}": "last attempt failed: {}",
    "dernière copie il y a {} jour(s)": "last backup {} day(s) ago",
    "restaurée et relue, {} lignes": "restored and read back, {} lines",
    "jamais essayée": "never tried",
    "pas encore joués": "not run yet",
    "pas encore joué": "not run yet",
    "{} réussis, {} sautés": "{} passed, {} skipped",
    "{} sur {} réussis": "{} of {} passed",
    "{}, le reste n'a pas pu être joué": "{}, the rest could not be run",
    "sait mener un travail (mesuré)": "can carry out a job (measured)",
    "mesuré incapable de mener un travail": "measured as unable to carry out a job",
    "jamais sondé : le modèle de repli prend sa place": "never tested: the fallback model takes its place",
    "{} ({} rôle(s))": "{} ({} role(s))",
    "{} : servi par son propre service, voir « modèle »": "{}: served by its own service, see \"model\"",
    "{} : fichier de vision absent : {}": "{}: vision file missing: {}",
    "télécharger le fichier mmproj du modèle": "download the model's mmproj file",
    "télécharger le GGUF ou corriger config/models.yaml": "download the GGUF or fix config/models.yaml",
    "télécharger le fichier, ou changer le modèle dans config/jarvis.yaml": "download the file, or change the model in config/jarvis.yaml",
    "relancer packaging/omarchy/install.sh (il remplace un lanceur ancien), puis python -m installer s'il manque encore":
        "run packaging/omarchy/install.sh again (it replaces an old launcher), then python -m installer if it is still missing",
    "voir /voice/state": "see /voice/state",
    "{} indisponible": "{} unavailable",
    "le binaire annonce {}, le réglage demande {}": "the binary reports {}, the setting asks for {}",
    "LLAMACPP_DEVICE={} dans .env": "LLAMACPP_DEVICE={} in .env",
    "servi par {} ; {} écarté : {}": "served by {}; {} set aside: {}",
    "{} : {} servis pour {} déclarés (plafond du catalogue)": "{}: {} served for {} declared (catalogue limit)",
    "aligner num_ctx du rôle sur context_max du catalogue llamacpp:": "match the role's num_ctx to context_max in the llamacpp: catalogue",
    "{} : {} < {}, les schémas d'outils de l'agent seront tronqués": "{}: {} < {}, the agent's tool schemas will be cut",
    "servir au moins 64k pour ce rôle": "serve at least 64k for this role",
    "{} : KV mixte {}/{} avec un binaire sans FA_ALL_QUANTS — attention sur le CPU": "{}: mixed KV {}/{} with a binary without FA_ALL_QUANTS — attention runs on the CPU",
    "recompiler le binaire (voir binaire)": "rebuild the binary (see binary)",
    "{} : {} servis, KV {}/{}": "{}: {} served, KV {}/{}",
    # ── Installation sous Windows, petits modèles et raccourcis
    "Démarrage avec la session : {}": "Starts with your session: {}",
    "oui (refuser : python -m installer reparer --sans-demarrage)": "yes (to turn it off: python -m installer repair --no-autostart)",
    "groupe de processus refusé, erreur {}": "process group refused, error {}",
    "services non arrêtés": "services not stopped",
    "services non relancés": "services not restarted",
    "tâches planifiées non créées": "scheduled tasks not created",
    "tâches planifiées non retirées": "scheduled tasks not removed",
    "Hermes Agent non relié : le jeton local ne se lit pas. Réessayer : menu Démarrer, Hermes OS, Réparer.":
        "Hermes Agent not connected: the local token cannot be read. Try again: Start menu, Hermes OS, Repair.",
    "Hermes Agent relié : {}, {}, {}": "Hermes Agent connected: {}, {}, {}",
    "Hermes Agent relié : {}, {}": "Hermes Agent connected: {}, {}",
    "Hermes Agent relié : {}": "Hermes Agent connected: {}",
    "Studio : de quoi agrandir une image": "Studio: what it needs to enlarge an image",
    "le jeton local": "the local token",
    "le temps de répondre à une demande d'accord": "the time to answer an approval request",
    "les outils de Hermes OS": "the Hermes OS tools",
    "{}, {} Mo": "{}, {} MB",
    "Carte : {} ; moteur : {}": "Card: {}; engine: {}",
    "aucune utilisable": "none usable",
    "prêt : {}": "ready: {}",
    "forcer une famille": "force a family",
    "Étape 1 sur 4 : Python et ses dépendances": "Step 1 of 4: Python and its libraries",
    "Étape 2 sur 4 : Hermes Agent (téléchargement, plusieurs minutes)": "Step 2 of 4: Hermes Agent (download, several minutes)",
    "Étape 3 sur 4 : moteur des modèles pour cette carte graphique": "Step 3 of 4: model engine for this graphics card",
    "Étape 4 sur 4 : services, réglages et contrôle": "Step 4 of 4: services, settings and checks",
    "Démarrage du cockpit, jusqu'à quelques minutes la première fois…": "Starting the cockpit, up to a few minutes the first time…",
    "Hermes OS répond : {}": "Hermes OS is running: {}",
    "Installation arrêtée : {}": "Installation stopped: {}",
    "Pas de moteur : le cockpit marchera, pas les modèles locaux. Réessayer : menu Démarrer, Hermes OS, Réparer.":
        "No engine: the cockpit will work, local models will not. Try again: Start menu, Hermes OS, Repair.",
    "déjà installé : laissé tel quel": "already installed: left as is",
    "Hermes Agent est installé mais introuvable : {}": "Hermes Agent is installed but cannot be found: {}",
    "Hermes Agent ne s'est pas installé, raison ci-dessus": "Hermes Agent did not install, reason above",
    "le cockpit n'a pas répondu sur {}": "the cockpit did not answer at {}",
    "{} : arrêté, mémoire rendue": "{}: stopped, memory freed",
    "{} : ne démarre pas (code {})": "{}: does not start (code {})",
    "{} : port {} refusé ({})": "{}: port {} refused ({})",
    "{} : prêt": "{}: ready",
    "Aucun journal d'installation.": "No installation log.",
    "Journaux d'installation": "Installation logs",
    "Rapport posé : {}": "Report saved: {}",
    "Accepter les licences de Krea 2 et de ReCaVSR ?": "Accept the licences of Krea 2 and ReCaVSR?",
    "Installer aussi MiniMax H3, en ayant le droit de l'utiliser ?": "Also install MiniMax H3, and confirm you are allowed to use it?",
    "Installer aussi LTX 2.5 ?": "Also install LTX 2.5?",
    "Rien n'a été téléchargé.": "Nothing was downloaded.",
    "ComfyUI connaît tous les nœuds du Studio.": "ComfyUI knows every Studio node.",
    "Nœuds inconnus de ComfyUI : {}": "Nodes unknown to ComfyUI: {}",
    "accepter les licences de Krea 2 et de ReCaVSR sans question": "accept the licences of Krea 2 and ReCaVSR without asking",
    "demander au ComfyUI en marche s'il connaît chaque nœud": "ask the running ComfyUI whether it knows every node",
    "installer aussi LTX 2.5, l'autre moteur de vidéo, autorisé en Europe": "also install LTX 2.5, the other video engine, allowed in Europe",
    "installer aussi MiniMax H3 : tu confirmes avoir le droit de l'utiliser": "also install MiniMax H3: you confirm you are allowed to use it",
    "lancé par Hermes OS : l'arrêter arrêterait aussi ce programme": "started by Hermes OS: stopping it would stop this program too",
    "{} : aucune source publique connue": "{}: no known public source",
    "1 Go de mémoire, et 1,1 Go de disque pour ses outils": "1 GB of memory, and 1.1 GB of disk for its tools",
    "3 Go de mémoire, et 1,2 Go de disque pour ses outils": "3 GB of memory, and 1.2 GB of disk for its tools",
    "1 Go de mémoire": "1 GB of memory",
    "2,5 Go de mémoire": "2.5 GB of memory",
    "10 Go de carte, le temps de regarder": "10 GB of the card, while it looks",
    "2,3 Go de carte, le temps de lire": "2.3 GB of the card, while it reads",
    "2,5 Go de carte, le temps de trier": "2.5 GB of the card, while it sorts",
    "LFM Open License 1.0 (gratuit sous 10 M$ de chiffre d'affaires)": "LFM Open License 1.0 (free under $10M in revenue)",
    "la voix (1,1 Go)": "the voice (1.1 GB)",
    "choisir en une demi-seconde quel modèle répond à une demande": "choose in half a second which model answers a request",
    "comprendre une image, un schéma, une capture": "understand an image, a diagram, a screenshot",
    "lire le texte d'une photo ou d'un scan": "read the text of a photo or a scan",
    "lire les réponses à voix haute": "read answers aloud",
    "retrouver un souvenir ou un document par le sens": "find a memory or a document by meaning",
    "résumer et faire les petites tâches de fond": "summarise and do the small background tasks",
    "trier les passages trouvés, le plus utile d'abord": "sort the passages found, most useful first",
    "écrire ce que tu dis": "write down what you say",
    "{}, choisir en une demi-seconde quel modèle répond à une demande": "{}, to choose in half a second which model answers a request",
    "licence : {}, {}": "licence: {}, {}",
    "le dossier des modèles s'appelle {}": "the models folder is named {}",
    # ── Relayé aussi au cockpit, qui le traduit avec `frontend/src/langues/en.json` : les deux vont ensemble
    "Étape 1 sur 4 : ComfyUI": "Step 1 of 4: ComfyUI",
    "Étape 2 sur 4 : les nœuds du Studio": "Step 2 of 4: the Studio nodes",
    "Étape 3 sur 4 : les modèles": "Step 3 of 4: the models",
    "Étape 4 sur 4 : branchement à Hermes OS": "Step 4 of 4: connecting to Hermes OS",
    "nœud {}": "node {}",
    "{} sur {} : {}, {} Gio": "{} of {}: {}, {} GiB",
    "Installation du Studio arrêtée : {}": "Studio installation stopped: {}",
    "Le Studio est prêt : menu Démarrer, Hermes OS, Ouvrir le Studio.": "The Studio is ready: Start menu, Hermes OS, Open the Studio.",
    "Le Studio est prêt : redémarre Hermes OS, puis ouvre le Studio.": "The Studio is ready: restart Hermes OS, then open the Studio.",
    "{} modèle(s) manquent. Relancer la même commande reprend où elle s'est arrêtée.":
        "{} model(s) missing. Run the same command again to pick up where it stopped.",
    "ComfyUI {} : déjà là": "ComfyUI {}: already there",
    "Il faut {} Gio libres sur ce disque. Autre disque : --dossier {}": "{} GiB free are needed on this disk. Another disk: --dossier {}",
    "Krea 2 (images) : {}": "Krea 2 (images): {}",
    "ReCaVSR (agrandir) : {}": "ReCaVSR (enlarging): {}",
    "MiniMax H3 (vidéo et images clés) : {}": "MiniMax H3 (video and key frames): {}",
    "LTX 2.5 (vidéo) : {}": "LTX 2.5 (video): {}",
    "Cette licence n'autorise pas l'usage dans l'Union européenne, au Royaume-Uni, en Corée du Sud et aux États-Unis":
        "This licence does not allow use in the European Union, the United Kingdom, South Korea or the United States",
    "sans accord écrit de MiniMax. Sans lui, choisis LTX 2.5 pour faire des vidéos.":
        "without written permission from MiniMax. Without it, choose LTX 2.5 to make videos.",
    "Autorisée en Europe, gratuite sous 10 millions de dollars de revenus par an. Tu dois dire qu'une vidéo est créée par IA.":
        "Allowed in Europe, free under 10 million dollars of revenue a year. You must say when a video is made by AI.",
    "Le Studio ne s'installe pas ici : {}.": "The Studio cannot be installed here: {}.",
    "l'archive de ComfyUI n'a pas la forme attendue": "the ComfyUI archive does not have the expected layout",
    "le correctif de {} ne s'applique pas": "the patch for {} does not apply",
    "les dépendances de {} ne s'installent pas": "the dependencies of {} do not install",
    "tâche du Studio non créée": "Studio task not created",
    "{} ne s'extrait pas : Windows 11 à jour est nécessaire (son tar lit le .7z)":
        "{} cannot be extracted: an up-to-date Windows 11 is needed (its tar reads .7z)",
    "PyTorch pour cette carte : plusieurs Go": "PyTorch for this card: several GB",
    "ComfyUI demande Python 3.10 à 3.14, Hermes OS tourne ici avec {}": "ComfyUI needs Python 3.10 to 3.14, Hermes OS runs here with {}",
    "PyTorch ne s'installe pas pour cette carte": "PyTorch does not install for this card",
    "il demande une Radeon RX 6000 ou plus récente": "it needs a Radeon RX 6000 or newer",
    "il demande une carte graphique NVIDIA RTX ou AMD Radeon": "it needs an NVIDIA RTX or AMD Radeon graphics card",
    "il demande une carte graphique de 8 Go au moins": "it needs a graphics card with at least 8 GB",
    "le Python du Studio ne se crée pas (paquet python3-venv ?)": "the Studio's Python cannot be created (python3-venv package?)",
    "le Studio n'est pas encore prêt pour ce système": "the Studio is not ready for this system yet",
    "les dépendances de ComfyUI ne s'installent pas": "the ComfyUI dependencies do not install",
    "ton compte n'a pas le droit de calculer sur la carte. Dans un terminal : « {} », puis ferme et rouvre ta session":
        "your account is not allowed to compute on the card. In a terminal: \"{}\", then log out and back in",
    "Préparation des outils de {}": "Preparing the tools of {}",
    "Téléchargement de Whisper small (0,5 Go)": "Downloading Whisper small (0.5 GB)",
    "Téléchargement de {} : {}": "Downloading {}: {}",
    "les outils de {} ne se sont pas installés : {}": "the tools of {} did not install: {}",
    "Moteur llama.cpp : {}, {} Mo": "llama.cpp engine: {}, {} MB",
    "Moteur llama.cpp pour ta carte graphique : {}": "llama.cpp engine for your graphics card: {}",
    "Moteur prêt : {}": "Engine ready: {}",
    "aucun moteur ne se lance sur cette machine": "no engine starts on this machine",
    "aucun moteur prêt pour ce processeur ({}) : {}": "no ready-made engine for this processor ({}): {}",
    "le llama-server de {} ne se lance pas sur cette machine": "the llama-server from {} does not start on this machine",
    "Docker ne répond pas. L'agent en a besoin pour écrire et exécuter sans toucher à ton PC.":
        "Docker does not answer. The agent needs it to write and run things without touching your PC.",
    "1. Installe Docker Desktop : {} (gratuit pour un usage personnel).": "1. Install Docker Desktop: {} (free for personal use).",
    "2. Lance-le et attends « Engine running ».": "2. Start it and wait for \"Engine running\".",
    "3. Dans Hermes OS : Garde, Services, « État de l'installation », ligne « Docker et l'Atelier ».":
        "3. In Hermes OS: Guard, Services, \"Install status\", \"Docker and the Workshop\" line.",
    "L'image n'a pas pu être téléchargée, raison ci-dessus. Relancer reprend où elle en était.":
        "The image could not be downloaded, reason above. Running it again picks up where it stopped.",
    "Le conteneur démarre mais n'écrit pas sur ton disque. Docker Desktop, Settings, Resources, File sharing : ajoute ton dossier personnel, puis relance.":
        "The container starts but cannot write to your disk. Docker Desktop, Settings, Resources, File sharing: add your home folder, then run this again.",
    "Prêt : l'agent peut écrire et exécuter dans son conteneur. L'Atelier et les missions sont utilisables.":
        "Ready: the agent can write and run things in its container. The Workshop and missions can be used.",
    "Téléchargement de l'image de l'agent (2,2 Go une fois ouverte)…": "Downloading the agent image (2.2 GB once unpacked)…",
    "Le modèle est prêt : {} jetons par seconde sur cette machine. Il apparaît dans l'Arsenal de Hermes OS.":
        "The model is ready: {} tokens per second on this machine. It appears in the Hermes OS Arsenal.",
    "Le modèle ne démarre pas sur cette machine, raison ci-dessus.": "The model does not start on this machine, reason above.",
    "Strata n'a pas écrit la configuration du modèle : voir les lignes au-dessus": "Strata did not write the model configuration: see the lines above",
    "Strata {}, puis {} : environ {} Go à recevoir, {} Go libres nécessaires dans {}":
        "Strata {}, then {}: about {} GB to download, {} GB free needed in {}",
    "l'archive de Strata n'a pas la forme attendue": "the Strata archive does not have the expected layout",
    "le modèle n'a rendu que {} jetons": "the model returned only {} tokens",
}


@lru_cache(maxsize=1)
def _gabarits() -> list[tuple[re.Pattern[str], str]]:
    """Les phrases à trou, la plus précise d'abord : « {} — {} » ne doit passer qu'après toutes les autres."""
    avec = sorted((f for f in ANGLAIS if "{}" in f), key=lambda f: -len(f.replace("{}", "")))
    return [(re.compile("(.*?)".join(re.escape(m) for m in f.split("{}")), re.S), ANGLAIS[f]) for f in avec]


def _anglais(texte: str) -> str:
    nu = texte.strip()
    if not nu:
        return texte
    traduit: Optional[str] = ANGLAIS.get(nu) if "{}" not in nu else None
    if traduit is None:
        for motif, modele in _gabarits():
            if trouve := motif.fullmatch(nu):
                morceaux = modele.split("{}")
                traduit = morceaux[0] + "".join(_anglais(g) + m for g, m in zip(trouve.groups(), morceaux[1:]))
                break
    return texte if traduit is None else texte.replace(nu, traduit, 1)


def tr(texte: str) -> str:
    """Le texte dans la langue de la machine. Une phrase inconnue passe telle quelle : mieux vaut du français que rien."""
    return texte if langue() == "fr" else "\n".join(_anglais(ligne) for ligne in texte.split("\n"))
