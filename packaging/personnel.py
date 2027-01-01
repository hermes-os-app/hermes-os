"""Ce qui ne doit partir ni dans une version, ni dans la copie publique : les noms, les adresses et les clés.

La liste des noms n'est pas ici : l'écrire dans le dépôt les publierait. Elle vit dans `prive/personnel.json`, absent des copies, et
s'y ajoutent le compte de la machine et l'identité git. Sans ce fichier, les clés et les comptes de la machine restent refusés.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
#: Des clés réelles, à leur longueur réelle ; un exemple de test, plus court ou répétitif, n'en est pas une.
CLES = (r"sk-or-v1-[0-9a-f]{64}", r"sk-ant-[A-Za-z0-9_-]{80,}", r"gh[pousr]_[A-Za-z0-9]{36}", r"github_pat_[A-Za-z0-9_]{60,}", r"hf_[A-Za-z0-9]{34}",
        r"AIza[0-9A-Za-z_-]{35}", r"tskey-[a-z]+-[A-Za-z0-9]{10,}-[A-Za-z0-9]{20,}",
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----\s+[A-Za-z0-9+/=\s]{100,}")
#: Des comptes que tout le monde a : les refuser ferait échouer la copie chez n'importe qui.
_COMMUNS = {"user", "root", "runner", "runneradmin", "admin", "administrator", "home", "exemple", "alice", "camille", "hermes", "ubuntu", "test"}


def _identite() -> list[str]:
    mots = {Path.home().name}
    for cle in ("user.email",):
        try:
            mots.add(subprocess.run(["git", "-C", str(RACINE), "config", cle], capture_output=True, text=True, encoding="utf-8", timeout=10).stdout.strip())  # noqa: S603, S607
        except (OSError, subprocess.SubprocessError):
            pass
    return [rf"\b{re.escape(m)}\b" for m in sorted(mots) if len(m) > 3 and m.lower() not in _COMMUNS]


def noms(racine: Path = RACINE) -> list[str]:
    fichier = racine / "prive" / "personnel.json"
    return list(json.loads(fichier.read_text(encoding="utf-8"))["interdits"]) if fichier.is_file() else []


def interdits(racine: Path = RACINE) -> re.Pattern[str]:
    """Un mot entre deux lettres d'un programme compacté n'est pas un prénom : les noms de la liste portent leurs bornes."""
    return re.compile("|".join([*(f"(?i:{m})" for m in (*noms(racine), *_identite())), *CLES]))


#: Deux chaînes collées sur une même ligne : `'ab' + 'cd'` ou `"ab" "cd"`.
_COUTURE = re.compile(r"""(["'])\s*(?:\+\s*|\s)[fbru]{0,2}["']""")


def releve(nom: str, texte: str, motif: re.Pattern[str]) -> list[str]:
    """« fichier:ligne: ce qui gêne » ; une clé n'est jamais recopiée.

    Un nom coupé en deux chaînes collées se lit aussi bien qu'entier (2027-01-01). Seuls les noms
    se cherchent ainsi : les fausses clés des tests sont coupées exprès, pour que GitHub ne les prenne pas pour de vraies."""
    vus = [f"{nom}:{texte.count(chr(10), 0, m.start()) + 1}: {m[0] if len(m[0]) < 30 else 'une clé'}" for m in motif.finditer(texte)]
    for n, ligne in enumerate(texte.splitlines(), 1):
        if len(ligne) < 2000 and (colle := _COUTURE.sub("", ligne)) != ligne:
            vus += [f"{nom}:{n}: {m[0]} (en morceaux)" for m in motif.finditer(colle) if not motif.search(ligne) and not any(re.search(c, m[0]) for c in CLES)]
    return vus

