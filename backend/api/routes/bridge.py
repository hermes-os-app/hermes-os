"""Ce que le runtime agentique sait réellement faire, servi au cockpit (HOS-265).

Deux routes, et chacune a un appelant frontend réel — c'est la condition
posée par la règle anti-orphelin (`test_pas_de_backend_orphelin.py`), et
elle existe parce que HOS-235 a déjà livré huit routes correctes sur une
surface que personne ne montait : `GET /api/v1/operations` rendait `404`
alors que ses tests passaient, parce qu'ils montaient le routeur eux-mêmes.

Lecture et rafraîchissement, rien d'autre. Le pont ne décide rien : il
rapporte une **mesure** — quelles méthodes le gateway de Hermes Agent
répond réellement — et Hermes OS garde toutes ses autorités.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.bridge import HermesAgentBridge

router = APIRouter(tags=["bridge"])

#: Un pont par processus. Il ne porte aucun état de décision — seulement un
#: verrou, un cache de négociation et la connexion au gateway — donc le
#: partager est sans risque, et en ouvrir deux coûterait deux fois les
#: skills chargées et deux découvertes MCP pour un runtime qui n'a qu'un
#: seul état sur le disque.
_pont = HermesAgentBridge()


def pont() -> HermesAgentBridge:
    """Le pont partagé. Exposé pour que `vue_agent` parle au même.

    Une fonction plutôt que l'attribut : un second `HermesAgentBridge()`
    créé ailleurs ouvrirait un second gateway sans que rien ne le dise.
    """
    return _pont


@router.get("/bridge/capabilities",
            summary="Capacités réellement négociées avec Hermes Agent")
async def capacites() -> JSONResponse:
    """Ce que le runtime installé sert, mesuré et non supposé.

    Servi depuis le cache tant que l'empreinte du runtime n'a pas changé ;
    mettre l'agent à jour la change et force une nouvelle mesure.
    """
    return JSONResponse((await asyncio.to_thread(_pont.negocier)).as_dict())


@router.get("/bridge/api/capabilities",
            summary="Répertoire des capacités HTTP exposées à l'interface")
async def repertoire_capacites(request: Request) -> JSONResponse:
    """Décrire la surface REST réellement montée dans l'application.

    Le frontend dispose ainsi d'un contrat découvrable pour le feature
    gating, les diagnostics et les futures intégrations. Les routes
    d'infrastructure sont décrites sans exposer d'implémentation interne,
    et les propriétés sont dérivées du routeur FastAPI réellement monté.
    """
    entries: list[dict[str, object]] = []
    for route in request.app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None)
        if not isinstance(path, str) or not isinstance(methods, set):
            continue
        if path.startswith("/openapi") or path.startswith("/docs") or path.startswith("/redoc"):
            continue
        endpoint = getattr(route, "endpoint", None)
        entries.append({
            "path": path,
            "methods": sorted(str(method) for method in methods),
            "name": str(getattr(endpoint, "__name__", "")),
            "summary": str(getattr(route, "summary", "") or ""),
            "tags": list(getattr(route, "tags", ()) or ()),
        })

    entries.sort(key=lambda item: (str(item["path"]), ",".join(item["methods"])))
    return JSONResponse({
        "capabilities": entries,
        "total": len(entries),
    })


@router.get("/bridge/agent", summary="Ce que le cerveau agentique porte")
async def vue_agent_complete() -> JSONResponse:
    """Sessions, outils, profils, délégation et routines en une lecture.

    Une seule route parce que le gateway coûte six secondes à froid : cinq
    appels frontend séparés rouvriraient la même connexion cinq fois.
    """
    from backend.services import vue_agent

    # Hors de la boucle : ouvrir le gateway prend des secondes, et un gateway refusé en prenait 25 pendant
    # lesquelles plus aucune route ne répondait (test_smoke_live_server, 2026-10-23).
    return JSONResponse(await asyncio.to_thread(vue_agent.vue_bornee))


@router.api_route("/relais-agent/{jeton}/{chemin:path}", methods=["GET", "POST"],
                  include_in_schema=False)
async def relais_agent(jeton: str, chemin: str, request: Request):
    """Le relais d'inférence de Hermes Agent (`backend/runtime/relais_agent.py`).

    Hors du schéma : son seul appelant est le processus de l'agent, jamais
    le cockpit. Exempté de `GardeJeton` (`PREFIXE`) et gardé par son propre
    jeton de session — voir le module pour pourquoi.
    """
    from backend.runtime import sous_agents
    from backend.runtime.relais_agent import relayer

    if jeton == sous_agents.CLE:
        return await sous_agents.relayer(chemin, request.method, await request.body(), request.client.host if request.client else "")
    return await relayer(jeton, chemin, request.method, dict(request.headers),
                         await request.body(),
                         request.client.host if request.client else "")


@router.get("/bridge/agent/permissions",
            summary="Ce que Hermes OS a répondu quand l'agent a demandé à écrire")
async def permissions() -> JSONResponse:
    """Observation seule : la décision reste dans l'adaptateur ACP.

    Le contrôle agit vraiment — mesuré, deux refus sur un seul tour — et
    n'avait aucun témoin. Un refus visible ici ne prouve pas qu'une
    écriture a été empêchée : le terminal de l'agent ne demande aucune
    permission, et il peut réessayer par là.
    """
    from backend.security import journal_permissions

    return JSONResponse(journal_permissions.decisions())


@router.get("/bridge/agent/boucles",
            summary="Les boucles d'outils repérées dans les tours de l'agent")
async def boucles() -> JSONResponse:
    """Observation seule (§9.3 Lot E, item 27) : aucune n'a interrompu un
    tour, et aucune ne le pouvait."""
    from backend.agents.boucles_outils import journal

    return JSONResponse({"alertes": journal()})


def _routine(appel):
    """Une écriture de routine : refus de politique en 422, refus du
    runtime en 502 — jamais un 200 qui laisserait croire à l'effet."""
    from backend.services.routines_agent import RoutineRefusee

    try:
        return JSONResponse(appel())
    except RoutineRefusee as exc:
        return JSONResponse({"statut": "refusee", "raison": str(exc)}, status_code=422)
    except RuntimeError as exc:
        return JSONResponse({"statut": "echec", "raison": str(exc)}, status_code=502)


@router.get("/bridge/agent/routines",
            summary="Les routines de l'agent, leur approbation et le ticker")
async def routines() -> JSONResponse:
    from backend.services import routines_agent

    return JSONResponse(await asyncio.to_thread(routines_agent.vue))


@router.post("/bridge/agent/routines",
             summary="Créer une routine de l'agent (accord d'Aegis requis)")
async def creer_routine(corps: dict | None = None) -> JSONResponse:
    from backend.services import routines_agent

    c = corps or {}
    return await asyncio.to_thread(_routine, lambda: routines_agent.creer(
        str(c.get("nom") or ""), str(c.get("horaire") or ""), str(c.get("consigne") or "")))


@router.post("/bridge/agent/routines/briefing",
             summary="Créer le briefing quotidien (accord d'Aegis requis)")
async def creer_briefing(corps: dict | None = None) -> JSONResponse:
    from backend.services import briefing

    heure = str((corps or {}).get("heure") or "08:00")
    try:
        briefing.horaire_quotidien(heure)
    except ValueError as exc:
        return JSONResponse({"statut": "refusee", "raison": str(exc)}, status_code=422)
    return await asyncio.to_thread(_routine, lambda: briefing.creer(heure))


@router.post("/bridge/agent/routines/{job_id}/{geste}",
             summary="Approuver, suspendre, reprendre ou lancer maintenant une routine")
async def geste_routine(job_id: str, geste: str) -> JSONResponse:
    from backend.services import routines_agent

    gestes = {"approuver": routines_agent.approuver, "suspendre": routines_agent.suspendre,
              "reprendre": routines_agent.reprendre,
              "lancer": routines_agent.declencher}
    if geste not in gestes:
        return JSONResponse({"statut": "refusee", "raison": f"geste inconnu : {geste}"},
                            status_code=404)
    return await asyncio.to_thread(_routine, lambda: gestes[geste](job_id))


@router.delete("/bridge/agent/routines/{job_id}", summary="Supprimer une routine")
async def supprimer_routine(job_id: str) -> JSONResponse:
    from backend.services import routines_agent

    return await asyncio.to_thread(_routine, lambda: routines_agent.supprimer(job_id))


@router.get("/bridge/agent/briefing", summary="Le dernier briefing quotidien")
async def dernier_briefing() -> JSONResponse:
    from backend.services import briefing

    return JSONResponse({"briefing": briefing.dernier()})


@router.get("/bridge/agent/briefing/audio", summary="Le dernier briefing, dit par la voix du contexte briefing")
async def audio_briefing():
    from fastapi.responses import FileResponse

    from backend.services import briefing

    chemin = briefing.audio()
    if chemin is None:
        return JSONResponse({"detail": "aucun briefing dit"}, status_code=404)
    return FileResponse(chemin, media_type="audio/ogg" if chemin.suffix == ".ogg" else "audio/wav")


@router.get("/bridge/agent/sessions/{cle}/historique",
            summary="Les messages d'une session stockée")
async def historique(cle: str) -> JSONResponse:
    """Lecture. L'activation prealable n'ecrit rien (mesure G-18)."""
    from backend.services import vue_agent

    return JSONResponse(await asyncio.to_thread(vue_agent.historique, cle))


@router.post("/bridge/agent/sessions/{cle}/titre",
             summary="Demander à l'agent de renommer une session")
async def renommer(cle: str, corps: dict | None = None) -> JSONResponse:
    from backend.services import mutations_agent

    titre = str((corps or {}).get("titre") or "")
    return JSONResponse(await asyncio.to_thread(mutations_agent.renommer_session, cle, titre))


@router.post("/bridge/agent/toolsets/{nom}",
             summary="Activer ou désactiver un toolset du cerveau")
async def basculer_toolset(nom: str, corps: dict | None = None) -> JSONResponse:
    """Écrit `config.yaml` côté agent — donc porte sur les missions.

    Le premier appel fige les défauts du jour dans le fichier : le
    round-trip YAML matérialise les toolsets implicites. Rien n'est perdu.
    """
    from backend.services import mutations_agent

    actif = bool((corps or {}).get("actif"))
    return JSONResponse(await asyncio.to_thread(mutations_agent.basculer_toolset, nom, actif))


@router.post("/bridge/agent/sessions/{cle}/brancher",
             summary="Demander à l'agent de brancher une session")
async def brancher(cle: str, corps: dict | None = None) -> JSONResponse:
    """La seule mutation intégrée, et elle appartient à l'agent (G-18).

    Hermes OS n'ouvre pas `state.db` : il demande. Un refus du runtime
    revient en `200` avec `applique: false` et sa raison — c'est un
    résultat, pas une panne, et l'interface doit pouvoir le distinguer
    d'une erreur de transport.
    """
    from backend.services import mutations_agent

    titre = str((corps or {}).get("titre") or "")
    return JSONResponse(await asyncio.to_thread(mutations_agent.brancher_session, cle, titre))


@router.post("/bridge/capabilities/refresh",
             summary="Re-négocier maintenant")
async def rafraichir() -> JSONResponse:
    """Relance une vraie négociation contre le gateway (~4 s mesurées).

    Utile quand la configuration de l'agent a changé sans que sa version
    bouge — un serveur MCP ajouté, un toolset activé — car l'empreinte
    seule ne l'aurait pas vu.
    """
    return JSONResponse((await asyncio.to_thread(lambda: _pont.negocier(forcer=True))).as_dict())


@router.get("/bridge/agent/skills/catalogue",
            summary="Une page du hub de Skills")
async def skills_catalogue(page: int = 1) -> JSONResponse:
    """Le hub distant — 5493 entrées mesurées — et non l'installation.

    Population distincte de `/skills` : les deux ne se recouvrent qu'à la
    marge, et les afficher ensemble laisserait croire qu'une entrée du
    catalogue est installée.
    """
    from backend.services import vue_skills

    return JSONResponse(vue_skills.catalogue(page))


@router.get("/bridge/agent/skills/recherche",
            summary="Chercher une Skill dans le hub")
async def skills_recherche(q: str = "") -> JSONResponse:
    from backend.services import vue_skills

    return JSONResponse(vue_skills.rechercher(q))


@router.get("/bridge/agent/skills/detail",
            summary="Le détail d'une entrée du catalogue")
async def skills_detail(nom: str = "") -> JSONResponse:
    """`connu: false` n'est pas une panne : le hub ignore ce nom.

    Une Skill installée hors hub tombe là, et l'interface doit le dire
    plutôt que d'ouvrir un panneau vide.
    """
    from backend.services import vue_skills

    return JSONResponse(vue_skills.detail(nom))
