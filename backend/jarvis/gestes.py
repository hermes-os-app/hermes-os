"""Agir dans Hermes OS à la voix : le catalogue fermé du chat (`mcp_server/cockpit.py`), un seul geste par phrase.

Le modèle choisit une action et recopie ses paramètres dans ce qu'on lui montre ; il ne compose ni adresse ni identifiant, et n'enchaîne
rien : un travail à plusieurs étapes part vers Hermes Agent. Ce qui lit part aussitôt. Ce qui change attend un « oui », parce qu'une
phrase s'entend de travers ; ce que le catalogue marque « accord » attend en plus le clic de l'opérateur, comme dans le chat.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Awaitable, Callable

logger = logging.getLogger("hermes_os.voice")

#: Ce qui se dit en une phrase. Écrire un document, un plan de film ou du code se fait à l'écran, pas ici.
PERMISES = (
    "routines.lister", "routines.lancer", "routines.suspendre", "routines.reprendre", "automatismes.lister", "automatismes.activer",
    "arsenal.classement", "arsenal.bancs", "arsenal.lancer_banc", "arsenal.arreter_banc", "arsenal.stockage",
    "factory.travaux", "factory.voir", "factory.depuis_phrase", "factory.demarrer", "factory.pause", "factory.dire", "factory.suite",
    "factory.annuler", "factory.fusionner", "studio.projets", "studio.file", "studio.rushes",
    "agenda.creneaux", "agenda.retablir", "mails.trier", "mails.supprimer", "mails.nettoyer", "mails.preparer_reponses", "mails.regles", "mails.regler", "mails.oublier_regle", "mails.desabonner", "mails.relances",
    "mails.relancer", "mails.papiers", "mails.ranger", "mails.repondre", "mails.ecrire", "mails.rendez_vous", "quotidien.rendez_vous",
)
AUCUNE = "aucune"
#: Proposé après lecture d'un mail, jamais choisi sur une phrase : poser un rendez-vous passe par le carnet, qui calcule la date.
_SANS_CHOIX = ("quotidien.rendez_vous",)
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["action", "parametres"], "properties": {
    "action": {"type": "string", "enum": [*(p for p in PERMISES if p not in _SANS_CHOIX), AUCUNE]},
    "parametres": {"type": "array", "maxItems": 5, "items": {
        "type": "object", "additionalProperties": False, "required": ["nom", "valeur"],
        "properties": {"nom": {"type": "string"}, "valeur": {"type": "string"}}}}}}
RESULTAT_MAX = 5000
#: Les listes où se lisent les identifiants : (route, clé de la liste, champs montrés).
_REPERES = (("routine", "/bridge/agent/routines", "elements", ("id", "nom")), ("regle", "/automatismes", "regles", ("id", "phrase", "nom")),
            ("travail", "/factory/travaux", "", ("id", "titre", "statut")), ("projet", "/studio/projets", "projets", ("id", "nom")),
            ("modeles", "/models/ranking", "models", ("model_id",)), ("mail", "/quotidien/mails", "messages", ("id", "de", "objet", "le")))

Lire = Callable[[str], Awaitable[Any]]


def _catalogue() -> dict[str, Any]:
    from backend.mcp_server import cockpit

    return {a.nom: a for a in cockpit.CATALOGUE if a.nom in PERMISES}


def notice() -> str:
    """Stable d'un appel à l'autre : le modèle la garde en cache."""
    return "\n".join(f"{n} : {a.aide}." + (f" Paramètres : {', '.join(f'{k} ({v})' if v else k for k, v in a.parametres.items())}." if a.parametres else "")
                     for n, a in _catalogue().items() if n not in _SANS_CHOIX)


async def reperes(lire: Lire) -> str:
    """Les noms et identifiants du moment, tous lus ensemble. Une liste muette se passe : le geste qui en dépend sera refusé."""
    async def un(genre: str, route: str, cle: str, champs: tuple[str, ...]) -> str:
        try:
            r = await lire(route)
            lignes = (r.get(cle) if cle and isinstance(r, dict) else r) or []
            return f"{genre} : " + " ; ".join(", ".join(str(x.get(c)).replace(";", " ").replace(",", " ")[:80] for c in champs if x.get(c)) for x in lignes[:15] if isinstance(x, dict))
        except Exception as exc:  # noqa: BLE001
            logger.info("repères absents (%s) : %r", genre, exc)
            return ""

    return "\n".join(filter(None, await asyncio.gather(*(un(*r) for r in _REPERES))))


def lire_choix(brut: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """L'action et ses paramètres, mis à la forme que le catalogue attend. `aucune` si rien ne convient."""
    nom = str(brut.get("action") or "")
    a = _catalogue().get(nom)
    if a is None:
        return AUCUNE, {}
    aides = {k.rstrip("*"): v for k, v in a.parametres.items()}
    p: dict[str, Any] = {}
    for x in brut.get("parametres") or []:
        cle, valeur = str(x.get("nom") or "").rstrip("*"), str(x.get("valeur") or "").strip()
        # Le projet se reconnaît dans la phrase : au banc, le modèle écrivait un nom là où il faut un identifiant.
        if cle not in aides or not valeur or cle == "projet_id":
            continue
        if aides[cle].startswith("liste"):
            p[cle] = [v.strip() for v in valeur.split(",") if v.strip()]
        elif valeur.lower() in ("true", "false"):
            p[cle] = valeur.lower() == "true"
        else:
            p[cle] = valeur
    return nom, p


def dater(nom: str, params: dict[str, Any], phrase: str, maintenant: datetime | None = None) -> dict[str, Any]:
    """La période se calcule sur la phrase : au banc, « cette semaine » recopiait la date d'exemple du catalogue (2026-12-27)."""
    from backend.jarvis import dates
    from backend.mobile.commandes import normaliser

    if nom != "agenda.creneaux":
        return params
    reste = {k: v for k, v in params.items() if k not in ("du", "au")}
    maintenant = maintenant or datetime.now()
    if p := dates.periode(normaliser(phrase), maintenant):
        reste |= {"du": max(p[0], maintenant).isoformat(timespec="minutes"), "au": p[1].isoformat(timespec="minutes")}
    return reste


def identifiants_connus(params: dict[str, Any], connus: str) -> bool:
    """Un identifiant qui n'est dans aucune liste montrée a été inventé : le geste ne part pas."""
    vus = {bout.split(", ")[0].strip() for ligne in connus.splitlines() for bout in ligne.split(" : ", 1)[-1].split(" ; ")}
    vises = [str(params[k]) for k in ("routine", "regle", "travail", "projet") if k in params] + list(params.get("modeles") or [])
    vises += [m for m in [*(params.get("mails") or []), *([params["mail"]] if "mail" in params else [])] if m != "infolettres"]
    return all(v in vus for v in vises)


def lecture_seule(nom: str) -> bool:
    from backend.mcp_server import cockpit

    a = _catalogue().get(nom)
    return a is not None and a.risque == cockpit.LECTURE


def _decrire_les_mails(nom: str, params: dict[str, Any], connus: str) -> str:
    """Un « oui » qui supprime doit porter sur des mails nommés : « remettre, 41292 » ne disait rien (essai du 2026-12-30)."""
    if nom == "mails.ranger" and params.get("geste") == "remettre":
        return "Remettre les derniers mails dans ta boîte de réception"
    if nom == "mails.nettoyer":
        lots = {"pubs": "toutes les publicités", "reseaux": "tous les mails des réseaux sociaux", "inutiles": "tous les mails inutiles",
                "tout": "les publicités, les réseaux sociaux et les mails inutiles"}
        vise = lots.get(str(params.get("lot") or ""), f"tous les mails de {params['expediteur']}" if params.get("expediteur") else "")
        return f"Mettre à la corbeille {vise}, sur {params.get('jours') or 30} jours" if vise else ""
    if nom == "mails.regler" and params.get("expediteur"):
        faire = {"jeter": "Toujours mettre à la corbeille", "archiver": "Toujours archiver", "lu": "Toujours marquer lus", "papiers": "Toujours ranger dans Papiers les PDF de"}
        return f"{faire.get(str(params.get('geste')), 'Poser une règle sur')} {'' if params.get('geste') == 'papiers' else 'les mails de '}{params['expediteur']}"
    if nom == "mails.desabonner" and params.get("expediteur"):
        return f"Te désabonner de {params['expediteur']}"
    if nom == "mails.supprimer":
        lignes = {b[0]: b for ligne in connus.splitlines() for bout in ligne.split(" : ", 1)[-1].split(" ; ") if len(b := bout.split(", ")) > 2}
        vus = [f"{lignes[i][1]}, {lignes[i][2]}" for i in params["mails"] if i in lignes]
        if vus:
            reste = f", et {len(params['mails']) - 3} autres" if len(params["mails"]) > 3 else ""
            return f"Mettre à la corbeille {'le mail' if len(params['mails']) == 1 else 'les mails'} de " + " ; de ".join(vus[:3]) + reste
    return ""


def decrire(nom: str, params: dict[str, Any], connus: str = "") -> str:
    """Ce que le « oui » va faire, avec le nom que l'opérateur connaît plutôt qu'un identifiant. Lève si la demande ne tient pas."""
    from backend.mcp_server import cockpit

    if nom not in PERMISES:
        raise cockpit.ActionRefusee("cette action ne se fait pas à la voix")
    a, _, _ = cockpit._preparer(nom, params)
    if nom.startswith("mails.") and (dit := _decrire_les_mails(nom, params, connus)):
        return dit
    dits = []
    for cle, valeur in params.items():
        texte = ", ".join(valeur) if isinstance(valeur, list) else str(valeur)
        for ligne in connus.splitlines():
            for bout in ligne.split(" : ", 1)[-1].split(" ; "):
                if bout.startswith(f"{texte}, "):
                    texte = bout.split(", ")[1]
        dits.append({"True": "oui", "False": "non"}.get(texte, texte))
    return a.aide.split(" ; ")[0] + (f" : {', '.join(dits)}" if dits else "")


async def faire(nom: str, params: dict[str, Any]) -> tuple[bool, str]:
    """`(fait, ce que l'action a rendu)`. Aegis, les choix de la Garde et la trace sont ceux du chat : c'est la même fonction."""
    from backend.mcp_server import cockpit

    if nom not in PERMISES:
        return False, "cette action ne se fait pas à la voix"
    r = await cockpit.cockpit_do(nom, params)
    if not r.get("fait"):
        return False, str(r.get("raison") or "Hermes OS a refusé")
    return True, json.dumps(r.get("resultat"), ensure_ascii=False, default=str)[:RESULTAT_MAX]


def objet(brut: str) -> dict[str, Any]:
    try:
        d = json.loads(brut)
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def dit_fait(nom: str, brut: str) -> str:
    """« C'est fait » laissait croire qu'un mail était parti."""
    r = objet(brut)
    if nom in ("mails.repondre", "mails.ecrire"):
        return f"Le brouillon pour {r.get('a') or 'lui'} est dans ta messagerie. Relis-le et envoie-le toi-même."
    if nom == "mails.ranger":
        n = r.get("fait") or 0
        if n and r.get("geste") == "remettre":
            return f"{n} mail{'s' if n > 1 else ''} de retour dans ta boîte de réception."
        return (f"{n} mail{'s' if n > 1 else ''} rangé{'s' if n > 1 else ''}." + (" Dis « remets-les » pour les ramener." if r.get("defaire") else "")) if n else "Je n'ai rien rangé."
    if nom in ("mails.supprimer", "mails.nettoyer"):
        n = r.get("fait") or 0
        reste = f" Il en reste {r['reste']}, redemande-le-moi pour continuer." if r.get("reste") else ""
        return f"{n} mail{'s' if n > 1 else ''} à la corbeille.{reste} Dis « remets-les » pour les ramener." if n else "Je n'ai rien supprimé."
    if nom == "mails.regler":
        return "C'est noté pour ses prochains mails. Factures et commandes resteront en place."
    if nom == "mails.desabonner":
        return "La demande de désabonnement est acceptée. Ses mails peuvent encore arriver quelques jours."
    if nom == "mails.relancer":
        return f"La relance pour {r['a']} est dans tes brouillons, envoie-la toi-même."
    if nom == "mails.papiers":
        n = r["fait"]
        return f"{n} document{'s' if n > 1 else ''} rangé{'s' if n > 1 else ''} dans Papiers." if n else "Aucun nouveau papier dans tes mails."
    if nom == "mails.preparer_reponses":
        n = r.get("fait") or 0
        return (f"{n} brouillon{'s' if n > 1 else ''} dans ta messagerie, pour {', '.join(b['a'] for b in r['brouillons'])}. Relis-les et envoie-les toi-même."
                if n else "Aucun mail n'attend de réponse.")
    if r.get("chevauche"):
        return f"C'est fait. Attention, tu as déjà {r['chevauche'][0]} à ce moment-là."
    return "C'est fait."


def attend_un_clic(nom: str, params: dict[str, Any]) -> bool:
    from backend.mcp_server import cockpit

    return cockpit.cle_d_accord(nom, params) is not None
