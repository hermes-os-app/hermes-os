"""Le chat principal agit sur un projet du Studio (2026-12-24, demande de l'opérateur).

Le chat du Studio a déjà tout ce qu'il faut : la fiche d'un projet en texte (`conversation.contexte`) et le contrôle de chaque
action (`conversation._action`, avant et après compris). Mais il pense avec son propre modèle, donc sous son propre bail : appelé
par l'agent du chat principal, qui tient déjà la carte, il l'attendrait jusqu'à l'expiration. L'agent lit donc la fiche et propose
les actions lui-même ; ce module les contrôle avec les mêmes règles et les applique.

Une consigne, un réglage ou un plan s'applique tout de suite : c'est ce qui vient d'être demandé, l'ancienne valeur reste dans
l'historique du Studio, et rien n'est calculé. Un rendu occupe la carte de longues minutes : il reste une proposition, à lancer
d'un clic dans le Studio.
"""
from __future__ import annotations

from typing import Any

from backend.studio import conversation, projets, tableau

ESSAIS = 3


def _libre(pris: set[str], tete: str) -> str:
    n = len(pris) + 1
    while f"{tete}_{n}" in pris:
        n += 1
    return f"{tete}_{n}"


def _appliquer(t: dict[str, Any], a: dict[str, Any]) -> None:
    """Le pendant de `appliquer` (frontend, `assistant.ts`), sur le tableau du serveur."""
    if a["type"] == "plan":
        plan = {"id": _libre({p["id"] for p in t["plans"]}, "plan"), "nom": a["nom"], **({"texte": a["texte"]} if a["texte"] else {})}
        rang = next((i for i, p in enumerate(t["plans"], 1) if p["id"] == a["apres_plan"]), len(t["plans"]))
        t["plans"].insert(rang, plan)
        t["blocs"].append({
            "id": _libre({b["id"] for b in t["blocs"]}, "bloc"), "workflow": a["workflow"], "plan": plan["id"],
            "colonne": "video" if a["workflow"] in ("h3_brouillon", "ltx_video") else "image", "source": "", "rendus": [], "fichiers": [], "choisi": "",
            "fiche": {"nom": "", "consigne": a["consigne"] or a["texte"], "parametres": {}, "source": "", "minutes": ""}})
        return
    bloc = next(b for b in [*t["blocs"], *t["bibliotheque"]] if b["id"] == a["bloc"])
    fiche = dict(bloc.get("fiche") or {})
    if a["type"] == "consigne":
        fiche["consigne"] = a["apres"]
    else:
        fiche["parametres"] = {**(fiche.get("parametres") or {}), **a["reglages"]}
    bloc["fiche"] = fiche


def _nom(projet: str) -> str:
    """« orphée » désigne « Orphee-et-Eurydice » quand un seul projet y répond ; sinon les noms qui existent, jamais un choix."""
    import unicodedata

    def plat(x: str) -> str:
        sans = unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode()
        return "".join(c for c in sans.lower() if c.isalnum())

    if not projet:
        return ""
    noms = [p["nom"] for p in projets.lister()]
    if projet in noms:
        return projet
    trouves = [n for n in noms if plat(projet) and plat(projet) in plat(n)]
    if len(trouves) != 1:
        raise conversation.ConversationImpossible(f"projet introuvable : « {projet} ». Existent : {', '.join(trouves or noms)}")
    return trouves[0]


def fiche(projet: str, cherche: str = "") -> dict[str, Any]:
    projet = _nom(projet)
    t = tableau.lire(projet)
    return {"projet": projet, "fiche": conversation.contexte(projet, t, [cherche] if cherche else [])}


def agir(projet: str, demande: str, actions: list[Any]) -> dict[str, Any]:
    """Contrôle puis applique. Une action refusée dit pourquoi et n'empêche pas les autres."""
    if not isinstance(actions, list) or not actions:
        raise conversation.ConversationImpossible("aucune action donnée")
    projet = _nom(projet)
    for _ in range(ESSAIS):
        t = tableau.lire(projet)
        faites: list[dict[str, Any]] = []
        refus: list[str] = []
        for brut in actions[:conversation.ACTIONS_MAXI]:
            try:
                a = conversation._action(t, brut if isinstance(brut, dict) else {})
            except conversation.ConversationImpossible as e:
                refus.append(str(e))
                continue
            if a["type"] == "rendu":
                if any(x["type"] == "rendu" for x in faites):
                    refus.append(f"{a['titre']} : un plan à la fois, il donne d'abord son verdict sur le premier")
                    continue
            else:
                _appliquer(t, a)
                a["etat"] = "appliquee"
            faites.append(a)
        if any(a["etat"] == "appliquee" for a in faites):
            ecrit = tableau.ecrire(projet, t, int(t.get("revision") or 0))
            if not ecrit.get("success"):
                continue  # l'écran vient d'enregistrer : on relit et on recommence sur sa version
        if faites:
            conversation._ajouter(projet, {"role": "moi", "texte": (demande or "Demandé depuis le chat principal.")[:2000]})
            conversation._ajouter(projet, {"role": "studio", "modele": "", "texte": "Fait depuis le chat principal.",
                                           "actions": faites, "refus": refus})
        return {"appliquees": [a["titre"] for a in faites if a["etat"] == "appliquee"],
                "a_lancer_dans_le_studio": [a["titre"] for a in faites if a["etat"] == "proposee"],
                "refus": refus,
                "details": [{k: a.get(k) for k in ("type", "titre", "avant", "apres")} for a in faites]}
    raise conversation.ConversationImpossible("le projet change en ce moment dans le Studio : réessaie")
