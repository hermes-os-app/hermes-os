"""Memory endpoints — cahier des charges §24.1 (subset: POST /memory,
DELETE /memory/{id}), plus GET /memory to list
entries and POST /memory/index to feed the documentary store — both
needed to exercise the full remember -> index -> recall loop, not just
listed verbatim in the §24.1 sketch. Every operation goes through
EchoAgent, never episodic.py/semantic.py directly.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from backend.agents.echo import EchoAgent
from backend.core.agent_registry import get_agent_registry
from backend.memory.confiance import provenance_de
from backend.memory.episodic import MemoryEntry

router = APIRouter()


class MemoryCreateRequest(BaseModel):
    type: str
    content: str
    tags: list[str] = []
    confidence: float = 1.0
    project_id: str | None = None


class MemoryResponse(BaseModel):
    id: str
    project_id: str | None
    type: str
    content: str
    tags: list[str]
    #: Metadonnee libre, ecrite par l'appelant. **N'autorise rien** :
    #: le filtre de quarantaine ne la lit pas (HOS-249).
    confidence: float
    created_at: str
    # ── Provenance (HOS-250) ─────────────────────────────────────────
    #: Ce qu'il faut pour qu'un operateur sache quoi promouvoir : d'ou
    #: vient la memoire, si elle est en quarantaine, et qui l'a validee.
    #: Sans ces trois champs, la route de promotion existe et personne ne
    #: peut savoir sur quoi l'appeler.
    origine: str | None = None
    en_quarantaine: bool = False
    promu_par: str | None = None
    verifie_le: str | None = None
    # ── Cycle de vie (Lot F) ─────────────────────────────────────────
    etat: str = "actif"
    en_vigueur: bool = True
    valide_jusqu_a: str | None = None
    version: str | None = None
    remplace_par: str | None = None
    utilise_le: str | None = None


class IndexDocumentRequest(BaseModel):
    doc_id: str
    text: str
    metadata: dict = {}
    project_id: str | None = None


class IndexDocumentResponse(BaseModel):
    doc_id: str
    chunks_indexed: int


def _echo() -> EchoAgent:
    return get_agent_registry().get("echo")


def _to_response(entry: MemoryEntry) -> MemoryResponse:
    return MemoryResponse(
        id=entry.id,
        project_id=entry.project_id,
        type=entry.type,
        content=entry.content,
        tags=[t for t in entry.tags.split(",") if t],
        confidence=entry.confidence,
        created_at=entry.created_at.isoformat(),
        origine=entry.origine,
        # Derivee de la provenance, jamais d'une colonne propre : une
        # colonne d'etat serait modifiable sans changer l'origine,
        # c'est-a-dire promouvable sans acteur.
        en_quarantaine=provenance_de(entry).en_quarantaine,
        promu_par=entry.promu_par,
        verifie_le=entry.verifie_le.isoformat() if entry.verifie_le else None,
        etat=entry.etat or "actif",
        en_vigueur=entry.en_vigueur,
        valide_jusqu_a=entry.valide_jusqu_a.isoformat() if entry.valide_jusqu_a else None,
        version=entry.version,
        remplace_par=entry.remplace_par,
        utilise_le=entry.utilise_le.isoformat() if entry.utilise_le else None,
    )


@router.post("/memory")
async def create_memory(request: MemoryCreateRequest) -> MemoryResponse:
    # HOS-249 : cette route est celle d'un **humain** — le Cockpit, un
    # appel direct de l'operateur. `HUMAIN` est dans
    # `ORIGINES_DE_CONFIANCE`, donc ce qui est ecrit ici est utilisable
    # par l'agent sans promotion. C'est la difference avec le chemin MCP,
    # ou c'est le modele qui ecrit depuis ce qu'il a lu.
    from backend.memory.confiance import Origine

    entry = _echo().remember(
        type_=request.type,
        content=request.content,
        tags=request.tags,
        confidence=request.confidence,
        project_id=request.project_id,
        origine=Origine.HUMAIN,
    )
    return _to_response(entry)


class MemoryPromoteRequest(BaseModel):
    """Qui sort cette memoire de quarantaine.

    `promu_par` est **obligatoire et non vide** : la regle de
    `Provenance.promouvoir` est qu'une promotion sans acteur nomme n'est
    pas une promotion.

    ## Ce que ce nom prouve, et ce qu'il ne prouve pas

    Il ne prouve **rien** cryptographiquement : Hermes OS n'a pas de
    mecanisme d'identite humaine, et son conventionnel d'accord humain
    existant — `POST /security/approvals/{id}` — n'en porte pas non plus.
    Ce qui fait foi ici est le **canal** : cette route est servie par
    l'API locale et n'existe pas comme outil MCP, donc l'agent ne peut
    pas l'appeler.

    Le nom est une trace d'audit, pas une preuve. C'est exactement le
    modele de confiance deja retenu pour les approbations Aegis, et
    l'ecrire ici evite qu'on croie a une garantie plus forte.
    """

    promu_par: str

    project_id: str | None = None
    """Scope exact de la memoire a promouvoir (G-2). `None` signifie le
    niveau permanent, jamais "n'importe quel projet" — un appelant qui
    connait le projet doit le nommer explicitement."""


@router.post("/memory/{memory_id}/promote")
async def promote_memory(memory_id: str, request: MemoryPromoteRequest) -> MemoryResponse:
    """Sortir une memoire de quarantaine, en nommant qui l'a decide.

    Une memoire d'origine `AGENT`, `WEB` ou `INCONNUE` n'est jamais
    rendue au chemin agent. Cette route est la seule sortie, et elle est
    humaine par construction : **aucun outil MCP ne l'expose**.

    L'origine initiale n'est pas modifiee — une memoire ecrite par
    l'agent reste `agent` pour toujours. Ce qui change est la confiance,
    et `promu_par` porte la trace de qui en a decide.
    """
    from backend.memory.confiance import PromotionRefusee
    from backend.memory.episodic import DejaPromue

    try:
        entry = _echo().promouvoir(
            memory_id, par=request.promu_par, project_id=request.project_id)
    except PromotionRefusee as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404, detail=f"No memory entry {memory_id!r}") from exc
    except DejaPromue as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _to_response(entry)


@router.get("/memory")
async def list_memory(type: str | None = None, project_id: str | None = None) -> list[MemoryResponse]:
    entries = _echo().list_memories(type_=type, project_id=project_id)
    return [_to_response(e) for e in entries]


@router.delete("/memory/{memory_id}")
async def delete_memory(memory_id: str, response: Response,
                        project_id: str | None = None) -> dict:
    """« Oublie ceci » : la mémoire, ses versions précédentes, une trace
    sans contenu, et la relecture qui le prouve (politique §12).

    Le corps garde sa forme ; le détail est en en-têtes. Une suppression
    que la relecture contredit n'est pas annoncée : c'est une 500."""
    oubli = _echo().oublier(memory_id, project_id=project_id, par="operateur")
    if not oubli["supprimees"] and not oubli["verifie"]:
        raise HTTPException(status_code=404, detail=f"No memory entry {memory_id!r}")
    if not oubli["verifie"]:
        raise HTTPException(status_code=500, detail=(
            f"oubli de {memory_id!r} non vérifié : des versions sont toujours présentes"))
    response.headers["X-Hermes-Oubli-Versions"] = str(len(oubli["supprimees"]))
    if oubli["trace"]:
        response.headers["X-Hermes-Oubli-Trace"] = oubli["trace"]
    return {"deleted": True, "id": memory_id}


class MemoryModifyRequest(BaseModel):
    """Politique §11 : montrer l'ancienne et la nouvelle valeur, puis écrire.

    `apercu=True` rend les deux sans rien écrire. Route **de l'opérateur**
    (aucun outil MCP ne l'expose) : la nouvelle version est donc d'origine
    `HUMAIN`, même si l'ancienne venait de l'agent.
    """

    content: str | None = None
    type: str | None = None
    tags: list[str] | None = None
    project_id: str | None = None
    apercu: bool = False


@router.patch("/memory/{memory_id}")
async def modify_memory(memory_id: str, request: MemoryModifyRequest) -> dict:
    from backend.memory.confiance import Origine

    try:
        return _echo().modifier(
            memory_id, project_id=request.project_id, content=request.content,
            type_=request.type, tags=request.tags, apercu=request.apercu,
            origine=Origine.HUMAIN)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"No memory entry {memory_id!r}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/memory/quarantaine/groupes")
async def quarantine_groups() -> dict:
    """La quarantaine rangée par groupe, avec la raison de chaque proposition.
    Lecture seule : écarter passe par `/memory/{id}/etat`, promouvoir par `/promote`."""
    from backend.memory.tri import grouper

    entrees = [_to_response(e).model_dump(mode="json") for e in _echo().list_memories()]
    return {"groupes": grouper(entrees)}


class MemoryStateRequest(BaseModel):
    etat: str
    project_id: str | None = None


@router.post("/memory/{memory_id}/etat")
async def set_memory_state(memory_id: str, request: MemoryStateRequest) -> MemoryResponse:
    """Marquer obsolète (ou réactiver) sans supprimer : une mémoire obsolète
    explique encore le passé, elle ne pilote plus rien (politique §5, §8)."""
    from backend.memory.episodic import EtatInconnu

    try:
        return _to_response(_echo().changer_etat(
            memory_id, request.etat, project_id=request.project_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"No memory entry {memory_id!r}") from exc
    except EtatInconnu as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class MemoryVerifyRequest(BaseModel):
    par: str
    project_id: str | None = None


@router.post("/memory/{memory_id}/verifier")
async def verify_memory(memory_id: str, request: MemoryVerifyRequest) -> MemoryResponse:
    """L'opérateur confirme qu'une mémoire est toujours vraie (politique §5)."""
    try:
        return _to_response(_echo().verifier(
            memory_id, par=request.par, project_id=request.project_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"No memory entry {memory_id!r}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ── Contradictions (refonte Mémoire, étape 2) : l'opérateur tranche ──

def _contradiction_dto(session, c) -> dict:
    from backend.memory import episodic

    def vue(i):
        e = episodic.get_memory(session, i)
        return None if e is None else {"id": e.id, "content": e.content, "etat": e.etat or "actif",
                                       "created_at": e.created_at.isoformat() if e.created_at else None,
                                       "verifie_le": e.verifie_le.isoformat() if e.verifie_le else None}
    return {"id": c.id, "a": vue(c.a_id), "b": vue(c.b_id), "raison": c.raison, "statut": c.statut,
            "detectee_par": c.detectee_par, "detectee_le": c.detectee_le.isoformat(),
            "gagnant_id": c.gagnant_id}


class ContradictionRequest(BaseModel):
    a_id: str
    b_id: str
    raison: str = ""


class TrancherRequest(BaseModel):
    garder_id: str


def _contradiction_agir(action):
    from backend.memory import contradictions

    try:
        with _echo()._session_factory() as session:
            return _contradiction_dto(session, action(session))
    except contradictions.ContradictionInconnue as exc:
        raise HTTPException(status_code=404, detail="Contradiction inconnue") from exc
    except contradictions.ContradictionInvalide as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/memory/contradictions")
async def list_contradictions() -> list[dict]:
    from backend.memory import contradictions

    with _echo()._session_factory() as session:
        return [_contradiction_dto(session, c) for c in contradictions.ouvertes(session)]


@router.post("/memory/contradictions/detecter")
async def detect_contradictions() -> dict:
    """Une passe du détecteur, lancée par l'opérateur (« Chercher les contradictions ») : Ornith 9B sous bail, bornée
    à 20 paires. La relecture de nuit en fait une aussi : le GPU reste à qui s'en sert."""
    from backend.memory import detecteur_contradictions as det

    async def chat(messages, **kw):
        return await get_agent_registry().ollama_client.chat(messages, **kw)

    with _echo()._session_factory() as session:
        return await det.passe(session, chat)


@router.post("/memory/contradictions")
async def report_contradiction(request: ContradictionRequest) -> dict:
    from backend.memory import contradictions

    return _contradiction_agir(lambda s: contradictions.signaler(
        s, request.a_id, request.b_id, raison=request.raison, par="operateur"))


@router.post("/memory/contradictions/{cid}/trancher")
async def settle_contradiction(cid: str, request: TrancherRequest) -> dict:
    from backend.memory import contradictions

    return _contradiction_agir(lambda s: contradictions.trancher(s, cid, request.garder_id))


@router.post("/memory/contradictions/{cid}/ecarter")
async def dismiss_contradiction(cid: str) -> dict:
    from backend.memory import contradictions

    return _contradiction_agir(lambda s: contradictions.ecarter(s, cid))


@router.get("/memory/{memory_id}/pourquoi")
async def why_remembered(memory_id: str) -> dict:
    """Pourquoi l'agent s'en souvient : combien de fois servi, pour quelles demandes, avec quoi."""
    from backend.memory import episodic, trace_service

    with _echo()._session_factory() as session:
        if episodic.get_memory(session, memory_id) is None:
            raise HTTPException(status_code=404, detail=f"No memory entry {memory_id!r}")
        return trace_service.pourquoi(session, memory_id)


class ToiRequest(BaseModel):
    index: int
    attendu: str
    nouveau: str | None = None


@router.get("/memory/toi")
async def toi() -> list[dict]:
    from backend.memory import toi as toi_mod

    return toi_mod.lire()


@router.get("/memory/toi/deductions")
async def toi_deductions() -> list[dict]:
    from backend.memory import toi as toi_mod

    with _echo()._session_factory() as session:
        return toi_mod.deductions(session)


@router.post("/memory/toi")
async def toi_modifier(request: ToiRequest) -> list[dict]:
    """Corriger (ou, sans `nouveau`, retirer) une ligne du profil, par l'écriture de l'agent."""
    from backend.memory import toi as toi_mod

    try:
        if request.nouveau is None:
            return toi_mod.retirer(request.index, request.attendu)
        return toi_mod.modifier(request.index, request.attendu, request.nouveau)
    except toi_mod.ToiRefuse as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/memory/rappel")
async def recall_candidates(projet: str | None = None, contexte: str = "") -> list[dict]:
    """Ce qui mérite qu'on y revienne : décisions sans suite, souvenirs dormants, à revérifier."""
    from backend.memory import rappel

    with _echo()._session_factory() as session:
        return rappel.candidats(session, projet=projet, contexte=contexte)


@router.get("/memory/agent")
async def agent_memory() -> dict:
    """Ce que Hermes Agent retient de son côté (Lot F, item 39).

    **Lecture seule**, et c'est voulu : ces fichiers sont le magasin de
    l'agent, qu'il réécrit lui-même sous verrou. Hermes OS les montre pour
    que « qu'est-ce que tu sais sur moi ? » ait une réponse complète ; il
    ne les modifie pas.
    """
    from backend.memory.memoire_agent import lire

    return lire()


@router.post("/memory/index")
async def index_document(request: IndexDocumentRequest) -> IndexDocumentResponse:
    chunks = _echo().index_document(
        request.doc_id, request.text, request.metadata, project_id=request.project_id
    )
    return IndexDocumentResponse(doc_id=request.doc_id, chunks_indexed=chunks)


# GET /memory/search n'est plus ici (2026-09-28). Deux implémentations
# répondaient au même chemin : celle-ci (Echo seul) à la racine, celle de
# backend/memory/routes.py (MemoryManager + Echo, `_resultats_echo`) sous
# /api/v1 — la seule que le Cockpit appelle. La seconde contient déjà la
# première ; en garder deux faisait lire le mauvais code à qui cherchait
# « la » recherche mémoire.

@router.get("/memory/project/{project_id}")
async def project_brief(project_id: str) -> dict:
    """A project's memory grouped by the §12 kinds (architecture,
    roadmap, decision, documentation), rather than one flat list — the
    shape an agent needs before starting work on a project."""
    brief = _echo().project_brief(project_id)
    return {
        "project_id": brief.project_id,
        "by_type": brief.by_type,
        "other": brief.other,
        "total": brief.total,
    }


@router.get("/memory/permanent")
async def permanent_memory() -> list[dict]:
    """The permanent level only (§12) — entries belonging to no project.
    Distinct from GET /memory, which filters nothing and therefore mixes
    every project's entries in."""
    return _echo().permanent_memory()


