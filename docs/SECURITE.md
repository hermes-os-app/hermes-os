# Sécurité

Hermes OS tourne sur la machine de l'opérateur, avec ses droits. Ce document dit ce qui est réellement appliqué, ce qui ne l'est
pas, et où lire le code. Le principe de départ est celui de `CLAUDE.md` : un contrôle n'existe que si quelque chose l'appelle sur
le chemin d'une mission.

## 1. La frontière réelle

- **Aucun bac à sable ne confine l'agent à lui seul.** Hermes Agent s'exécute avec les droits de l'utilisateur. La frontière est
  l'interdiction des toolsets d'exécution dans son profil ACP, doublée d'un crochet qui échoue fermé
  (`backend/ral/adapters/lanceur_agent.py`, `config/hooks/`).
- **Son terminal est un conteneur Docker sans privilèges** (décision du 2026-10-01), défini une fois dans
  `config/hermes-agent-managed/config.yaml` et exigé par trois gardes (`lanceur_agent.verifier_profil_execution_gouvernee`,
  `acp_tool_guard`, `terminal_isole`). Il sert tous les chemins : assistant, missions, autonome, Factory, routines.
- **Aegis** (`backend/security/aegis_engine.py`) est l'autorité de politique : les catégories d'actions et leur niveau
  d'autonomie minimal sont dans `config/security.yaml`. `mandatory_validation` reste obligatoire à tous les niveaux : le niveau
  le plus permissif n'auto-autorise ni une suppression de fichier ni une migration de données.
- Le pipeline `SecurityEngine` / `IsolationManager` (HOS-057) décrit des profils sans confiner de processus et n'est pas une
  barrière sur le chemin d'une mission ; seul `AgentTrustEngine` est alimenté par les missions.

## 2. Niveau d'autonomie

`config/security.yaml` livre `autonomy_level: medium`. L'opérateur peut le changer à chaud sans éditer le YAML
(`backend/security/autonomy.py`, dérogation lisible sans la base : `/security/autonomy`). **En service, Aegis tourne en `full`
par dérogation, sans échéance** : décision du 2026-12-23, `full` est gardé pour ses projets, avec une date de fin affichée et
renouvelable en un geste (état dans `ROADMAP.md`). Lire `/security/autonomy` avant de supposer le niveau.

## 3. Contrôles appliqués

| Contrôle | Ce qu'il fait | Où |
|---|---|---|
| Jeton d'API | tout le backend répond 401 sans jeton, sauf `GET /api/v1/health` ; le cockpit vérifie `Host`, `Origin`, `Sec-Fetch-Site` et injecte le jeton | `backend/security/jeton_api.py`, `frontend/src/middleware.ts` |
| Environnement minimal | l'agent ne reçoit qu'une liste blanche de variables (`HERMES_AGENT_ENV_ALLOWLIST` pour en ajouter) ; groupe de processus tué en entier | `backend/security/sous_processus.py` |
| Frontières de données | audit statique de toute sortie réseau ; la requête de recherche web passe le pare-feu | `backend/security/frontieres_donnees.py`, `config/sortie_reseau.yaml` |
| Signature des skills | Ed25519, niveaux de confiance | `backend/security/signing.py`, `backend/skills/security.py` |
| Fichiers sensibles | clés SSH, `.env`, trousseaux : validation humaine (Aegis) et refus par le crochet de l'agent | `config/hooks/fichiers_sensibles.py`, `config/hooks/garde_workspace.py` |
| Limitation de débit | MCP par outil, par session et globale ; OpenRouter | `backend/security/rate_limiter.py` |
| Masquage | secrets masqués là où le cockpit affiche une sortie d'outil | `backend/core/audit_log.py` (`redact`) |
| Étiquettes de sensibilité | une session MCP qui a lu une donnée sensible voit ses sorties vers l'extérieur retenues ; l'agent ne peut plus valider ses propres demandes (`approvals_decide` refuse toujours) | `backend/security/etiquettes.py`, `backend/mcp_server/server.py` |
| Détection d'injection | un signal (`security.injection.suspected`), pas un blocage | `backend/security/injection_scanner.py` |
| Pare-feu cloud | tout envoi vers un modèle en ligne exige l'accord Aegis `envoi_cloud` à chaque fois | `backend/security/pare_feu.py` |
| Accès aux dossiers | le coffre Obsidian et le code de Hermes OS s'ouvrent à l'agent du chat en **lecture seule**, au même chemin que sur la machine ; clés et dossiers cachés recouverts ; jamais pour un modèle en ligne (décision du 2026-12-23) | `backend/security/dossiers_lecture.py` |

## 4. Le terminal isolé : réseau filtré et projets de confiance

Décidé le 2026-10-21 et mené le jour même. Le conteneur n'avait ni Internet, ni cache, et laissait des conteneurs orphelins
(jusqu'à 8 Go de RAM chacun). Résultat, avec sa preuve :

- **Conteneurs orphelins** : retirés à la fermeture de session, ramasse-miettes par l'étiquette `hermes-agent=1` et l'image
  `hermes-os/` (`backend/runtime/terminaux_docker.py`, jamais `pkill -f`). Un conteneur sans maître vit au plus 2 h
  (`PLAFOND_SANS_MAITRE_S`) ; la garde cherche aussi le gateway des routines.
- **Réseau filtré par un proxy de sortie** : liste blanche, journal, domaines ajoutables depuis l'interface (Sécurité, Sortie
  réseau). pip, npm et git HTTPS passent par le proxy ; un domaine absent est refusé et journalisé ; sans proxy, repli sans réseau.
  Un domaine autorisé reste un canal d'exfiltration possible : la liste reste courte et l'ajout est un acte de l'opérateur.
- **Caches persistants** : la deuxième session ne réinterroge que l'index de `pypi.org`.
- **Projet de confiance** : un projet marqué par l'opérateur (réglage plus confirmation tapée) tourne en terminal local sous
  Aegis ; chaque commande passe par `/security/gate` et attend un humain. Jamais pour une routine, jamais par défaut.
- **Non fait** : ports de développement publiés (impossibles sur un réseau `--internal`, mesuré : un serveur de dev relève du
  mode « de confiance ») ; chemin identique à celui de l'hôte pour le workspace.
- **Surveillance** : état du démon Docker et RAM réellement utilisée par terminal vivant.

## 5. Deux décisions de conception (cahier du 2026-09)

Gardées par `backend/tests/test_decisions_hos_215_218.py`, qui lit ce texte et vérifie dans le code qu'aucun contrôle d'accès ne se fonde
sur `user_id`.

**Le pare-feu de données refuse par défaut : sur un cas ambigu, le cloud est refusé.** Classer trop haut un contenu anodin rend le cloud
indisponible (visible, réversible, une gêne) ; classer trop bas un secret l'envoie chez un tiers pour toujours, sans que personne le
sache. Un classement qui hésite penche donc du côté visible, et le prix est payé en confort, pas en sécurité. Trois garde-fous le rendent
supportable :

1. **Le refus est nommé** : jamais « indisponible », toujours ce qui a déclenché la classification.
2. **L'utilisateur peut passer outre une fois, explicitement** : le contournement est une décision tracée dans le registre des runs, pas
   un réglage qu'on met à « permissif » et qu'on oublie.
3. **Un contournement enseigne** : un motif écarté à la main trois fois devient une proposition de règle, soumise, jamais appliquée d'office.

La liste des motifs de classification se construit sur des cas réels, pas d'avance.

**La structure se pose maintenant, sans authentification.** Les identifiants `user_id`, `project_id` et workspace entrent dans le modèle de
données dès le registre des runs (trois colonnes aujourd'hui, une migration sur données réelles demain). L'authentification d'une
personne, non : Hermes OS écoute sur `127.0.0.1`, sur un poste personnel, et une authentification apporterait une surface (jetons,
sessions, mots de passe) sans protéger contre rien de réel. `user_id` vaut `"local"` par défaut. **Ligne à ne pas franchir** : `user_id`
est un champ de traçabilité, jamais une identité vérifiée ; aucun contrôle d'accès ne s'y fonde.

## 6. Ce qui reste ouvert

Les écarts de sécurité ouverts sont suivis dans `ROADMAP.md`. Une revue se déclenche dès qu'on touche à : secrets, authentification, validation des entrées, chemins de fichiers, hooks, bac à sable,
réseau.
