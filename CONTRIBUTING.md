# Contribuer à Hermes OS

> **In English.** The code, its comments and the guides are in French; issues and pull requests are welcome in English. Easy first
> contributions: say how it runs on your graphics card (issue template « It runs on my card »), fix a sentence of the English interface
> (`frontend/src/langues/en.json`), or translate a guide. To run the tests: `python -m venv .venv`, `.venv/bin/pip install -r requirements.txt`,
> then `.venv/bin/python -m pytest -q`. One rule matters more than the others: Hermes Agent is the brain, Hermes OS never thinks in its place.

Lire d'abord `CLAUDE.md` : il garde ce qui a coûté du temps de débogage (Hermes Agent est le cerveau des missions ; on ne croit
ni un succès ni un échec sur parole). L'architecture est dans `ARCHITECTURE.md`, ce qui reste à faire dans `ROADMAP.md`.

Le projet est sous AGPL-3.0 (`LICENSE`) : une contribution envoyée ici est publiée sous la même licence. Règles de conduite :
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Environnement

1. Python 3.11 ou plus : `.venv` et `requirements.txt` (l'environnement de Hermes Agent est à part, jamais confondu).
2. Frontend : `cd frontend && npm install`.
3. Installation complète et services : `docs/EXPLOITATION.md`.

## Conventions de code

- Python : `from __future__ import annotations`, annotations de type complètes, `Protocol` plutôt que classes abstraites,
  `dataclass(frozen=True)` pour les objets immuables, `threading.RLock` pour les modules partagés, aucune instance globale
  (injection de dépendances).
- Les commentaires expliquent la raison d'être, jamais ce que fait la ligne. Les tests nomment l'incident ou le risque qu'ils
  évitent. Les tests sont hors ligne (doublures, mémoire) ; `backend/tests/` et `tests/` tournent ensemble par `pytest.ini`.
- Tout événement publié est déclaré (`backend/core/event_topics.py`, `backend/core/bootstrap/event_wiring.py`). Toute route a un appelant
  dans `frontend/src` ou `mobile/js`. Toute sortie réseau est justifiée (`test_frontieres_donnees.py`).
- Modifications minimales : pas d'abstraction pour un seul usage, pas de code mort (un composant que plus rien n'utilise se supprime
  avec son test).
- À l'ajout d'une dépendance ou d'un modèle, noter sa licence (`config/licences.yaml`, puis `python scripts/licences.py` régénère
  `docs/LICENCES.md`) ; ComfyUI (GPL-3.0) reste un service séparé appelé en HTTP, jamais embarqué.
- Un seul document par type : roadmap (`ROADMAP.md`), architecture (`ARCHITECTURE.md`), historique (`CHANGELOG.md`). Un fait périmé
  disparaît, un fait encore vrai est écrit une seule fois, avec sa mesure et sa date. Garde : `backend/tests/test_documents_uniques.py`.
  Le CHANGELOG raconte le pourquoi et les mesures, pas la liste des fichiers ; une entrée corrigée par une mesure ultérieure est amendée
  explicitement.

## Tester

```bash
systemd-run --user --scope -q -p MemoryHigh=8G .venv/bin/python -m pytest -q   # ~13 min, doit être vert
cd frontend && npx tsc --noEmit && npx vitest run
```

Sans argument de chemin : `pytest.ini` déclare `testpaths = backend/tests tests`, et un chemin en argument l'écrase. Une suite partielle
sert pendant le travail, jamais à valider un commit. `pytest -m lent` charge de vrais modèles : réservé aux essais voulus.

## Git

Messages de commit en français, `type(domaine): …`. On ne commite pas sans que la suite complète soit verte. Seule exception, un test qui
affirme un contrat architectural qu'on vient de remplacer : il est nommé dans le message de commit avec l'ancien et le nouveau contrat,
son échec est une assertion mesurée (le même test passe au commit précédent), aucun autre rouge n'existe, et une passe dédiée le réécrit.

## Travailler avec Claude Code

- Un chantier de roadmap, une session. Entre deux chantiers distincts : `/clear`, pas `/compact`. Dans un même chantier devenu volumineux,
  `/compact` à une pause logique seulement, en gardant tests, changements, erreurs, décisions et prochaine action ; sur une mauvaise branche
  de travail : `/rewind`. `/usage` et `/context` avant une décision de modèle.
- Modèle par défaut `opusplan` : Opus planifie, Sonnet exécute. Tâche simple et bornée : `sonnet`. Micro-tâche mécanique : `haiku`. Effort
  `medium` pour le travail courant, `high` pour l'architecture, la sécurité, le débogage difficile et les preuves ; `max` seulement sur un
  besoin démontré. Ne pas changer de modèle en plein chantier (le cache se reconstruit).
- Les sous-agents ne sont pas un réflexe : seulement pour une séparation réelle des tâches, en petit nombre.
- Les outils MCP sont déférés ; préférer le CLI quand il donne la même information ; jamais d'`alwaysLoad` ni de skill permanent sans
  bénéfice mesuré. Une optimisation de jetons ne s'adopte qu'après mesure de la qualité, de la durée et du coût sur une vraie tâche, et ne
  retire jamais une preuve : tests de sécurité, mutations, vérification réelle.
- Rapport final factuel : baseline, changements, chemin réel, tests, persistance, sécurité, écarts, commit, suite.

## Interface : Braise

Les pages qui servent de référence sont dans l'application : Foyer, Arsenal, Studio, Dialogue. Les maquettes d'origine (2026-10-23) sont dans git
(`git show 1fa7be22 --stat -- docs/design`).

- **Principes** : la chaleur (braise) marque ce qui est vivant, le reste est cendre ; une fissure seulement sur un défaut ; filets fins,
  pas de boîtes dans des boîtes ; pas d'emoji, de dégradé de texte, de carte arrondie à ombre ni de tuiles identiques ; capitales espacées
  pour les étiquettes ; angles vifs. Polices : Chakra Petch (titres), Barlow (texte), JetBrains Mono.
- **Couleurs** : jamais codées en dur. Elles viennent du thème Omarchy (`frontend/src/features/theme/omarchy-palette.ts`), par
  `var(--hermes-*)` ou les variables de `frontend/src/app/braise.css`. Contraste minimal de 4,5:1, texte de 12 px au moins.
- **Structure** : sept lieux (Foyer, Dialogue, Atelier, Arsenal, Mémoire, Studio, Garde), un onglet par vue, une fonction utile à un seul
  endroit (`frontend/src/components/nav-model.ts`). Composants de base : `frontend/src/components/braise/`.
- **Fluide** : l'écran de l'opérateur fait 3440×1440 ; grilles en `fr`, rien ne déborde de 1280 à 3440 de large, et le téléphone (390 px)
  compte aussi.
- **Fonctionnel d'abord** : aucun bouton mort, aucun libellé qui ment. Une action sans route backend se désactive avec la raison visible. Un
  état vide, un chargement et une erreur ont chacun un rendu propre ; un chiffre non mesuré s'affiche « non mesuré », jamais 0.
- **Nuée** : les états et les listes se dessinent en nuages de points (`frontend/src/components/braise/`), en mouvement, sans WebGL hors de la figure de la barre et des scènes
  qui l'ont déjà, chacune avec un repli.
- **Voir le cockpit** : `preview_start` (`cockpit-production` sur le dépôt principal ; `hermes-cockpit`, port 3010, dans un worktree).
  Jamais un `npm run dev` détaché, jamais `next dev` sur le checkout principal.
- Un composant, un jeton ou un motif existe peut-être déjà : vérifier avant d'en créer un (skill `design-system`).
