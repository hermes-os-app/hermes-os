"""La Factory apprend de ses erreurs réparées — avec l'accord de l'opérateur, et par écrit dans Obsidian.

Hermes Agent sait s'écrire des compétences seul (`background_review`, curateur) ; pour la Factory, cela ferait entrer des
conseils faux ou trop larges dans tous les travaux suivants sans passer par aucun contrôle. Ici, la boucle est fermée
par des faits et par une décision :

1. **Constat** : un incrément a échoué à son contrôle, puis une réparation l'a fait passer (preuve : contrôle vert sur
   le disque). Un échec non réparé n'apprend rien.
2. **Proposition** : la signature de l'erreur (sans chemins ni nombres), le travail, la tâche et les fichiers que la
   réparation a touchés sont gardés ; une même signature compte ses occurrences. Aucun modèle n'invente de conseil.
3. **Décision** : l'opérateur active la proposition en écrivant le conseil (`activer`), ou la rejette. Seules les
   propositions activées entrent dans `pieges.py`.
4. **Trace** : chaque constat, activation et rejet est ajouté (jamais réécrit) à la note Obsidian
   « Factory — apprentissages » ; seuls des faits mesurés y vont, jamais le contenu d'un projet confidentiel.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

import yaml

logger = logging.getLogger(__name__)

NOTE = "Factory — apprentissages.md"
DOSSIER_NOTE = ("Projets", "Hermes OS")
_SIGNALS = re.compile(r"(Error|Exception|assert|FAILED|failed|not found|No such|422|500|404|refus|introuvable|absent)", re.I)


def _vault() -> Path:
    return Path(os.environ.get("HERMES_OBSIDIAN_VAULT", str(Path.home() / "Documents" / "Obsidian Vault")))


def _fichier_propositions() -> Path:
    from backend.core import etat

    return etat.chemin("config", "factory_pieges_propositions.json")


def fichier_appris() -> Path:
    from backend.core import etat

    return etat.chemin("config", "factory_pieges_appris.yaml")


def signature(probleme: str) -> str:
    """La ligne la plus parlante du problème, sans chemins, nombres ni identifiants : stable d'un projet à l'autre."""
    lignes = [l.strip() for l in (probleme or "").splitlines() if l.strip()]
    choisie = next((l for l in lignes if _SIGNALS.search(l)), lignes[0] if lignes else "")
    choisie = re.sub(r"(/[\w.\-]+)+", "<chemin>", choisie)
    choisie = re.sub(r"\b[0-9a-f]{8,}\b|\d+", "<n>", choisie)
    return " ".join(choisie.split())[:160]


def _lire() -> list[dict[str, Any]]:
    try:
        return json.loads(_fichier_propositions().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _ecrire(propositions: list[dict[str, Any]]) -> None:
    f = _fichier_propositions()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(propositions, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def _tracer(ligne: str) -> None:
    """Ajoute une ligne à la note Obsidian ; ne réécrit ni ne supprime rien, et ne casse jamais la construction."""
    try:
        note = _vault().joinpath(*DOSSIER_NOTE, NOTE)
        if not note.parent.is_dir():
            return
        if not note.exists():
            note.write_text(
                "---\ntags: [projet, hermes-os, factory, apprentissage]\nsources: [Factory v2, backend/factory/apprentissage.py]\n"
                f"maj: {time.strftime('%Y-%m-%d')}\n---\n\n# Factory — apprentissages\n\n"
                "Erreurs de la Factory réparées en cours de travail, pièges proposés puis décidés par l'opérateur. "
                "Voir [[Hermes OS]], [[Factory — état et mesures]] et [[Incidents et leçons]].\n\n", encoding="utf-8")
        with note.open("a", encoding="utf-8") as f:
            f.write(f"- {time.strftime('%Y-%m-%d %H:%M')} — {ligne}\n")
    except OSError:
        logger.warning("note Obsidian des apprentissages non écrite", exc_info=True)


def noter_reparation(travail_id: str, tache: str, probleme: str, fichiers: list[str]) -> Optional[dict[str, Any]]:
    """À appeler quand une réparation a fait passer l'incrément. Rend la proposition (nouvelle ou comptée)."""
    sig = signature(probleme)
    if not sig:
        return None
    pid = hashlib.sha1(sig.encode()).hexdigest()[:10]
    propositions = _lire()
    p = next((x for x in propositions if x["id"] == pid), None)
    nouvelle = p is None
    if nouvelle:
        p = {"id": pid, "signature": sig, "etat": "proposee", "occurrences": 0, "travaux": [], "fichiers": [],
             "premier_exemple": probleme[:600]}
        propositions.append(p)
    p["occurrences"] += 1
    if travail_id not in p["travaux"]:
        p["travaux"] = [*p["travaux"], travail_id][-10:]
    p["fichiers"] = sorted({*p["fichiers"], *fichiers})[:20]
    _ecrire(propositions)
    if nouvelle:
        _tracer(f"**Réparé** (tâche {tache}, travail {travail_id}) : « {sig} » — fichiers touchés par la réparation : "
                f"{', '.join(fichiers[:6]) or 'aucun mesuré'}. Piège `{pid}` proposé, en attente de décision.")
    return p


def propositions() -> list[dict[str, Any]]:
    return _lire()


def _mettre_a_jour(pid: str, etat: str) -> dict[str, Any]:
    propositions = _lire()
    p = next((x for x in propositions if x["id"] == pid), None)
    if p is None:
        raise KeyError(pid)
    p["etat"] = etat
    _ecrire(propositions)
    return p


def activer(pid: str, conseil: str) -> dict[str, Any]:
    """L'opérateur écrit le conseil : la proposition devient un piège connu."""
    conseil = " ".join((conseil or "").split())
    if len(conseil) < 20:
        raise ValueError("un conseil d'au moins 20 caractères est nécessaire")
    p = _mettre_a_jour(pid, "activee")
    try:
        appris = yaml.safe_load(fichier_appris().read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        appris = {}
    pieges = [x for x in appris.get("pieges") or [] if x.get("id") != f"appris_{pid}"]
    pieges.append({"id": f"appris_{pid}", "motif": re.escape(p["signature"]).replace("<n>", r"\d+").replace("<chemin>", r"\S+"),
                   "conseil": conseil})
    fichier_appris().write_text(yaml.safe_dump({"pieges": pieges}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    from backend.factory import pieges as modele_pieges

    modele_pieges.recharger()
    _tracer(f"**Piège activé** `{pid}` après {p['occurrences']} occurrence(s) : « {p['signature']} » → {conseil}")
    return p


def rejeter(pid: str) -> dict[str, Any]:
    p = _mettre_a_jour(pid, "rejetee")
    _tracer(f"**Piège rejeté** `{pid}` : « {p['signature']} »")
    return p
