"""Qualification des modèles par benchmarks publics (2026-10-14).

Remplace la batterie maison S1-S8 (`benchmark_suite/tasks/*.yaml`) comme
**source principale** de qualification des rôles. La batterie reste
lisible et ses runs restent consultables, sous leur propre nom : jamais
un score S1-S8 n'est relu comme un score de benchmark public.

Le découpage, de la définition à la décision :

    benchmarks.yaml / roles.yaml   définitions versionnées (definitions.py)
    disponibilite.py               prérequis réels : environnement, données, licence
    plan.py                        quels tests, dans quel mode, et pourquoi pas les autres
    executeurs/                    les trois chemins d'inférence, jamais confondus
    adaptateurs/                   un benchmark = un adaptateur, aucune branche dans le moteur
    campagne.py                    exécution : bail, budget, annulation, événements
    store.py                       historique immuable des campagnes
    attribution.py                 preuves → état par rôle, avec ses raisons

Voir `docs/MODELES.md`.
"""
