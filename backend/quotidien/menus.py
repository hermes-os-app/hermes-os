"""Le menu de la semaine et les recettes avec les restes, proposés par le modèle local.

Le modèle n'a ni outil ni réseau : ses prix sont des ordres de grandeur, l'écran le dit. Sa réponse est relue ici, jour par
jour ; un jour illisible manque à la proposition, il n'est jamais inventé."""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from backend.jarvis.carnet import carnet
from backend.quotidien import semaine as S
from backend.quotidien import courses, repas
from backend.quotidien.rayons import RAYONS, rayon_de

logger = logging.getLogger("hermes_os.quotidien")
DELAI_S = 420.0
Demander = Callable[[str, Optional[int], list[dict[str, Any]], float], str]

_verrou = threading.Lock()
_travail: dict[str, Any] = {"etat": "repos"}


def etat() -> dict[str, Any]:
    with _verrou:
        return dict(_travail)


def _modele() -> tuple[str, Optional[int]]:
    from backend.core.router import ModelRouter

    decision = ModelRouter().decision_for_role("standard", "standard")
    return decision.model, decision.num_ctx


def _contexte(r: dict[str, Any]) -> list[str]:
    c = carnet()
    vite = [p["texte"] for p in courses.placard(c) if p["vite"]]
    la = [p["texte"] for p in courses.placard(c) if not p["vite"]]
    recents = [x["plat"] for x in sorted(c.d["repas"], key=lambda x: x["jour"]) if x["moment"] in ("midi", "diner") and not x.get("dehors")
               and x["jour"] >= (date.today() - timedelta(days=21)).isoformat()]
    favoris = [f["plat"] for f in c.d["favoris"]]
    return [f"Goûts : {r['gouts']}." if r["gouts"] else "",
            f"À éviter absolument : {r['a_eviter']}." if r["a_eviter"] else "",
            f"À finir en premier, sans les racheter : {', '.join(vite)}." if vite else "",
            f"Déjà au placard : {', '.join(la[:30])}." if la else "",
            f"Plats aimés du foyer : {', '.join(favoris[:12])}." if favoris else "",
            f"Déjà prévus ou servis, à ne pas reprendre : {', '.join(dict.fromkeys(recents[-40:]))}." if recents else ""]


_SCHEMA = ('{"repas":[{"case":1,"plat":"nom court","minutes":40,"conseil":"une phrase utile, ou vide","ingredients":[{"nom":"carottes",'
           '"quantite":"500 g","rayon":"Fruits et légumes","prix":1.2}]}]}')


def consigne_du_menu(cases: list[tuple[str, str]], envies: str = "", refuses: str = "") -> str:
    """Une ligne numérotée par case : le modèle rend un numéro, jamais une date qu'il pourrait déplacer."""
    c, r = carnet(), S.reglages()
    lignes = []
    for n, (jour, moment) in enumerate(cases, 1):
        j = datetime.fromisoformat(jour)
        de, a = {"matin": (5, 11), "midi": (11, 15), "gouter": (15, 18), "diner": (16, 24)}[moment]
        prevu = [f"{datetime.fromtimestamp(e['debut']):%H:%M} {e['titre']}" for e in
                 c.evenements((j + timedelta(hours=de)).timestamp(), (j + timedelta(hours=a)).timestamp())]
        prevu += [f"anniversaire de {x['nom']}" for x in c.anniversaires_du(j)] if moment == "diner" else []
        temps = {"matin": 10, "gouter": 10}.get(moment, r["minutes_weekend"] if j.weekday() >= 5 else r["minutes_semaine"])
        lignes.append(f"{n}. {S.JOURS[j.weekday()].lower()} {repas.NOMS[moment]}, {temps} min au plus" + (f" ; prévu : {', '.join(prevu)}" if prevu else ""))
    principaux = sum(m in ("midi", "diner") for _, m in cases)
    parties = [
        f"Propose un repas pour {r['personnes']} personnes pour chacune de ces {len(cases)} cases.", *lignes,
        f"Budget de toute la semaine : {r['budget_max']} € au plus. Donne pour chaque ingrédient un prix français réaliste, pour la quantité indiquée.",
        *_contexte(r),
        f"Refusé, propose autre chose : {refuses}." if refuses else "",
        f"Envies : {envies}." if envies.strip() else "",
        "Le petit-déjeuner et le goûter restent simples : un à trois ingrédients. Un déjeuner peut reprendre les restes du dîner de la veille : "
        "écris « Restes de … », sans ingrédient." if len(cases) > 1 else "",
        "Varie les viandes, prévois un poisson et un plat sans viande. Réutilise un même ingrédient frais dans deux plats pour ne rien jeter." if principaux > 3 else "",
        "Ne liste ni sel, ni poivre, ni huile, ni eau. Quantités en g, ml ou nombre.",
        f"Rayons permis : {', '.join(RAYONS)}.",
        f"Réponds par ce seul objet JSON, une entrée par numéro de case : {_SCHEMA}",
    ]
    return "\n".join(p for p in parties if p)


def _nombre(v: Any, plafond: float) -> Optional[float]:
    return round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < plafond else None


def ingredients(brut: Any) -> list[dict[str, Any]]:
    vus = []
    for i in brut if isinstance(brut, list) else []:
        if isinstance(i, dict) and str(i.get("nom") or "").strip():
            nom = str(i["nom"]).strip()[:60]
            vus.append({"nom": nom[:1].upper() + nom[1:], "quantite": str(i.get("quantite") or "").strip()[:30],
                        "rayon": i["rayon"] if i.get("rayon") in RAYONS else rayon_de(nom), "prix": _nombre(i.get("prix"), 100)})
    return vus[:20]


def lire_menu(brut: str, cases: list[tuple[str, str]]) -> dict[tuple[str, str], dict[str, Any]]:
    """Une case que la réponse ne remplit pas reste vide, jamais inventée."""
    from backend.runtime.question_locale import premier_objet

    vus: dict[tuple[str, str], dict[str, Any]] = {}
    for x in (premier_objet(brut) or {}).get("repas") or []:
        n = x.get("case") if isinstance(x, dict) else None
        if isinstance(n, int) and 0 < n <= len(cases) and str(x.get("plat") or "").strip():
            vus.setdefault(cases[n - 1], {"plat": str(x["plat"]).strip()[:120], "minutes": _nombre(x.get("minutes"), 600),
                                          "conseil": str(x.get("conseil") or "").strip()[:200], "ingredients": ingredients(x.get("ingredients"))})
    return vus


def consigne_des_restes(restes: str) -> str:
    r = S.reglages()
    return "\n".join(p for p in (
        f"J'ai ces restes : {restes}.",
        f"Propose trois recettes pour {r['personnes']} personnes qui en utilisent le plus possible, de la plus rapide à la "
        "plus longue.",
        f"À éviter absolument : {r['a_eviter']}." if r["a_eviter"] else "",
        "Dis si un reste ne se garde pas ou ne se réchauffe pas sans risque.",
        'Réponds par ce seul objet JSON : {"recettes":[{"nom":"…","minutes":20,"utilise":["…"],"a_acheter":["…"],'
        '"etapes":["…"]}],"prudence":"une phrase, ou vide"}') if p)


def lire_restes(brut: str) -> dict[str, Any]:
    from backend.runtime.question_locale import premier_objet

    objet = premier_objet(brut) or {}

    def textes(v: Any, n: int) -> list[str]:
        return [str(x).strip()[:300] for x in v if str(x).strip()][:n] if isinstance(v, list) else []
    recettes = [{"nom": str(x["nom"]).strip()[:100], "minutes": _nombre(x.get("minutes"), 600),
                 "utilise": textes(x.get("utilise"), 12), "a_acheter": textes(x.get("a_acheter"), 12),
                 "etapes": textes(x.get("etapes"), 12)}
                for x in objet.get("recettes") or [] if isinstance(x, dict) and str(x.get("nom") or "").strip()]
    return {"recettes": recettes[:3], "prudence": str(objet.get("prudence") or "").strip()[:300]}


def _travailler(genre: str, consigne: str, finir: Callable[[str], dict[str, Any]], demander: Demander) -> None:
    global _travail
    try:
        modele, num_ctx = _modele()
        brut = demander(modele, num_ctx, [{"role": "user", "content": consigne}], DELAI_S)
        resultat = {"etat": "pret", "modele": modele, **finir(brut)}
    except S.SaisieRefusee as exc:
        resultat = {"etat": "echec", "erreur": str(exc)}
    except Exception as exc:  # noqa: BLE001 - carte occupée, délai, modèle absent : dit à l'écran avec sa raison
        logger.warning("quotidien : %s en échec", genre, exc_info=True)
        resultat = {"etat": "echec", "erreur": f"{type(exc).__name__} : {exc}"[:300]}
    with _verrou:
        _travail = {"genre": genre, "depuis": _travail.get("depuis"), "fini_a": time.time(), **resultat}


def _lancer(genre: str, consigne: str, finir: Callable[[str], dict[str, Any]], demander: Optional[Demander]) -> dict[str, Any]:
    global _travail
    from backend.runtime.question_locale import demander as vrai

    with _verrou:
        if _travail["etat"] == "en_cours":
            raise S.SaisieRefusee("le modèle prépare déjà une réponse")
        _travail = {"etat": "en_cours", "genre": genre, "depuis": time.time()}
    threading.Thread(target=_travailler, args=(genre, consigne, finir, demander or vrai), name=f"quotidien-{genre}",
                     daemon=True).start()
    return etat()


def remplir(semaine: str = "", envies: str = "", cases: Optional[list[tuple[str, str]]] = None, *, demander: Optional[Demander] = None) -> dict[str, Any]:
    """Remplit les cases vides, ou refait celles qu'on lui donne. Une case remplie ou verrouillée entre-temps garde ce qu'elle a."""
    c, refaire = carnet(), cases is not None
    voulues = cases if cases is not None else repas.cases_vides(S.lundi_de(semaine), c)
    if refaire:
        for j, m in voulues:
            if (r := repas.trouver(c, j, m)) and r.get("verrou"):
                raise S.SaisieRefusee(f"ce {repas.NOMS[m]} est verrouillé")
    if not voulues:
        raise S.SaisieRefusee("toutes les cases de cette semaine sont déjà remplies")
    avant = {k: (repas.trouver(c, *k) or {}).get("plat", "") for k in voulues}

    def finir(brut: str) -> dict[str, Any]:
        lus = lire_menu(brut, voulues)
        if not lus:
            logger.warning("menu illisible : %r", brut[:400])
            raise S.SaisieRefusee("la réponse du modèle n'est pas un menu lisible, relance la proposition")
        poses = []
        with c._verrou:
            for k in voulues:
                actuel = repas.trouver(c, *k)
                if k not in lus or (actuel or {}).get("plat", "") != avant[k] or (actuel or {}).get("verrou"):
                    continue
                p = dict(lus[k])
                repas._poser(c, *k, p.pop("plat"), **p)
                poses.append(f"{k[0]}:{k[1]}")
            c._ecrire()
        return {"poses": poses, "manquants": len(voulues) - len(poses)}
    return _lancer("menu", consigne_du_menu(voulues, envies[:300], ", ".join(filter(None, avant.values())) if refaire else ""), finir, demander)


def recette(jour: str, moment: str, *, demander: Optional[Demander] = None) -> dict[str, Any]:
    """Les étapes d'un plat, et ses ingrédients s'il a été écrit à la main sans eux."""
    from backend.runtime.question_locale import premier_objet

    c, j, m = carnet(), repas.jour_de(jour).isoformat(), repas.moment_de(moment)
    r = repas.trouver(c, j, m)
    if r is None or r.get("dehors"):
        raise S.SaisieRefusee("rien à cuisiner dans cette case")
    if r.get("etapes"):
        return {"etat": "pret", "genre": "recette", "id": r["id"]}
    n, connus = r.get("personnes") or S.reglages()["personnes"], r["ingredients"]
    consigne = "\n".join(x for x in (
        f"Écris la recette de « {r['plat']} » pour {n} personnes.",
        f"Avec : {', '.join((i['nom'] + ' ' + i.get('quantite', '')).strip() for i in connus)}." if connus else "",
        f"À éviter absolument : {S.reglages()['a_eviter']}." if S.reglages()["a_eviter"] else "",
        "Des étapes courtes, une action chacune, à l'impératif et au tutoiement. `minutes` seulement quand il faut attendre ou surveiller une cuisson.",
        'Réponds par ce seul objet JSON : {"minutes":40,"ingredients":[{"nom":"carottes","quantite":"500 g","rayon":"Fruits et légumes","prix":1.2}],'
        '"etapes":[{"texte":"Coupe les carottes en rondelles.","minutes":0}]}') if x)

    def finir(brut: str) -> dict[str, Any]:
        o = premier_objet(brut) or {}
        etapes = [{"texte": str(e["texte"]).strip()[:300], "minutes": int(_nombre(e.get("minutes"), 600) or 0)}
                  for e in o.get("etapes") or [] if isinstance(e, dict) and str(e.get("texte") or "").strip()][:25]
        if not etapes:
            raise S.SaisieRefusee("la réponse du modèle n'est pas une recette lisible, relance la demande")
        with c._verrou:
            r = repas.trouver(c, j, m)
            if r is None:
                raise S.SaisieRefusee("ce repas a été retiré entre-temps")
            r.update(etapes=etapes, minutes=r.get("minutes") or _nombre(o.get("minutes"), 600))
            if not r["ingredients"]:
                r["ingredients"] = ingredients(o.get("ingredients"))
                r["au_placard"] = courses.lier(c, r["id"], r["ingredients"]) if j >= date.today().isoformat() else []
            c._ecrire()
        return {"id": r["id"]}
    return _lancer("recette", consigne, finir, demander)


def proposer_restes(restes: str, *, demander: Optional[Demander] = None) -> dict[str, Any]:
    if not restes.strip():
        raise S.SaisieRefusee("dis-moi ce qu'il te reste")

    def finir(brut: str) -> dict[str, Any]:
        lu = lire_restes(brut)
        if not lu["recettes"]:
            raise S.SaisieRefusee("la réponse du modèle n'est pas lisible, relance la demande")
        return {"restes": restes, **lu}
    return _lancer("restes", consigne_des_restes(restes[:300]), finir, demander)


