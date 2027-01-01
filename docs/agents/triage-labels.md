# Étiquettes de triage

Les skills parlent de cinq rôles de triage. Dans le tracker Markdown de Hermes OS, l'étiquette est la valeur de la
ligne `Status:` d'un ticket (`docs/agents/issue-tracker.md`).

| Rôle (mattpocock/skills) | Valeur dans nos tickets | Sens |
| --- | --- | --- |
| `needs-triage` | `needs-triage` | L'opérateur doit l'évaluer |
| `needs-info` | `needs-info` | Il manque une information de l'opérateur |
| `ready-for-agent` | `ready-for-agent` | Entièrement spécifié, un agent peut le prendre seul |
| `ready-for-human` | `ready-for-human` | Demande une action de l'opérateur (accord, matériel, décision) |
| `wontfix` | `wontfix` | Ne sera pas fait |

`ready-for-agent` n'autorise rien de ce que CLAUDE.md réserve à l'opérateur (relancer Carnet, supprimer du réel,
commiter avec une suite rouge) : ces tickets restent `ready-for-human`.
