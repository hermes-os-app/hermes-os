"""Ce que `Ctrl+K` trouve à l'intérieur des choses : messages, travaux, souvenirs, notes (2026-12-24).

La palette ne connaissait que des noms : une phrase écrite la veille dans une conversation, ou une note du coffre, restait
introuvable sans savoir déjà où la chercher. Une seule question, chaque magasin à part, des mots et non du sens : la réponse
suit la frappe, donc ni modèle ni embedding ici.

Lecture seule, pour l'opérateur devant son écran. Rien de ceci n'est donné à un agent, dont la recherche a ses propres
portées (`backend/knowledge/acces_agent.py`)."""
from __future__ import annotations

import logging
import re
import sqlite3
import unicodedata
from contextlib import closing
from typing import Any, Callable

logger = logging.getLogger(__name__)

PAR_FAMILLE = 5
#: Les conversations et l'historique des modèles sont exportés en notes : les rendre deux fois noierait le reste.
_NOTES_ECARTEES = ("20 - ", "60 - ")


def plier(texte: str) -> str:
    """Sans accent ni majuscule : « Prométhée » se trouve en tapant « promethee »."""
    return "".join(c for c in unicodedata.normalize("NFD", texte or "") if not unicodedata.combining(c)).lower()


def _contient(texte: str | None, *mots: str) -> bool:
    plie = plier(texte or "")
    return all(m in plie for m in mots)


def extrait(texte: str, mots: list[str], largeur: int = 110) -> str:
    """Le passage qui contient le premier mot cherché, sur une ligne."""
    net = " ".join((texte or "").split())
    plie = plier(net)
    # Plier garde la longueur sauf ligature rare : au pire l'extrait se décale de quelques lettres.
    ou = min((i for i in (plie.find(m) for m in mots) if i >= 0), default=0)
    debut = max(0, ou - largeur // 3)
    return ("…" if debut else "") + net[debut:debut + largeur].strip() + ("…" if debut + largeur < len(net) else "")


def _base() -> sqlite3.Connection:
    from backend.core.config import get_settings

    c = sqlite3.connect(f"file:{get_settings().sqlite_path}?mode=ro", uri=True, timeout=5.0)
    c.row_factory = sqlite3.Row
    c.create_function("contient", -1, lambda texte, *mots: _contient(texte, *mots), deterministic=True)
    return c


def _resultat(famille: str, ident: str, titre: str, texte: str, **ou: Any) -> dict[str, Any]:
    return {"famille": famille, "id": f"{famille}:{ident}", "titre": titre, "extrait": texte, "vue": "", "param": None,
            "lien": None, **ou}


def dans_les_messages(mots: list[str]) -> list[dict[str, Any]]:
    trous = ",".join("?" * len(mots))
    with closing(_base()) as c:
        lignes = c.execute(
            "SELECT m.session_id, m.content, COALESCE(s.title_custom, s.title, '') AS titre, MAX(m.id) "
            "FROM conversation_message m JOIN conversation_session s ON s.session_id = m.session_id "
            f"WHERE m.role IN ('user','assistant') AND contient(m.content, {trous}) "
            "GROUP BY m.session_id ORDER BY s.updated_at DESC LIMIT ?", (*mots, PAR_FAMILLE)).fetchall()
    return [_resultat("message", r["session_id"], r["titre"] or "Conversation", extrait(r["content"], mots),
                      vue="conversation", param=r["session_id"]) for r in lignes]


def dans_les_travaux(mots: list[str]) -> list[dict[str, Any]]:
    trous = ",".join("?" * len(mots))
    with closing(_base()) as c:
        lignes = c.execute(
            "SELECT id, titre, demande FROM factory_travail "
            # Un travail relancé porte le même titre : le dernier suffit.
            "WHERE rowid IN (SELECT MAX(rowid) FROM factory_travail "
            f"WHERE contient(titre || ' ' || demande, {trous}) GROUP BY titre) ORDER BY rowid DESC LIMIT ?", (*mots, PAR_FAMILLE)).fetchall()
    return [_resultat("travail", r["id"], r["titre"] or "Travail", extrait(r["demande"], mots),
                      vue="execution", param=r["id"]) for r in lignes]


def dans_les_souvenirs(mots: list[str]) -> list[dict[str, Any]]:
    trous = ",".join("?" * len(mots))
    with closing(_base()) as c:
        lignes = c.execute(
            "SELECT id, content FROM memory_long WHERE COALESCE(etat, 'actif') = 'actif' "
            f"AND contient(content, {trous}) ORDER BY created_at DESC LIMIT ?", (*mots, PAR_FAMILLE)).fetchall()
    return [_resultat("souvenir", r["id"], " ".join(r["content"].split())[:80], extrait(r["content"], mots),
                      vue="neural", param="savoir") for r in lignes]


def dans_les_notes(mots: list[str], *, lexical=None) -> list[dict[str, Any]]:
    from backend.core.agent_registry import get_agent_registry
    from backend.knowledge.vaults import RegistreVaults

    if lexical is None:
        lexical = get_agent_registry().get("echo")._documents._lexical
    if lexical is None:
        return []
    racines = {v.id: v.chemin for v in RegistreVaults().tous()}
    par_note: dict[str, dict[str, Any]] = {}
    for meta, passage, score in lexical.chercher_tous(" ".join(mots), n=60):
        chemin = str(meta.get("chemin") or "")
        if chemin.startswith(_NOTES_ECARTEES) and meta.get("vault_genre") == "hermes":
            continue
        cle = f"{meta.get('vault_id') or ''}/{chemin or meta.get('source') or ''}"
        if cle in par_note:
            continue
        racine = racines.get(str(meta.get("vault_id") or ""))
        titre = str(meta.get("title") or chemin or meta.get("source") or "Document")
        # Tes notes d'abord, puis celles que Hermes écrit ; à genre égal, la plus pertinente.
        par_note[cle] = _resultat("note", cle, re.sub(r"\.md$", "", titre), " ".join(passage.split()), vue="neural", param="savoir",
                                  lien=f"{racine}/{chemin}" if racine and chemin else None,
                                  rang=(meta.get("vault_genre") != "personnel", -score))
    choisies = sorted(par_note.values(), key=lambda r: r.pop("rang"))
    return choisies[:PAR_FAMILLE]


FAMILLES: tuple[tuple[str, Callable[[list[str]], list[dict[str, Any]]]], ...] = (
    ("notes", dans_les_notes), ("conversations", dans_les_messages),
    ("travaux", dans_les_travaux), ("souvenirs", dans_les_souvenirs),
)


def chercher(requete: str) -> dict[str, Any]:
    """Un magasin illisible est nommé : « rien trouvé » et « pas pu chercher » ne se disent pas pareil."""
    mots = re.findall(r"\w+", plier(requete))[:8]
    resultats: list[dict[str, Any]] = []
    illisibles: list[str] = []
    if sum(map(len, mots)) >= 3:
        for nom, cherche in FAMILLES:
            try:
                resultats += cherche(mots)
            except Exception:  # noqa: BLE001 - une famille muette ne prive pas des autres
                logger.warning("recherche dans les %s impossible", nom, exc_info=True)
                illisibles.append(nom)
    return {"resultats": resultats, "illisibles": illisibles}
