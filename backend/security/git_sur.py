"""Lancer git dans un projet sans exécuter ce que ce projet a écrit dans sa configuration (2026-12-31).

Le dossier d'un projet est monté en écriture dans le conteneur de l'agent, `.git` compris. Or git exécute des commandes
nommées par la configuration du dépôt : `core.fsmonitor`, les crochets, les filtres, un diff externe. Mesuré : une ligne
écrite dans `.git/config` depuis le conteneur, et le `git status` suivant de Hermes OS la lançait sur la machine, hors de
tout bac à sable. Git ne sait pas ignorer la configuration d'un dépôt ; chaque réglage qui lance quelque chose est donc
relu, puis recouvert par une valeur neutre, qui l'emporte parce qu'elle arrive en dernier.

Limite connue : la configuration est lue juste avant la commande. Un programme qui la réécrirait en boucle dans le
conteneur garde quelques millisecondes pour y glisser un filtre d'un nom nouveau ; les crochets et `fsmonitor`, eux, sont
recouverts quoi qu'il arrive.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Mapping, Optional

#: Posés à chaque appel, présents ou non dans le dépôt : ce sont les plus faciles à piéger, et aucun ne nous sert.
TOUJOURS = {"core.fsmonitor": "false", "core.hooksPath": "/dev/null", "protocol.ext.allow": "never"}
#: Clé locale dangereuse → valeur qui la rend sans effet.
_NEUTRES: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(m, re.IGNORECASE), v) for m, v in (
    (r"core\.(sshcommand|gitproxy|askpass|alternaterefscommand|editor)|sequence\.editor|diff\.external", ""),
    (r"core\.pager|pager\..+|interactive\.difffilter", "cat"),
    (r"filter\..+\.(clean|smudge|process)", ""),
    (r"filter\..+\.required", "false"),
    (r"diff\..+\.command", ""),
    (r"diff\..+\.textconv", "cat"),
    (r"merge\..+\.driver", "false"),
    (r"gpg\.(.+\.)?program", "false"),
    (r"credential\.(.+\.)?helper|trailer\..+\.(command|cmd)", ""),
    (r"remote\..+\.uploadpack", "git-upload-pack"),
    (r"remote\..+\.receivepack", "git-receive-pack"),
    (r"submodule\..+\.update", "none"),
))
#: Rediriger une adresse suffit à envoyer un push ailleurs, et aucune valeur neutre ne l'annule.
_REFUSES = re.compile(r"url\..+\.(insteadof|pushinsteadof)", re.IGNORECASE)
#: Git LFS s'installe parfois dans le dépôt lui-même : ces valeurs exactes, et elles seules, sont les siennes.
_LFS = {"filter.lfs.clean": "git-lfs clean -- %f", "filter.lfs.smudge": "git-lfs smudge -- %f",
        "filter.lfs.process": "git-lfs filter-process", "filter.lfs.required": "true"}


class DepotPiege(RuntimeError):
    """La configuration de ce dépôt détourne git et ne peut pas être neutralisée."""


def _locales(depot: Path, env: Mapping[str, str]) -> list[tuple[str, str]]:
    """Les réglages qui viennent du dépôt, fichiers inclus compris. Lire la configuration n'exécute rien."""
    try:
        r = subprocess.run(["git", "-C", str(depot), "config", "--list", "-z", "--show-scope"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=10, env=dict(env))
    except (OSError, subprocess.SubprocessError):
        return []  # sans git, ou git figé : la commande qui suit échouera d'elle-même
    champs = r.stdout.split("\0")
    paires = (champ.partition("\n") for portee, champ in zip(champs[::2], champs[1::2]) if portee in ("local", "worktree"))
    return [(cle, valeur) for cle, _, valeur in paires]


def environnement(depot: str | Path, base: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    """L'environnement à donner à tout `git` lancé dans un dossier que l'agent peut écrire."""
    depot = Path(depot)
    env = {k: v for k, v in (os.environ if base is None else base).items() if not k.startswith("GIT_CONFIG")}
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"})
    poses = dict(TOUJOURS)
    for cle, valeur in _locales(depot, env):
        if _REFUSES.fullmatch(cle):
            raise DepotPiege(f"ce dépôt redirige des adresses ({cle}) : à retirer de son .git/config")
        if cle.lower() == "core.worktree" and not _dedans(depot, valeur):
            raise DepotPiege("ce dépôt désigne un autre dossier que le sien (core.worktree) : à retirer de son .git/config")
        if _LFS.get(cle.lower()) == valeur:
            continue
        neutre = next((v for motif, v in _NEUTRES if motif.fullmatch(cle)), None)
        if neutre is not None:
            poses[cle] = neutre
    env["GIT_CONFIG_COUNT"] = str(len(poses))
    for i, (cle, valeur) in enumerate(poses.items()):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = cle, valeur
    return env


def _dedans(depot: Path, valeur: str) -> bool:
    """`core.worktree` est relatif au dossier `.git` ; un sous-module y nomme légitimement son propre dossier."""
    racine = depot.resolve()
    git = racine / ".git"
    base = git if git.is_dir() else racine
    return (base / valeur).resolve() == racine


def arguments(args: list[str] | tuple[str, ...]) -> list[str]:
    """`diff`, `log` et `show` sans programme externe : recouvert par du vide, un tel réglage les ferait échouer."""
    return [args[0], "--no-ext-diff", "--no-textconv", *args[1:]] if args and args[0] in ("diff", "log", "show") else list(args)
