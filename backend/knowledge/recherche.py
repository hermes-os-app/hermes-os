"""Le contrat canonique d'un résultat de connaissance, et ses quatre modes.

Avant le 2026-10-16, `/memory/search` triait ensemble un 0,9 constant
(souvenirs), des constantes par type (`RetrievalEngine`) et des
similarités cosinus, ignorait le `mode` que le Cockpit envoyait, et le
Cockpit fabriquait de faux `MemoryEntry` (identifiant `type-i`, portée
`GLOBAL`) qu'il affichait en pourcentages. Un résultat ne menait à rien.

Ici :

- un résultat porte l'**identifiant réel** de sa source (`memory_id`,
  identifiant de morceau, `node_id`), le vault et le chemin d'une note, et
  sa **provenance** ;
- un score n'est donné qu'avec son genre (`cosinus`, `bm25`, `rerank`,
  `mots`), jamais converti en pourcentage, et le classement dit s'il
  compare des choses comparables (`rerank`) ou s'il juxtapose des sources
  (`par_source`) ;
- les quatre modes interrogent réellement des jambes différentes ;
- la portée projet est un filtre **de la requête** (Chroma `where`, BM25
  SQL, souvenirs SQL) : un document d'un autre projet n'est jamais chargé
  pour être jeté ensuite (amendement du 2026-10-16).
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field

logger = logging.getLogger(__name__)

MODES = ("hybride", "semantique", "mots", "graphe")
ALIAS_MODES = {"hybrid": "hybride", "semantic": "semantique", "keyword": "mots",
               "graph": "graphe"}
GENRES = ("souvenir", "document", "note", "noeud")


class ModeInconnu(ValueError):
    pass


def normaliser_mode(mode: str | None) -> str:
    m = ALIAS_MODES.get((mode or "hybride").lower(), (mode or "hybride").lower())
    if m not in MODES:
        raise ModeInconnu(f"mode inconnu : {mode!r} (attendu : {', '.join(MODES)})")
    return m


@dataclass
class ResultatConnaissance:
    id: str
    genre: str
    titre: str
    extrait: str
    source: dict
    provenance: dict
    projet: str | None = None
    score: float | None = None
    score_genre: str | None = None
    rang: int = 0
    horodatage: str | None = None
    extra: dict = field(default_factory=dict)

    def vers_dict(self) -> dict:
        d = asdict(self)
        extra = d.pop("extra")
        d.update(extra)
        # Champs historiques du Memory Center, gardés le temps que les
        # anciens appelants migrent : même valeur, pas d'invention.
        d["type"] = self.genre
        d["title"] = self.titre
        d["snippet"] = self.extrait
        d["justification"] = _justification(self)
        return d


def _justification(r: ResultatConnaissance) -> str:
    ou = r.source.get("chemin") or r.source.get("doc_id") or r.id
    if r.score is None:
        return f"{r.genre} — {ou}"
    return f"{r.genre} — {ou} ({r.score_genre} {r.score:.3f})"


def provenance_document(meta: dict) -> dict:
    """Tout document indexé — note Obsidian comprise, même écrite par
    Hermes OS — est une donnée **non fiable** : il contient du texte
    d'agent ou d'un tiers, et ne devient jamais une consigne."""
    return {"origine": meta.get("origine") or "document", "fiable": False,
            "quarantaine": False, "vault": meta.get("vault"),
            "vault_genre": meta.get("vault_genre"), "chemin": meta.get("chemin"),
            "hos_id": meta.get("hos_id"), "hos_nature": meta.get("hos_nature"),
            **({"confidentiel": True} if meta.get("confidentiel") else {})}


def _document(hit: dict) -> ResultatConnaissance:
    meta = hit.get("metadata") or {}
    est_note = bool(meta.get("vault_id") or str(meta.get("source", "")).startswith("obsidian/"))
    distance, bm25 = hit.get("distance"), hit.get("bm25")
    if hit.get("relevance") is not None:
        score, genre = float(hit["relevance"]), "rerank"
    elif distance is not None:
        # Collection en L2² sur vecteurs normalisés : 1 − d/2 = cosinus.
        score, genre = round(max(0.0, min(1.0, 1.0 - float(distance) / 2)), 4), "cosinus"
    elif bm25 is not None:
        score, genre = round(float(bm25), 4), "bm25"
    else:
        score, genre = None, None
    titre = meta.get("title") or meta.get("source") or meta.get("doc_id") or hit["id"]
    if meta.get("section"):
        titre = f"{titre} › {meta['section']}"
    return ResultatConnaissance(
        id=hit["id"], genre="note" if est_note else "document", titre=str(titre),
        extrait=(hit.get("content") or "")[:1200],
        source={"magasin": "documents", "doc_id": hit["id"], "vault": meta.get("vault"),
                "vault_id": meta.get("vault_id"), "chemin": meta.get("chemin"),
                "hos_id": meta.get("hos_id"), "source": meta.get("source")},
        provenance=provenance_document(meta), projet=meta.get("project_id"),
        score=score, score_genre=genre)


def _souvenir(m: dict) -> ResultatConnaissance:
    return ResultatConnaissance(
        id=str(m["id"]), genre="souvenir", titre=m.get("type") or "souvenir",
        extrait=(m.get("content") or "")[:1200],
        source={"magasin": "souvenirs", "memory_id": m["id"], "project_id": m.get("project_id")},
        provenance={"origine": m.get("origine", "inconnue"),
                    "fiable": not m.get("quarantaine", True),
                    "quarantaine": bool(m.get("quarantaine", True))},
        projet=m.get("project_id"), horodatage=m.get("created_at"))


def _noeud(n) -> ResultatConnaissance:
    props = n.properties or {}
    return ResultatConnaissance(
        id=n.node_id, genre="noeud", titre=n.label or n.node_id, extrait=n.node_type,
        source={"magasin": "graphe", "node_id": n.node_id, "node_type": n.node_type,
                "chemin": props.get("path"), "vault_id": props.get("vault_id"),
                "hos_id": props.get("hos_id")},
        provenance={"origine": "systeme" if n.node_type != "obsidian" else "document",
                    "fiable": n.node_type != "obsidian", "quarantaine": False},
        projet=props.get("projet"))


def rechercher(requete: str, *, mode: str = "hybride", projet: str | None = None,
               pour_agent: bool = False, genres: list[str] | None = None,
               vaults: list[str] | None = None, inclure_quarantaine: bool = False,
               limite: int = 20, echo=None, graphe=None) -> dict:
    """`pour_agent` : la portée et la quarantaine d'un agent (projet +
    global, quarantaine écartée). Sinon la console : sans `projet`, tout ;
    avec, ce projet et le global."""
    mode = normaliser_mode(mode)
    genres = [g for g in (genres or GENRES) if g in GENRES]
    limite = max(1, min(int(limite or 20), 100))
    requete = (requete or "").strip()
    resultats: list[ResultatConnaissance] = []
    indisponibles: list[str] = []
    if not requete:
        return _reponse([], mode, "vide", indisponibles, projet, pour_agent)
    if echo is None and mode != "graphe":
        try:
            from backend.core.agent_registry import get_agent_registry

            echo = get_agent_registry().get("echo")
        except Exception as exc:  # noqa: BLE001 - dit, jamais avalé
            indisponibles.append(f"echo: {type(exc).__name__}")
    tous = projet is None and not pour_agent
    where = {"vault_id": {"$in": list(vaults)}} if vaults else None
    veut_docs = any(g in genres for g in ("document", "note"))

    if echo is not None and veut_docs and mode in ("hybride", "semantique", "mots"):
        try:
            if mode == "semantique":
                hits = echo.recall(requete, n_results=limite, project_id=projet,
                                   tous_projets=tous, where=where)
            elif mode == "mots":
                hits = echo.recall_lexical(requete, n_results=limite, project_id=projet,
                                           tous_projets=tous, where=where)
            else:
                hits = echo.recall(requete, n_results=limite, project_id=projet,
                                   tous_projets=tous, where=where)
                vus = {h["id"] for h in hits}
                hits += [h for h in echo.recall_lexical(requete, n_results=limite,
                                                        project_id=projet, tous_projets=tous,
                                                        where=where) if h["id"] not in vus]
            for h in hits:
                r = _document(h)
                if pour_agent and r.provenance.get("confidentiel"):
                    continue  # marquée par l'opérateur dans l'en-tête de la note : aucun agent, même local
                if r.genre in genres:
                    resultats.append(r)
        except Exception as exc:  # noqa: BLE001
            indisponibles.append(f"documents: {type(exc).__name__}")

    if echo is not None and "souvenir" in genres and mode in ("hybride", "mots") and not vaults:
        try:
            if pour_agent:
                mems = echo.search_memories_pour_agent(requete, n_results=limite,
                                                       project_id=projet)
            else:
                # La console a le droit de tout voir : filtrer ici ce
                # projet + le permanent ne retire rien à un contexte
                # d'agent (lui passe par la requête portée ci-dessus).
                mems = [m for m in echo.search_memories(requete, n_results=limite * 3)
                        if projet is None or m.get("project_id") in (projet, None)][:limite]
            for m in mems:
                r = _souvenir(m)
                if r.provenance["quarantaine"] and not (inclure_quarantaine and not pour_agent):
                    continue
                resultats.append(r)
        except Exception as exc:  # noqa: BLE001
            indisponibles.append(f"souvenirs: {type(exc).__name__}")

    if "noeud" in genres and mode in ("graphe", "hybride") and graphe is not None:
        try:
            # Par mots, pas par la phrase entière : sur les copies des bases
            # (2026-10-16), « site vitrine Hermes OS mission » ne trouvait
            # aucun nœud — aucune étiquette ne contient la requête d'un bloc,
            # alors que la note de mission en porte chacun des mots. Les
            # nœuds se rangent par part de mots retrouvés.
            mots = [m for m in re.findall(r"\w+", requete.casefold()) if len(m) >= 3]
            notes_n = []
            for n in graphe.find_nodes():
                etiquette = (n.label or "").casefold()
                trouves = sum(1 for m in mots if m in etiquette)
                if trouves:
                    notes_n.append((trouves / len(mots), n))
            notes_n.sort(key=lambda t: (-t[0], t[1].label or ""))
            for part, n in notes_n:
                if n.node_type == "obsidian" and vaults and (n.properties or {}).get(
                        "vault_id") not in vaults:
                    continue
                p = (n.properties or {}).get("projet")
                if p and not tous and p != projet:
                    continue
                r = _noeud(n)
                r.score, r.score_genre = round(part, 4), "etiquette"
                resultats.append(r)
                if len([r for r in resultats if r.genre == "noeud"]) >= limite:
                    break
        except Exception as exc:  # noqa: BLE001
            indisponibles.append(f"graphe: {type(exc).__name__}")

    classement = {"semantique": "cosinus", "mots": "bm25_puis_souvenirs",
                  "graphe": "etiquette", "hybride": "par_source"}[mode]
    resultats = resultats[:limite]
    for i, r in enumerate(resultats, start=1):
        r.rang = i
    return _reponse(resultats, mode, classement, indisponibles, projet, pour_agent)


def _reponse(resultats, mode, classement, indisponibles, projet, pour_agent) -> dict:
    return {"results": [r.vers_dict() for r in resultats], "total": len(resultats),
            "mode": mode, "classement": classement,
            "sources_indisponibles": indisponibles,
            "portee": {"projet": projet,
                       "regle": ("agent : ce projet et le global, quarantaine écartée"
                                 if pour_agent else
                                 "console : tout" if projet is None else
                                 "console : ce projet et le global")}}
