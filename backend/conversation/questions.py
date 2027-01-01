"""Les questions à choix que l'agent pose au milieu d'un tour (demande de l'opérateur, 2026-12-24).

L'agent sait déjà le faire : son outil `clarify` (cinq questions au plus, quatre choix chacune, la recommandation en tête). Il manquait
notre moitié. Faute d'annoncer `elicitation.form`, ses questions arrivaient comme des demandes de permission, jugées par Aegis.

Ici, la question s'annonce dans le flux du tour et attend une réponse : un choix, plusieurs, ou les mots de l'opérateur (« Autre »).
Sans écran qui écoute (mission, rôle de la Factory), elle est passée aussitôt : personne ne répondrait.
"""
from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import dataclass
from typing import Any, Optional

#: Juste sous `agent.clarify_timeout` (900 s) : la carte se ferme avant que l'agent n'abandonne de son côté.
ATTENTE_S = 880.0
REPONSE_MAX = 4000
_RECOMMANDE = "(Recommended)"
#: « Tu veux que je regarde tes mails ? » : lire ne demande aucun accord, et l'opérateur vient de le demander. Une phrase qui offre un
#: vrai choix (« … ou … ») reste une question.
_PEUX_JE_LIRE = re.compile(
    r"\s*(?:est-ce que )?(?:(?:tu (?:veux|souhaites|voudrais)|(?:veux|souhaites|voudrais)-tu) que je|dois-je|(?:je peux|puis-je)) "
    r"(?:(?:d'abord|directement|te|les?|la) |l')*(?:regard|consult|vérifi|list|lis|lire|relis|relire)\w*\b(?!.*\bou\b)[^\n]{0,160}", re.I)
OUI_LIS = "Oui. Lire ne demande jamais d'accord : fais-le maintenant et réponds à la question."


@dataclass
class _Attente:
    futur: asyncio.Future
    boucle: asyncio.AbstractEventLoop
    multiple: bool


_attentes: dict[str, _Attente] = {}


def lire(params: dict[str, Any]) -> dict[str, Any]:
    """La question telle que l'écran la montre, sans le mot anglais que l'agent colle à sa préférée."""
    schema = (((params.get("requestedSchema") or {}).get("properties") or {}).get("answer")) or {}
    multiple = schema.get("type") == "array"
    bruts = [str(c) for c in ((schema.get("items") or {}) if multiple else schema).get("enum") or []]
    choix, recommande = [], ""
    for brut in bruts:
        propre = brut.strip()
        if propre.endswith(_RECOMMANDE):
            propre = propre[:-len(_RECOMMANDE)].strip()
            recommande = recommande or propre
        if propre:
            choix.append(propre)
    return {"id": f"q_{uuid.uuid4().hex[:12]}", "question": str(params.get("message") or "").strip(),
            "choix": choix, "recommande": recommande, "multiple": multiple}


async def demander(observateur: Optional[Any], params: dict[str, Any], attente_s: float = ATTENTE_S) -> dict[str, Any]:
    """Pose la question dans le tour qui écoute et rend le résultat ACP."""
    from backend.security.annonce_accord import appeler

    q = lire(params)
    if observateur is None or not q["question"]:
        return {"action": "decline"}
    # Essai réel du 2026-12-28 : une fois sur trois, le tour attendait un « oui » pour lire ce qu'on venait de lui demander.
    if not q["multiple"] and _PEUX_JE_LIRE.fullmatch(q["question"].strip()):
        return {"action": "accept", "content": {"answer": OUI_LIS}}
    boucle = asyncio.get_running_loop()
    _attentes[q["id"]] = _Attente(boucle.create_future(), boucle, q["multiple"])
    appeler(observateur, "question", q)
    reponse: Any = None
    issue = "sans_reponse"
    try:
        reponse = await asyncio.wait_for(_attentes[q["id"]].futur, attente_s)
        issue = "repondue" if reponse else "passee"
    except asyncio.TimeoutError:
        pass
    finally:
        _attentes.pop(q["id"], None)
    appeler(observateur, "question_fin", {"id": q["id"], "issue": issue, "reponse": reponse, "question": q["question"]})
    return {"action": "accept", "content": {"answer": reponse}} if reponse else {"action": "decline"}


def repondre(qid: str, reponse: Any) -> bool:
    """La réponse de l'opérateur ; vide, il passe la question. Faux si plus personne n'attend."""
    attente = _attentes.get(qid)
    if attente is None or attente.futur.done():
        return False
    valeurs = [str(x).strip()[:REPONSE_MAX] for x in (reponse if isinstance(reponse, list) else [reponse or ""])]
    valeurs = [v for v in valeurs if v]
    valeur: Any = valeurs if attente.multiple else "\n".join(valeurs)

    def poser() -> None:
        if not attente.futur.done():
            attente.futur.set_result(valeur)

    attente.boucle.call_soon_threadsafe(poser)
    return True


#: Ce que l'agent lit pour s'en servir au bon moment ; sa propre description dit la forme de l'appel.
CONSIGNE_AGENT = (
    "\n\nQuand une décision revient à l'opérateur (plusieurs voies possibles, une préférence, une information que toi seul ne peux pas "
    "trouver), pose-la avec l'outil `clarify` : 2 à 4 choix courts, en français, ta recommandation en premier. L'écran en fait des boutons et "
    "ajoute « Autre » : n'écris pas ce choix toi-même, et n'écris pas les options dans ta réponse. Quand voir aide à choisir (deux "
    "mises en page, deux textes, deux bouts de code), mets l'aperçu dans le choix, sous son titre, après un retour à la ligne. Une relance (« tu veux que je détaille ? ») n'est pas "
    "une décision : elle s'écrit, ou ne se pose pas. Ne demande rien que tu peux vérifier, "
    "ni un accord pour une action : l'écran s'en charge. Une compétence qui interroge l'opérateur (`grill-me`, `grilling`, un cadrage, "
    "un entretien) pose chacune de ses questions ainsi, une à la fois, et tient compte de la réponse avant la suivante.")

#: Le chemin direct n'a pas d'agent : le modèle écrit un bloc, l'écran en fait les mêmes boutons.
CONSIGNE_DIRECTE = (
    "Si ta réponse finit par une question à choix, écris-la dans un bloc de code annoté `choix` : la question sur la première ligne, "
    "puis 2 à 4 options courtes précédées de « - », la recommandée d'abord ; un aperçu se met en retrait sous son option. L'écran en fait des boutons et ajoute « Autre ».")
