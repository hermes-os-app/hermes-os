# Architecture de Hermes OS

Ce document dit comment l'application assemblée fonctionne aujourd'hui. Il remplace les anciens documents d'architecture par
sous-système (`docs/architecture/`, supprimés : leur contenu utile est ici, l'historique est dans git). Ce qui a coûté du débogage
est dans `CLAUDE.md` ; ce qui reste à faire, dans `ROADMAP.md`.

## 1. La règle qui prime

**Hermes Agent (NousResearch, `~/.hermes/hermes-agent`) est le cerveau des missions. Hermes OS est son système d'exploitation** :
runtime, workspace, modèles, sécurité, persistance, observabilité, interface. Il ne raisonne pas à la place de l'agent, ne choisit
pas ses outils et n'exécute aucune seconde boucle agentique sur le chemin d'une mission. Garde-fou :
`backend/tests/test_hermes_agent_is_the_brain.py`.

Hermes OS est un système d'exploitation pour agents, pas un assistant : il gère les modèles (inférence locale par llama.cpp et
Strata, cloud seulement en repli explicite et par l'agent), les agents, une mémoire portée et requêtable, l'exécution de tâches en
graphe avec reprise, et un bus d'événements qui relie tout. Local d'abord : le matériel de référence est une RX 6800 (16 Go),
un i5-13500, 32 Go de RAM.

## 2. Le chemin d'une mission

```mermaid
graph LR
    UI[Cockpit Next.js] -->|proxy + jeton| API["/api/v1/missions"]
    API --> PL[MissionPlanner<br/>décomposition en graphe]
    PL --> GE[GraphExecutor<br/>capacité = ResourceManager]
    GE --> TE[RealTaskExecutor]
    TE --> HA[Hermes Agent<br/>harnais ACP]
    HA -->|MCP + jeton| MCP["/mcp<br/>outils gardés par Aegis"]
    HA --> LS[llama-server :8090<br/>sous bail d'exécution]
    GE --> VF[verification.py<br/>workspace avant/après]
```

1. **Planification** : `backend/mission/planner/mission_planner.py` décompose la demande en graphe de tâches (acyclique, vérifié).
2. **Exécution** : `backend/mission/graph_executor.py` demande à `ResourceManager.places_disponibles` combien de tâches tiennent et
   respecte la réponse ; `backend/execution/task_executor.py` (`RealTaskExecutor`) confie la tâche à Hermes Agent.
3. **Agent** : session ACP tenue ouverte (`backend/ral/adapters/hermes_agent_acp.py`), outils de Hermes OS par MCP (`/mcp`),
   modèle servi par `llama-server` ou Strata, toujours sous bail.
4. **Vérification** : `backend/mission/verification.py` compare le workspace avant et après et émet `mission.unverified` si rien n'a
   changé. `success = true` et `exit 0` ne prouvent rien : un artefact se vérifie sur le disque.

L'application est assemblée par `backend/core/bootstrap/` (`service_registry.py`, `router_registry.py`, `event_wiring.py`).
La fondation d'origine (HOS-000 à HOS-028 : `backend/ral/`, `backend/agent/`, `MissionControlService`, `RuntimeRouter`,
`MultiAgentSupervisor`, `HermesAgentAdapter`) existe encore dans le dépôt mais n'est pas sur le chemin d'une mission : l'application
assemblée ne l'instancie pas.

## 3. Ressources : une seule vérité de capacité

- **Quatre grandeurs, quatre noms** : la *capacité* (la carte), le *besoin déclaré* (`config/models.yaml` : `vram_gb` d'un rôle à son
  `num_ctx`, `vram_gb_max` pire cas du tag), la *réservation* (promesse d'un run) et l'*occupation observée* (mesure).
- `ResourceManager.places_disponibles` (`backend/runtime/resources/resource_manager.py`) répond à « combien de tâches tiennent ». Le
  portillon n'autorise rien : seule la réservation donne un droit sur la VRAM.
- **Occupation réelle** : `backend/runtime/resources/vram_physique.py`. Une source qui sous-estime ne sert jamais de repli
  d'admission : sans mesure, on refuse. L'admission va jusqu'à la carte entière (15,98 Gio, bureau compris) depuis le 2026-12-27 et
  ne refuse que ce qui déborderait sur la RAM.
- **Aucune inférence sans bail** : `LlamaServerManager.ensure` sur un autre profil arrête celui qui tourne. Tout appel à `ensure`,
  `stop` ou `unload_model` passe par `backend/runtime/execution_lease.py`.
- **Contexte** : l'endpoint `/v1` qu'utilise Hermes Agent ne transporte pas `num_ctx`. Sous ~64k servis, les schémas d'outils sont
  tronqués et l'agent répond qu'il n'a pas d'outils ; `backend/runtime/context_guard.py` le détecte au démarrage. Le contexte vient de
  ce que chaque modèle sert (Modelfile, ou fenêtre du lanceur), jamais d'une constante globale.
- Les choix de modèles et leurs mesures : `docs/MODELES.md`.

## 4. Les sous-systèmes

| Dossier | Rôle |
|---|---|
| `backend/mission/` | planification, exécution en graphe, vérification sur disque, programmes par jalons |
| `backend/execution/` | exécuteur de tâches et de missions, ordonnanceur, état d'exécution |
| `backend/runs/` | registre des runs, préparation de la demande, pièces jointes |
| `backend/ral/` | adaptateurs vers Hermes Agent (ACP, CLI), cloud par l'agent, arbitrage |
| `backend/runtime/` | serveurs de modèles, bail d'exécution, ressources, ticker des routines, veille des services |
| `backend/model_intelligence/`, `backend/benchmark_suite/` | sonde agentique, qualification des modèles, bancs |
| `backend/conversation/` | tours de conversation, mesures, compaction, espaces projet, commandes, mentions |
| `backend/factory/` | la Software Factory (voir plus bas) |
| `backend/memory/`, `backend/knowledge/` | mémoire unifiée par portées, mémoire durable et export vers Obsidian |
| `backend/security/` | Aegis, jeton, pare-feu, étiquettes, signature des skills (voir `docs/SECURITE.md`) |
| `backend/skills/`, `backend/tools/`, `backend/mcp_server/` | skills et leur gouvernance, outils, serveur MCP exposé à l'agent |
| `backend/studio/` | le Studio (voir `docs/STUDIO.md`) |
| `backend/jarvis/`, `backend/voice/`, `backend/mobile/` | voix, assistant mobile, porte du téléphone (voir `docs/INTEGRATIONS.md`) |
| `backend/maj/` | mises à jour (voir `docs/EXPLOITATION.md`) |
| `backend/quotidien/`, `backend/automatismes/`, `backend/bilan/` | page Quotidien, automatismes, bilan de la semaine |
| `backend/progres/` | ce que Hermes OS apprend de lui-même : carnet des échecs, mécanismes muets, automatisations proposées, amélioration de nuit (ses gestes passent par `learning`, `amelioration`, `automatismes` et `routines_agent`) |
| `backend/applications/` | Blender, LibreOffice et Kdenlive sans fenêtre et confinés, ouverture d'une application, navigateur de l'assistant |
| `backend/amelioration/` | Hermes OS modifié sur une copie, essayé, installé au clic, retour arrière automatique |
| `backend/core/` | configuration, bootstrap, événements, état de l'utilisateur hors du dépôt (`etat.py`), son prénom dans les consignes (`proprietaire.py`) |
| `frontend/` | le cockpit Next.js, sept lieux (Foyer, Dialogue, Atelier, Arsenal, Mémoire, Studio, Garde) |
| `mobile/`, `android/` | client téléphone (PWA) et coquille Android |
| `installer/`, `packaging/` | installeur Python, intégration Omarchy, script Windows |

Les routes sont sous `/api/v1/`, toutes exigent le jeton sauf `GET /api/v1/health`. Chaque route a un appelant dans `frontend/src`
ou `mobile/js` : `backend/tests/test_pas_de_backend_orphelin.py`. Les flux vivants sont `/api/v1/ws` et
`/api/v1/runtime/events/ws`.

## 5. Événements

Un bus d'événements central relie les sous-systèmes. Tout événement publié est déclaré par un dict `<DOMAINE>_EVENTS` enregistré
dans `backend/core/bootstrap/event_wiring.py` **et** listé dans `backend/core/event_topics.py` (garde :
`backend/tests/test_topics_publies_sont_autorises.py`). `event_topics.py` est le catalogue de référence ; il n'y a pas d'autre liste.
L'`event_store` ne contient aucune inférence : lire le registre des runs et l'audit.

## 6. La conversation

Référence de ce que le chantier du 2026-10-14 a mis en place (le pourquoi est au CHANGELOG).

- **Un tour** (`backend/conversation/tours.py`) : `POST /conversation/stream` démarre un tour porté par une tâche du backend ; la
  réponse HTTP n'en est que le premier abonné. Statuts : `en_cours`, `termine`, `erreur`, `annule`, `interrompu` (posé au démarrage
  si le processus a disparu). Événements numérotés (`seq`), reprise par `GET /conversation/{sid}/tours/{tid}/flux?depuis=N`. Une
  déconnexion n'annule jamais ; annuler se fait par `/cancel` ou `/tours/{id}/annuler`. Un seul tour actif par conversation (un
  second envoi rend 409).
- **Mesures** (`metriques_tour.py`) : chaque valeur dit sa nature (`mesuree`, `estimee`, `indisponible`) et sa source. Le TTFT part de
  la prise en charge ; le débit de génération est le temps de génération pure ; le contexte est celui d'un seul appel, jamais une somme.
- **Espaces projet** : `kind` `code` (dossier de travail) ou `documentaire` ; instructions et documents bornés, injection limitée à
  6 000 caractères. La liaison d'un projet n'est pas une permission de fichier.
- **Agir dans Hermes OS** : deux outils MCP, `cockpit_actions` et `cockpit_do` (`backend/mcp_server/cockpit.py`), sur un catalogue fermé
  d'actions qui appellent les routes du cockpit. Risque `accord` : l'outil attend l'opérateur, le tour retrouve la demande et montre la
  carte (`accords_omarchy.py`). Les rôles de la Factory n'ont pas ces outils.
- **Ce que l'assistant peut faire sans demander** : mode de la conversation (`security/modes_accord.py`), règles de l'opérateur
  (`security/regles_permanentes.py`), dossiers ouverts en écriture (`security/dossiers_lecture.py`). Hors du projet, une écriture se demande
  et laisse une copie (`security/ecritures_hors_projet.py`) ; le système, les clés et le code de Hermes OS restent fermés.
- **Corriger un tour en cours** : `POST /conversation/{sid}/orienter` envoie `/steer` à l'agent, sans l'interrompre.
- **Compaction** : Hermes Agent compacte de lui-même à son seuil (75 % sous 512k de fenêtre) ; la jauge alerte 5 points avant ;
  `/compact` tapé est traduit en `/compress`. Sur le chemin direct, une fenêtre de 20 messages et un résumé de fond par `resume_fond`.
- **Préparer une demande** : « Structurer la demande » propose une réécriture montrée et modifiable, appliquée seulement sur clic
  (`POST /api/v1/executions/preparer`, `backend/runs/preparation_demande.py`). Déterministe, sans modèle : la carte est souvent occupée
  et un modèle pourrait déplacer le sens.
- **Avant une mission** : `GET /system/diagnostic-mission?projet=` (lecture seule : harnais, terminal isolé, projet, disque, VRAM).
- **Routage local ou cloud** : politique `local_uniquement`, `local_d_abord` (défaut), `hybride`, `cloud_d_abord` avec repli local
  (`config/routage_hybride.yaml`, `docs/MODELES.md`). Le cloud passe toujours par Hermes Agent, avec l'accord Aegis `envoi_cloud`.

## 7. Mémoire

- **Mémoire unifiée** (`backend/memory/`) : sept portées (`SESSION`, `MISSION`, `AGENT`, `PROJECT`, `USER`, `GLOBAL`, `EXPERIENCE`),
  recherche par mode, souvenirs du chat (par LFM3-1.7B sous `resume_fond`), quarantaine des documents indexés.
- **Mémoire durable** (`backend/knowledge/`) : activité réelle, capture durable, export dans Obsidian, indexation, recherche avec
  provenance, réutilisation par l'agent. Deux coffres, un seul écrit : le coffre de Hermes OS (`~/Documents/Hermes OS`,
  `HERMES_KNOWLEDGE_VAULT`) en écriture contrôlée, le coffre personnel en **lecture seule, toujours** (c'est le type qui le garantit).
  Les deux sont indexés quand la machine est au repos. Une note personnelle marquée `confidentialite:` n'atteint aucun agent ; les
  autres, jamais un modèle en ligne, et l'outil MCP n'en rend que l'adresse : le texte se lit derrière Aegis.
  Le coffre n'est jamais une source de vérité opérationnelle : les bases restent les sources, le coffre en est une projection
  reconstructible. L'export ne recopie pas les événements (une note par session, mission, projet ou jour), passe par `audit_log.redact`
  et n'écrase jamais. Familles sans producteur (apprentissages, incidents, commits) : déclarées absentes, jamais inventées. Le
  contexte compilé est injecté, borné, dans les conversations, avec la provenance « non fiable » des documents indexés. Limite
  connue : `redact` reconnaît les secrets techniques, pas un contenu que l'opérateur a dicté.

## 8. La Software Factory

Un **travail** Factory transforme une demande en changement vérifié dans le workspace d'un projet : spécification, plan, construction,
revues indépendantes, audit des preuves, décision. Chaque intervention d'un rôle est une mission du moteur partagé, exécutée par Hermes
Agent ; la Factory n'appelle aucun modèle et n'ajoute aucune boucle d'outils.

- **Source de vérité** : la base (`factory_travail`, `factory_transition`, `factory_execution_role`, `backend/factory/store.py`), jamais
  un fichier. Transitions validées côté serveur, idempotentes ; un travail actif n'est bloqué que si son processus est prouvé mort ; un
  seul travail ouvert par dossier : deux travaux d'un même projet cohabitent seulement si chacun a sa branche.
- **États** : `RECEIVED`, `TRIAGED`, `SPECIFIED`, `PLANNED`, `BUILDING`, `VERIFYING`, `REVIEWING`, `AUDITING`, `COMPLETED`, avec
  `NEEDS_REPAIR`, `WAITING_APPROVAL`, `BLOCKED` (raison typée : une attente de ressource n'est jamais présentée comme un échec du
  modèle), `FAILED`, `CANCELLED`.
- **Rôles** (`config/factory_roles.yaml`, validé au chargement) : dix rôles de travail (`SPEC_WRITER`, `MISSION_PLANNING`,
  `TEST_DESIGNER`, `FACTORY_BUILDER`, `TARGETED_REPAIR`, `FAILURE_DIAGNOSIS`, `CODE_REVIEW`, `SECURITY_REVIEW`, `UI_REVIEW`,
  `EVIDENCE_AUDIT`) et cinq rôles `JARVIS_*` qui servent la voix. Un verdict dont la première ligne n'est pas exactement
  `VERDICT: PASS` ou `VERDICT: CHANGES`, ou un `CHANGES` sans finding numéroté, est `INVALIDE` : le travail se bloque, rien n'est supposé.
  Les rôles de lecture n'ont pas les outils d'écriture et leur terminal monte le workspace en `:ro`.
- **Qualité** : `qualite == "verifiee"` exige des tests exécutés et réussis ; sans tests, la vérification est `partielle` et le travail
  demande une approbation humaine. Le filet est le point de restauration (`checkpoints`) et, sur un projet qui a déjà
  du code, la branche du travail, fusionnée au clic (par défaut depuis le 2026-12-24).
- **Travaux du chat** (`backend/conversation/travaux.py`, routes `/assistant`) : fond, objectif, répétition, surveillance, relecture. Cahier JSON
  sous la racine d'état, une horloge, un seul tour à la fois par `stream_message`, jamais quand une conversation répond ou que la carte est
  réservée. Fin annoncée par `chat.travail.fini`. À côté : `corrections.py` (relues dans l'amorce), `document_vivant.py` (écriture sur version).
- **Sous-agents du chat** (`backend/runtime/sous_agents.py`) : `delegate_task` part vers LFM3 sur le processeur (service `hermes-os-resume`, 65536
  jetons, une place) par `/relais-agent/sous-agents`, avec cinq outils de lecture. Aucun bail : la carte n'est pas touchée.
- **Questions à choix** (`backend/conversation/questions.py`) : l'agent du chat les pose par `elicitation/create` (ACP). Elles passent par le
  flux du tour, jamais par Aegis, et leur réponse n'accorde aucune action ; sans écran qui écoute, elles sont passées aussitôt.
- **Pilotage** (`backend/factory/pilotage.py`) : ce que l'opérateur décide, sans modèle. Le travail se met en `PAUSED` avant les tests et le
  code pour montrer son plan (`plan_a_valider`) ou poser une question (`questions`) ; ses choix vivent dans `changements`, sous
  `CLES_DURABLES`, que la construction ne réécrit pas. Programmations et fiches de projet sont des fichiers de l'état (`factory/*.json`).
  Un blocage `ressource` se réessaie seul (`service.attendre_la_carte`).
- **Admission** : à chaque rôle, la carte, puis la RAM d'un modèle qui y tient ses experts (`ram_gb`, marge `RESERVE_RAM_GIO`, 6 Gio par défaut) ; un modèle refusé se
  replie sur Muse, puis sur Bonsai, qui tiennent sur la carte (`backend/factory/modeles.py`).
- **Revues** : en série, groupées par modèle (en parallèle, les baux les sérialisaient et trois revues sur quatre avaient expiré).
- **Limites mesurées** : le parcours court, par défaut depuis le 2026-12-31, a été comparé au complet sur neuf essais du banc, une seule fois chacun ou presque ; la réduction de dix à
  neuf rôles, la porte qualité bloquante et le critère de fin « 15 missions réussies sur deux bancs de suite » ne sont pas atteints
  (`ROADMAP.md`).
- **Écran** : lieu Atelier ; vue 3D chargée à la demande, vue en liste sinon.

## 9. Corrélation entre un run et un skill

Mesurée impossible le 2026-10 (G-29, HOS-277), puis établie (HOS-279 et 280). La mesure, qui vaut pour ne pas la reproposer : le mode
jetable lance l'agent avec `--query --model --provider --base_url --max_turns [--toolsets] --quiet --usage-file`, sans aucun
identifiant de tâche, et `session/prompt` ne transporte que `{sessionId, prompt}` ; le `task_id` d'un événement skill est généré par
l'agent, sans rapport avec celui de Hermes OS. Le plafond de granularité d'une session est le projet (`cle_de_session` rend `projet:P1`
pour deux missions d'un même projet, délibérément), et la table `runs` porte 29 colonnes, aucune de session. Les trois raccourcis (le
plus proche dans le temps, la seule session ouverte, le dernier run démarré) produisent des associations fausses et confiantes : refusés,
et interdits par des tests.

La relation existe depuis qu'une **étiquette de tour** que Hermes OS frappe (`_meta.hermes.turnId` sur la requête ACP) est restituée par
l'agent dans chaque événement skill (`client_turn_id`). Démontrée sur deux processus et par-delà un redémarrage. Chacun garde son identité :
Hermes OS le `run_id`, l'agent le `task_id` et le `session_id`, l'étiquette est une troisième identité, opaque. Garde :
`backend/tests/test_correlation_run_skill.py`.

## 10. Décisions de conception de la fondation

Elles restent vraies pour les modules de la fondation et inspirent le reste :

| Décision | Pourquoi |
|---|---|
| Protocoles plutôt que classes de base | un runtime est tout objet qui expose le bon contrat, sans hériter d'une classe de Hermes OS |
| `RLock` partout dans les modules partagés | une méthode peut appeler une autre méthode du même objet sans interblocage |
| Un bus d'événements central, en mémoire | pas de dépendance externe pour un système mono-utilisateur ; pas de couplage par rappels directs |
| Graphe d'exécution acyclique | exprimer le parallélisme, détecter les cycles, trier topologiquement |
| Machines à états plutôt que booléens | transitions validées, toute transition invalide lève une erreur |
| Score composite et explicable pour choisir un runtime | santé, fiabilité, performance, capacité, politique, pénalité du disjoncteur |
| Tests sans réseau | chaque module se teste avec des doublures en mémoire |
| Une dépendance à Hermes Agent encapsulée dans un seul adaptateur | le reste du système n'en connaît que l'interface publique |

## 11. Deux environnements Python

Hermes OS : `.venv` (`requirements.txt`). Hermes Agent : `~/.hermes/hermes-agent/venv`. Confondus jusqu'à HOS-103, `hermes update`
resynchronisait les dépendances de Hermes OS en silence. `backend/core/venvs.py` (`python_de`) trouve l'interpréteur de l'agent ;
il n'est jamais remplacé par `sys.executable`.
