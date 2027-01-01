"""Tout ce qui attend l'opérateur, en une liste triée par urgence (audit E4, 2026-12-23).

Les demandes vivaient à cinq endroits : Aegis, Atelier, Arsenal, Mémoire, mises à jour. Le téléphone n'en montrait qu'un et
disait « aucune demande » pendant que l'Atelier en comptait dix-huit.

Lecture seule. La liste n'accorde rien et ne juge rien : elle relit les routes que le Cockpit emploie déjà. Seule une demande
d'Aegis se tranche depuis le téléphone, par la commande `approval.accept` / `approval.reject` et sa portée « une action
exacte ». Le reste s'ouvre dans le Cockpit, au bon écran : le téléphone n'a aucune route pour décider à leur place.

Mêmes règles que les écrans du Cockpit :
  * Atelier : accord attendu ou travail bloqué ; un essai de banc bloqué ne demande aucune décision (`rangerAttente`) ;
  * Arsenal : rôle sans modèle, ou proposition différente du modèle en place (`arsenal-canevas.tsx`) ;
  * Hermes OS : les erreurs qui se répètent dans son propre journal (`backend/logging/pannes.py`) ;
  * Mémoire : souvenirs en quarantaine et en vigueur ; mises à jour : disponibles et non bloquées (`aMettreAJour`).
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from backend.mobile.noms import BLOCAGES, pluriel, role

V1 = "/api/v1"
MAINTENANT, BIENTOT, PLUS_TARD = "maintenant", "bientot", "plus_tard"
_ORDRE = {MAINTENANT: 0, BIENTOT: 1, PLUS_TARD: 2}

#: Un projet créé par un banc (`estEssai`, frontend/src/lib/projets.ts).
_ESSAI = re.compile(r"/(qualif/artefacts|essais-factory)/")

#: `None` = la lecture a échoué. Un écran qui confondrait « illisible » et « rien » dirait que rien n'attend.
Lecture = Callable[[str], Awaitable[Optional[Any]]]


def _date(valeur: Any) -> float | None:
    if isinstance(valeur, (int, float)):
        return float(valeur)
    try:
        d = datetime.fromisoformat(str(valeur).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def _ligne(source: str, ident: str, urgence: str, titre: str, detail: str = "", *, depuis: Any = None, vue: str = "",
           onglet: str = "", decision: bool = False) -> dict[str, Any]:
    """`vue` et `onglet` : l'écran du Cockpit où la décision se prend. `decision` : elle peut se prendre dans la liste."""
    return {"id": f"{source}:{ident}", "cible": ident, "source": source, "urgence": urgence, "titre": titre,
            "detail": detail, "depuis": _date(depuis) if depuis is not None else None, "vue": vue, "onglet": onglet,
            "decision": decision}


def d_aegis(demandes: list[dict]) -> list[dict[str, Any]]:
    """Un agent est arrêté tant que l'opérateur n'a pas répondu : toujours en tête."""
    return [_ligne("aegis", str(d.get("id")), MAINTENANT, str(d.get("description") or d.get("action_type") or "Demande d'accord"),
                   " · ".join(str(x) for x in (d.get("target_path"), d.get("reason")) if x),
                   depuis=d.get("created_at"), vue="governance", decision=True)
            for d in demandes if d.get("status", "pending") == "pending" and not d.get("expired")]


#: Le travail n'a encore rien écrit : il montre son plan ou pose sa question.
PLAN_ATTENDU = {"plan_a_valider": "Son plan est prêt. Il attend ton accord avant de coder.",
                "questions": "Il a une question avant de coder."}


def de_l_atelier(travaux: list[dict]) -> list[dict[str, Any]]:
    lignes, essais = [], []
    for t in travaux:
        plan = t.get("statut") == "PAUSED" and t.get("raison_blocage") in PLAN_ATTENDU
        if t.get("archive") or not plan and t.get("statut") not in {"WAITING_APPROVAL", "BLOCKED"}:
            continue
        bloque = t["statut"] == "BLOCKED"
        if bloque and _ESSAI.search(f"{t.get('workspace') or ''}/"):
            essais.append(t)
            continue
        raison = BLOCAGES.get(str(t.get("raison_blocage") or ""), "Le travail est arrêté.") if bloque else (
            PLAN_ATTENDU[t["raison_blocage"]] if plan else "Ton accord est attendu.")
        lignes.append(_ligne("atelier", str(t.get("id")), BIENTOT if bloque else MAINTENANT, str(t.get("titre") or "Travail"),
                             raison, depuis=t.get("modifie_le"), vue="execution", onglet=str(t.get("id") or "")))
    if essais:
        lignes.append(_ligne("atelier", "essais", PLUS_TARD, pluriel(len(essais), "essai de banc arrêté", "essais de banc arrêtés"),
                             "Rien à décider : tu peux les archiver d'un coup.", vue="factory"))
    return lignes


def de_l_arsenal(propositions: list[dict], roles: list[dict]) -> list[dict[str, Any]]:
    lignes = [_ligne("arsenal", f"role-{r.get('role')}", BIENTOT, f"« {role(str(r.get('role')))} » n'a pas de modèle",
                     "Son fichier n'est pas installé : une demande de ce rôle échouera.", vue="roles")
              for r in roles if not r.get("model") or r.get("installe") is False]
    utiles = [p for p in propositions if p.get("etat") == "mieux"]
    if utiles:
        # Une seule ligne : elles se comparent entre elles, et chacune se confirme dans l'Arsenal.
        lignes.append(_ligne("arsenal", "propositions", PLUS_TARD,
                             pluriel(len(utiles), "modèle conseillé pour un rôle", "modèles conseillés pour des rôles"),
                             ", ".join(role(str(p.get("role"))) for p in utiles), vue="roles"))
    return lignes


def de_hermes_os(pannes: list[dict]) -> list[dict[str, Any]]:
    """Trois au plus : une panne en entraîne d'autres, et la première suffit pour la chercher."""
    return [_ligne("panne", str(p.get("endroit")), PLUS_TARD if p.get("finie") else BIENTOT,
                   "Une erreur s'est répétée dans Hermes OS" if p.get("finie") else "Une erreur se répète dans Hermes OS",
                   f"{pluriel(int(p.get('fois') or 0), 'fois', 'fois')} : {p.get('message')}", depuis=p.get("depuis"), vue="system")
            for p in pannes[:3]]


def de_l_essai_de_nuit(essai: dict) -> list[dict[str, Any]]:
    rates = [e for e in essai.get("essais") or [] if e.get("etat") == "echec"]
    return [_ligne("panne", "essai-de-nuit", BIENTOT, "L'essai de cette nuit a échoué",
                   " ; ".join(f"{e['nom']} : {e['dit']}" for e in rates), depuis=essai.get("le"), vue="system")] if rates else []


def de_la_memoire(souvenirs: list[dict]) -> list[dict[str, Any]]:
    n = sum(1 for s in souvenirs if s.get("en_quarantaine") and s.get("etat", "actif") == "actif")
    return [_ligne("memoire", "quarantaine", PLUS_TARD, pluriel(n, "souvenir à relire", "souvenirs à relire"),
                   "Hermes ne s'en sert pas tant que tu ne les as pas gardés. Le tri se fait par groupe.", vue="neural")] if n else []


def des_lecons(vue: dict) -> list[dict[str, Any]]:
    n = len(vue.get("propositions") or [])
    return [_ligne("memoire", "lecons", PLUS_TARD, pluriel(n, "consigne relevée cette nuit", "consignes relevées cette nuit"),
                   "Tirées de tes conversations. Hermes ne les applique que si tu les retiens.", vue="neural")] if n else []


def des_mises_a_jour(vue: dict) -> list[dict[str, Any]]:
    composants = ((vue.get("verification") or {}).get("composants") or {}).values()
    prets = [c for c in composants if c.get("a_jour") is False and c.get("disponible") and not c.get("bloque")]
    return [_ligne("maj", "composants", PLUS_TARD, pluriel(len(prets), "mise à jour disponible", "mises à jour disponibles"),
                   ", ".join(f"{c.get('nom')} {c['disponible']}" for c in prets), vue="system", onglet="maj")] if prets else []


def du_progres(vue: dict) -> list[dict[str, Any]]:
    """Un mécanisme muet, une correction prête, une automatisation proposée : une ligne chacun au plus, pour ne pas noyer le reste."""
    lignes = [_ligne("panne", f"mecanisme-{p['id']}", BIENTOT, p["titre"], p["detail"], depuis=p.get("depuis"), vue="evolution")
              for p in (vue.get("pannes") or [])[:2]]
    if (c := vue.get("correction")) and c.get("prouvee"):
        lignes.append(_ligne("maj", "correction", PLUS_TARD, "Une correction de Hermes OS est prête", str(c.get("titre")), vue="evolution"))
    props = [p for p in vue.get("automatisations") or [] if p.get("etat") == "proposee"]
    if props:
        lignes.append(_ligne("memoire", "automatisations", PLUS_TARD, pluriel(len(props), "automatisation proposée", "automatisations proposées"),
                             str(props[0].get("titre")), vue="evolution"))
    return lignes


async def relever(lire: Lecture, *, complet: bool) -> dict[str, Any]:
    """`complet` : l'appareil a le Cockpit entier. Sans cette portée, il ne voit que les demandes d'Aegis, comme avant."""
    aegis = lire(f"{V1}/security/approvals?status=pending")
    if complet:
        a, travaux, propositions, modeles, souvenirs, maj, pannes, essai, lecons, progres = await asyncio.gather(
            aegis, lire(f"{V1}/factory/travaux"), lire(f"{V1}/banc/conseils"),
            lire(f"{V1}/system/models"), lire(f"{V1}/memory"), lire(f"{V1}/maj"),
            lire(f"{V1}/logs/pannes"), lire(f"{V1}/system/essai-de-nuit"), lire(f"{V1}/assistant/corrections"),
            lire(f"{V1}/progres"))
    else:
        a, travaux, propositions, modeles, souvenirs, maj, pannes, essai, lecons, progres = await aegis, [], {}, {}, [], {}, [], {}, {}, {}
    lignes: list[dict[str, Any]] = []
    illisibles: list[str] = []
    for nom, brut, composer in (
        ("Aegis", a, lambda: d_aegis(a)),
        ("Hermes OS", pannes, lambda: de_hermes_os(pannes)),
        ("Essai de nuit", essai, lambda: de_l_essai_de_nuit(essai)),
        ("Atelier", travaux, lambda: de_l_atelier(travaux)),
        ("Arsenal", None if propositions is None or modeles is None else True,
         lambda: de_l_arsenal(propositions.get("conseils") or [], modeles.get("roles") or [])),
        ("Mémoire", souvenirs, lambda: de_la_memoire(souvenirs)),
        ("Consignes", lecons, lambda: des_lecons(lecons)),
        ("Progrès", progres, lambda: du_progres(progres)),
        ("Mises à jour", maj, lambda: des_mises_a_jour(maj)),
    ):
        try:
            if brut is None:
                raise ValueError("lecture impossible")
            lignes += composer()
        except (AttributeError, KeyError, TypeError, ValueError):
            illisibles.append(nom)
    # Un travail qui attend l'accord d'Aegis est déjà dans la liste, par sa demande : compté deux fois, « 3 » devenait « 5 » (2026-12-31).
    demandes = {str(d.get("task_id")) for d in a or [] if d.get("status", "pending") == "pending" and not d.get("expired")} if isinstance(a, list) else set()
    lignes = [x for x in lignes if not (x["source"] == "atelier" and x["urgence"] == MAINTENANT and x["cible"] in demandes)]
    lignes.sort(key=lambda x: (_ORDRE[x["urgence"]], x["depuis"] or float("inf")))
    return {"lignes": lignes, "illisibles": illisibles, "partiel": not complet,
            # Ce que la pastille compte : « plus tard » n'y entre pas, sinon elle ne s'éteindrait jamais.
            "compte": sum(1 for x in lignes if x["urgence"] != PLUS_TARD)}
