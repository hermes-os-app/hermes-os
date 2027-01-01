"""REST API routes for skill distribution (HOS-048)."""

from __future__ import annotations

import functools
from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from .skill_cache import SkillCache
from .skill_distributor import SkillDistributor
from .skill_loader import SkillLoader
from .skill_models import (
    SkillDefinition,
    SkillDistribution,
    SkillProfile,
    SkillSelection,
)
from .skill_profiler import SkillProfiler
from .skill_registry import SkillRegistry
from .skill_selector import SkillSelector

# ── Global instances ─────────────────────────────────────────

_registry = SkillRegistry()
_profiler = SkillProfiler()
_cache = SkillCache(max_size=50)
_loader = SkillLoader(_registry)
_selector = SkillSelector(_registry)
from .dependency_resolver import SkillDependencyResolver
_resolver = SkillDependencyResolver(_registry)
_distributor = SkillDistributor(_registry, _selector, _resolver, _loader, _cache, _profiler)


# ── Helper to simulate HTTP routing (pure function interface) ─

def handle_get_skills(category: Optional[str] = None, domain: Optional[str] = None,
                      status: Optional[str] = None, tag: Optional[str] = None) -> dict:
    """GET /skills"""
    skills: list[dict] = []
    for skill in _registry.list_all():
        if category and skill.category.value != category:
            continue
        if domain and skill.domain.value != domain:
            continue
        if status and skill.status.value != status:
            continue
        if tag and tag not in skill.tags:
            continue
        skills.append(_skill_to_dict(skill))
    return {"skills": skills, "count": len(skills), "stats": _registry.stats()}


def handle_get_skill(skill_id: str) -> Optional[dict]:
    """GET /skills/{id}"""
    skill = _registry.get(skill_id)
    if skill is None:
        return None
    instances = _loader.get_loaded(skill_id)
    profile = _profiler.get(skill_id)
    return {
        "skill": _skill_to_dict(skill),
        "instances": len(instances),
        "profile": _profile_to_dict(profile) if profile else None,
    }


def handle_post_select(task_description: str = "", categories: Optional[list[str]] = None,
                       technologies: Optional[list[str]] = None,
                       agent_capabilities: Optional[list[str]] = None,
                       max_skills: int = 10) -> dict:
    """POST /skills/select"""
    selections = _selector.select(
        task_description=task_description,
        categories=categories,
        technologies=technologies,
        agent_capabilities=agent_capabilities,
        max_skills=max_skills,
    )
    return {
        "selections": [_selection_to_dict(s) for s in selections],
        "count": len(selections),
    }


def handle_post_load(skill_id: str, agent_id: str = "", mission_id: str = "") -> dict:
    """POST /skills/load"""
    instance = _loader.load(skill_id, agent_id=agent_id, mission_id=mission_id)
    if instance is None:
        return {"error": f"Skill {skill_id} not found", "loaded": False}
    _cache.put(skill_id)
    return {"instance_id": instance.id, "skill_id": skill_id, "state": instance.load_state.value, "loaded": True}


def handle_post_unload(skill_id: str) -> dict:
    """POST /skills/unload"""
    count = 0
    for inst in _loader.get_loaded(skill_id):
        if _loader.unload(inst.id):
            _cache.evict(skill_id)
            count += 1
    return {"skill_id": skill_id, "unloaded": count}


def handle_get_cache() -> dict:
    """GET /skills/cache"""
    return _cache.stats()


def handle_get_statistics() -> dict:
    """GET /skills/statistics"""
    return {
        "registry": _registry.stats(),
        "cache": _cache.stats(),
        "loader": _loader.stats(),
        "profiler": _profiler.stats(),
        "distributor": _distributor.stats(),
    }


def handle_post_distribute(mission_id: str, agent_tasks: dict) -> dict:
    """POST /skills/distribute"""
    distribution = _distributor.distribute(mission_id, agent_tasks)
    return _distribution_to_dict(distribution)


# ── Serialization helpers ────────────────────────────────────

def _skill_to_dict(s: SkillDefinition) -> dict:
    return {
        "id": s.id, "name": s.name, "version": s.version,
        "category": s.category.value, "domain": s.domain.value,
        "tags": s.tags, "technologies": s.technologies,
        "dependencies": s.dependencies, "status": s.status.value,
        "memory_cost_mb": s.memory_cost_mb, "token_cost_estimate": s.token_cost_estimate,
        "quality_score": s.quality_score, "success_rate": s.success_rate,
        "usage_count": s.usage_count,
    }


def _selection_to_dict(s: SkillSelection) -> dict:
    return {
        "skill_id": s.skill_id, "skill_name": s.skill_name,
        "relevance_score": s.relevance_score, "justification": s.justification,
        "priority": s.priority, "estimated_cost_mb": s.estimated_cost_mb,
        "estimated_tokens": s.estimated_tokens,
    }


def _profile_to_dict(p: SkillProfile) -> dict:
    return {
        "skill_id": p.skill_id, "avg_load_time_ms": p.avg_load_time_ms,
        "avg_memory_mb": p.avg_memory_mb, "avg_tokens": p.avg_tokens,
        "failure_rate": p.failure_rate, "sample_count": p.sample_count,
    }


def _distribution_to_dict(d: SkillDistribution) -> dict:
    return {
        "id": d.id, "mission_id": d.mission_id,
        "agents": len(d.assignments),
        "total_memory_mb": d.total_memory_mb,
        "total_tokens": d.total_tokens,
        "assignments": {
            agent_id: [_selection_to_dict(s) for s in skills]
            for agent_id, skills in d.assignments.items()
        },
    }


# ── HTTP surface ─────────────────────────────────────────────
# Thin delegation to the handlers above (HOS-066B). The distributor and its
# registry/selector/loader/cache/profiler are the module-level instances built
# at the top of this file; create_skill_routes() takes the same object from the
# container so both access paths share one graph.

router = APIRouter(prefix="/skills", tags=["skills"])


def create_skill_routes(distributor: SkillDistributor) -> APIRouter:
    """Bind the container-owned distributor to these routes."""
    global _distributor
    _distributor = distributor
    return router


def _change_les_competences(route):
    """La liste gardee 30 s est relue apres ce geste : une competence posee doit se voir aussitot."""
    @functools.wraps(route)
    async def enveloppe(*args, **kwargs):
        from backend.api.lecture_a_part import oublier

        try:
            return await route(*args, **kwargs)
        finally:
            oublier("competences:")
    return enveloppe


@router.get("")
async def get_skills(
    category: Optional[str] = Query(None),
    domain: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    tag: Optional[str] = Query(None),
) -> dict:
    return handle_get_skills(category, domain, status, tag)


@router.get("/agent")
async def competences_de_l_agent() -> dict:
    """Les competences que porte reellement Hermes Agent (HOS-176).

    `GET /skills` sert le `SkillDistributor`, dont le registre est **vide** :
    zero competence, mesure le 2026-08-26. Pendant ce temps l'agent en
    porte quatre-vingt-une sur le disque, lues par
    `backend/skills/registre.py` depuis HOS-153, et aucun ecran ne les
    montrait.

    Les deux ne sont pas la meme chose et ne sont donc pas fusionnes : le
    distributeur decrit des competences que Hermes OS distribuerait, celles
    d'ici sont ce que le cerveau des missions sait deja faire. Confondre
    les deux ferait croire le distributeur peuple.
    """
    from backend.api.lecture_a_part import lire_a_part

    return await lire_a_part("competences:agent", _competences_de_l_agent, garder_s=30.0)


def _competences_de_l_agent() -> dict:
    """Le parcours du disque, hors de la boucle du serveur (110 ms mesurees)."""
    from backend.skills import provenance as prov
    from backend.skills import registre

    competences = registre.lire()
    groupes = registre.par_domaine(competences)
    # Servie ici plutot que par une route a part : cet appel marche deja
    # l'arbre, et la provenance coute 134 ms mesurees pour soixante-cinq
    # competences, hachage des dossiers compris. Une seconde route la
    # ferait payer deux fois et pourrait la desynchroniser de la liste.
    origines = prov.par_competence(competences)
    inconnue = prov.Provenance(prov.INCONNUE, "non calculee")
    # Item 14 : le niveau de confiance est servi ICI, dans la liste que
    # l'ecran montre, et non par une route a part qu'aucun ecran
    # n'appellerait. Une verification qui echoue se voit sur la ligne de
    # la competence, pas dans un journal que personne n'ouvre.
    from backend.skills import security as sec

    niveaux = sec.evaluer(competences)
    return {
        "total": len(competences),
        "domaines": [
            {
                "nom": domaine,
                "competences": [
                    {
                        "nom": c.nom,
                        "description": c.description,
                        **_origine(origines.get(c.nom, inconnue)),
                        **niveaux[c.nom].as_dict(),
                    }
                    for c in sorted(liste, key=lambda x: x.nom)
                ],
            }
            for domaine, liste in sorted(groupes.items())
        ],
        "confiance": sec.vue(niveaux),
        "racine": str(registre.racine_des_competences()),
        "correlation_impossible": prov.CORRELATION_IMPOSSIBLE,
    }


def _origine(p) -> dict:
    """La categorie **et sa preuve**.

    Rendre la categorie seule en ferait une affirmation d'interface, ce que
    G-27 interdit : l'ecran doit pouvoir dire d'ou il la tient, et un
    lecteur aller verifier le fichier nomme.
    """
    return {
        "provenance": p.categorie,
        "provenance_preuve": p.preuve,
        **({"provenance_conflit": list(p.conflit)} if p.conflit else {}),
    }


@router.get("/observations")
async def observations_de_l_agent(limite: int = Query(200, ge=1, le=1000)) -> dict:
    """Quel Run a mute quelle Skill (G-34, HOS-282).

    La premiere surface produit de la relation etablie en G-32 et observee
    en G-33. Elle ne calcule rien : elle lit ce que l'observateur a note
    chez l'agent, resout chaque etiquette par la relation que Hermes OS a
    elle-meme publiee sur son bus, et joint le Run Ledger pour dire ce
    qu'est le Run.

    Distincte de `/skills/agent`, et les deux ne se remplacent pas :
    `/skills/agent` liste l'**inventaire** installe — soixante-cinq
    competences, avec leur provenance ; celle-ci liste les **mutations**
    observees depuis que le plugin tourne. Une competence de l'inventaire
    n'a de Run que si une mutation lui en attache un, et l'absence reste
    une absence.
    """
    from backend.skills import observations as obs

    return await obs.vue(limite)


@router.get("/gouvernance")
async def gouvernance_du_cycle_de_vie(
    limite: int = Query(200, ge=1, le=1000),
) -> dict:
    """Le dossier du cycle de vie des Skills, VERIFIE (G-35, HOS-283).

    L'agent tient deja ce dossier sur son disque — `.hub/audit.log` et
    `.hub/lock.json` — et rien dans Hermes OS ne le lisait. Cette route ne
    le recopie pas : elle le lit, et **confronte** ce que l'agent a
    enregistre a ce que le disque porte, en recalculant l'empreinte.

    Elle ne declenche rien. `skills.manage install` rend
    `{"installed": true}` dans tous les cas, y compris apres un blocage de
    securite : gouverner une operation qu'on ne peut pas verifier
    reviendrait a signer un compte rendu qu'on n'a pas lu. Le declenchement
    reste DEFER, et sa raison est mesuree — voir §10 de la roadmap.
    """
    from backend.skills import gouvernance

    return gouvernance.vue(limite)


@router.get("/versions")
async def versions_des_skills(
    skill: Optional[str] = Query(None),
    limite: int = Query(200, ge=1, le=1000),
) -> dict:
    """Le ledger de mutations de l'agent, LU (G-42, HOS-303).

    §10 attendait le versioning et le rollback ; le ledger qui les
    porterait (`tools/skill_ledger.py` chez l'agent) existe reellement,
    depuis son commit d'aout, mais rien ne le lisait et le fichier
    `.curator_ledger.jsonl` lui-meme n'existe pas encore sur cette
    installation faute de mutation. Cette route ne fabrique rien : chaque
    entree qu'elle rend EST une ligne que l'agent a ecrite, avec le diff de
    fichiers derive directement de ses `before`/`after`.

    Le declenchement du rollback reste DEFER, meme motif que
    `/skills/gouvernance` pour l'installation : `hermes curator rollback
    <id>` existe cote agent, aucune RPC ne l'expose, et l'invoquer d'ici
    demanderait la meme decision de gouvernance que G-36 a prise pour la
    pose. `rollback_absent_raison` le dit explicitement plutot que de
    laisser un ecran vide le taire.
    """
    from backend.skills import versioning

    return versioning.vue(skill=skill, limite=limite)


@router.post("/installer")
@_change_les_competences
async def installer_une_competence(payload: dict = Body(...)) -> dict:
    """Demander la pose d'une Skill, sous l'autorite d'Aegis (G-36, HOS-285).

    Cette route n'installe rien elle-meme et ne contourne rien. Elle
    soumet l'action a Aegis, transmet au runtime seulement si Aegis
    autorise, puis rend ce que le DISQUE dit — jamais le `installed: true`
    que `skills.manage` rend dans tous les cas, y compris apres un blocage
    du scanner (mesure G-35).

    Le premier appel sur une competence non approuvee rend
    `approbation_requise` et n'ecrit rien : la demande part dans la file
    d'Aegis, ou un humain decide. Une approbation d'Aegis autorise **la
    prochaine tentative identique**, une fois — le second appel la
    consomme. Ce n'est pas un detour : une file qui rejouerait des actions
    stockees aurait besoin d'un repartiteur capable de tout reexecuter, ce
    qu'une barriere de securite ne doit pas posseder.
    """
    from backend.skills import installation

    return installation.installer(str(payload.get("identifiant") or ""))


@router.get("/candidates")
async def candidates_de_skills(
    longueur_max: int = Query(5, ge=2, le=8),
    tours_min: int = Query(3, ge=2, le=1000),
    sources_min: int = Query(2, ge=1, le=1000),
    limite: int = Query(50, ge=1, le=500),
) -> dict:
    """Les suites d'outils que l'agent a réellement rejouées (item 22).

    Lecture seule : aucune candidate n'est posée, ni même proposée. Rend
    aussi la base consignée — « aucune candidate » ne se lit pas pareil
    sur trois tours et sur trois mille. `tours_min` ne descend pas sous 2 :
    une séquence vue une fois n'est pas une fréquence.
    """
    from backend.skills import decouverte

    return decouverte.vue(longueur_max=longueur_max, tours_min=tours_min,
                          sources_min=sources_min, limite=limite)


@router.post("/candidates/proposer")
async def proposer_une_candidate(payload: dict = Body(...)) -> dict:
    """Proposer une candidate à l'opérateur, par la file d'Aegis.

    Même contrat qu'`/installer` : le premier appel dépose la demande et
    n'écrit rien. La séquence est recalculée côté serveur depuis la seule
    `cle` — jamais reprise du corps de la requête. Même approuvée, rien
    n'est écrit sous le foyer de l'agent.
    """
    from backend.skills import decouverte

    return decouverte.proposer(str(payload.get("cle") or ""))


@router.post("/importer")
async def examiner_un_import(payload: dict = Body(...)) -> dict:
    """Examiner une Skill tierce en quarantaine (§9.3 Lot D, item 24).

    `{"source": {"type": "github", "depot": "owner/repo", "chemin": "...",
    "ref": "..."}}` ou `{"source": {"type": "agentskills", "url": ".../SKILL.md"}}`,
    et `inclure_scripts` (faux par défaut). Rien n'est écrit chez l'agent :
    l'archive va dans la quarantaine de Hermes OS, et la réponse est
    l'examen — fichiers gardés, scripts exclus, outils traduits et
    inconnus. Le téléchargement est bloquant : hors de la boucle.
    """
    import asyncio

    from backend.skills import importer

    return await asyncio.to_thread(
        importer.examiner, payload.get("source") or {},
        inclure_scripts=payload.get("inclure_scripts") is True)


@router.get("/importer/{examen_id}")
async def lire_un_import(examen_id: str) -> dict:
    from backend.skills import importer

    try:
        return {"statut": importer.EXAMINEE, **importer.lire_examen(examen_id)}
    except importer.ImportRefuse as exc:
        raise HTTPException(status_code=404, detail=exc.raison) from exc


@router.post("/importer/{examen_id}/installer")
@_change_les_competences
async def installer_un_import(examen_id: str) -> dict:
    """Poser une Skill examinée, par la porte d'Aegis d'`installation`.

    Même contrat qu'`/installer` : premier appel `approbation_requise`,
    rien n'est transmis ; l'accord humain porte sur l'empreinte de CET
    examen. Le résultat confronte ce que l'agent a posé à l'examen.
    """
    import asyncio

    from backend.skills import importer

    return await asyncio.to_thread(importer.installer_examen, examen_id)


@router.post("/banc")
@_change_les_competences
async def lancer_un_banc(payload: dict = Body(...)) -> dict:
    """Mesurer l'impact d'une Skill : la même épreuve avec et sans elle,
    plusieurs essais par bras (§9.3 Lot D, item 23).

    `{"competence", "consigne", "verification", "fichiers"?,
    "fichiers_verification"?, "essais"?, "modele"?, "delai_s"?}`. Rend tout
    de suite le banc `en_cours` ; un seul à la fois (409 sinon). Le foyer
    réel de l'agent n'est pas touché : chaque essai a le sien, jeté après.
    """
    from backend.skills import banc_impact

    try:
        return banc_impact.demarrer(payload)
    except banc_impact.BancRefuse as exc:
        code = 409 if "déjà en cours" in str(exc) else 422
        raise HTTPException(status_code=code, detail=str(exc)) from exc


@router.get("/banc")
async def bancs_d_impact(limite: int = Query(20, ge=1, le=200)) -> dict:
    from backend.skills import banc_impact

    return {"bancs": banc_impact.lister(limite)}


@router.get("/banc/{banc_id}")
async def lire_un_banc(banc_id: str) -> dict:
    from backend.skills import banc_impact

    try:
        return banc_impact.lire(banc_id)
    except banc_impact.BancRefuse as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/signer")
@_change_les_competences
async def signer_des_competences(payload: dict = Body(...)) -> dict:
    """Signer une ou plusieurs competences avec la cle de l'operateur (item 14).

    Meme contrat qu'`/installer` : le premier appel rend
    `approbation_requise` et n'ecrit rien ; l'accord humain dans la file
    d'Aegis autorise la tentative identique suivante, une fois. L'agent
    detient le jeton d'API : sans cette porte, il signerait ses propres
    competences. `{"noms": [...]}` signe un lot sous une seule
    approbation — c'est le chemin de transition des competences deja
    presentes, dont aucune n'est signee.
    """
    from backend.skills import security

    noms = payload.get("noms")
    if isinstance(noms, str):
        noms = [noms]
    if not isinstance(noms, list):
        noms = [payload.get("nom") or ""]
    return security.demander_signature(str(n) for n in noms)


def _brouillon(geste: Callable[[], Any]) -> dict:
    from backend.runtime.execution_lease import BailRefuse
    from backend.skills import depuis_travail

    try:
        resultat = geste()
    except KeyError as exc:
        raise HTTPException(404, "ce brouillon n'existe plus") from exc
    except depuis_travail.BrouillonRefuse as exc:
        raise HTTPException(422, str(exc)) from exc
    except BailRefuse as exc:
        raise HTTPException(409, f"La carte graphique est prise, réessaie après : {exc}") from exc
    except TimeoutError as exc:
        raise HTTPException(504, "Le modèle n'a pas fini en cinq minutes") from exc
    return {"resultat": resultat, "brouillons": depuis_travail.lister()}


@router.get("/brouillons")
def brouillons() -> dict:
    return _brouillon(lambda: None)


@router.post("/brouillons")
def rediger_un_brouillon(payload: dict = Body(...)) -> dict:
    """Tirer une compétence d'un travail réussi ou d'une conversation. Rien n'est posé chez l'agent."""
    from backend.skills import depuis_travail

    return _brouillon(lambda: depuis_travail.rediger(str(payload.get("genre") or ""), str(payload.get("source") or "")))


@router.put("/brouillons/{id_}")
def corriger_un_brouillon(id_: str, payload: dict = Body(...)) -> dict:
    from backend.skills import depuis_travail

    return _brouillon(lambda: depuis_travail.corriger(id_, str(payload.get("texte") or "")))


@router.post("/brouillons/{id_}/installer")
def installer_un_brouillon(id_: str) -> dict:
    from backend.skills import depuis_travail

    return _brouillon(lambda: depuis_travail.installer(id_))


@router.delete("/brouillons/{id_}")
def retirer_un_brouillon(id_: str) -> dict:
    from backend.skills import depuis_travail

    return _brouillon(lambda: depuis_travail.retirer(id_))


@router.get("/cache")
async def get_cache() -> dict:
    return handle_get_cache()


@router.get("/statistics")
async def get_statistics() -> dict:
    return handle_get_statistics()


@router.post("/select")
async def select_skills(payload: dict = Body(default_factory=dict)) -> dict:
    return handle_post_select(
        task_description=payload.get("task_description", ""),
        categories=payload.get("categories"),
        technologies=payload.get("technologies"),
        agent_capabilities=payload.get("agent_capabilities"),
        max_skills=int(payload.get("max_skills", 10)),
    )


@router.post("/load")
async def load_skill(payload: dict = Body(...)) -> dict:
    return handle_post_load(
        skill_id=payload.get("skill_id", ""),
        agent_id=payload.get("agent_id", ""),
        mission_id=payload.get("mission_id", ""),
    )


@router.post("/unload")
async def unload_skill(payload: dict = Body(...)) -> dict:
    return handle_post_unload(payload.get("skill_id", ""))


# 2026-11-13 : `POST /skills/distribute` retirée (dette d'orphelins, aucun appelant).


@router.get("/{skill_id}")
async def get_skill(skill_id: str) -> dict:
    result = handle_get_skill(skill_id)
    if result is None:
        raise HTTPException(404, f"skill {skill_id!r} not found")
    return result
