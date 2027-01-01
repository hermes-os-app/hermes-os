"""Surface REST de la qualification — onglet Models → Benchmark.

Délégation mince : handlers d'abord (testables sans HTTP), routeur
ensuite. Depuis le 2026-12-28 ce banc se consulte et ne conseille plus :
le banc par niveaux (`echelle/conseil.py`) est le seul juge d'un rôle.
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from backend.benchmark_suite.qualif import cibles, local
from backend.benchmark_suite.qualif import disponibilite as dispo
from backend.benchmark_suite.qualif.attribution import Attribution
from backend.benchmark_suite.qualif.campagne import (
    QUALIFICATION_EVENTS, CampagneDejaEnCours, get_moteur,
)
from backend.benchmark_suite.qualif.modele import ModeExecution, Niveau

router = APIRouter(prefix="/models/qualification", tags=["qualification"])


def _niveau(v: str) -> Niveau:
    try:
        return Niveau(v)
    except ValueError as exc:
        raise HTTPException(422, f"niveau inconnu {v!r} — {[n.value for n in Niveau]}") from exc


def _modes(vs: Optional[list[str]]) -> Optional[list[ModeExecution]]:
    if not vs:
        return None
    try:
        return [ModeExecution(v) for v in vs]
    except ValueError as exc:
        raise HTTPException(422, f"mode inconnu — {[m.value for m in ModeExecution]}") from exc


async def _harnais_pret(modes: Optional[list[ModeExecution]]) -> Optional[bool]:
    if modes and ModeExecution.HERMES_AGENT not in modes:
        return None
    try:
        from backend.ral.adapters.prerequis_harnais import verifier

        etat = await asyncio.to_thread(verifier)
        return bool(etat.pret)
    except Exception:  # noqa: BLE001
        return None


# ── catalogue et modèles ─────────────────────────────────────────────

def handle_catalogue(modele: str = "") -> dict[str, Any]:
    m = get_moteur()
    cat = m.catalogue
    cible = cibles.cible(modele) if modele else None
    benchmarks = []
    for b in cat.benchmarks.values():
        d = b.as_dict()
        d["licence_acceptee"] = local.licence_acceptee(b.id)
        from backend.benchmark_suite.qualif import preparation

        d["preparation_etat"] = preparation.etat(b)
        if cible is not None:
            # Les seuls modes que le benchmark sait jouer : « non applicable »
            # sur un mode qu'il n'a jamais eu n'apprend rien à l'opérateur.
            d["disponibilite"] = {mo.value: dispo.evaluer(b, mo, cible).as_dict()
                                  for mo in b.modes_supportes()}
        benchmarks.append(d)
    return {"success": True, "benchmarks": benchmarks,
            "roles": [r.as_dict() for r in cat.roles.values()],
            "affectation_config": {k: list(v) for k, v in cat.affectation_config.items()},
            "provisoire": cat.provisoire, "empreinte": cat.empreinte,
            "niveaux": [n.value for n in Niveau], "modes": [mo.value for mo in ModeExecution]}


def handle_modeles() -> dict[str, Any]:
    return {"success": True, "modeles": [
        {"tag": c.tag, "type": c.type.value, "runtime": c.runtime,
         "contexte_servi": cibles.contexte_servi(c.tag) if c.generatif else None}
        for c in cibles.modeles()]}


# ── plan et campagnes ────────────────────────────────────────────────

async def handle_plan(corps: dict[str, Any]) -> dict[str, Any]:
    modes = _modes(corps.get("modes"))
    try:
        p = get_moteur().plan(str(corps.get("modele") or ""), _niveau(str(corps.get("niveau") or "quick")),
                              roles=corps.get("roles") or None, modes=modes,
                              harnais_pret=await _harnais_pret(modes),
                              budget_campagne_s=corps.get("budget_campagne_s"),
                              benchmarks=corps.get("benchmarks") or None)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from exc
    return {"success": True, "plan": p.as_dict()}


async def handle_demarrer(corps: dict[str, Any]) -> dict[str, Any]:
    modes = _modes(corps.get("modes"))
    niveau = _niveau(str(corps.get("niveau") or "quick"))
    if niveau == Niveau.DEEP_AUDIT and not corps.get("confirmer_audit_approfondi"):
        raise HTTPException(422, "DEEP_AUDIT n'est jamais implicite : confirmer_audit_approfondi requis")
    options = {k: corps[k] for k in ("max_tokens", "think", "temperature", "num_ctx",
                                     "budget_campagne_s", "chemin_agent", "attente_bail_s",
                                     "reasoning_effort", "reasoning_budget_tokens")
               if corps.get(k) is not None}
    try:
        cid = get_moteur().demarrer(str(corps.get("modele") or ""), niveau,
                                    roles=corps.get("roles") or None, modes=modes,
                                    options=options, origine="models_center",
                                    harnais_pret=await _harnais_pret(modes),
                                    benchmarks=corps.get("benchmarks") or None)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from exc
    except CampagneDejaEnCours as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"success": True, "campagne_id": cid}


def handle_annuler(cid: str) -> dict[str, Any]:
    return {"success": get_moteur().annuler(cid)}


def handle_active() -> dict[str, Any]:
    return {"success": True, "active": get_moteur().active()}


def handle_campagnes(modele: str = "", limite: int = 50) -> dict[str, Any]:
    return {"success": True, "campagnes": get_moteur().store.campagnes(modele=modele or None,
                                                                       limite=limite)}


def handle_campagne(cid: str) -> dict[str, Any]:
    c = get_moteur().store.campagne(cid)
    if c is None:
        raise HTTPException(404, f"campagne inconnue {cid!r}")
    return {"success": True, "campagne": c}


def handle_items(eid: str) -> dict[str, Any]:
    store = get_moteur().store
    ex = store.execution(eid)
    if ex is None:
        raise HTTPException(404, f"exécution inconnue {eid!r}")
    return {"success": True, "execution": ex, "items": store.items(eid)}


def handle_comparer(ids: list[str]) -> dict[str, Any]:
    """Deux exécutions ne se comparent directement que si benchmark,
    version, mode, liste d'items et champs de comparabilité coïncident.
    Sinon la comparaison est rendue, mais marquée et motivée."""
    store = get_moteur().store
    cat = get_moteur().catalogue
    execs = [store.execution(i) for i in ids]
    if any(e is None for e in execs):
        raise HTTPException(404, "exécution inconnue")
    ref = execs[0]
    ecarts: list[str] = []
    for e in execs[1:]:
        for champ in ("benchmark", "benchmark_version", "mode", "niveau", "items_empreinte"):
            if e[champ] != ref[champ]:
                ecarts.append(f"{champ} : {ref[champ]} ≠ {e[champ]} ({e['id']})")
        try:
            champs = cat.benchmark(ref["benchmark"]).comparabilite
        except KeyError:
            champs = ()
        for c in champs:
            a = ref["runtime"].get(c, (ref["runtime"].get("reglage") or {}).get(c, ref["runner"].get(c)))
            b = e["runtime"].get(c, (e["runtime"].get("reglage") or {}).get(c, e["runner"].get(c)))
            if a != b:
                ecarts.append(f"{c} : {a} ≠ {b} ({e['id']})")
    return {"success": True, "comparable": not ecarts, "ecarts": ecarts, "executions": execs}


# ── attribution ──────────────────────────────────────────────────────

def _attribution() -> Attribution:
    m = get_moteur()
    return Attribution(m.store, m.catalogue)


def handle_roles_modele(modele: str) -> dict[str, Any]:
    return {"success": True, "verdicts": [v.as_dict() for v in _attribution().roles_du_modele(modele)]}


def handle_matrice() -> dict[str, Any]:
    return {"success": True, **_attribution().matrice([c.tag for c in cibles.modeles()])}


def handle_synthese() -> dict[str, Any]:
    return {"success": True, **_attribution().synthese([c.tag for c in cibles.modeles()])}


# ── licences, seuils, préparation ────────────────────────────────────

def handle_accepter_licence(bench: str, corps: dict[str, Any]) -> dict[str, Any]:
    if bench not in get_moteur().catalogue.benchmarks:
        raise HTTPException(404, f"benchmark inconnu {bench!r}")
    try:
        return {"success": True, "acceptation": local.accepter_licence(bench, str(corps.get("raison") or ""))}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def handle_retirer_licence(bench: str) -> dict[str, Any]:
    return {"success": local.retirer_licence(bench)}


def handle_seuil(corps: dict[str, Any]) -> dict[str, Any]:
    cat = get_moteur().catalogue
    role = cat.roles.get(str(corps.get("role") or ""))
    if role is None:
        raise HTTPException(404, "rôle inconnu")
    cle = str(corps.get("cle") or "")
    if cle not in {e.cle for e in role.exigences}:
        raise HTTPException(404, f"exigence inconnue {cle!r} pour {role.id}")
    try:
        local.poser_seuil(role.id, cle, float(corps["valeur"]), str(corps.get("raison") or ""))
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"success": True}


_preparations: dict[str, dict[str, Any]] = {}
_verrou_prep = threading.Lock()


def handle_preparer(bench_id: str, rafraichir: bool = False) -> dict[str, Any]:
    """Geste explicite : environnement, dépôt, données. En arrière-plan,
    une préparation à la fois par benchmark ; le journal est publié."""
    from backend.benchmark_suite.qualif import preparation

    cat = get_moteur().catalogue
    if bench_id not in cat.benchmarks:
        raise HTTPException(404, f"benchmark inconnu {bench_id!r}")
    with _verrou_prep:
        if (_preparations.get(bench_id) or {}).get("statut") == "en_cours":
            raise HTTPException(409, "préparation déjà en cours")
        etat = {"statut": "en_cours", "debut": time.time(), "journal": []}
        _preparations[bench_id] = etat

    def journal(ligne: str) -> None:
        etat["journal"] = (etat["journal"] + [ligne])[-200:]
        try:
            from backend.core.event_hub import get_event_hub

            get_event_hub().publish(QUALIFICATION_EVENTS["preparation"],
                                    {"benchmark": bench_id, "ligne": ligne[:500]})
        except Exception:  # noqa: BLE001
            pass

    def tourner() -> None:
        try:
            etat["rapport"] = asyncio.run(preparation.preparer(cat.benchmark(bench_id), journal=journal,
                                                               rafraichir=rafraichir))
            etat["statut"] = "terminee"
        except Exception as exc:  # noqa: BLE001
            etat["statut"], etat["erreur"] = "echouee", f"{type(exc).__name__}: {exc}"[:2000]
        etat["fin"] = time.time()
        journal(f"préparation {etat['statut']}")

    threading.Thread(target=tourner, name=f"qualif-prep-{bench_id}", daemon=True).start()
    return {"success": True, "statut": "en_cours"}


def handle_etat_preparation(bench_id: str) -> dict[str, Any]:
    from backend.benchmark_suite.qualif import preparation

    cat = get_moteur().catalogue
    if bench_id not in cat.benchmarks:
        raise HTTPException(404, f"benchmark inconnu {bench_id!r}")
    return {"success": True, "etat": preparation.etat(cat.benchmark(bench_id)),
            "tache": _preparations.get(bench_id)}


# ── routeur ──────────────────────────────────────────────────────────

@router.get("/catalogue")
async def get_catalogue(modele: str = Query("")) -> dict[str, Any]:
    return await asyncio.to_thread(handle_catalogue, modele)


@router.get("/modeles")
async def get_modeles() -> dict[str, Any]:
    return await asyncio.to_thread(handle_modeles)


@router.post("/plan")
async def post_plan(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await handle_plan(corps)


@router.post("/campagnes")
async def post_campagne(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await handle_demarrer(corps)


@router.get("/campagnes")
async def get_campagnes(modele: str = Query(""), limite: int = Query(50)) -> dict[str, Any]:
    return handle_campagnes(modele, limite)


@router.get("/campagnes/active")
async def get_active() -> dict[str, Any]:
    return handle_active()


@router.get("/campagnes/{cid}")
async def get_campagne(cid: str) -> dict[str, Any]:
    return handle_campagne(cid)


@router.post("/campagnes/{cid}/annuler")
async def post_annuler(cid: str) -> dict[str, Any]:
    return handle_annuler(cid)


@router.get("/executions/{eid}")
async def get_items(eid: str) -> dict[str, Any]:
    return handle_items(eid)


@router.get("/comparer")
async def get_comparer(ids: str = Query(...)) -> dict[str, Any]:
    return handle_comparer([i for i in ids.split(",") if i])


@router.get("/roles")
async def get_roles_modele(modele: str = Query(...)) -> dict[str, Any]:
    return await asyncio.to_thread(handle_roles_modele, modele)


@router.get("/matrice")
async def get_matrice() -> dict[str, Any]:
    return await asyncio.to_thread(handle_matrice)


@router.get("/synthese")
async def get_synthese() -> dict[str, Any]:
    return await asyncio.to_thread(handle_synthese)


@router.post("/licences/{bench}")
async def post_licence(bench: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return handle_accepter_licence(bench, corps)


@router.delete("/licences/{bench}")
async def delete_licence(bench: str) -> dict[str, Any]:
    return handle_retirer_licence(bench)


@router.post("/seuils")
async def post_seuil(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return handle_seuil(corps)


@router.post("/preparation/{bench}")
async def post_preparation(bench: str, rafraichir: bool = Query(False)) -> dict[str, Any]:
    return handle_preparer(bench, rafraichir)


@router.get("/preparation/{bench}")
async def get_preparation(bench: str) -> dict[str, Any]:
    return await asyncio.to_thread(handle_etat_preparation, bench)
