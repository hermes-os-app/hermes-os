# Intégrations

Tout ce que Hermes OS branche sur autre chose que lui-même : Hermes Agent, Omarchy, Strata, le téléphone, la voix, ComfyUI,
Telegram, Obsidian. Pour chacune : la frontière, le chemin réel dans le code, ce qui est prouvé.
Les dossiers `experiments/` et `.scratch/` cités plus bas gardent les mesures brutes de l'auteur ; ils ne sont pas livrés dans le dépôt public.

## 1. Hermes Agent (le cerveau des missions)

Hermes Agent ([NousResearch](https://github.com/NousResearch/hermes-agent), installé sous `~/.hermes/hermes-agent`) est le
cerveau des missions ; Hermes OS est son système d'exploitation (règle de `CLAUDE.md`, garde-fou
`backend/tests/test_hermes_agent_is_the_brain.py`).

### Les trois chemins réels

| Chemin | Module | Sens | Usage |
|---|---|---|---|
| ACP | `backend/ral/adapters/hermes_agent_acp.py`, lancé par `lanceur_agent.py` | Hermes OS vers l'agent | session tenue ouverte ; chemin des missions |
| CLI | `backend/ral/adapters/hermes_agent_cli.py` | Hermes OS vers l'agent | un sous-processus `cli.py` par tâche, jeté ensuite |
| MCP | `backend/mcp_server/server.py`, monté sur `/mcp` | agent vers Hermes OS | outils de Hermes OS exposés à l'agent |

L'agent a son propre interpréteur (`~/.hermes/hermes-agent/venv`), pointé en absolu (`backend/core/venvs.py`) : `.venv` n'a
aucune de ses dépendances. `HermesAgentAdapter` (`backend/integrations/hermes_agent/adapter.py`) est un module de la fondation
d'origine qu'aucun chemin de l'application en service n'instancie : il n'est pas Hermes Agent.

### Ce que l'OS impose au processus de l'agent

- **Environnement minimal** : `backend/security/sous_processus.py` ne transmet qu'une liste blanche (`PATH`, `HOME`, locales,
  `XDG_*`) plus les ajouts du lanceur et `HERMES_AGENT_ENV_ALLOWLIST`. Aucune clé d'API du backend ne passe.
- **Groupe de processus propre** : `start_new_session`, arrêt de tout le groupe. Une commande de terminal ou un serveur MCP en
  stdio lancé par l'agent ne survit pas à son parent.
- **Fichiers sensibles** : le crochet `pre_tool_call` `config/hooks/garde_workspace.py` refuse `read_file`, `search_files`,
  `write_file` et `patch` sur clés SSH, `.env`, trousseaux, clé de signature des skills ; Aegis exige une validation humaine
  pour les mêmes motifs.
- **Instructions de l'opérateur** : une forme condensée du contrat de l'opérateur est chargée dans `~/.hermes/SOUL.md`
  (sources : `docs/utilisateur/`).

### Ce que l'OS impose au canal MCP

- **Jeton** : `/mcp` exige `Authorization: Bearer <jeton>` comme toute l'API. `install.sh` écrit `HERMES_OS_API_TOKEN` dans
  `~/.hermes/.env` ; la configuration de l'agent déclare le serveur (modèle complet : `config/hermes_agent_mcp.example.yaml`).
  Les crochets et plugins côté agent (`aegis_gate.py`, `plugin_api.py`, `hermes-ollama-cmd`) envoient le même jeton.
- **Débit** : fenêtre glissante par outil, par session `mcp-session-id` et globale (`mcp_rate_limit_*`, `backend/core/config.py`).
- **Approbations** : l'outil `approvals_decide` refuse toujours ; une approbation se décide par l'opérateur dans le cockpit.
- **Étiquettes de sensibilité et injection** : voir `SECURITE.md`.

### Routines : un gateway par passage (Hermes Agent 0.22)

Depuis 0.22.x, les routines d'agent s'exécutent dans un **gateway**, un seul par `HERMES_HOME` (`gateway.lock`). Tout est dans
`backend/runtime/ticker_routines.py` :

- un `hermes gateway run --quiet` par passage (`gateway_du_passage`), sous le même bail et le même relais d'inférence que le tick ;
  un gateway déjà vivant est refusé (il tournerait hors relais et hors bail) ;
- le pont (`HermesAgentBridge`) est suspendu pendant le passage ; un gateway refusé fait lever `ConnexionFermee` tout de suite ;
- les crochets sont lancés avec un environnement épuré : `profil_execution_cli(pythonpath_crochets=…)` les réécrit
  `env PYTHONPATH=<racine> python -m config.hooks.…` ;
- la fin du passage se lit dans `~/.hermes/cron/executions.db`, pas sur la sortie du tick ;
- **ne jamais lancer `hermes cron run` ni `cron tick` à la main** : l'exécution a lieu dans le processus appelant, hors relais et
  hors bail, vers le `base_url` de la configuration personnelle de l'agent (le 2026-10-23, le prompt du briefing est parti vers
  openrouter.ai). Pour tester une routine : `POST /bridge/agent/routines/{id}/lancer`.

`cli.py --query` se rattache lui aussi à un gateway `--idle-exit` existant, avec l'environnement de celui-ci (profil, crochets,
`TERMINAL_CWD`) : une sonde qui échoue sur `hook exited 1` ou `/workspace` se diagnostique par `ps` d'abord.

Les commandes de l'agent que Hermes OS expose sans les réimplémenter (sauvegarde, audit OSV, arrêt d'urgence, suggestions
d'approbation, recette de projet) sont dans `backend/services/outils_agent.py`, routes `/system/agent/…`.

### Tableau de bord de l'agent (plugin)

`config/hermes_agent_dashboard/` est un plugin du tableau de bord de Hermes Agent (`hermes dashboard`) : quatre cartes en lecture seule
(système, projets, tâches, auto-évolution) lues dans l'API de Hermes OS. Installation : copier le dossier sous
`~/.hermes/plugins/hermes-ollama/dashboard` **et** ajouter `hermes-ollama` à `plugins.enabled` dans `~/.hermes/config.yaml` (sans cela, le
plugin apparaît mais toutes ses routes répondent 404), puis redémarrer `hermes dashboard`. Si le backend n'est pas sur
`http://127.0.0.1:8000`, poser `HERMES_OLLAMA_BACKEND_URL`. Le proxy `plugin_api.py` tourne côté serveur, dans le processus de l'agent :
aucun CORS à élargir. Le contrat de l'onglet n'a pas été revalidé depuis Hermes Agent 0.19 (testé alors sur une machine Windows avec
Ollama ; l'inférence est aujourd'hui llama.cpp sous Omarchy). Test : `backend/tests/test_hermes_dashboard_plugin.py`. Si
`hermes dashboard` échoue à construire (`tsc` introuvable), le défaut est dans l'espace npm de l'agent : `npm install typescript
--workspace web` depuis `~/.hermes/hermes-agent`. Le spike ACP d'août 2026 (blocage sous Windows, trois hypothèses réfutées par la
mesure) n'a plus d'objet : l'adaptateur existe, le texte est dans git.

## 2. Omarchy

Hermes OS traite Omarchy comme une capacité d'exécution externe, jamais comme une copie de ses sources.

- Le skill officiel `omarchy` reste à l'environnement installé ; Hermes OS le découvre sous `HERMES_HOME/skills/omarchy` (global,
  préféré) ou `HERMES_HOME/profiles/<profil>/skills/omarchy`. `/usr/share/omarchy` n'est jamais modifié.
- Toute commande passe par `OmarchyCommandExecutor` (`backend/integrations/omarchy/command_executor.py`) : argv en liste,
  `shell=False`, évaluateur Aegis injecté ; `system_command` exige une validation humaine. Un code de sortie 0 ne prouve rien : un
  vérificateur de postcondition relit l'état.
- `detect_omarchy()` est en lecture seule ; l'état est `not_installed`, `degraded` ou `ready`.
- Opérations typées : `omarchy.theme.list`, `omarchy.theme.current`, `omarchy.theme.set` (relecture du thème après changement,
  `verified` vrai seulement si le thème observé est le thème demandé).
- Le cockpit a un Center **Omarchy** (page `/omarchy`) ; il n'appelle jamais le CLI : les changements passent par Hermes OS et
  rendent le verdict d'Aegis. Les couleurs de l'interface viennent toujours du thème Omarchy (`GET /bridge/omarchy/theme/colors`).
- Le paquet `backend/integrations/omarchy/` : `environment.py` (découverte), `skill.py` (enregistrement du skill installé),
  `command_executor.py` (CLI sous Aegis), `integration.py` (façade), `theme.py` et `theme_colors.py`, `agent.py`, `capabilities.py`,
  `config.py`, `health.py`, `http.py`, `mcp.py`, `shell.py`.
- Tests : `tests/integrations/test_omarchy_*.py`.

## 3. Strata (moteur à cache d'experts)

Strata ([Niko1221/Strata](https://github.com/Niko1221/Strata)) garde sur la carte les experts les plus utilisés d'un modèle MoE
et laisse les autres dans le cache de fichiers. Hermes OS s'en sert pour les modèles que llama.cpp ne lit pas ou lit trop
lentement : Mistral 5 Nano, Muse Glimmer 1.5, Swift-Heretic. Gyro-S et Inkling
l'ont utilisé jusqu'au 2026-12-29, Heretic et Agent-Venus jusqu'au 2026-12-30.

- **Branchement.** Une entrée du catalogue (`config/models.yaml`, section `llamacpp`) porte `lanceur:`, un script appelé
  `lanceur PORT FENETRE` qui doit répondre comme llama-server sur `/health` et `/v1` : les `packaging/omarchy/strata-*.sh`
  nommés par le catalogue. Le bail, l'admission et l'arrêt sont ceux
  de tout profil : Strata prend la place de llama-server, il ne tourne pas à côté.
- **Deux pièges payés.** Aucun drapeau de llama-server ne passe au lanceur (il porte ses réglages ; Hermes OS ne décide que du
  port et de la fenêtre). `/health` répond 200 dès que le port écoute, avec `loaded: false` : le gestionnaire attend
  `loaded: true`. Garde : `backend/tests/test_llamacpp_server_lanceur.py`.
- **Installation.** Tout vit hors du dépôt, dans `~/.local/share/hermes-os-strata/` : un dossier `moteur-X.Y.Z/` par version (avec
  son `venv`), le lien `actif`, un lien à part pour un modèle que la version courante ralentit (`actif-swift-heretic`), les `packs/` de modèles, `mtp/` pour la tête de brouillon. Compilation : `packaging/omarchy/build-strata.sh`
  (HIP gfx1030, ROCm du système, dans bwrap sans réseau), pilotée par `backend/maj/strata.py` (voir `EXPLOITATION.md`).
- **Qwen4 sous Strata.** Depuis la 0.2.35, le démarrage exige la bibliothèque Python `strata-gguf-py`, un moteur cherché dans le
  dossier du moteur et un programme nommé `strata`. À 524k et 1M, le cache en RAM bloquait 12 fois sur 12 ; avec
  `STRATA_KV_AUTO_RESIDENT=0`, 0 sur 5. Le lanceur réserve 1 700 Mio au
  bureau (`STRATA_QWEN4_RESERVE` ; 1 450 en 0.2.41, qui en ajoute 256 d'elle-même), après la conversion de Strata qui efface les
  options ajoutées, et coupe la seconde copie des matrices de la 0.2.41 (`STRATA_Q8_PACKED=0`). Mesures : `experiments/vitesse-2026-12/RAPPORT.md`.
- **Images de Swift-Heretic.** Elles passent par `strata-vision`, compilé avec le moteur depuis le 2026-12-24 ; avant, chaque mise à jour
  l'effaçait sans un message. L'essai de mise à jour lui montre une image et rend la vue tout seul quand elle manque : lecteur
  compilé, sinon dernier lecteur prouvé, sinon il garde l'ancien moteur. La mise à jour passe dans les trois cas.
- **Table rocBLAS.** `tables-rocblas/`, mesurée sur cette carte par `packaging/omarchy/reglage-rocblas.sh`, dit au moteur quel
  programme de calcul prendre pour lire un prompt. Elle ne vaut que pour une version exacte de rocBLAS (voir `EXPLOITATION.md`, § 6).
- **Retour arrière.** Rebasculer le lien `actif` sur le dossier précédent (un clic dans le cockpit).
- **Méthode d'optimisation et mesures** : `MODELES.md` et `experiments/moe-optimisation/`.

## 4. Téléphone (Hermes Mobile, la voix, application Android)

Principe : le téléphone demande, Hermes OS décide, Aegis autorise. **Rien ne tourne sur le téléphone** : ni modèle, ni base, ni
logique métier.

```text
Chrome Android (PWA)  --Tailscale-->  tailscale serve (HTTPS)  -->  127.0.0.1:8020  porte mobile (backend/mobile/porte.py)
                                                                    --> application Hermes OS : garde du jeton d'appareil,
                                                                        matrice des portées, routes existantes, Aegis, bail
```

- **La porte** est un second écouteur du backend, sur `127.0.0.1:8020` (`HERMES_MOBILE_HOST`, `HERMES_MOBILE_PORT`, `0` pour la
  couper). Elle n'accepte que la boucle locale ou une adresse Tailscale, refuse le jeton d'API même valide, et ne sert que le
  client et les routes de la matrice. Le port 8000 n'est jamais exposé.
- **PWA plutôt qu'Expo** (audit du 2026-10-08) : aucun outillage mobile sur la machine, aucune dépendance côté client, mise à jour
  par le dépôt ; la seule chose qu'apporterait Expo, le push système, exige de toute façon une infrastructure externe.

### Relier sans compte (iroh)

`backend/mobile/liaison.py` et `android/…/LienDirect.kt`. Le QR porte la clé publique du PC et le code à usage unique ; le téléphone et le PC se
joignent par leurs clés, en direct quand le réseau le permet, sinon par un relais public d'iroh qui ne voit que des octets chiffrés.

- **Coupée par défaut**, ouverte par le premier « Relier mon téléphone ». Une clé inconnue n'est écoutée que tant qu'un code est valable ; retirer
  un téléphone ferme sa connexion.
- **Un seul QR** : il ouvre une page servie un quart d'heure sur le réseau de la maison (`backend/mobile/envoi.py`, port 8030), qui donne
  l'application puis la relie. Un pare-feu Linux la bloque souvent : l'écran affiche la commande. `mobile/hermes-os.apk` est l'application
  neutre (`gradle assembleRelease -Pneutre`), hors du dépôt comme `jarvis.apk`.
- **Un code sans QR** : huit caractères donnent, par 600 000 tours de PBKDF2, une clé provisoire que le PC écoute tant que le code vaut. Il n'y
  répond que sa clé publique.
- **Deux destinations seulement** : la porte mobile et la porte complète, qui jugent le jeton comme par Tailscale.
- **Dans l'application**, les pages vivent sous `http://hermes.localhost` et `http://cockpit.hermes.localhost`, servis par un mandataire local.
- **Coupure de réseau** : après un trou, une connexion neuve prend la relève (une seconde environ au lieu de 6). Ne pas rajouter `removeImplicitRules` au
  mandataire du WebView : avec une règle inversée, il renvoie `.localhost` au téléphone lui-même.
- Le relais est choisi au démarrage, le plus proche : iroh gardait un relais américain depuis la France.

### Installer et appairer par Tailscale

1. Installer Tailscale sur la machine (`sudo pacman -S tailscale`, `sudo systemctl enable --now tailscaled`, `sudo tailscale up`), et
   sur le téléphone, même compte, si l'on passe par un navigateur (l'application Android a sa liaison intégrée).
2. Activer MagicDNS et HTTPS Certificates dans la console Tailscale, puis exposer la porte et elle seule :
   `tailscale serve --bg --https=443 http://127.0.0.1:8020` (`serve`, pas `funnel` : visible du seul tailnet).
3. Poser `HERMES_MOBILE_URL=https://<machine>.<tailnet>.ts.net` dans `~/.config/hermes-os/environment`, redémarrer le backend.
4. Cockpit, **Garde**, onglet **Sécurité**, panneau **Appareils mobiles** : cocher les portées, « Apparier par une adresse » (un QR et
   un code de huit caractères, cinq minutes, une fois). Scanner avec le téléphone, nommer l'appareil, puis « Ajouter à l'écran
   d'accueil ». Révoquer : même panneau, effet immédiat.

### Authentification

| Élément | Valeur |
|---|---|
| Code d'appariement | 8 caractères, 5 min, usage unique, créé par l'opérateur avec le jeton d'API |
| Jeton d'accès `hmd_…` | 256 bits, 1 h, porte les portées de l'appareil |
| Jeton de rafraîchissement `hmr_…` | 256 bits, **90 jours depuis le dernier usage** (30 avant le 2026-12-23), tourne à chaque usage ; un jeton déjà tourné qui revient révoque l'appareil ; avis 7 jours puis la veille de l'expiration |
| Stockage serveur | empreintes SHA-256 seulement, `<HERMES_DATA_DIR>/mobile/appareils.db` (0600) |
| Force brute sur `/pair` | 10 échecs par minute, puis refus de tout code pendant la fenêtre |

Portées données d'office : `chat`, `missions`, `autonomous`, `benchmarks`, `runtime_read`, `approvals`. Deux autres se posent à la main :
`complet` (le cockpit entier, donc la machine entière) et `foyer` (agenda, repas, courses, pour le téléphone d'un proche). Les premières ouvrent une liste blanche de routes
(`backend/mobile/matrice.py`) ; tout le reste est un 403. Hors `complet`, aucune portée n'ouvre la gestion des appareils, les clés et réglages,
les services, la mémoire, les fichiers, MCP, ni l'accord en arborescence : depuis le téléphone, un accord vaut pour une action
exacte, une fois.

### Ce que le téléphone fait

- **Commandes** (`backend/mobile/commandes.py`, par règles, jamais par le modèle) : état du système, modèle chargé, création de
  projet (un nom, jamais un chemin), création, démarrage, pause et annulation de mission, objectifs autonomes, bancs, liste et
  décision des approbations. Une phrase non reconnue part à la conversation. Les modifications sont **proposées** puis confirmées :
  la proposition nomme sa cible, sert une fois, vit cinq minutes, appartient à l'appareil.
- **Projet de travail** : sans projet, une mission n'a aucun outil de fichier. Le choix du projet est gardé sur l'appareil.
- **La voix** (« Jarvis » jusqu'au 2026-12-31, nom gardé dans le code) : conversation vocale directe. Whisper small (CPU) transcrit, Ternary Bonsai 2.5 27B comprend et rédige, Pocket TTS
  prononce (`backend/voice/parole.py`), LFM3-1.7B fait le travail de fond, LFM3-Omni sert d'oeil et de repli. Le travail part vers
  Hermes Agent par le Contrôleur, sans « oui » s'il ne fait que lire. Aucune décision ne repose sur un mot-clé.
  *Carnet* (`backend/jarvis/comprendre.py`) : Bonsai relève les demandes (ajouter, modifier, retirer, lire ; plusieurs par phrase)
  et recopie le moment ; `dates.py` le calcule. Une demande simple dite dans la forme attendue reste servie par une règle, sans
  modèle. Un rappel peut revenir chaque jour, chaque jour ouvré, chaque semaine, chaque mois ou chaque année. *État de Hermes OS*
  (`backend/jarvis/maison.py`) : le modèle dit le sujet, la phrase vient des routes du Cockpit. Une réponse coupée garde dans le fil
  ce qui a été entendu. L'automatisme « le faire dire par Hermes » passe par le chemin des rappels : muet pendant le silence.
- **Notifications** : Web Push chiffré (RFC 8291 et 8292, `backend/mobile/notifications.py`), clé privée VAPID dans
  `<HERMES_DATA_DIR>/mobile/vapid_prive.pem` (0600). Un appareil n'est notifié que pour ses portées. Activation depuis la cloche.
- **Application Android** (`android/`) : trois `WebView`, dont seul celui de Jarvis porte le pont `HermesAndroid`, jamais celui des
  pages ni celui du mode complet. Pas d'`iframe` dedans (un cadre hérite du pont). Mot d'éveil : Silero puis reconnaissance française
  embarquée ; aucun son ne quitte le téléphone avant le mot « Hermes ». Clé et mot de passe de signature dans
  `android/local.properties`, hors dépôt.
- **Liaison intégrée** (`android/lien`, `Lien.kt`) : un nœud Tailscale en espace utilisateur, propre à l'application, avec un mandataire sur
  `127.0.0.1` que les seules pages du PC empruntent (`ProxyController`, contournement inversé). Accès gardé dans `files/lien`. Se coupe dans
  les réglages de la voix ; l'application Tailscale reprend alors la main. Un navigateur, et les boutons d'une notification reçue dans
  Chrome, ont toujours besoin de l'application Tailscale. Essai sur émulateur : `android/lien/emulateur_test.go`.
- **Mise à jour de l'application** : la page compare `mobile/jarvis.json` (écrit par `construire.sh`) au numéro installé ; `MiseAJour.kt`
  télécharge depuis le PC (`Range`, reprise après coupure), vérifie l'empreinte et passe par `PackageInstaller`. Augmenter `versionCode` à
  chaque construction livrée. Un échec se lit au journal du backend : « jarvis.apk : envoyé de … à … ».
- **Deux écrans au téléphone** : la voix, et le vrai Hermes OS (portée `complet`). `mobile/js/app.js`, `ECRANS`, dit quel écran ouvre chaque
  notification. Pas de troisième interface : l'ancienne console par onglets a été retirée le 2026-12-31.
- **Construire l'APK** : `android/scripts/construire.sh` (JDK 21, SDK, NDK, Go et Gradle 8.10 sous `~/.local/share/hermes-android`, ou `HERMES_ANDROID`).
  Il faut un `android/local.properties` hors dépôt (`sdk.dir`, `hermes.adresse`, `hermes.cle`, `hermes.cle.mdp`). L'APK est déposé à
  `mobile/jarvis.apk`, servi à `/mobile/jarvis.apk`.
- **Résilience** : `/ws` reconnecté avec un délai plafonné à 30 s ; le hub ne rejoue aucun événement. Le service worker garde la
  coquille hors ligne, jamais une réponse de l'API.

**Prouvé** : appariement, refus, lectures, flux, voix, commandes, révocation (`experiments/hermes-mobile/demo_porte.py`), parcours
navigateur (`demo_navigateur.py`), téléphone simulé avec voix réelle sur socket. **Confirmé en 4G** par l'opérateur, sans
l'application Tailscale (2026-12-27). **Non prouvé** : micro
réel, notification écran verrouillé (voir `ROADMAP.md`).

## 5. Voix

- **Écoute** : Silero VAD, puis faster-whisper (Whisper small sur CPU) ; le bruit se lit avec `no_speech_prob`.
- **Parole de Jarvis** : Pocket TTS sur CPU, avec la voix du chat (`backend/voice/parole.py`), phrase par phrase ; une voix se juge à l'oreille, pas au
  nom du réglage.
- **Voix de profil** : Qwen3-TTS crée les voix à la demande (environnement séparé, CPU) ; Pocket TTS (Kyutai) les rejoue
  sur CPU à partir de l'audio de référence (`backend/voice/pocket_tts.py`). Moteurs et poids installés par
  `backend/voice/installation.py` et `scripts/installer_poids_voix.py` ; réglage dans `config/voice_engines.yaml`.
- **Studio** : Drama 3 est le seul moteur de voix des vidéos (`backend/studio/drama3.py`) ; la voix du chat ne change pas.
- **Mot d'éveil** : openWakeWord, modèles pré-entraînés non commerciaux (voir `LICENCES.md`).
- **Prononciation** : dictionnaire (`backend/voice/prononciation.py`, par exemple « Hermes » dit « Hermesse »).

Non prouvé : le micro réel du navigateur, les mesures de latence et de RAM de Pocket TTS sous charge.

## 6. ComfyUI (Studio)

Service séparé, appelé en HTTP, désactivé par défaut (`hermes-os-comfyui`, voir `EXPLOITATION.md` pour ses options). Hermes OS
n'y embarque rien (GPL-3.0). Les nœuds de Hermes OS (`packaging/comfyui/noeuds/hermes_etapes`) sauvent conditionnement et latents
entre les étapes d'un rendu. Réservation de la carte : un travail à la fois (`/tmp/hermes-carte.json`). Fonctions du Studio :
`STUDIO.md`.

## 7. Telegram

Le bot du briefing (`telegram_bot_token`, `telegram_chat_id` dans `backend/core/config.py`) livre le briefing de 5 h, les rappels
de Jarvis en repli, et les rendus du Studio en fichiers natifs non compressés (limite de 50 Mo par envoi : au-delà, le dire). Un envoi
Telegram passe par Aegis, 20 passages par heure au plus. L'envoi des rendus se fait par un bouton des rushes ou la case « Envoyer sur
Telegram à la fin ».

## 8. Obsidian et mémoire durable

Le coffre Obsidian est la référence du profil et des projets de l'opérateur. Hermes OS le lit en lecture seule pour l'agent du chat
(`SECURITE.md`) et alimente le sien par `backend/knowledge/` (capture, export, ingestion, recherche : `ARCHITECTURE.md`, « Mémoire
durable »). Importeur : `backend/integrations/obsidian/importer.py`.

## 9. Services de l'opérateur hors du dépôt

- **Coolify** (déploiement d'applications) : installé sur la machine de référence le 2026-11-07, tableau de bord sur le port 8100,
  proxy local ; aucune ligne de Hermes OS ne l'appelle, et rien n'a été relevé en service le 2026-12-23.
- **Ollama** : plus nécessaire ; Hermes OS n'en est que le client HTTP si l'opérateur en lance un.
