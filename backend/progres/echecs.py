"""Le carnet des échecs : la même panne, dite une fois, avec son nombre.

Les échecs existaient déjà, dispersés dans quatre registres que personne ne relit (exécutions, tours du chat, Atelier, erreurs
répétées). Ici on les lit, on retire ce qui change d'une fois à l'autre (chemins, nombres, identifiants) et on regroupe. Aucun modèle :
deux pannes sont la même quand leur message est le même.
"""
from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime
from typing import Any, Iterable, Optional

from backend.rapport_support import assainir
from backend.progres import magasin

JOURS = 30
#: Ce que l'opérateur a voulu n'est pas une panne.
VOULUS = ("annulé par l'opérateur", "arrêté par l'opérateur", "cancelled by")
#: (motif, ce que c'est en clair, nature). `defaut` : du code à corriger ; `ressource` : la machine était pleine ou prise ;
#: `coupure` : Hermes OS s'est arrêté pendant ce temps.
CONNUS: tuple[tuple[str, str, str], ...] = (
    ("processus porteur", "Un travail a été coupé par un arrêt de Hermes OS", "coupure"),
    ("backend s'est arrêté", "Une réponse a été coupée par un arrêt de Hermes OS", "coupure"),
    ("ram insuffisante", "Pas assez de mémoire vive pour le modèle demandé", "ressource"),
    ("no vram admission", "La carte graphique était déjà pleine", "ressource"),
    ("la carte déborderait", "La carte graphique était déjà pleine", "ressource"),
    ("est en pleine conversation", "Hermes parlait à voix haute et gardait la carte", "ressource"),
    ("no_compatible_model", "Aucun modèle installé n'a une fenêtre assez grande", "ressource"),
    ("budget de mission atteint", "Un travail a dépassé le temps prévu", "ressource"),
    ("could not serve", "Un modèle n'a pas pu démarrer", "defaut"),
    ("non servi", "Un modèle n'a pas pu démarrer", "defaut"),
    ("llama-server sert", "Deux demandes se sont disputé le même modèle", "defaut"),
    ("session de rôle perdue", "L'Atelier a perdu la session d'un de ses rôles", "defaut"),
    ("hermes agent exited", "L'agent s'est arrêté sans finir", "defaut"),
    ("increment_en_echec", "Une étape de l'Atelier n'a pas passé ses contrôles", "defaut"),
    ("verdict_invalide", "Un vérificateur de l'Atelier a rendu une réponse illisible", "defaut"),
    ("sans_progression", "L'Atelier tournait en rond", "defaut"),
    ("service_indisponible", "Un service nécessaire à l'Atelier ne répondait pas", "ressource"),
)
_CHANGEANT = re.compile(r"(?:/[\w.\-]+){2,}/?|\b[0-9a-f]{8,}\b|\b[\w]*\d[\w.,:]*\b|'[^']{0,120}'|«[^»]{0,120}»")


def signature(message: str) -> str:
    return hashlib.sha256(" ".join(_CHANGEANT.sub("#", message.lower()).split())[:160].encode()).hexdigest()[:16]


def _quand(brut: Any) -> float:
    try:
        return float(brut)
    except (TypeError, ValueError):
        pass
    try:
        d = datetime.fromisoformat(str(brut))
    except ValueError:
        return 0.0
    # Les tours du chat s'écrivent sans fuseau, en temps universel.
    if d.tzinfo is None:
        from datetime import UTC
        d = d.replace(tzinfo=UTC)
    return d.timestamp()


def _evenements() -> Iterable[tuple[str, str, float]]:
    """`(lieu, message, quand)`."""
    for r in magasin.requete("hermes_os.db", "SELECT raison, cree_le FROM runs WHERE statut IN ('echoue', 'perdu') ORDER BY cree_le DESC LIMIT 3000"):
        yield "Missions", str(r["raison"] or ""), _quand(r["cree_le"])
    for r in magasin.requete("hermes.db", "SELECT raison_fin, debut FROM conversation_tour WHERE statut IN ('erreur', 'interrompu')"):
        yield "Chat", str(r["raison_fin"] or ""), _quand(r["debut"])
    for r in magasin.requete("hermes.db", "SELECT raison_blocage, detail_blocage, modifie_le, workspace FROM factory_travail WHERE statut = 'BLOCKED'"):
        if "/essais-factory/" not in f"{r['workspace'] or ''}/":
            yield "Atelier", f"{r['raison_blocage'] or ''} {r['detail_blocage'] or ''}", _quand(r["modifie_le"])


def _dire(message: str) -> tuple[str, str]:
    bas = message.lower()
    for motif, titre, nature in CONNUS:
        if motif in bas:
            return titre, nature
    return assainir(" ".join(message.split())[:110]), "defaut"


def _chantiers() -> dict[str, dict[str, Any]]:
    from backend.amelioration import service

    return {a["id"]: a for a in service.lister()}


def carnet(maintenant: Optional[float] = None, *, jours: int = JOURS) -> list[dict[str, Any]]:
    """Les pannes des derniers jours, les plus fréquentes d'abord. Une panne dite corrigée revient si elle se reproduit."""
    t = maintenant if maintenant is not None else time.time()
    groupes: dict[str, dict[str, Any]] = {}
    for lieu, message, quand in _evenements():
        if not message.strip() or quand < t - jours * 86_400 or any(v in message.lower() for v in VOULUS):
            continue
        titre, nature = _dire(message)
        # Une panne reconnue se regroupe par ce qu'elle est ; une inconnue, par son message.
        cle = signature(titre if any(titre == t for _, t, _ in CONNUS) else message)
        g = groupes.setdefault(cle, {"id": cle, "titre": titre, "nature": nature, "lieux": [], "fois": 0, "premiere": quand, "derniere": quand,
                                     "exemple": " ".join(message.split())[:400]})
        g["fois"] += 1
        if lieu not in g["lieux"]:
            g["lieux"].append(lieu)
        if quand >= g["derniere"]:
            g["derniere"], g["exemple"] = quand, " ".join(message.split())[:400]
        g["premiere"] = min(g["premiere"], quand)
    dits, chantiers = magasin.lire("echecs", {}), _chantiers()
    for g in groupes.values():
        g["exemple"] = assainir(g["exemple"])
        d = dits.get(g["id"]) or {}
        if d.get("etat") == "en_correction":
            a = chantiers.get(str(d.get("amelioration")), {})
            if a.get("etat") == "installee":
                d = {**d, "etat": "corrige", "le": a.get("fin") or a.get("modifie_le")}
            elif a.get("etat") in (None, "abandonnee", "annulee"):
                d = {**d, "etat": "ouverte"}
        # « Ignorer » tient pour toujours ; « corrigé » seulement tant que la panne ne revient pas.
        revenue = d.get("etat") == "corrige" and g["derniere"] > float(d.get("le") or 0)
        g["etat"] = "revenue" if revenue else d.get("etat") or "ouverte"
        g["amelioration"] = d.get("amelioration") or ""
    return sorted(groupes.values(), key=lambda g: (g["etat"] in ("ignoree", "corrige"), -g["fois"]))


def noter(ident: str, etat: str, **suite: Any) -> dict[str, Any]:
    if etat not in ("ouverte", "ignoree", "corrige", "en_correction"):
        raise ValueError("état inconnu")
    with magasin.verrou:
        d = magasin.lire("echecs", {})
        d[ident] = {**(d.get(ident) or {}), "etat": etat, "le": time.time(), **suite}
        magasin.ecrire("echecs", d)
        return d[ident]


def trouver(ident: str) -> dict[str, Any]:
    g = next((x for x in carnet() if x["id"] == ident), None)
    if g is None:
        raise LookupError("cette panne n'est plus au carnet")
    return g


def ouverts(debut: float) -> list[dict[str, Any]]:
    """Pour le bilan de la semaine : ce qui a échoué depuis, sans ce que l'opérateur a rangé."""
    return [g for g in carnet(jours=max(1, int((time.time() - debut) / 86_400) or 1)) if g["etat"] not in ("ignoree", "corrige")]
