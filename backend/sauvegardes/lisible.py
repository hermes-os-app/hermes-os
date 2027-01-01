"""Partir avec ses données, dans des formats que tout logiciel ouvre (2026-12-31).

La valise (`valise.py`) déménage Hermes OS vers un autre PC : elle ne s'ouvre qu'avec lui. Celui-ci s'adresse à qui veut lire ses
données ailleurs, ou arrêter Hermes OS : du texte, du JSON et ses fichiers tels quels. Aucun mot de passe, aucune clé.

Écrit sur le disque et non en mémoire : `/tmp` est en RAM sur certaines machines, et des années de conversations pèsent."""
from __future__ import annotations

import asyncio
import json
import re
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

from backend.core import etat

#: Les fichiers de l'utilisateur, copiés tels quels. Ni briefings audio (leur texte suit), ni caches, ni réglages.
DOSSIERS = {"papiers": ("*",), "reunions": ("*",), "briefings": ("*.md", "*.txt", "*.json")}
LISEZMOI = """# Tes données de Hermes OS

Exporté le {jour}. Tout s'ouvre sans Hermes OS.

- `conversations/` : une conversation par fichier, en Markdown. `conversations.json` : les mêmes, avec leurs dates et modèles.
- `souvenirs.md` et `souvenirs.json` : ce que Hermes OS a retenu, avec son origine et sa date.
- `quotidien.json` : agenda, rappels, listes, notes, repas, anniversaires.
- `projets.json` : tes projets et leurs consignes. Leurs fichiers sont restés dans leurs dossiers, dont le chemin est noté.
- `papiers/`, `reunions/`, `briefings/` : tes fichiers.

Absents : les mots de passe, les clés, les modèles, et tes mails, qui restent dans ta boîte.
Pour reprendre sur un autre PC avec Hermes OS, prends plutôt Garde, Sauvegardes, « Changer de PC ».
"""


def _nom(texte: str, pris: set[str]) -> str:
    base = re.sub(r"[^\w-]+", "-", texte).strip("-")[:60] or "conversation"
    nom, n = base, 2
    while nom.lower() in pris:  # Windows ne distingue pas les majuscules
        nom, n = f"{base}-{n}", n + 1
    pris.add(nom.lower())
    return nom


def _json(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, indent=1, default=str)


def _conversations(z: zipfile.ZipFile) -> int:
    from backend.conversation import routes as R

    gestion, pris, toutes = R._get_manager(), set(), []  # noqa: SLF001
    for ligne in gestion.list_sessions(1_000_000, archivees=None):
        session = gestion.get_session(ligne["session_id"])
        if session is None or not session.messages:
            continue
        titre, messages = ligne.get("title") or "Conversation", R.messages_exportes(session)
        nom = _nom(f"{str(ligne.get('created_at') or '')[:10]}-{titre}", pris)
        z.writestr(f"conversations/{nom}.md", R.en_markdown(ligne["session_id"], titre, messages))
        toutes.append({"id": ligne["session_id"], "titre": titre, "creee_le": ligne.get("created_at"), "messages": messages})
    z.writestr("conversations.json", _json(toutes))
    return len(toutes)


def _souvenirs(z: zipfile.ZipFile) -> int:
    from backend.api.routes.memory import list_memory

    lus = [s.model_dump(mode="json") for s in asyncio.run(list_memory())]
    z.writestr("souvenirs.json", _json(lus))
    z.writestr("souvenirs.md", "# Souvenirs\n\n" + "\n".join(f"- {s['content']} _({s['type']}, {str(s.get('created_at'))[:10]})_" for s in lus) + "\n")
    return len(lus)


def _projets(z: zipfile.ZipFile) -> int:
    from backend.api.routes.projects import list_projects
    from backend.projects import documents

    lus = [{**p.model_dump(mode="json"), "documents": documents.lister(p.id, avec_contenu=True)} for p in asyncio.run(list_projects(None, None))]
    z.writestr("projets.json", _json(lus))
    return len(lus)


def _fichiers(z: zipfile.ZipFile) -> int:
    n = 0
    for dossier, motifs in DOSSIERS.items():
        base = etat.chemin(dossier)
        for p in sorted({p for m in motifs for p in base.rglob(m)} if base.is_dir() else ()):
            # Un lien mènerait hors du dossier de l'utilisateur.
            if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(base.resolve()):
                z.write(p, f"{dossier}/{p.relative_to(base)}")
                n += 1
    return n


def faire() -> tuple[Path, dict[str, int]]:
    """Le fichier, à effacer par l'appelant une fois envoyé, et ce qu'il contient."""
    from backend.jarvis.carnet import carnet

    dossier = etat.chemin("cache")
    dossier.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dossier, prefix="export-", suffix=".zip", delete=False) as f:
        chemin = Path(f.name)
    try:
        with zipfile.ZipFile(chemin, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("LISEZ-MOI.md", LISEZMOI.format(jour=date.today().strftime("%d/%m/%Y")))
            compte = {"conversations": _conversations(z), "souvenirs": _souvenirs(z), "projets": _projets(z), "fichiers": _fichiers(z)}
            z.writestr("quotidien.json", _json(carnet().public()))
    except BaseException:
        chemin.unlink(missing_ok=True)
        raise
    return chemin, compte
