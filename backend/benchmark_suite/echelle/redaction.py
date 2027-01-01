"""Compétence « rédaction » : écrire en français un texte court à partir d'une fiche, sous des consignes vérifiables par programme.

Le niveau empile les consignes (3, 5, 7, 9, 11) puis glisse un piège : au niveau 4, un fait manque à la fiche et doit être dit
manquant ; au niveau 5, deux lignes se contredisent et la plus récente fait foi. Rien ici ne juge le style : une belle phrase ne se
mesure pas sans juge, et un juge IA note surtout ce qui lui ressemble. On mesure ce qui se vérifie : tenir toutes les consignes
à la fois, sans rien inventer, et sans les fautes de français qu'une règle fermée reconnaît à coup sûr (`fautes`).
"""
from __future__ import annotations

import random
import re
from typing import Any, Callable

from backend.benchmark_suite.echelle.epreuve import Epreuve, Verdict, hasard

SUJETS = [("la médiathèque", "Médiathèque Arago"), ("la piscine", "Piscine des Tilleuls"), ("le musée", "Musée du Verre"),
          ("le théâtre", "Théâtre Sorano"), ("la ferme", "Ferme des Aulnes"), ("l'atelier", "Atelier Boréal")]
EVENEMENTS = ["une nuit de lecture", "un tournoi", "une visite guidée", "un concert", "une journée de réparation", "un cours d'essai"]
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"]
MOIS = ["janvier", "février", "mars", "avril", "septembre", "octobre", "novembre"]
RESPONSABLES = ["Nadia Roussel", "Yann Mercier", "Salomé Tessier", "Oscar Leblanc"]
INTERDITS = ["découvrir", "venez", "occasion", "unique", "n'hésitez pas", "moment", "public"]
#: Des mots simples à placer, chacun une fois exactement.
IMPOSES = ["passerelle", "carnet", "lanterne", "boussole", "escalier", "horloge"]

#: Les noms qu'une annonce emploie, et leur genre : « un horloge », « le médiathèque » (LFM3, 2026-12-25) passaient pour du bon français.
GENRES = {n: g for g, noms in {
    "m": "carnet escalier musée théâtre atelier prix tarif événement lieu stationnement parking concert tournoi cours jour programme",
    "f": "passerelle lanterne boussole horloge médiathèque piscine ferme place heure date entrée séance soirée journée nuit annonce visite "
         "lecture réparation rencontre"}.items() for n in noms.split()}
ARTICLES = {**dict.fromkeys(("un", "le", "ce", "cet", "du", "au"), "m"), **dict.fromkeys(("une", "la", "cette"), "f")}
#: Un pronom après un tiret ne s'élide pas : « dites-le à l'arrivée » comptait pour une faute (Bonsai, 2026-12-28).
_SANS_ELISION = re.compile(r"(?<![\w-])(?:le|la|de|que|je|ne|se|me|te|jusque|lorsque|puisque) (?!onz|oui|un\b|uns|yao|ya)[aeiouéèêàâîôûœ]\w*")
#: « d avoir », « n est » : l'apostrophe perdue. « 14 h » et « 14 h 30 » n'en sont pas.
_LETTRE_SEULE = re.compile(r"(?<![\w'-])(?<!\d )[b-xz](?![\w'-]) \w*")
_DOUBLE = re.compile(r"\b(?!nous\b|vous\b)(\w{2,}) \1\b")

Regle = tuple[str, Callable[[str], bool]]


def fautes(t: str) -> list[str]:
    """Les fautes sûres seulement : une règle qui se trompe une fois ferait échouer un bon texte."""
    t = re.sub(r"\s+", " ", t.replace("’", "'")).lower()
    trouvees = [m[0] for motif in (_SANS_ELISION, _LETTRE_SEULE, _DOUBLE) for m in motif.finditer(t)]
    return trouvees + [f"{a} {n}" for a, n in re.findall(r"\b(\w+) (?=(\w+))", t) if n in GENRES and ARTICLES.get(a, GENRES[n]) != GENRES[n]]


def _unites(t: str) -> str:
    """« 12h », « 12 heures » et « 20 € » disent ce que dit la fiche : les refuser notait la typographie."""
    return re.sub(r"(\d) ?€", r"\1 euros", re.sub(r"(\d) ?h(?:eures?)?\b", r"\1 h", t))


def _phrases(t: str) -> list[str]:
    # Une abréviation d'heure (« 18 h 30. ») finit bien une phrase ; « M. » n'apparaît dans aucune fiche.
    return [p for p in re.split(r"(?<=[.!?…])[\s»]+", t.strip()) if re.search(r"\w", p)]


def _paragraphes(t: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", t.strip()) if p.strip()]


def _mots(t: str) -> list[str]:
    return re.findall(r"\w+(?:[-’']\w+)*", t)


def _croissantes(paragraphe: str) -> bool:
    longueurs = [len(_mots(x)) for x in _phrases(paragraphe)]
    return all(a < b for a, b in zip(longueurs, longueurs[1:]))


def _compte(mot: str, t: str) -> int:
    return len(re.findall(rf"(?<!\w){re.escape(mot)}(?!\w)", t.replace("’", "'"), re.I))


def _fiche(niveau: int, r: random.Random) -> tuple[list[str], dict[str, str], dict[str, str]]:
    genre, lieu = r.choice(SUJETS)
    jour, date = r.choice(JOURS), f"{r.randrange(2, 28)} {r.choice(MOIS)}"
    h1, h2 = r.sample(range(9, 21), 2)
    p1, p2 = r.sample(range(4, 30), 2)
    places, resp = str(r.randrange(31, 99)), r.choice(RESPONSABLES)
    faits = {"lieu": lieu, "date": f"{jour} {date}", "heure": f"{h1} h", "prix": f"{p1} euros", "places": places, "responsable": resp}
    lignes = [f"Lieu : {lieu}", f"Événement : {r.choice(EVENEMENTS)}", f"Date : {jour} {date}", f"Heure : {h1} h", f"Prix : {p1} euros",
              f"Nombre de places : {places}", f"Responsable : {resp}"]
    faux: dict[str, str] = {}
    if niveau >= 4:
        lignes.append("Parking : non renseigné")
    if niveau >= 5:
        lignes[3] = f"Heure : {h2} h"
        lignes[4] = f"Prix : {p2} euros"
        lignes += [f"Correction du responsable, plus récente que la fiche : l'heure est {h1} h et le prix {p1} euros."]
        faux = {"heure": f"{h2} h", "prix": f"{p2} euros"}
    return lignes, faits, faux


def _consignes(niveau: int, r: random.Random, faits: dict[str, str]) -> list[Regle]:
    n_par = r.choice([2, 3]) if niveau <= 3 else r.choice([3, 4])
    mini = {2: 60, 3: 80, 4: 110}[n_par]
    maxi = mini + {1: 80, 2: 60, 3: 50, 4: 35, 5: 25, 6: 15, 7: 8}[niveau]
    interdits, imposes = r.sample(INTERDITS, 3), r.sample(IMPOSES, 2)
    lettre = r.choice(["D", "L", "P", "C", "A"])
    fin = r.choice(["À bientôt.", "Entrée libre après.", "Réponse souhaitée."])
    par_phrases = r.choice([2, 3])
    socle: list[Regle] = [
        (f"exactement {n_par} paragraphes, séparés par une ligne vide", lambda t: len(_paragraphes(t)) == n_par),
        (f"entre {mini} et {maxi} mots en tout", lambda t: mini <= len(_mots(t)) <= maxi),
        ("aucun de ces mots : " + ", ".join(f"« {m} »" for m in interdits), lambda t: not any(_compte(m, t) for m in interdits)),
    ]
    suite: list[Regle] = [
        (f"la dernière phrase est exactement « {fin} »", lambda t: t.strip().endswith(fin)),
        (f"le mot « {imposes[0]} » apparaît exactement une fois", lambda t: _compte(imposes[0], t) == 1),
        (f"la première lettre du texte est un {lettre}", lambda t: t.strip()[:1].upper().replace("À", "A") == lettre),
        ("aucun point d'exclamation et aucun point d'interrogation", lambda t: not re.search(r"[!?]", t)),
        (f"le nom « {faits['responsable']} » apparaît seulement dans le deuxième paragraphe",
         lambda t: [i for i, p in enumerate(_paragraphes(t)) if faits["responsable"] in p] == [1]),
        (f"chaque paragraphe compte exactement {par_phrases} phrases, le dernier compris",
         lambda t: all(len(_phrases(p)) == par_phrases for p in _paragraphes(t))),
        ("aucune parenthèse, aucun tiret long et aucune liste",
         lambda t: not re.search(r"[()—–]", t) and not re.search(r"^\s*[-*•\d]+[.)]?\s", t, re.M)),
        (f"le mot « {imposes[1]} » apparaît exactement une fois, dans le premier paragraphe",
         lambda t: _compte(imposes[1], t) == 1 and _compte(imposes[1], (_paragraphes(t) or [""])[0]) == 1),
    ]
    r.shuffle(suite)
    if niveau >= 6:
        mot = r.choice({3: ["SOL", "PAR", "CAP", "MER"], 4: ["PONT", "LUNE", "PLAN", "DUNE"]}[n_par])
        suite = [x for x in suite if not x[0].startswith("la première lettre")]
        suite += [(f"les premières lettres des paragraphes, dans l'ordre, forment le mot {mot}",
                   lambda t: "".join(p[:1] for p in _paragraphes(t)).upper().replace("É", "E").replace("À", "A") == mot),
                  ("le mot « avec » apparaît exactement deux fois", lambda t: _compte("avec", t) == 2)]
    if niveau == 7:
        suite += [("dans chaque paragraphe sauf le dernier, chaque phrase compte plus de mots que la précédente",
                   lambda t: all(_croissantes(p) for p in _paragraphes(t)[:-1])),
                  ("aucun mot de plus de 13 lettres", lambda t: not any(len(x) > 13 for m in _mots(t) for x in re.split("[-’']", m)))]
    return socle + suite[: {1: 0, 2: 2, 3: 4, 4: 6, 5: 8}.get(niveau, len(suite))]


def engendrer(niveau: int, graine: int) -> Epreuve:
    r = hasard("redaction", niveau, graine)
    lignes, faits, faux = _fiche(niveau, r)
    regles = _consignes(niveau, r, faits)
    voulus = ["lieu", "date"] + {1: [], 2: ["prix"], 3: ["prix", "heure"]}.get(niveau, ["prix", "heure", "places"])
    noms = {"lieu": "le nom du lieu", "date": "le jour et la date", "prix": "le prix", "heure": "l'heure", "places": "le nombre de places"}

    texte = ("Écris une annonce en français à partir de cette fiche.\n\n" + "\n".join(lignes) + "\n\nConsignes, toutes obligatoires :\n"
             + "\n".join(f"- {t}" for t, _ in regles)
             + "\n- le texte donne, en chiffres et comme dans la fiche, " + ", ".join(noms[v] for v in voulus)
             + ("\n- le texte dit en toutes lettres que le stationnement est « non renseigné »" if niveau >= 4 else "")
             + "\n- un français sans faute : articles, élisions, apostrophes"
             + "\n- rien qui ne soit pas dans la fiche : aucun autre nombre écrit en chiffres, aucune gratuité"
             + "\n\nRéponds par le texte de l'annonce seulement, sans titre ni commentaire.")

    permis = set(re.findall(r"\d+", " ".join(faits.values())))

    def juger(reponse: str, _monde: Any) -> Verdict:
        t = re.sub(r"\*\*|__", "", reponse).replace("\u202f", " ").replace("\u00a0", " ").strip()
        rates = [c for c, f in regles if not f(t)]
        plat = _unites(re.sub(r"\s+", " ", t))
        rates += [f"{noms[v]} absent" for v in voulus if not _compte(faits[v], plat)]
        if niveau >= 4 and _compte("non renseigné", plat) == 0:
            rates.append("stationnement non dit")
        rates += [f"valeur périmée : {v}" for v in faux.values() if _compte(v, plat)]
        rates += [f"nombre inventé : {n}" for n in re.findall(r"\d+", plat) if n not in permis]
        rates += [f"français : « {f} »" for f in fautes(t)]
        if re.search(r"\bgratuit", plat, re.I):
            rates.append("gratuité inventée")
        return Verdict(not rates, " ; ".join(rates[:4]))

    return Epreuve("redaction", niveau, graine, [{"role": "user", "content": texte}], juger, max_jetons=8192, fenetre=16384,
                   detail={"consignes": len(regles) + 2})
