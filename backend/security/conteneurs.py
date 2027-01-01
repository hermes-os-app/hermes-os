"""Les protections de tout conteneur que Hermes OS lance lui-même (2026-12-31).

Le terminal de l'agent les avait déjà, posées par Hermes Agent. L'installation des dépendances, les tests et l'aperçu, eux,
tournaient avec les droits par défaut de Docker, alors qu'ils exécutent le même code : celui du projet et de ses paquets.
Mêmes valeurs que l'agent, pour qu'un environnement installé d'un côté serve de l'autre."""
from __future__ import annotations

#: Les cinq droits rendus sont ceux qu'il faut à `pip` et `npm` pour poser des fichiers en tant que root du conteneur.
DURCI: tuple[str, ...] = (
    "--cap-drop", "ALL", *(x for c in ("CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID") for x in ("--cap-add", c)),
    "--security-opt", "no-new-privileges", "--pids-limit", "2048")


def durcir(argv: list[str]) -> list[str]:
    """`docker run …` avec ses protections. Ce que l'appelant a déjà choisi n'est pas doublé."""
    return argv if "--cap-drop" in argv else [*argv[:2], *DURCI, *argv[2:]]
