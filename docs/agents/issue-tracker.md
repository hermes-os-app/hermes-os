# Suivi des tickets : Markdown local, rattaché à la roadmap

Ce fichier sert à l'auteur et à ses agents : `.scratch/` n'est pas livré, et un contributeur passe par les issues GitHub. Pour son propre suivi, l'auteur
n'utilise pas les issues GitHub. Le plan officiel est la roadmap (`ROADMAP.md`) : elle reste la source de vérité. Les specs et tickets produits par les
skills (`to-spec`, `to-tickets`, `wayfinder`, `triage`) vivent en Markdown dans `.scratch/`, un dossier par chantier.

## Conventions

- Un chantier par dossier : `.scratch/<chantier>/`. Si le chantier correspond à une section de la roadmap, le nommer
  d'après elle (`.scratch/hos-142-routage/`) et citer la section en tête de la spec.
- La spec : `.scratch/<chantier>/spec.md`.
- Un fichier par ticket : `.scratch/<chantier>/issues/<NN>-<slug>.md`, numérotés à partir de `01`, jamais un fichier
  de tickets combiné.
- L'état de triage est une ligne `Status:` en tête de chaque ticket (voir `triage-labels.md`).
- Les échanges s'ajoutent en bas du fichier sous `## Commentaires`.
- Un ticket n'est `resolved` que vérifié sur le disque ou par la suite de tests (CLAUDE.md : « ne jamais croire un
  succès sur parole »), jamais d'après le texte d'un modèle.
- En fin de chantier, l'avancement est reporté dans `ROADMAP.md` (et le CHANGELOG) : les fichiers
  de `.scratch/` ne remplacent pas la roadmap.

## Quand un skill dit « publier dans le tracker »

Créer un fichier sous `.scratch/<chantier>/` (créer le dossier au besoin).

## Quand un skill dit « récupérer le ticket »

Lire le fichier au chemin indiqué. L'opérateur donne normalement le chemin ou le numéro.

## Wayfinding (`/wayfinder`)

La **carte** est un fichier avec un fichier **enfant** par ticket.

- **Carte** : `.scratch/<effort>/map.md` (Notes / Décisions acquises / Brouillard).
- **Ticket enfant** : `.scratch/<effort>/issues/NN-<slug>.md`, la question dans le corps. Une ligne `Type:`
  (`research`/`prototype`/`grilling`/`task`), une ligne `Status:` (`claimed`/`resolved`).
- **Blocage** : une ligne `Blocked by: NN, NN` en tête. Débloqué quand chaque fichier cité est `resolved`.
- **Front** : parcourir `.scratch/<effort>/issues/` pour les fichiers ouverts, débloqués, non réclamés ; le plus
  petit numéro passe d'abord.
- **Réclamer** : poser `Status: claimed` et enregistrer avant tout travail.
- **Résoudre** : ajouter la réponse sous `## Réponse`, poser `Status: resolved`, puis ajouter un pointeur (résumé +
  lien) dans les Décisions acquises de `map.md`.
