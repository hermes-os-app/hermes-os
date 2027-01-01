"""Un seul vocabulaire pour dire ce qu'un travail a prouvé, et le dossier qui le montre (2026-12-31).

« Terminé » disait deux choses à la fois : que l'agent s'était arrêté, et que c'était bon. Le téléphone annonçait « toutes les
tâches ont abouti » pour une mission que le disque contredisait. Partout, une fin porte maintenant l'un de ces quatre mots :
rien n'est dit vérifié sans un contrôle qui a tourné."""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

VERIFIE, PARTIEL, NON_VERIFIE, CONTREDIT = "verifie", "partiel", "non_verifie", "contredit"
LIBELLES = {VERIFIE: "Vérifié", PARTIEL: "Vérifié en partie", NON_VERIFIE: "Non vérifié", CONTREDIT: "Le contrôle dit non"}
_QUALITES = {"verifiee": VERIFIE, "partielle": PARTIEL, "contredite": CONTREDIT}
CAPTURES_MAX, OCTETS_MAX = 20, 40_000_000


def de_qualite(qualite: Optional[str]) -> str:
    """`qualite_de` (`backend/mission/verification.py`) mesure ; ici, seulement le mot. Inconnu : non vérifié."""
    return _QUALITES.get(str(qualite or ""), NON_VERIFIE)


def controle(verification: Optional[dict[str, Any]]) -> str:
    """Ce qui a été contrôlé, en une phrase. Vide de contrôle : elle le dit."""
    v = verification or {}
    tests, fichiers = v.get("tests") or {}, sum(len(v.get(k) or []) for k in ("created", "modified", "deleted"))
    dits = []
    if tests.get("ran"):
        dits.append("les tests passent" if tests.get("passed") else "les tests échouent")
    if (site := v.get("site") or {}).get("ran"):
        dits.append("la page s'ouvre avec des défauts" if site.get("defauts") else "la page s'ouvre sans erreur")
    if fichiers:
        dits.append(f"{fichiers} fichier{'s' if fichiers > 1 else ''} changé{'s' if fichiers > 1 else ''} sur le disque")
    elif v.get("measured"):
        dits.append("rien n'a changé sur le disque")
    return ", ".join(dits) or "aucun contrôle n'a tourné"


def _date(t: Any) -> str:
    return datetime.fromtimestamp(float(t)).strftime("%d/%m/%Y %H:%M") if isinstance(t, (int, float)) else str(t or "")


def _liste(titre: str, lignes: list[Any]) -> str:
    return f"\n## {titre}\n\n" + "\n".join(f"- {x}" for x in lignes) + "\n" if lignes else ""


def _captures(racine: str) -> list[Path]:
    """Seulement des images rangées sous le dossier du projet : un lien vers ailleurs ne sort pas dans le dossier."""
    from backend.mission.site_statique import DOSSIER_RENDU

    if not racine or not (base := Path(racine).resolve() / DOSSIER_RENDU).is_dir():
        return []
    return [p for p in sorted(base.glob("*.png")) if p.resolve().parent == base.resolve() and p.is_file()][:CAPTURES_MAX]


def _zip(rapport: str, brut: dict[str, Any], *, diff: str = "", tests: str = "", racine: str = "") -> bytes:
    from backend.core.audit_log import redact

    sortie = io.BytesIO()
    with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, texte in (("rapport.md", rapport), ("rapport.json", json.dumps(brut, ensure_ascii=False, indent=1, default=str)),
                           ("diff.patch", diff), ("tests.log", tests)):
            if texte:
                z.writestr(nom, redact(texte))
        reste = OCTETS_MAX
        for p in _captures(racine):
            if (reste := reste - p.stat().st_size) > 0:
                z.write(p, f"captures/{p.name}")
    return sortie.getvalue()


def nom_de_fichier(titre: str) -> str:
    return "preuves-" + (re.sub(r"[^\w-]+", "-", titre.lower()).strip("-")[:50] or "travail") + ".zip"


def dossier_atelier(tid: str) -> tuple[str, bytes]:
    from backend.factory import rapport as R
    from backend.factory.service import orchestrateur

    store = orchestrateur().store
    t, r = store.lire(tid), R.construire(store, tid, detail=False)
    ch = t.get("changements") or {}
    verif, essai = ch.get("verification") or {}, ch.get("essai_reel") or {}
    texte = "\n".join([
        f"# {t['titre']}", "", f"**{LIBELLES[de_qualite(r['qualite'])]}** : {controle(verif)}.", "",
        f"Atelier, travail {tid}. Commencé le {_date(t.get('cree_le'))}, fini le {_date(t.get('fini_le'))}.",
        "", "## Demandé", "", str(t.get("demande") or t["titre"])])
    texte += _liste("Critères", [f"{c.get('texte') or c.get('critere')} : {c.get('etat') or c.get('statut') or 'non jugé'}" if isinstance(c, dict) else c for c in r["criteres"] or []])
    for nom, cle in (("Fichiers créés", "crees"), ("Fichiers modifiés", "modifies"), ("Fichiers supprimés", "supprimes")):
        texte += _liste(nom, r["fichiers"][cle])
    texte += _liste("Reste ouvert", r["findings_ouverts"])
    texte += _liste("Modèles", [f"{m}, {n} intervention{'s' if n > 1 else ''}" for m, n in r["modeles"].items()])
    texte += _liste("Décisions", [f"{_date(d['le'])} : {d['de']} → {d['vers']}, {d['raison']}" for d in r["decisions"]])
    tests = "\n\n".join(f"== {n}\n{x}" for n, x in (("tests", _sortie(verif.get("tests"))), ("essai réel", _sortie(essai))) if x)
    return nom_de_fichier(t["titre"]), _zip(texte, r, diff=str(ch.get("diff") or ""), tests=tests, racine=str(t.get("workspace") or ""))


def dossier_mission(cle: str) -> tuple[str, bytes]:
    from backend.runs.projection import projeter

    p = projeter(cle)
    if p is None:
        raise KeyError(cle)
    v = p.get("verification") or {}
    texte = "\n".join([
        f"# {p.get('titre') or cle}", "", f"**{LIBELLES[de_qualite(p.get('qualite'))]}** : {controle(v)}.", "",
        f"Mission {cle}. Commencée le {_date(p.get('demarre_le'))}, finie le {_date(p.get('fini_le'))}."])
    texte += _liste("Étapes", [f"{t.get('titre')} : {t.get('statut')}" + (f", {t['modele_servi']}" if t.get("modele_servi") else "")
                               for t in (p.get("plan") or {}).get("taches") or []])
    for nom, champ in (("Fichiers créés", "created"), ("Fichiers modifiés", "modified"), ("Fichiers supprimés", "deleted")):
        texte += _liste(nom, v.get(champ) or [])
    texte += _liste("Erreurs", (p.get("resultat") or {}).get("erreurs") or [])
    return nom_de_fichier(str(p.get("titre") or cle)), _zip(texte, p, tests=_sortie(v.get("tests")), racine=str((p.get("projet") or {}).get("racine") or ""))


def _sortie(x: Any) -> str:
    if not isinstance(x, dict):
        return ""
    return "\n".join(f"{k} : {v}" for k, v in x.items() if v not in (None, "", [], {}))
