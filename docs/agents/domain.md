# Documentation du domaine

Comment les skills d'ingénierie lisent la documentation de Hermes OS avant d'explorer le code. Dépôt
**mono-contexte**.

## Avant d'explorer, lire

- **`CLAUDE.md`** (racine) : les règles qui ont coûté du débogage réel. Elles priment sur tout le reste.
- **`ARCHITECTURE.md`** : la carte des sous-systèmes.
- **`.claude/skills/hermes/architecture/`** : où chercher, et les noms à ne pas confondre.
- **`GLOSSARY.md`** (racine) et **`docs/adr/`** : n'existent pas encore. S'ils manquent, **continuer sans le
  signaler** ; `/domain-modeling` les crée au moment où un terme ou une décision se tranche.

## Vocabulaire

Les termes du projet sont en français et déjà fixés par le code et les docs : mission, chantier, Factory (Atelier),
rôle, bail (`execution_lease`), relais, Aegis, harnais, campagne, qualification, Braise. Les reprendre tels quels dans
un titre de ticket, une proposition de refactor, une hypothèse ou un nom de test ; ne pas glisser vers un synonyme.

Les quatre grandeurs de VRAM (capacité, besoin déclaré, réservation, occupation observée) ont chacune leur nom dans
CLAUDE.md : ne jamais les confondre dans un texte.

## Conflits de décisions

Si une sortie contredit une décision écrite (CLAUDE.md, ADR, section de roadmap), le dire explicitement :

> _Contredit « Aucune inférence sans bail » (CLAUDE.md), mais à rouvrir parce que…_

## Standards de code (pour `/code-review`)

Les sources de standards sont `CLAUDE.md` (sections « Conventions » et « Commandes ») et
`.claude/skills/hermes/development-rules/SKILL.md`. Elles priment sur la liste d'odeurs de code de base.
