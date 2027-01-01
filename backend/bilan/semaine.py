"""Le bilan de la semaine (audit E10) : ce qui a été fait, ce qui a échoué, ce qui ne sert pas, une seule proposition.

Tout était déjà mesuré quelque part, mais rien ne le rassemblait. Écrit par des règles, sans modèle : un compte rendu de
faits ne gagne rien à être rédigé, et ne doit rien inventer."""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from backend.core import etat

logger = logging.getLogger("hermes_os.bilan")

LIEUX = {"dashboard": "Foyer", "quotidien": "Quotidien", "conversation": "Conversation", "voice": "Voix", "factory": "Atelier",
         "models": "Arsenal", "neural": "Mémoire", "studio": "Studio", "garde": "Garde", "reglages": "Réglages"}
_verrou = threading.Lock()


def _fichier() -> Path:
    return etat.chemin("usage-ecrans.json")


def _usage() -> dict[str, float]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def noter(ecran: str) -> None:
    """Le dernier jour où un écran a été ouvert ; ni durée, ni contenu. `depuis` date le début du relevé."""
    if ecran not in LIEUX:
        return
    with _verrou:
        u = _usage()
        u.setdefault("depuis", time.time())
        u[ecran] = time.time()
        f = _fichier()
        provisoire = f.with_suffix(".tmp")
        provisoire.write_text(json.dumps(u), encoding="utf-8")
        provisoire.replace(f)


def _pl(n: int, un: str, plusieurs: str) -> str:
    return f"{n} {plusieurs if n > 1 else un}"


#: Une erreur de programme ne dit rien à qui la lit : le Foyer affichait « URLError: <urlopen error [Errno 111]…> » (2026-12-28).
RAISONS = (("Connection refused", "le serveur d'images était arrêté"), ("timed out", "le serveur d'images n'a pas répondu à temps"),
           ("out of memory", "la mémoire de la carte était pleine"), ("No space left", "le disque était plein"))


def en_clair(raison: str) -> str:
    return next((dit for motif, dit in RAISONS if motif.lower() in raison.lower()), raison[:120])


def _conversations(debut: float) -> tuple[list[str], list[str]]:
    from backend.conversation.conversation_store import SqliteConversationStore

    n = sum(1 for c in SqliteConversationStore().list_recent(500, archivees=None)
            if datetime.fromisoformat(str(c["updated_at"])).timestamp() >= debut)
    # Le bilan annonçait « 0 échec » une semaine où le chat en comptait onze (2026-12-30) : il ne regardait que l'Atelier et le Studio.
    from backend.progres import echecs

    rates = [g for g in echecs.ouverts(debut) if set(g["lieux"]) & {"Chat", "Missions"}]
    return ([_pl(n, "conversation avec Hermes", "conversations avec Hermes")] if n else []), [f"{g['titre']} ({g['fois']} fois)" for g in rates[:3]]


def _studio(debut: float) -> tuple[list[str], list[str]]:
    from backend.studio import reveil

    r = reveil.resumer(debut)
    par: dict[str, int] = {}
    for f in r["finis"]:
        par[f["projet"] or "sans projet"] = par.get(f["projet"] or "sans projet", 0) + 1
    faits = [f"{_pl(len(r['finis']), 'rendu', 'rendus')} au Studio ({', '.join(f'{p} : {n}' for p, n in sorted(par.items(), key=lambda x: -x[1])[:3])})"] if r["finis"] else []
    return faits, [f"Studio, {e['identifiant']} : {en_clair(e['raison'])}" for e in r["echecs"][:3]]


def _atelier(debut: float) -> tuple[list[str], list[str]]:
    from backend.factory import service

    faits, echecs = [], []
    travaux = [t for t in service.orchestrateur().store.lister()
               if float(t.get("modifie_le") or 0) >= debut and "/essais-factory/" not in f"{t.get('workspace') or ''}/"]
    finis = [t for t in travaux if t["statut"] == "COMPLETED"]
    if finis:
        faits.append(f"{_pl(len(finis), 'travail livré', 'travaux livrés')} par l'Atelier : {', '.join(str(t['titre'])[:60] for t in finis[:3])}")
    echecs += [f"Atelier, {str(t['titre'])[:80]} : arrêté" for t in travaux if t["statut"] in ("BLOCKED", "FAILED")][:3]
    return faits, echecs


def _dates_conversations(debut: float) -> list[float]:
    from backend.conversation.conversation_store import SqliteConversationStore

    return [datetime.fromisoformat(str(c["updated_at"])).timestamp() for c in SqliteConversationStore().list_recent(500, archivees=None)]


def _dates_studio(debut: float) -> list[float]:
    from backend.studio import reveil

    return [f["le"] for f in reveil.resumer(debut)["finis"]]


def _dates_atelier(debut: float) -> list[float]:
    from backend.factory import service

    return [float(t.get("modifie_le") or 0) for t in service.orchestrateur().store.lister()
            if t["statut"] == "COMPLETED" and "/essais-factory/" not in f"{t.get('workspace') or ''}/"]


#: Ce qui compte pour l'activité d'un jour : sa clé dans la réponse, et les dates (secondes) depuis un instant.
ACTIVITES: dict[str, Callable[[float], list[float]]] = {
    "conversations": _dates_conversations, "rendus": _dates_studio, "travaux": _dates_atelier}


def journees(maintenant: float) -> list[dict[str, Any]]:
    """Les sept derniers jours, aujourd'hui compris, jour civil par jour civil. Une source illisible vaut `None`, pas zéro."""
    aujourdhui = datetime.fromtimestamp(maintenant).date()
    dates = [aujourdhui - timedelta(days=6 - i) for i in range(7)]
    jours: list[dict[str, Any]] = [{"jour": d.isoformat()} for d in dates]
    debut = datetime(dates[0].year, dates[0].month, dates[0].day).timestamp()
    for nom, source in ACTIVITES.items():
        try:
            par: dict[str, int] = {}
            for t in source(debut):
                j = datetime.fromtimestamp(t).date().isoformat()
                par[j] = par.get(j, 0) + 1
            for x in jours:
                x[nom] = par.get(x["jour"], 0)
        except Exception:  # noqa: BLE001 - une source muette se dit, elle n'efface pas les autres
            logger.warning("bilan : jours de %s illisibles", nom, exc_info=True)
            for x in jours:
                x[nom] = None
    return jours


#: Déclaré dans `event_wiring`.
BILAN_EVENTS = {"pret": "bilan.semaine.pret"}

SOURCES: dict[str, Callable[[float], tuple[list[str], list[str]]]] = {"conversations": _conversations, "studio": _studio, "atelier": _atelier}


def _proposition(echecs: list[str], jamais: list[str], pires: list[dict[str, Any]]) -> Optional[dict[str, str]]:
    """Une seule : la plus utile d'abord. Trois propositions n'en font aucune."""
    if pires:
        p = pires[0]
        return {"texte": f"L'écran {LIEUX.get(p['ecran'], p['ecran'])} s'est dégradé : {p['quoi']}. C'est à corriger en premier.", "vue": p["ecran"]}
    if echecs:
        return {"texte": f"Reprendre ce qui a échoué : {echecs[0]}", "vue": "studio" if echecs[0].startswith("Studio") else "factory"}
    if jamais:
        vue = next(v for v, n in LIEUX.items() if n == jamais[0])
        return {"texte": f"{jamais[0]} n'a pas été ouvert depuis deux semaines. Ouvre-le une fois, ou dis-moi de le ranger.", "vue": vue}
    return None


def bilan(maintenant: Optional[float] = None) -> dict[str, Any]:
    fin = maintenant if maintenant is not None else time.time()
    debut = fin - 7 * 86_400
    faits: list[str] = []
    echecs: list[str] = []
    illisibles: list[str] = []
    for nom, source in SOURCES.items():
        try:
            f, e = source(debut)
            faits += f
            echecs += e
        except Exception:  # noqa: BLE001 - une source muette se dit, elle n'efface pas les autres
            logger.warning("bilan : %s illisible", nom, exc_info=True)
            illisibles.append(nom)
    u = _usage()
    # Un relevé de moins de deux semaines ne prouve pas qu'un écran ne sert pas.
    assez = fin - u.get("depuis", fin) >= 14 * 86_400
    jamais = [n for v, n in LIEUX.items() if u.get(v, 0) < fin - 14 * 86_400] if assez else []
    pires: list[dict[str, Any]] = []
    try:
        from backend.ecrans import audit

        d = audit.dernier()
        pires = d.get("pires", []) if d and d["le"] >= debut else []
    except Exception:  # noqa: BLE001
        logger.warning("bilan : audit des écrans illisible", exc_info=True)
    return {"du": debut, "au": fin, "faits": faits, "echecs": echecs, "ecrans_non_ouverts": jamais, "illisibles": illisibles,
            "jours": journees(fin),
            "proposition": _proposition(echecs, jamais, pires)}


def prochain(maintenant: Optional[datetime] = None) -> datetime:
    """Dimanche 18 h : la semaine est finie, la soirée ne l'est pas."""
    t = maintenant or datetime.now()
    d = (t + timedelta(days=(6 - t.weekday()) % 7)).replace(hour=18, minute=0, second=0, microsecond=0)
    return d if d > t else d + timedelta(days=7)


async def boucle_bilan() -> None:
    import asyncio

    from backend.core.event_hub import get_event_hub
    from backend.progres import battements

    while True:
        # Par tranches : une veille du PC fige une longue attente et décalerait l'annonce d'autant.
        cible = prochain()
        while (reste := (cible - datetime.now()).total_seconds()) > 0:
            await asyncio.sleep(min(reste, 600))
        try:
            b = await asyncio.to_thread(bilan)
            battements.battre("bilan")
            if b["faits"] or b["echecs"]:
                get_event_hub().publish(BILAN_EVENTS["pret"], {"faits": len(b["faits"]), "premier": (b["faits"] or b["echecs"])[0]})
        except Exception as e:  # noqa: BLE001
            logger.exception("bilan de la semaine")
            battements.battre("bilan", erreur=f"{type(e).__name__} : {e}")
