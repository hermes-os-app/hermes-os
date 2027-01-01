"""Le résumé de la nuit : ce qui est rendu, ce qui a échoué et pourquoi, une planche des images (2026-12-23, audit D9).

Le matin, l'opérateur ouvrait la File, puis Rushes, puis chaque projet pour savoir ce que la nuit avait donné. Tout était
déjà écrit (`rendus.jsonl` pour ce qui est fini, le journal pour les échecs) : ceci le rassemble, sans rien juger.
`texte()` en donne la version parlée, pour le briefing.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import subprocess
import time
from typing import Any, Optional

from backend.studio import controle, defauts, emplacements, projets, rendus, workflows
from backend.studio.relecteur import ffmpeg

IMAGES_PLANCHE = 12


def hier_soir(maintenant: Optional[float] = None) -> float:
    """20 h, la veille du matin en cours : une nuit commence souvent avant minuit."""
    t = dt.datetime.fromtimestamp(maintenant if maintenant is not None else time.time())
    soir = t.replace(hour=20, minute=0, second=0, microsecond=0)
    return (soir if t >= soir else soir - dt.timedelta(days=1)).timestamp()


def _projet(fichiers: list[str], parametres: dict[str, Any]) -> str:
    racine = os.path.realpath(emplacements.generations())
    if fichiers:
        return projets.projet_de(os.path.relpath(os.path.realpath(fichiers[-1]), racine))
    return projets.projet_de(str((parametres or {}).get("prefixe") or ""))


def _echecs(depuis: float) -> list[dict[str, Any]]:
    try:
        with open(emplacements.travail("nuit", "rapport.json"), encoding="utf-8") as f:
            rapport = json.load(f)
    except (OSError, ValueError):
        return []
    sortie = []
    for p in rapport.get("plans") or []:
        if p.get("etat") not in ("echoue", "abandonne") or float(p.get("fin") or rapport.get("fin") or rapport.get("debut") or 0) < depuis:
            continue
        sortie.append({"identifiant": str(p.get("identifiant") or ""), "workflow": str(p.get("gabarit") or ""),
                       "projet": _projet([], p.get("parametres") or {}), "etat": p["etat"],
                       "raison": str(p.get("raison") or "raison non consignée")[:300]})
    return sortie


def resumer(depuis: Optional[float] = None, projet: Optional[str] = None) -> dict[str, Any]:
    """Les rendus finis et les échecs depuis `depuis` (hier 20 h par défaut)."""
    depuis = hier_soir() if depuis is None else depuis
    finis = []
    for r in rendus.lire():
        fichiers = [f for f in r.get("fichiers") or [] if isinstance(f, str) and os.path.isfile(f)]
        if float(r.get("le") or 0) < depuis or not fichiers:
            continue
        p = _projet(fichiers, r.get("parametres") or {})
        if projet is not None and p != projet:
            continue
        w = workflows.DESCRIPTIONS.get(str(r.get("workflow") or "")) or {}
        vu = defauts.garde(fichiers[-1]) if fichiers[-1].lower().endswith(".mp4") else None
        finis.append({"identifiant": str(r.get("identifiant") or ""), "projet": p, "workflow": str(r.get("workflow") or ""),
                      "titre": str(w.get("titre") or "").split(" — ")[0], "fichier": fichiers[-1], "duree_s": float(r.get("duree_s") or 0),
                      "le": float(r.get("le") or 0), "verdict": controle.lire(fichiers[-1])["verdict"],
                      "a_regarder": None if vu is None else len(vu["defauts"])})
    echecs = [e for e in _echecs(depuis) if projet is None or e["projet"] == projet]
    # Un plan relancé et réussi n'est plus un échec à traiter.
    reussis = {f["identifiant"] for f in finis}
    echecs = [e for e in echecs if e["identifiant"] not in reussis]
    return {"depuis": depuis, "finis": finis, "echecs": echecs, "minutes": round(sum(f["duree_s"] for f in finis) / 60)}


def texte(resume: dict[str, Any]) -> str:
    """Le résumé en phrases, pour le briefing et le Foyer. Vide s'il ne s'est rien passé."""
    finis, echecs = resume["finis"], resume["echecs"]
    if not finis and not echecs:
        return ""
    par_projet: dict[str, int] = {}
    for f in finis:
        par_projet[f["projet"] or "sans projet"] = par_projet.get(f["projet"] or "sans projet", 0) + 1
    phrases = []
    if finis:
        detail = ", ".join(f"{n} pour {p}" if p != "sans projet" else f"{n} sans projet" for p, n in par_projet.items())
        phrases.append(f"Studio : {len(finis)} rendu{'s' if len(finis) > 1 else ''} fini{'s' if len(finis) > 1 else ''} ({detail}).")
        a_voir = sum(1 for f in finis if f["a_regarder"])
        if a_voir:
            phrases.append(f"{a_voir} {'ont' if a_voir > 1 else 'a'} des instants à regarder.")
    if echecs:
        phrases.append(f"{len(echecs)} échec{'s' if len(echecs) > 1 else ''} : "
                       + " ; ".join(f"{e['identifiant']}, {e['raison'][:90]}" for e in echecs[:3]) + ".")
    return " ".join(phrases)


def planche(resume: dict[str, Any]) -> str:
    """Les images de la nuit sur une seule, à envoyer ou à montrer. Rend son chemin, ou `""` s'il n'y a rien à montrer."""
    from backend.studio import vignettes

    images = []
    for f in resume["finis"][:IMAGES_PLANCHE]:
        try:
            images.append(vignettes.fabriquer(f["fichier"]))
        except (OSError, vignettes.VignetteImpossible, subprocess.SubprocessError):
            continue
    if not images:
        return ""
    cible = emplacements.travail("reveil", hashlib.sha1("\n".join(images).encode()).hexdigest()[:16] + ".jpg")
    if os.path.isfile(cible):
        return cible
    os.makedirs(os.path.dirname(cible), exist_ok=True)
    colonnes = min(4, len(images))
    lignes = -(-len(images) // colonnes)
    entrees = [a for i in images for a in ("-i", i)]
    # Les vignettes n'ont pas toutes la même forme : chacune est centrée dans une case carrée.
    filtre = "".join(f"[{i}:v]scale=320:320:force_original_aspect_ratio=decrease,pad=328:328:(ow-iw)/2:(oh-ih)/2:color=0x101010,setsar=1[c{i}];"
                     for i in range(len(images)))
    if len(images) == 1:
        filtre = filtre.replace("[c0];", "[v]")
    else:
        places = "|".join(f"{(i % colonnes) * 328}_{(i // colonnes) * 328}" for i in range(len(images)))
        filtre += "".join(f"[c{i}]" for i in range(len(images))) + f"xstack=inputs={len(images)}:layout={places}:fill=0x101010[v]"
    subprocess.run([ffmpeg() or "ffmpeg", "-v", "error", "-y", *entrees, "-filter_complex", filtre, "-map", "[v]", "-frames:v", "1",
                    "-q:v", "3", cible], capture_output=True, timeout=60)
    return cible if os.path.isfile(cible) and lignes else ""


__all__ = ["hier_soir", "planche", "resumer", "texte"]
