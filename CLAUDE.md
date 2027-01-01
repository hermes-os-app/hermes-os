# Hermes OS — notes pour un agent

Ce fichier garde ce qui n'est écrit nulle part et qui a coûté du temps de débogage réel (architecture : `ARCHITECTURE.md` ; état :
`ROADMAP.md` ; mesures : `docs/MODELES.md` et le CHANGELOG). Un seul document par type : pas de second fichier de roadmap,
d'architecture ou d'historique (`backend/tests/test_documents_uniques.py`).

## La règle qui prime

**Hermes Agent (NousResearch, `~/.hermes/hermes-agent`) est le cerveau des missions. Hermes OS est son système d'exploitation** :
runtime, workspace, modèles, sécurité, persistance, observabilité, UI. Il ne raisonne pas à la place de l'agent, ne choisit pas ses
outils et n'exécute aucune seconde boucle agentique sur le chemin d'une mission.

Déjà violée (`RealTaskExecutor` écrasait l'agent par sa boucle d'outils). Garde-fou :
`backend/tests/test_hermes_agent_is_the_brain.py` (`HERMES_AGENT_BYPASS_DETECTED`). Ne le contourne pas : s'il gêne, c'est lui qui a
probablement raison.

## Ne croire ni un succès ni un échec sur parole

Cinq défauts distincts ont produit des missions `success: True, 5/5` sur un workspace **vide** (boucle d'outils concurrente, toolsets CLI
vidés, objectif perdu à la décomposition, contexte servi à 4096, timeout de 180 s). Sur huit défauts de mesure du catalogue, **cinq
produisaient de faux échecs** (extracteur JSON glouton : 0/5 d'objets parfaits ; `/api/generate` fusionnant raisonnement et réponse ;
foin 28 % trop gros ; contrainte fausse dans un test ; extracteur de code sans vérifier qu'il compile).

- Un artefact se vérifie **sur le disque**. `success = true` et `exit 0` ne prouvent rien. `backend/mission/verification.py` compare le
  workspace avant/après et émet `mission.unverified` si rien n'a changé.
- Quand ça échoue, lire le tableau `errors` des tâches et la ligne de commande du processus (`/proc/<pid>/cmdline`).
- Les faux échecs se trouvent sur un chiffre invraisemblable, jamais en relisant du code. Deux signaux imposent de s'arrêter : **deux
  modèles sans rien de commun qui échouent identiquement**, et **une durée absurde** (`0 s` = un HTTP 400 jamais regardé ; 439 s pour
  5460 caractères = réponse tronquée). Avant de conclure qu'un modèle ne sait pas, conserver sa réponse brute.
- Un contexte fixe mesure le réglage, pas les modèles : `num_ctx` vient de ce que **chaque** modèle sert. `done_reason == "length"` = la
  fenêtre s'est fermée sur le modèle : une réponse tronquée n'est pas une erreur de raisonnement.

## Modèles : mesurer, jamais supposer

Le seul juge est `backend/model_intelligence/agentic_probe.py` (3 essais minimum, **un modèle à la fois**, verrou exclusif). La taille ne
prédit rien ; les benchmarks publiés font une liste courte, pas une décision. Matériel : RX 6800, ~16 Go de VRAM. Un modèle qui déborde
sur CPU répond quand même, sans erreur, dix fois plus lentement : `size` moins `size_vram` dans `/api/ps`.

- **L'architecture décide, pas le nombre de paramètres** (un MoE de 35 Md à 3 Md actifs tient 128k à 89 tok/s là qu'un dense de 27 Md
  déborde ; avec KV q4_0, binaire recompilé et tête MTP, le 27B tient 64k et 128k). Une empreinte se mesure *avec* son réglage de KV et son
  binaire : le KV est alloué à la taille de la fenêtre.
- **Le binaire llama.cpp compte** : celui du paquet est compilé sans `GGML_CUDA_FA_ALL_QUANTS`, toute paire KV **mixte** retombe sur le
  CPU sans erreur (4,9 tok/s au lieu de 23,5). `llama-bench` mesure le binaire qu'on lui donne, pas celui qui sert : mesurer avec
  `experiments/kv-reel/mesure.py` et vérifier `LLAMACPP_BINARY`.
- **`/api/ps` ne mesure que les poids**, ni KV ni tampons (Muse-Glimmer 64k : 9,55 Gio annoncés, 13,21 réels). Occupation réelle :
  `backend/runtime/resources/vram_physique.py` (admission) ; `model_bench.py` (`gpu_dedicated_bytes`) pour un processus. Ne pas calculer un
  KV sans le motif d'attention (3 couches locales sur 4 : 64k→128k coûte 0,43 Gio, pas 3,25).
- **Quatre grandeurs, quatre noms** : capacité, besoin déclaré (`models.yaml` : `vram_gb` du rôle, `vram_gb_max` pire cas du tag, car `/v1`
  ne transporte pas `num_ctx`), réservation, occupation observée. `ResourceManager.places_disponibles` est l'unique réponse à « combien de
  tâches tiennent » (`ARCHITECTURE.md`, §3). **Une source qui sous-estime ne sert jamais de repli d'admission** : sans `rocm-smi`,
  `/api/ps` annonçait 12,74 Gio pour 15,12 réels et on admettait 1,5 Gio sur 0,87 libre. Sans mesure, on refuse.
- **Aucune inférence sans bail** : `LlamaServerManager.ensure` sur un autre profil *arrête* celui qui tourne. Tout appel à `ensure`, `stop`
  ou `unload_model` passe par `backend/runtime/execution_lease.py`. L'admission ne refuse que ce qui déborderait sur la RAM :
  carte entière (15,98 Gio), occupation du bureau comprise (0,3 à 0,9 Gio).
- **`LlamaServerManager` tue tout processus qui tient son port** (`_kill_foreign_squatter`) : un script de mesure sur le 8099 a tué le
  classifieur Decide (2026-11-12). 8090-8092 sont Jarvis, 8099 Decide : un banc prend un port relevé libre.
- **La RAM libre se lit avec le zram** (swappiness 150) : une page swappée reste en RAM, compressée. Gyro (Strata) veut ~17 Gio de cache ;
  le 2026-11-12, 8,5 Gio de zram l'ont fait tomber de 33 à 7 tok/s (`/sys/block/zram0/mm_stat`). Embedding et Decide dorment derrière leur
  socket : une sonde qui se connecte au port public les réveille, passer par `backend/runtime/veille.py`.
- **Un `llama-server` muet n'est pas gratuit** : sans `GPU_MAX_HW_QUEUES=1` (`ENV_LLAMACPP`), il tient la carte à 99 % et double le temps de
  calcul de ses voisins. Un débit se mesure seul, ou avec `gpu_busy_percent` au repos sous les yeux.
- **Le wattmètre retarde** (moyenne glissante ~0,4 s) : J/jeton **marginal** au-dessus du repos, `None` sous 1 s de décodage.
  L'`event_store` ne contient aucune inférence : lire le registre des runs et l'audit.

## Contexte Ollama : le piège le plus coûteux

L'endpoint `/v1` qu'utilise Hermes Agent **ne transporte pas `num_ctx`**. Par ordre de préférence : (1) `PARAMETER num_ctx` dans un Modelfile
(par modèle, définitif) ; (2) `options.num_ctx` dans la requête (endpoints natifs seulement) ; (3) `OLLAMA_CONTEXT_LENGTH`, global donc
dangereux (à 65536, l'embedding est passé de 0,64 à 5,88 Go et 57 s par appel). Sous ~64k servis, les schémas d'outils sont tronqués et
l'agent répond qu'il n'a pas d'outils ; `backend/runtime/context_guard.py` le détecte au démarrage.

## Deux environnements Python, voulu

Hermes OS : `.venv`. Hermes Agent : `~/.hermes/hermes-agent/venv`. Confondus jusqu'à HOS-103, `hermes update` resynchronisait les
dépendances de Hermes OS en silence (huit modules de test cassés). L'interpréteur de l'agent se trouve par
`backend/core/venvs.py` (`python_de`), **en absolu** : ne jamais le remplacer par `sys.executable`.

## Routines (Hermes Agent 0.22) : un gateway par passage

Les routines d'agent s'exécutent dans un **gateway**, un seul par `HERMES_HOME` (`gateway.lock`). Le ticker
(`backend/runtime/ticker_routines.py`) en lance un par passage, sous le bail et le relais d'inférence, et **suspend le pont**. **Ne jamais
lancer `hermes cron run` ni un `cron tick` à la main** : l'exécution a lieu dans le processus appelant, hors relais et hors bail, vers le
`base_url` de la configuration personnelle de l'agent (le 2026-10-23, le prompt du briefing est parti vers openrouter.ai). Tester une
routine : `POST /bridge/agent/routines/{id}/lancer`. Détail : `docs/INTEGRATIONS.md`, retour arrière : `docs/EXPLOITATION.md`.

`cli.py --query` se rattache à un gateway `--idle-exit` existant, avec **l'environnement de celui-ci**. Une sonde agentique qui échoue sur
`hook exited 1` ou `/workspace` : `ps` d'abord (le 2026-11-04, un gateway périmé a produit un faux 0/3).

## Jarvis : Whisper écoute, Bonsai pense, l'agent travaille

Trois modèles chargés ensemble, sans bascule : Ternary Bonsai 2.5 27B sur son port (8092, 2 slots, pool 65536 ; Saluki avant le 2026-11-27),
LFM3-1.7B (8090, 1 slot, 64k, `-ub 32`, le travail), Omni Q4 (8091, texte sur le processeur, seule sa tour de vision sur la carte, l'œil et le
repli). Pic 13,6 Gio repos compris. Omni seul aiguillait 33 phrases sur 59, Bonsai 58/59. Pas de boucle d'outils là-dedans :
le travail part vers Hermes Agent par le Contrôleur, sans « oui » s'il ne fait que lire. Aucune décision sur un mot-clé (« je cherche une
idée de cadeau » lançait une mission). Pièges payés sur le vrai chemin, tous invisibles dans les tests :

- En KV unifié, llama-server **vide les slots au repos** sauf `--no-cache-idle-slots` (14 s par tour, sans message). Un tenant qui reste
  chargé se compte deux fois sans `ResourceManager.constater`.
- **Sortir des poids de la carte accélère ce qui reste dessus** (Omni sur le processeur : Saluki passe de 17 à 28 tok/s). **Des lots courts
  (`-ub 32`) sur l'agent rendent la carte à la parole** (première phrase sous charge 3,7 → 1,7 s).
- Tout ce qui finit le dernier message échappe au cache : le stable va dans l'historique, écrit comme une note, pas comme une demande (le
  modèle imite : « Salut » → « C'était quoi le résultat de ma recherche ? »).
- **Une lenteur de la voix peut venir d'ailleurs** : Whisper est passé de 0,4 à 1,8 s derrière le serveur d'embedding. Regarder `top`
  avant de régler un modèle (`ceder_a_la_voix` suspend l'indexation de fond).
- **Un verdict jeté ne se voit pas** : le vérificateur rendait un tableau, l'extracteur attendait des puces, « aucun constat ». Lire la sortie
  brute dans `~/.hermes/state.db` avant de conclure qu'un rôle n'a rien fait.
- Annuler une tâche envoie deux annulations et une session peut encore s'ouvrir une minute après : `shield` d'un seul bloc et
  `SessionsDeMission.condamner`. Un statut `annulee` ne prouve rien : `ps` sur `lanceur_agent`.

La voix est Pocket TTS partout (`backend/voice/parole.py`, choisie à l'écoute le 2026-12-28, Piper et Supertonic retirés) :
une voix se juge à l'oreille. Coquille Android :
seul le `WebView` de Jarvis porte le pont `HermesAndroid`, jamais celui des pages ni du mode complet, et pas d'`iframe` (un cadre hérite du pont).

## La roadmap est un document, pas une mémoire de session

Avant tout travail de roadmap : lire `ROADMAP.md` ; rester dans le périmètre du chantier et de son critère de fin ; mettre à jour
`ROADMAP.md` **et** le CHANGELOG en fin de passe. Une ligne ne passe pas « fait » parce qu'un rapport l'affirme : l'échelle de preuve est en
tête de `ROADMAP.md` (les défauts les plus coûteux vivaient entre « le code existe » et « quelque chose l'appelle »).

## Commandes

```bash
systemd-run --user --scope -q -p MemoryHigh=8G .venv/bin/python -m pytest -q   # ~13 min, doit être vert
cd frontend && npx tsc --noEmit                       # typecheck
cd frontend && npx eslint src --quiet                 # la CI construit avec, le service local avec --no-lint
```

**Sans argument de chemin** : `pytest.ini` déclare `testpaths = backend/tests tests`, un chemin en argument l'**écrase**
(`test_commandes_documentees.py` lit les blocs `bash` ci-dessus). **Sous plafond mémoire** : la suite monte à 12 Gio ; non plafonnée, elle a
poussé 12 Gio des *autres* programmes dans le zram (2026-11-13, Gyro refusé). Idem pour toute tâche lourde lancée à la main.

Le backend ne se lance jamais par `preview_start` ni à la main : c'est le service `systemd --user`
(`systemctl --user restart hermes-os-backend.service`), et **importer `backend.main` marque les campagnes vivantes interrompues**. Le cockpit
se voit par `preview_start`, jamais par un `npm run dev` détaché : **checkout principal** `{name: "cockpit-production"}` (3000, jamais
`next dev` ici : Next 15 écrit dans le `frontend/.next` que sert `next start`) ; **worktree** `{name: "hermes-cockpit"}`
(`.claude/preview-worktree.sh`, port 3010 ; `npm run dev -- --port 3010` passait deux ports et `preview_start` attendait sans fin).

**Jamais `pkill -f` ni `pgrep -f` dans une commande shell composée** : le motif figure dans la ligne de commande du shell, qui se tue
(sortie 144) ou se trouve lui-même et boucle. Cibler un PID relevé à part.

## Conventions

- Le CHANGELOG raconte le **pourquoi** et les mesures, pas la liste des fichiers ; une entrée corrigée par une mesure ultérieure est amendée
  explicitement, jamais réécrite en silence. Les commentaires disent la raison d'être ; les tests nomment l'incident qu'ils empêchent.
- Ne jamais commiter sans que la suite complète soit verte. **Seule exception** : un test qui affirme un contrat architectural qu'on vient de
  remplacer est **périmé** (conditions cumulatives : chaque test toléré est **nommé dans le message de commit** avec l'ancien et le nouveau
  contrat ; son échec est une **assertion** mesurée, le même test passe au commit précédent ; **aucun autre rouge**, aucune désélection,
  assertion affaiblie, suppression, `skip` ou `xfail` ; une passe dédiée, annoncée, les réécrit ensuite). Sinon la suite rouge reste interdite.

## Agent skills et graphe

Les skills de Matt Pocock (plugin global) remplacent les anciens skills projet de revue, débogage, TDD, planification et refactoring.
Issue tracker, labels, domaine : `docs/agents/`.

Graphe du dépôt dans `graphify-out/` (local, par arbre syntaxique ; les hooks git le reconstruisent). Pour une question sur le code,
`graphify query "<question>"` **avant** le premier grep ou la première lecture (et dans tout prompt de sous-agent qui explore le code) ;
`graphify path`, `explain`, `section` ; un nom ambigu sort en code 3 avec les candidats. Après une modification hors commit : `graphify
update .`. Le graphe ne remplace pas la lecture : un artefact se vérifie toujours sur le disque.
