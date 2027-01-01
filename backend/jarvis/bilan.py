"""Le bilan du soir : ce que la journée a donné, demain, et ce qui attend une décision, en une minute à voix haute.

Des faits relus à leur source, aucun modèle : un bilan inventé serait pire que pas de bilan. Une source muette se tait.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from backend.jarvis import dates, maison, meteo
from backend.jarvis.carnet import carnet

logger = logging.getLogger("hermes_os.voice")

ANNONCE = "Ton bilan du soir est prêt. Dis « fais-moi le bilan » pour l'écouter."


def _n(n: int, mot: str, pluriel: str = "") -> str:
    return f"{n} {mot}" if n < 2 else f"{n} {pluriel or mot + 's'}"


async def _travaux(lire: Callable[[str], Awaitable[Any]], minuit: float) -> list[str]:
    r = await lire("/factory/travaux")
    liste = r if isinstance(r, list) else r.get("travaux") or []
    finis = [t for t in liste if t.get("statut") == "COMPLETED" and _instant(t.get("modifie_le")) >= minuit]
    return [f"L'Atelier a fini {_n(len(finis), 'travail', 'travaux')} : {', '.join(str(t.get('titre') or '')[:60] for t in finis[:3])}."] if finis else []


def _instant(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        try:
            return datetime.fromisoformat(str(v)).timestamp()
        except ValueError:
            return 0.0


async def _studio(lire: Callable[[str], Awaitable[Any]], minuit: float) -> list[str]:
    nuit = await lire("/studio/night")
    r = nuit.get("rapport") or {}
    if nuit.get("en_cours"):
        return ["La file du Studio tourne encore."]
    if _instant(r.get("fin")) < minuit:
        return []
    compte = r.get("compte") or {}
    def n(*etats: str) -> int:
        return sum(int(compte.get(e) or 0) for e in etats)

    # « indetermine » : rendu, pas relu. Ni une réussite ni un échec, et ça se dit (`file_de_nuit.EtatDuPlan`).
    bouts = [t for k, t in ((n("retenu"), _n(n("retenu"), "rendu retenu", "rendus retenus")),
                            (n("indetermine", "rendu"), f"{_n(n('indetermine', 'rendu'), 'rendu')} à regarder"),
                            (n("rejete"), _n(n("rejete"), "rendu rejeté", "rendus rejetés")),
                            (n("echoue", "abandonne"), _n(n("echoue", "abandonne"), "échec"))) if k]
    return [f"Au Studio aujourd'hui : {', '.join(bouts)}."] if bouts else []


async def _accords(lire: Callable[[str], Awaitable[Any]], minuit: float) -> list[str]:
    # Illisible n'est pas « rien n'attend » : `maison.dire` le dit.
    return await maison.dire("accords", lire)


async def _mails(lire: Callable[[str], Awaitable[Any]], minuit: float) -> list[str]:
    r = await lire("/quotidien/mails")
    attendent = [m for m in r.get("messages") or [] if m.get("classe") == "repondre"]
    return [f"{_n(len(attendent), 'mail attend', 'mails attendent')} ta réponse, dont celui de {attendent[0]['de']}."] if attendent else []


def _plat_du(jour: datetime) -> str:
    from backend.quotidien import semaine

    try:
        v = semaine.lire(semaine.cle_de(jour.date()))
        return next((str((j["repas"] or {}).get("plat") or "") for j in v["jours"] if j["date"] == jour.date().isoformat()), "")
    except (OSError, ValueError, KeyError) as exc:
        logger.info("bilan : menu illisible : %r", exc)
        return ""


async def composer(maintenant: datetime | None = None, lire: Callable[[str], Awaitable[Any]] = maison._lire) -> tuple[str, list[str]]:
    """(ce qui se dit, les lignes de la carte)."""
    maintenant = maintenant or datetime.now()
    minuit = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
    demain = minuit + timedelta(days=1)
    c = carnet()

    async def sur(f: Callable[..., Awaitable[list[str]]]) -> list[str]:
        try:
            return await f(lire, minuit.timestamp())
        except Exception as exc:  # noqa: BLE001 — une source muette n'empêche pas le reste du bilan
            logger.info("bilan : source muette (%s) : %r", f.__name__, exc)
            return []

    async def ciel() -> list[str]:
        try:
            return [(await meteo.previsions(c.options()["ville_meteo"])).phrase(1)]
        except meteo.MeteoIndisponible:
            return []

    travaux, studio, accords, mails, temps = await asyncio.gather(sur(_travaux), sur(_studio), sur(_accords), sur(_mails), ciel())
    jour = [*travaux, *studio]
    evts = c.evenements(demain.timestamp(), (demain + timedelta(days=1)).timestamp())
    lignes = [f"{dates.lisible(datetime.fromtimestamp(e['debut']), maintenant)} : {e['titre']}" for e in evts]
    rappels = [r for r in c.rappels("rappel") if r["echeance"] < (demain + timedelta(days=1)).timestamp()]
    plat = await asyncio.to_thread(_plat_du, demain)
    suite = [f"Demain à l'agenda : {'. '.join(lignes)}." if lignes else "Rien à l'agenda demain."]
    if rappels:
        suite.append(f"{_n(len(rappels), 'rappel').capitalize()} : {', '.join(r['texte'] for r in rappels[:3])}.")
    suite += [f"Demain, c'est l'anniversaire de {a['nom']}." for a in c.anniversaires_du(demain)]
    if plat:
        suite.append(f"Demain soir, c'est {plat}.")
    attente = accords or ["Je n'arrive pas à lire les accords en attente."]
    phrases = ["Voici ton bilan.", *(jour or ["Rien de terminé aujourd'hui dans Hermes OS."]), *suite, *temps, *mails, *attente]
    return " ".join(phrases), [*jour, *suite[:1], *suite[1:], *temps, *mails, *attente]
