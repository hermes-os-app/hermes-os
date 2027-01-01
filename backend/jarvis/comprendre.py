"""Ce qu'on demande au carnet, compris par le sens (2026-12-25).

Les règles de `jarvis_quotidien` ne connaissaient que leurs propres tournures : « réveille-moi dans vingt minutes » partait en
conversation, « n'oublie pas de me dire à 18 h de sortir le linge » effaçait un souvenir, et « pourquoi on n'a plus de dinosaures »
ajoutait des dinosaures aux courses. Mesuré sur 35 phrases : 21 justes par les règles, 35 par le modèle de Jarvis.

Le modèle relève les demandes et recopie le moment, sans rien calculer : la date reste le travail de `dates`, une règle fixe. Ce qui
s'écrit est local, montré par une carte, et s'annule d'un geste.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.jarvis import cartes, dates
from backend.jarvis.carnet import carnet
from backend.mobile.commandes import normaliser
from backend.quotidien import courses, quantites, rendez_vous, repas
from backend.quotidien.connexions import ConnexionRefusee
from backend.quotidien.saisie import SaisieRefusee

OPERATIONS = ("ajouter", "modifier", "retirer", "lire")
GENRES = ("minuteur", "rappel", "article", "repas", "placard", "evenement", "note", "souvenir")
#: « autre » : ce que la phrase demande en plus et qui n'est pas pour le carnet. Dans un champ à part, le modèle le doublait d'une note.
AUTRE = "autre"
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["demandes"], "properties": {
    "demandes": {"type": "array", "maxItems": 6, "items": {
        "type": "object", "additionalProperties": False, "required": ["operation", "genre", "objet", "quand"], "properties": {
            "operation": {"type": "string", "enum": list(OPERATIONS)}, "genre": {"type": "string", "enum": [*GENRES, AUTRE]},
            "objet": {"type": "string"}, "quand": {"type": "string"}}}}}}
#: Une question sans réponse (« Pour quand ? ») ne se rattache plus à la phrase suivante au-delà.
ATTENTE_S = 60.0
#: « Rappelle-le-moi dans dix minutes », dit peu après un rappel, parle de celui-là.
RAPPEL_RECENT_S = 1800.0


@dataclass
class Resultat:
    phrases: list[str] = field(default_factory=list)
    lignes: list[str] = field(default_factory=list)
    #: Ce que « Annuler » retire : tout ce que la phrase vient d'écrire.
    crees: list[str] = field(default_factory=list)
    #: La dernière entrée écrite ou changée : « non, plutôt à 19 h » parle d'elle.
    dernier: str = ""
    fin_a: Optional[float] = None
    #: La demande à laquelle il manque un moment.
    en_attente: Optional[dict[str, str]] = None


def propres(brut: dict[str, Any]) -> tuple[list[dict[str, str]], str]:
    """(demandes au carnet, le reste de la phrase)."""
    vues: list[dict[str, str]] = []
    reste: list[str] = []
    for d in brut.get("demandes") or []:
        d = {k: str(d.get(k) or "").strip() for k in ("operation", "genre", "objet", "quand")}
        if d["genre"] == AUTRE:
            reste.append(d["objet"])
        elif d["operation"] in OPERATIONS and d["genre"] in GENRES and d not in vues:
            vues.append(d)
    # « … et qui a écrit Germinal ? » revenait en note. Seule, une question dictée reste une note : « prends note : on change la porte ? »
    questions = [d for d in vues if d["genre"] == "note" and d["objet"].endswith("?")] if len(vues) > 1 else []
    return [d for d in vues if d not in questions], " ".join(filter(None, [*reste, *(d["objet"] for d in questions)]))


def _objet(t: str) -> str:
    return re.sub(r"^(?:(?:du|de la|des|une?)\s+|(?:de l|d)['’]\s*)", "", t.strip(" ,.;:!?\"'«»"), flags=re.I)


def _moments(quand: str, maintenant: datetime) -> tuple[list[datetime], str]:
    plat = normaliser(quand)
    if not plat:
        return [], ""
    cibles, repete = dates.echeances(plat, maintenant)
    if not cibles and not repete and (d := dates.duree(plat)):
        return [datetime.fromtimestamp(maintenant.timestamp() + d[0])], ""  # « quand ça fera un quart d'heure »
    return cibles, repete


_VIDES = frozenset("les des une mes mon ton rappel rendez vous minuteur note article souvenir pour chez avec sur dans que qui".split())


def _mots(t: str) -> set[str]:
    return {m for m in normaliser(t).split() if len(m) > 2 and m not in _VIDES}


def _ressemble(objet: str, entrees: list[dict[str, Any]], cle: str = "texte") -> Optional[dict[str, Any]]:
    """L'entrée que l'objet désigne : plus de la moitié des mots du plus court des deux. « Annule le rappel du linge » a retiré « sortir
    le bac jaune » au premier essai réel, pour le seul mot « sortir » (2026-12-25)."""
    vises = _mots(objet)
    notes = []
    for i, e in enumerate(entrees):
        mots = _mots(e[cle])
        if vises and mots and (n := len(vises & mots)) * 2 > min(len(vises), len(mots)):
            notes.append((n, i, e))
    return max(notes, key=lambda x: x[:2])[2] if notes else None


#: « N'oublie pas de me dire de sortir le linge » : ce qui se rappelle est « sortir le linge ».
_A_FAIRE = re.compile(r"^(?:(?:me |te )?(?:dire|rappeler|pr[ée]venir) (?:de |d['’]|que |qu['’])|penser [àa] )", re.I)
_RYTHMES = {"jour": "tous les jours", "jours ouvrés": "du lundi au vendredi", "semaine": "chaque semaine", "mois": "chaque mois",
            "an": "chaque année"}


def _ajouter(d: dict[str, str], r: Resultat, maintenant: datetime, dernier_rappel: tuple[str, float]) -> None:
    genre, objet = d["genre"], d["objet"].strip(" ,.;:!?\"'«»")
    c = carnet()
    if genre == "article":
        ajoutes = courses.ajouter([objet]) if objet else []
        r.crees += [a["id"] for a in ajoutes]
        r.phrases.append(f"{_objet(objet).capitalize()} ajouté à la liste." if ajoutes else f"{_objet(objet).capitalize()} est déjà sur la liste.")
        r.lignes.append(f"Courses : {_objet(objet)}")
        return
    if genre == "repas":
        _repas(d, r, maintenant)
        return
    if genre == "placard":
        if objet:
            p = courses.au_placard(objet)
            r.crees.append(p["id"])
            r.phrases.append(f"{p['texte']}, noté au placard.")
            r.lignes.append(f"Placard : {p['texte']}")
        return
    if genre in ("note", "souvenir"):
        if not objet:
            return
        e = c.noter(objet) if genre == "note" else c.retenir(objet)
        r.crees.append(e["id"])
        r.phrases.append("C'est noté." if genre == "note" else "C'est retenu.")
        r.lignes.append(objet)
        return
    if genre == "minuteur":
        duree = dates.duree(normaliser(d["quand"]) or normaliser(objet))
        if duree is None:
            r.en_attente = d
            r.phrases.append("Pour combien de temps ?")
            return
        fin = maintenant.timestamp() + duree[0]
        e = c.ajouter_rappel(f"Minuteur terminé : {objet}" if objet else "Minuteur terminé", fin, "minuteur")
        r.crees.append(e["id"])
        r.fin_a = fin if r.fin_a is None else r.fin_a
        r.phrases.append(f"Minuteur lancé pour {dates.duree_dite(duree[0])}.")
        r.lignes.append(f"Minuteur {dates.duree_dite(duree[0])}" + (f" : {objet}" if objet else ""))
        return
    cibles, repete = _moments(d["quand"], maintenant)
    if repete == "?":
        r.phrases.append("Je ne sais pas répéter à ce rythme. Je peux le faire chaque jour, chaque semaine, chaque mois ou chaque année.")
        return
    if not cibles:
        r.en_attente = d
        r.phrases.append("Pour quand ? Dis-moi le jour ou l'heure.")
        return
    dit = " et ".join(dates.lisible(x, maintenant) for x in cibles)
    if genre == "evenement":
        titre = (objet[:1].upper() + objet[1:]) or "Rendez-vous"
        r.crees += [c.ajouter_evenement(titre, x.timestamp())["id"] for x in cibles]
        pris = [e["titre"] for x in cibles for e in rendez_vous.conflits(x.timestamp()) if e["id"] not in r.crees]
        r.phrases.append(f"{titre} ajouté {dit}." + (f" Attention, tu as déjà {pris[0]} à ce moment-là." if pris else "") + (" Je ne répète que les rappels, pas les rendez-vous." if repete else ""))
        r.lignes.append(f"{titre} : {dit}")
        return
    if not objet and dernier_rappel[0] and maintenant.timestamp() - dernier_rappel[1] < RAPPEL_RECENT_S:
        objet = dernier_rappel[0]
    objet = _A_FAIRE.sub("", objet) or "ton rappel"
    r.crees += [c.ajouter_rappel(objet, x.timestamp(), repete=repete)["id"] for x in cibles]
    suite = f", puis {_RYTHMES[repete]}" if repete else ""
    r.phrases.append(f"C'est noté, je te le rappelle {dit}{suite}.")
    r.lignes.append(f"{objet} : {dit}{suite}")


def case_de(quand: str, maintenant: datetime) -> tuple[str, str]:
    """« jeudi soir », « demain midi », « le 19 mai » : le jour et le repas. Sans moment dit, le dîner."""
    if m := re.match(r"\s*(\d{4}-\d{2}-\d{2})", quand):  # le chat donne la date calculée
        return repas.jour_de(m[1]).isoformat(), _moment_du_repas(normaliser(quand)) or "diner"
    plat = normaliser(quand)
    jour = next((m for m in re.findall(r"apres demain|demain|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche", plat)), "")
    moment = _moment_du_repas(plat) or "diner"
    if not jour and dates.nomme_un_jour(plat) and (p := dates.periode(plat, maintenant)):  # « le 19 mai » tombait sur aujourd'hui
        return p[0].date().isoformat(), moment
    return repas.jour_de(jour, maintenant.date()).isoformat(), moment


def _moment_du_repas(plat: str) -> str:
    return next((m for mot, m in (("petit dejeuner", "matin"), ("matin", "matin"), ("gouter", "gouter"), ("quatre heures", "gouter"), ("midi", "midi"),
                                  ("dejeuner", "midi"), ("soir", "diner"), ("diner", "diner")) if mot in plat), "")


def case_a_venir(quand: str, maintenant: datetime) -> tuple[str, str]:
    """Où poser un plat. « Mercredi midi », dit un mercredi après le repas, est celui de la semaine d'après."""
    jour, moment = case_de(quand, maintenant)
    passe = jour == maintenant.date().isoformat() and maintenant.hour >= {"matin": 12, "midi": 16, "gouter": 19}.get(moment, 24)
    if passe and re.search(r"\b(?:lun|mar|mercre|jeu|vendre|same)di\b|\bdimanche\b", normaliser(quand)):
        jour = (datetime.fromisoformat(jour) + timedelta(days=7)).date().isoformat()
    return jour, moment


_MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")


def dire_case(jour: str, moment: str, maintenant: datetime, date: bool = False) -> str:
    j = datetime.fromisoformat(jour)
    ecart = (j.date() - maintenant.date()).days
    quand = {0: "aujourd'hui", 1: "demain"}.get(ecart, ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")[j.weekday()])
    if date or not 0 <= ecart < 7:  # au-delà de la semaine, le jour seul désigne le mauvais
        quand += f" {'1er' if j.day == 1 else j.day} {_MOIS[j.month - 1]}"
    return f"{quand} {({'matin': 'matin', 'midi': 'midi', 'gouter': 'au goûter', 'diner': 'soir'})[moment]}".replace("aujourd'hui soir", "ce soir").replace("aujourd'hui midi", "ce midi").replace("aujourd'hui matin", "ce matin")


_DEHORS = re.compile(r"\b(?:dehors|restaurant|resto|pas (?:a|à) la maison|pas l[aà])\b", re.I)


def _repas(d: dict[str, str], r: Resultat, maintenant: datetime) -> None:
    objet = d["objet"].strip(" ,.;:!?\"'«»")
    jour, moment = case_a_venir(d["quand"] or objet, maintenant)
    if not objet:
        r.phrases.append("Quel plat veux-tu prévoir ?")
        return
    objet = _objet(objet)
    pose = repas.poser(jour, "dehors" if _DEHORS.search(objet) else objet[:1].upper() + objet[1:], moment)
    dit = dire_case(jour, moment, maintenant)
    r.crees.append(pose["id"])
    r.phrases.append(f"{dit[:1].upper() + dit[1:]}, " + ("pas de repas à la maison." if pose.get("dehors") else f"c'est {pose['plat']}.") + (" Les courses suivent." if pose.get("ingredients") else ""))
    r.lignes.append(f"{dit[:1].upper() + dit[1:]} : {pose['plat']}")


def _entrees(genre: str) -> tuple[list[dict[str, Any]], str]:
    c = carnet()
    if genre in ("minuteur", "rappel"):
        return c.rappels(genre), "texte"
    if genre == "evenement":
        maintenant = datetime.now().timestamp()
        # Ceux d'un agenda relié aussi : « annule le dentiste » ne le trouvait pas s'il avait été pris sur le téléphone.
        dehors = [e for e in c.evenements(maintenant - 86400, maintenant + 86400 * 400) if e["id"].startswith("ext:")]
        return sorted([*c.d["agenda"], *dehors], key=lambda e: e["debut"]), "titre"
    return {"note": c.d["notes"], "souvenir": c.d["souvenirs"], "article": c.a_acheter(), "placard": c.d["placard"]}[genre], "texte"


_NOMS = {"minuteur": "minuteur", "rappel": "rappel", "article": "article", "evenement": "rendez-vous", "note": "note", "souvenir": "souvenir",
         "repas": "repas", "placard": "article au placard"}


def _dehors(e: dict[str, Any], r: Resultat, faire: Any, dit: str) -> None:
    """Un rendez-vous pris dans l'agenda relié : il change là-bas, ou la raison se dit."""
    try:
        faire()
    except ConnexionRefusee as exc:
        r.phrases.append(f"{e['titre'][:1].upper() + e['titre'][1:]} : {exc}.")
        return
    r.phrases.append(f"{e['titre'][:1].upper() + e['titre'][1:]}, {dit}. Dis « remets-le » si je me suis trompé.")


def _retirer(d: dict[str, str], r: Resultat, maintenant: datetime) -> None:
    if d["genre"] == "repas":
        jour, moment = case_de(d["quand"] or d["objet"], maintenant)
        ancien = repas.trouver(carnet(), jour, moment)
        du_jour = sorted((x for x in carnet().d["repas"] if (x["jour"] == jour if d["quand"] else x["jour"] >= jour)), key=lambda x: x["jour"], reverse=True)
        # « Enlève les lasagnes de mardi » : elles étaient à midi, et le soir répondait « rien n'est prévu » (essai du 2026-12-30).
        if vise := _ressemble(d["objet"], du_jour, "plat") if d["objet"] else du_jour[0] if d["quand"] and len(du_jour) == 1 and not ancien else None:
            ancien, jour, moment = vise, vise["jour"], vise["moment"]
        repas.poser(jour, "", moment) if ancien else None
        dit = dire_case(jour, moment, maintenant)
        r.phrases.append(f"{ancien['plat']}, retiré du menu de {dit}. Les courses suivent." if ancien else f"Rien n'est prévu {dit}.")
        return
    if d["genre"] in ("article", "placard") and d["objet"]:
        nom = courses.retirer([d["objet"]])[0] if d["genre"] == "article" else courses.plus_au_placard(d["objet"])
        r.phrases.append(f"{nom}, c'est retiré.")
        return
    entrees, cle = _entrees(d["genre"])
    if d["genre"] in ("note", "souvenir"):  # « oublie ce que je t'ai dit » : l'opérateur ne sait pas dans quelle rubrique c'est
        entrees = [*_entrees("note")[0], *_entrees("souvenir")[0]]
    if d["genre"] in ("evenement", "rappel") and (p := dates.periode(normaliser(d["quand"]), maintenant)):
        moment = "debut" if d["genre"] == "evenement" else "echeance"
        entrees = [e for e in entrees if p[0].timestamp() <= e[moment] < p[1].timestamp()]
        if len(entrees) == 1:
            d = {**d, "objet": ""}  # « mon rendez-vous de vendredi » : le jour suffit à le désigner
    vise = _ressemble(d["objet"], entrees, cle) if d["objet"] else (entrees[0] if len(entrees) == 1 else None)
    if vise is None and d["genre"] == "minuteur" and entrees:
        vise = entrees[0]  # le prochain à sonner
    if vise is None:
        r.phrases.append(f"Je ne trouve pas ce {_NOMS[d['genre']]}." if d["objet"] or not entrees else
                         f"Tu en as {len(entrees)}. Dis-moi lequel retirer.")
        r.lignes += [e[cle] for e in entrees[:6]] if entrees and not d["objet"] else []
        return
    if vise["id"].startswith("ext:"):
        _dehors(vise, r, lambda: rendez_vous.annuler(vise["id"]), "c'est annulé dans ton agenda")
        return
    carnet().retirer(vise["id"])
    r.phrases.append(f"{vise[cle][:1].upper() + vise[cle][1:]}, c'est retiré.")


def _lire(d: dict[str, str], r: Resultat, maintenant: datetime) -> None:
    if d["genre"] == "repas":
        jour, moment = case_de(d["quand"], maintenant)
        prevu, dit = repas.trouver(carnet(), jour, moment), dire_case(jour, moment, maintenant)
        r.phrases.append(f"{dit[:1].upper() + dit[1:]}, c'est {prevu['plat']}." if prevu else f"Rien n'est prévu {dit}.")
        return
    entrees, cle = _entrees(d["genre"])
    periode = dates.periode(normaliser(d["quand"]), maintenant)
    if d["genre"] in ("evenement", "rappel"):
        moment = "debut" if d["genre"] == "evenement" else "echeance"
        debut, fin = (periode[0].timestamp(), periode[1].timestamp()) if periode else (maintenant.timestamp(), float("inf"))
        entrees = [e for e in entrees if debut <= e[moment] < fin]
    if d["genre"] in ("rappel", "minuteur", "evenement"):
        moment = "debut" if d["genre"] == "evenement" else "echeance"
        lignes = [f"{e[cle]}, {dates.lisible(datetime.fromtimestamp(e[moment]), maintenant)}"
                  + (f", {_RYTHMES[e['repete']]}" if e.get("repete") else "") for e in entrees]
    else:
        lignes = [e[cle] for e in entrees][-10:]
    nom = _NOMS[d["genre"]]
    if not lignes:
        r.phrases.append("La liste est vide." if d["genre"] == "article" else
                         (f"{periode[2]}, rien de prévu." if periode else f"Aucun{'e' if nom == 'note' else ''} {nom}."))
        return
    r.phrases.append(f"{len(lignes)} {nom}{'s' if len(lignes) > 1 and not nom.endswith('s') else ''} : {'. '.join(lignes[:4])}."
                     + (" La suite est à l'écran." if len(lignes) > 4 else ""))
    r.lignes += lignes


_SORTE = re.compile(r"^(?:demi[- ][ée]cr[ée]m[ée]e?|[ée]cr[ée]m[ée]e?|enti(?:er|[eè]re)s?|bio|compl[eè]te?s?|demi[- ]sel|doux|sal[ée]e?s?|nature|rouges?|vert(?:e?s?)|jaunes?|"
                    r"blanc(?:he)?s?|surgel[ée]e?s?|frais|fra[iî]ches?|sans \w+)$", re.I)


def _modifier(d: dict[str, str], r: Resultat, maintenant: datetime, dernier_id: str, dernier_rappel: tuple[str, float]) -> None:
    """« Non, plutôt à dix-neuf heures » : l'entrée visée, sinon la dernière écrite, prend le nouveau moment ou le nouveau nom."""
    if d["genre"] == "repas":
        _repas(d, r, maintenant)
        return
    if d["genre"] == "article" and d["objet"] and d["quand"]:
        if _SORTE.match(d["quand"]):  # « le lait plutôt demi-écrémé » : c'est toujours du lait
            d = {**d, "quand": f"{courses.article(d['objet'])['texte']} {d['quand']}"}
        a = courses.changer(d["objet"], {"quantite": d["quand"]} if quantites.lire(d["quand"]) else {"texte": d["quand"]})
        r.dernier = a["id"]
        r.phrases.append(f"{a['texte']} : {a['quantite']}." if quantites.lire(d["quand"]) else f"Remplacé par {a['texte'].lower()}.")
        r.lignes.append(f"Courses : {a['texte']} {a.get('quantite', '')}".strip())
        return
    c = carnet()
    toutes = [(e, "titre") for e in c.d["agenda"]] + [(e, "texte") for e in c.d["rappels"] + c.d["notes"] + c.d["souvenirs"]]
    vise = next(((e, k) for e, k in toutes if e["id"] == dernier_id), None)
    if d["objet"]:
        entrees, cle = _entrees(d["genre"])
        if trouve := _ressemble(d["objet"], entrees, cle):
            vise = (trouve, cle)
    if vise is None:
        _ajouter({**d, "operation": "ajouter"}, r, maintenant, dernier_rappel)
        return
    e, cle = vise
    moment = "debut" if "debut" in e else "echeance" if "echeance" in e else ""
    if d["quand"] and moment:
        avant = datetime.fromtimestamp(e[moment])
        plat = normaliser(d["quand"])
        cibles, repete = _moments(d["quand"], maintenant)
        if e.get("genre") == "minuteur" and (duree := dates.duree(plat)):
            cibles = [datetime.fromtimestamp(maintenant.timestamp() + duree[0])]
        if not cibles:
            r.phrases.append("Je n'ai pas compris le nouveau moment.")
            return
        cible = cibles[0]
        # « Plutôt à 19 h » garde le jour déjà dit, et « c'est jeudi, pas mardi » garde l'heure.
        if not dates.nomme_un_jour(plat) and avant.date() > maintenant.date():
            cible = cible.replace(year=avant.year, month=avant.month, day=avant.day)
        elif dates.nomme_un_jour(plat) and not dates.nomme_une_heure(plat) and not plat.startswith("dans "):
            cible = cible.replace(hour=avant.hour, minute=avant.minute)
        if e["id"].startswith("ext:"):
            _dehors(e, r, lambda: rendez_vous.deplacer(e["id"], cible.isoformat()), f"c'est déplacé {dates.lisible(cible, maintenant)}")
            return
        c.deplacer(e["id"], cible.timestamp(), repete=repete if repete and repete != "?" else None)
        r.phrases.append(f"C'est changé : {dates.lisible(cible, maintenant)}.")
        r.lignes.append(f"{e[cle]} : {dates.lisible(cible, maintenant)}")
        r.dernier = e["id"]
        return
    if d["objet"] and e["id"] == dernier_id:
        c.renommer(e["id"], d["objet"])
        r.phrases.append("C'est corrigé.")
        r.lignes.append(d["objet"])
        r.dernier = e["id"]
        return
    r.phrases.append("Dis-moi ce que je dois changer.")


def executer(demandes: list[dict[str, str]], *, maintenant: Optional[datetime] = None, dernier_id: str = "",
             dernier_rappel: tuple[str, float] = ("", 0.0)) -> Resultat:
    maintenant = maintenant or datetime.now()
    r = Resultat()
    for d in demandes:
        try:
            if d["operation"] == "ajouter":
                _ajouter(d, r, maintenant, dernier_rappel)
            elif d["operation"] == "retirer":
                _retirer(d, r, maintenant)
            elif d["operation"] == "lire":
                _lire(d, r, maintenant)
            else:
                _modifier(d, r, maintenant, dernier_id, dernier_rappel)
        except SaisieRefusee as exc:
            r.phrases.append(f"{str(exc)[:1].upper()}{str(exc)[1:]}.")  # « oignons » n'est pas sur la liste, ce dîner est verrouillé
    if r.crees:
        r.dernier = r.crees[-1]
    return r


def completer(attente: dict[str, str], texte: str) -> Optional[dict[str, str]]:
    """La réponse à « Pour quand ? » : une phrase courte qui ne contient qu'un moment. Une autre demande suit son chemin."""
    plat = normaliser(texte)
    if len(plat.split()) > 8:
        return None
    if attente["genre"] == "minuteur":
        return {**attente, "quand": texte} if dates.duree(plat) else None
    cibles, repete = _moments(texte, datetime.now())
    return {**attente, "quand": texte} if cibles or repete else None


def dite(r: Resultat) -> str:
    """Les confirmations à la suite, sans répéter dix fois « ajouté à la liste »."""
    articles = [p[: -len(" ajouté à la liste.")] for p in r.phrases if p.endswith(" ajouté à la liste.")]
    if len(articles) < 2:
        return " ".join(r.phrases)
    noms = ", ".join([articles[0], *(a.lower() for a in articles[1:-1])]) + f" et {articles[-1].lower()}"
    autres = [p for p in r.phrases if not p.endswith(" ajouté à la liste.")]
    return " ".join([f"{noms} ajoutés à la liste.", *autres])


def carte(r: Resultat) -> Optional[dict[str, Any]]:
    if not r.lignes:
        return None
    actions = [cartes.action("Annuler", "annuler", ident=",".join(r.crees))] if r.crees else []
    if r.fin_a is not None and len(r.lignes) == 1:
        return cartes.carte("minuteur", "Minuteur", actions=actions, fin_a=r.fin_a)
    return cartes.carte("note", "Carnet", r.lignes, actions)


__all__ = ["ATTENTE_S", "GENRES", "OPERATIONS", "SCHEMA", "Resultat", "carte", "completer", "dite", "executer", "propres"]
