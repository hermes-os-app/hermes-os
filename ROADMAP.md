# Roadmap de Hermes OS

Le seul document de roadmap. Ce qui est fait, et pourquoi, se lit au `CHANGELOG.md`. Mis à jour le 2026-12-30.

**Échelle de preuve.** Une capacité ne devient « faite » que sur preuve, et aucun niveau ne s'infère d'un autre :
1. `PRESENT`, `IMPORTED`, `CALLED` : le code existe, quelque chose l'importe, quelque chose l'appelle.
2. `REAL PATH`, `BEHAVIOR CORRECT` : un chemin de production y passe, il fait ce qu'il annonce.
3. `PERSISTENT`, `RESTART-SAFE` : son effet survit au processus, puis à un redémarrage.
4. `ACTUALLY USED`, `TESTED` : le produit s'en sert, un test le couvre.
5. `DEMONSTRATED` : une mesure le prouve, mutation à l'appui. « Simulé » veut dire testé sur des sorties enregistrées, jamais sur la machine visée.

Les défauts les plus coûteux vivaient entre « le code existe » et « quelque chose l'appelle ».

## 1. Fait

Une ligne par domaine, avec ce qui le prouve.

| Domaine | État | Preuve |
|---|---|---|
| Hermes Agent est le cerveau des missions | en service | `backend/tests/test_hermes_agent_is_the_brain.py` |
| Contrat, vérification sur disque, registre des runs | en service | `test_mission_verification.py`, `backend/mission/verification.py` |
| Bail d'exécution unique et admission par la VRAM mesurée | en service | `test_execution_lease.py`, `test_concurrence_capacite.py`, `test_admission_des_ressources.py` |
| Sécurité : Aegis, jeton d'API, pare-feu de données, fichiers sensibles, terminal isolé, dossiers en lecture seule | en service | `test_aegis.py`, `test_jeton_api.py`, `test_pare_feu_donnees.py`, `tests/security/` |
| Routage des modèles, qualification, sonde agentique, routage local ou cloud | en service | `test_routage_canonique.py`, `test_routage_hybride.py`, `backend/benchmark_suite/qualif/` |
| Banc de l'Arsenal : niveaux, duels, file de nuit | livré le 2026-12-24, étalonnage au §2 | `test_banc_echelle.py`, `docs/MODELES.md` |
| Arsenal en nuée : quatre onglets, un seul juge, bancs de nuit en un bouton, historique des rôles | livré le 2026-12-28 | `test_banc_echelle.py`, `test_personnalisation_usage_reel.py`, `nuee-logique.test.ts` |
| Foyer et Quotidien en nuée : la journée en courant de points, la semaine en sept anneaux, « À traiter » réuni | livré le 2026-12-28 | `journee.test.ts`, `foyer-view.test.tsx`, `quotidien-view.test.tsx`, `test_bilan.py` |
| Quotidien en quatre onglets : quatre repas par jour, vrais prix et photos, placard, cuisine pas à pas, mails triés à l'écran, tout modifiable au chat et par Hermes | livré le 2026-12-30 | `test_quotidien.py`, `test_jarvis_quotidien.py`, `quotidien-view.test.tsx`, `semaine-logique.test.ts` |
| Réglages de chaque modèle selon sa fiche, dans toutes les fonctions : échantillonnage avec et sans réflexion, effort et limite par modèle | livré le 2026-12-28 | `test_reglages_modele.py`, contrôle réel de six modèles (`docs/MODELES.md`) |
| Arrêt propre du serveur, carte recomptée après un changement de modèle, Pocket TTS seule voix, interface en anglais relue écran par écran, Hermes Agent 1.1.2 | livré le 2026-12-29 | `test_omarchy_app_lifecycle.py`, `test_execution_lease.py`, `langue.test.ts`, `test_traduction_des_actions.py`, relevé automatique du français restant |
| Mémoire unifiée, mémoire durable et export vers Obsidian | en service | `test_memoire_*.py`, `test_knowledge_*.py` |
| Skills : signature, gouvernance, corrélation avec les runs | en service | `test_skills_agent.py`, `test_gouvernance_skills.py` |
| Software Factory v2 à v3 (dix rôles) | en service, sa v4 est ouverte (§2) | `test_factory_v2.py`, `test_factory_v3.py` |
| Cockpit « Braise » en sept lieux, barres en terminal (2026-12-25), chat en essaim et Nuée reliée aux baux (2026-12-26) ; toutes les routes ont un appelant | en service | `test_pas_de_backend_orphelin.py`, vitest |
| Mises à jour de Hermes OS, Hermes Agent, llama.cpp, Strata | en service (celle de Hermes OS par le centre non démontrée) | `test_mise_a_jour.py`, `test_maj_strata.py` |
| Hermes (voix, « Jarvis » jusqu'au 2026-12-31), téléphone, porte mobile, application Android 1.6 | en service ; carnet compris par le sens depuis le 2026-12-25 ; essais réels incomplets (§2) | `test_jarvis_*.py`, `test_mobile_*.py` |
| Studio en nuée : accueil des films, établi (contenu, image, réglages toujours à droite, bande des plans), montage et publication (Krea 2, H3, ReCaVSR, Drama 3, décortiqueur) | livré le 2026-12-28, établi le 2026-12-30 | `test_studio_*.py`, `studio-canevas.test.tsx`, `film-logique.test.ts` |
| Modèles : Mistral, Muse, Swift-Heretic (512k, et 262k léger), Bonsai 2.5, LFM3, WeVisOne | mesurés et servis | `docs/MODELES.md`, `experiments/` |
| 52 des 60 propositions du 2026-12-26 : quotidien relié, historique et annulation, autorisations par action, Short en neuf étapes, mode Simple, valise | écrites et testées, essais réels au §2 | `CHANGELOG.md`, entrées du 2026-12-26 |
| Audit du 2026-12-23, première livraison (chat de type Claude Code, Foyer unique, Quotidien, automatismes, surveillance) | livrée | `CHANGELOG.md`, entrées du 2026-12-23 |
| Audit du 2026-12-23, deuxième livraison (essai d'un modèle candidat, mise en ligne d'un site, compétences tirées des réussites, planning de la carte, stockage, sauvegardes) | livrée | `test_candidats.py`, `test_mise_en_ligne.py`, `test_skills_depuis_travail.py`, `test_planning_carte.py`, `test_stockage.py`, `test_sauvegardes.py` |
| Hermes OS démarre sur un Linux sans Omarchy | prouvé le 2026-12-23 | `test_demarre_sans_omarchy.py` |
| Chat qui agit dans tout Hermes OS et dans les applications, autorisations permanentes, amélioration de soi sur une copie | livré le 2026-12-24, essais réels au §2 | `test_autorisations_permanentes.py`, `test_cockpit_depuis_le_chat.py`, `test_applications_du_chat.py`, `test_amelioration_de_soi.py` |
| Studio assisté : méthode avant un rendu, contrôle des défauts, comparaison de deux essais, publication | prouvé le 2026-12-24 | joué sur Bleach bankai et Prométhée ; méthode et texte de publication par l'API, le reste à l'écran |

## 2. En cours et reste à faire

Chaque ligne a un critère de fin que quelqu'un d'autre peut vérifier.

| Chantier | Critère de fin |
|---|---|
| **Lot 4 : installation ailleurs** : code écrit et testé le 2026-12-31 ; Windows à carte AMD joué le 2027-01-01 (RX 6800, PC déjà utilisé, première mission réussie) ; reste un Linux neuf | une première mission réussie sans terminal |
| **Lot 5 : preuves et confort** : code écrit et testé le 2026-12-31 ; restent les sept parcours qui prennent la carte (`scripts/validation/parcours_reels.py`) | les onze parcours joués, aucun « le contrôle dit non » |
| **Essais réels sur le téléphone** (4G sans Tailscale confirmée le 2026-12-27 ; restent micro réel, notification écran verrouillé, tuile, casque et voiture de la 1.5) | cinq essais joués avec le téléphone, un par écran, résultat écrit au CHANGELOG |
| **Relier un téléphone sans compte** (iroh) : code écrit et testé sur téléphone simulé le 2026-12-31 | relié par QR sur un vrai téléphone, une conversation vocale en 4G avec coupure du Wi-Fi, une journée de batterie |
| **Propositions du 2026-12-26, essais réels** (agenda, boîte et Home Assistant à relier par l'opérateur ; widget ; anglais relu) | chacun joué une fois en service, résultat écrit au CHANGELOG |
| **Factory v4** (parcours court, neuf rôles, porte qualité bloquante) | 15 missions réussies, juge caché complet, sur deux bancs de suite |
| **Parcours court ou complet** (décidé le 2026-12-31 : les deux restent, le court par défaut ; mêmes notes sur neuf essais, 40 % de temps en moins) | les trois essais restants du second passage et un agent seul, au signal de l'opérateur |
| **Tests lents** (convertis : faux modèle, ou vraie réservation de carte) | passage complet vert le 2026-12-24 (36 sur 36) ; reste le passage hebdomadaire à activer dans la Garde, choix de l'opérateur |
| **Banc de l'Arsenal étalonné** | tous les modèles qui conversent notés ; 30 points au moins entre LFM3 1,7 Md et le meilleur ; même ordre avec deux graines ; toute épreuve ratée par tous relue |
| **Fluidité** : fait pour les interrogations (Dialogue 5,8 → 1,0 par seconde), les vignettes, les audios du briefing (997 → 45 Mo) et la sauvegarde chiffrée | un second disque choisi dans la Garde et une première copie vérifiée |
| **Chat : preuves d'usage** (relecture, amélioration de soi) | une journée d'usage relue dans `~/.hermes/state.db` avec moins de 10 % de l'attente en relecture ; une amélioration réelle installée puis retirée |
| **Gros fichiers** (écran de Dialogue : 2 261 lignes ; le chat et l'exécuteur des missions découpés le 2026-12-28) | découpés au fil des autres travaux, jamais en chantier séparé |

**Écarté, avec la raison.** Banc τ² complet et Terminal-Bench (ils mesurent sans rien changer pour l'opérateur) ; système de plugins
(MCP le remplit) ; conseil d'agents et orchestration avancée (la Factory couvre le besoin, aucun usage constaté) ; preuve
d'attribution de l'ordonnanceur ; runtime Claude Code dans Hermes (Claude Code s'utilise directement) ; tour cloud accordé et plafond
de dépense (budget de 0 €) ; cœur en Rust ; SaaS multi-clients.

