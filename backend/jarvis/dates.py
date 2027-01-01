"""Les dates dites à voix haute, sur une phrase déjà normalisée. Une règle fixe : un modèle de 2 Md ne calcule pas
« lundi prochain » de façon fiable, et un rappel à la mauvaise date est pire qu'une question."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Optional

_MOTS = {"une": 1, "un": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9,
         "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16, "dix sept": 17,
         "dix huit": 18, "dix neuf": 19, "vingt": 20, "vingt et une": 21, "vingt et un": 21, "vingt deux": 22, "vingt trois": 23,
         "trente": 30, "quarante": 40, "quarante cinq": 45, "cinquante": 50, "soixante": 60}
_N = r"(\d+|" + "|".join(sorted(_MOTS, key=len, reverse=True)) + ")"
_UNITES = {"seconde": 1, "minute": 60, "heure": 3600, "jour": 86400, "semaine": 604800}
_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
_MOIS = ("janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre",
         "decembre")
_HEURE = re.compile(r"\b(?:(?:a|vers|pour|de|des) )?(\d{1,2})\s*(?:h|heures?)(?:\s*(\d{2}))?\b|\ba (\d{1,2}) (\d{2})\b")
_MIDI = re.compile(r"\b(?:(?:a|vers|pour|ce|le) )?(midi|minuit)\b(?! et demie? heure)")
#: « Huit heures et demie », « et quart », « moins le quart » : ramenés à des minutes avant de lire l'heure.
_FRACTIONS = ((r"et demie?", "30"), (r"et quart", "15"), (r"trois quarts", "45"))
_FAMILIERS = ((r"\btrois quarts? d heures?\b", "45 minutes"), (r"\b(?:une )?demi(?:e)? heure\b", "30 minutes"),
              (r"\b(?:un )?quart d heure\b", "15 minutes"), (r"\bun instant\b", "1 minute"))
_MOMENTS = {"matin": (9, 0), "matinee": (9, 0), "midi": (12, 0), "apres midi": (14, 0), "soir": (19, 0), "soiree": (19, 0), "nuit": (22, 0)}
_MOMENT = re.compile(r"\b(?:(?:ce|cet|cette|au|le|la|l|du|de l|en|en fin d|en fin de|dans l|dans la) )?(apres midi|matinee|matin|soiree|soir|nuit)\b")
_DUREE = re.compile(rf"\b{_N} (seconde|minute|heure|jour|semaine)s?(?: et (?:(demie?)|{_N} (minute|seconde)s?))?\b")


def _preparer(plat: str) -> str:
    """Les façons de dire l'heure qui ne sont pas des chiffres : « dix-neuf heures trente », « huit heures moins le quart »."""
    for motif, chiffres in _FAMILIERS:
        plat = re.sub(motif, chiffres, plat)
    if m := re.search(rf"\b{_N} (h\b|heures?\b)", plat):
        if re.search(r"\b(?:dans|pendant|de|d|duree) $", plat[:m.start()]) and not re.search(r"\bde $", plat[:m.start()]):
            return plat  # « dans deux heures » est une durée
    plat = re.sub(rf"(?<!dans )\b{_N} (?=h\b|heures?\b)", lambda x: f"{_nombre(x[1])} ", plat)
    plat = re.sub(rf"\ble {_N}(?= (?:{'|'.join(_MOIS)}|du mois|de chaque mois|de tous les mois)\b|$)", lambda x: f"le {_nombre(x[1])}", plat)
    for motif, minutes in _FRACTIONS:
        plat = re.sub(rf"\b(\d{{1,2}}) (h|heures?) {motif}\b", rf"\1 \2 {minutes}", plat)
        plat = re.sub(rf"\bmidi {motif}\b", f"12 h {minutes}", plat)
    plat = re.sub(r"\b(\d{1,2}) (?:h|heures?) moins (?:le )?quart\b", lambda x: f"{int(x[1]) - 1} h 45", plat)
    return re.sub(rf"\b(\d{{1,2}}) (h|heures?) {_N}\b", lambda x: f"{x[1]} {x[2]} {_nombre(x[3]):02d}", plat)


def _nombre(mot: str) -> int:
    return int(mot) if mot.isdigit() else _MOTS[mot]


def _preparer_duree(plat: str) -> str:
    for motif, chiffres in _FAMILIERS:
        plat = re.sub(motif, chiffres, plat)
    return plat


def duree(plat: str) -> Optional[tuple[int, str]]:
    """(secondes, phrase sans la durée)."""
    plat = _preparer_duree(plat)
    m = _DUREE.search(plat)
    if m is None:
        return None
    s = _nombre(m[1]) * _UNITES[m[2]]
    if m[3]:
        s += _UNITES[m[2]] // 2
    elif m[4]:
        s += _nombre(m[4]) * _UNITES[m[5]]
    return s, (plat[:m.start()] + plat[m.end():]).strip()


def quand(plat: str, maintenant: datetime) -> Optional[tuple[datetime, str]]:
    """(date, phrase sans la date). Sans heure dite : 9 h, ou l'heure du moment nommé. Une heure passée, sans jour nommé,
    désigne demain : « à 8 h », dit à 10 h, n'est pas un rappel déjà échu."""
    plat = _preparer(plat)
    reste = plat
    m = re.search(r"\bdans " + _DUREE.pattern[2:], plat)
    if m:
        d = duree(m[0])
        assert d is not None
        return maintenant + timedelta(seconds=d[0]), (plat[:m.start()] + plat[m.end():]).strip()

    jour: Optional[datetime] = None
    heure: Optional[tuple[int, int]] = None

    def retirer(motif: re.Match[str]) -> None:
        nonlocal reste
        reste = reste.replace(motif[0], " ", 1)

    if m := re.search(r"\bapres demain\b", reste):
        jour = maintenant + timedelta(days=2)
        retirer(m)
    elif m := re.search(r"\bdemain\b", reste):
        jour = maintenant + timedelta(days=1)
        retirer(m)
    elif m := re.search(r"\baujourd hui\b", reste):
        jour = maintenant
        retirer(m)
    elif m := re.search(rf"\b(?:le |ce )?(?:(?:{'|'.join(_JOURS)}) )?(\d{{1,2}}|1er) ({'|'.join(_MOIS)})\b", reste):
        # « mardi 5 janvier » : le nom du jour seul l'emportait, et le rappel partait la mauvaise semaine (2026-12-26).
        jour = _prochain(1 if m[1] == "1er" else int(m[1]), _MOIS.index(m[2]) + 1, maintenant)
        if jour is None:
            return None
        retirer(m)
    elif m := re.search(rf"\b(?:le |ce )?({'|'.join(_JOURS)})(?: prochain)?\b", reste):
        ecart = (_JOURS.index(m[1]) - maintenant.weekday()) % 7
        jour = maintenant + timedelta(days=ecart or 7)
        retirer(m)
    elif m := re.search(r"\b(?:ce |le )?(?:week end|weekend)(?: prochain)?\b", reste):
        jour = maintenant + timedelta(days=(5 - maintenant.weekday()) % 7 or 7)
        retirer(m)
    elif m := re.search(r"\b(?:la )?semaine prochaine\b", reste):
        jour = maintenant + timedelta(days=7 - maintenant.weekday())
        retirer(m)
    elif m := re.search(rf"\ble (\d{{1,2}}|1er)(?: ({'|'.join(_MOIS)}))?\b", reste):
        numero = 1 if m[1] == "1er" else int(m[1])
        mois = _MOIS.index(m[2]) + 1 if m[2] else maintenant.month
        jour = _prochain(numero, mois if m[2] else None, maintenant)
        if jour is None:
            return None
        retirer(m)

    moment = _MOMENT.search(reste)
    if m := _HEURE.search(reste):
        heure = (int(m[1] or m[3]), int(m[2] or m[4] or 0))
        retirer(m)
        if moment:
            # « Huit heures du soir » est 20 h : pris au pied de la lettre, le rappel partait douze heures trop tôt.
            if moment[1] in ("soir", "soiree", "apres midi") and heure[0] < 12:
                heure = (heure[0] + 12, heure[1])
            retirer(moment)
    elif m := _MIDI.search(re.sub(r"\bapres midi\b", "apres-midi", reste).replace("apres-midi", "apres_midi")):
        heure = (12, 0) if m[1] == "midi" else (0, 0)
        retirer(m)
    elif moment:
        heure = _MOMENTS[moment[1]]
        retirer(moment)

    if jour is None and heure is None:
        return None
    if heure is not None and not (0 <= heure[0] < 24 and 0 <= heure[1] < 60):
        return None
    h, mn = heure or (9, 0)
    cible = (jour or maintenant).replace(hour=h, minute=mn, second=0, microsecond=0)
    if jour is None and cible <= maintenant:
        cible += timedelta(days=1)
    return cible, re.sub(r"\s+", " ", reste).strip()


def _prochain(numero: int, mois: Optional[int], maintenant: datetime) -> Optional[datetime]:
    """« Le 31 », dit en novembre, est le 31 décembre ; « le 31 février » n'existe pas. Le calcul d'avant levait une erreur en plein
    tour quand le mois suivant n'avait pas ce jour."""
    d = maintenant.replace(day=1)
    for _ in range(12 * 8 if mois else 12):  # huit ans : l'écart maximal entre deux 29 février
        if mois in (None, d.month):
            try:
                if (jour := d.replace(day=numero)).date() >= maintenant.date():
                    return jour
            except ValueError:
                pass
        d = (d + timedelta(days=32)).replace(day=1)
    return None


def mois_suivant(d: datetime) -> datetime:
    """Le même jour du mois suivant, ou son dernier jour : le 31 n'existe pas partout."""
    premier = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
    fin = (premier + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return premier.replace(day=min(d.day, fin.day))


#: Un rappel qui revient : le pas, ou les jours où il tombe.
REPETITIONS = ("jour", "jours ouvrés", "semaine", "mois", "an")
_REPETE = ((r"\b(?:tous les jours|chaque jour|chaque matin|tous les matins|chaque soir|tous les soirs|quotidiennement)\b", "jour"),
           (r"\b(?:en semaine|les jours de semaine|tous les jours de (?:la )?semaine|du lundi au vendredi|les jours ouvres)\b", "jours ouvrés"),
           (rf"\b(?:tous les|chaque) (?:{'|'.join(_JOURS)})s?\b|\b(?:toutes les|chaque) semaines?\b", "semaine"),
           (r"\b(?:de )?(?:tous les|chaque) mois\b", "mois"), (r"\b(?:tous les ans|chaque annee|toutes les annees)\b", "an"))


def repetition(plat: str) -> str:
    """« jours ouvrés » avant « jour » : « tous les jours de la semaine » dit les deux."""
    for genre in ("jours ouvrés", "semaine", "mois", "an", "jour"):
        if any(g == genre and re.search(motif, plat) for motif, g in _REPETE):
            return genre
    return ""


def sans_repetition(plat: str) -> str:
    """« Tous les lundis à 8 h » → « lundi à 8 h » : `quand` lit alors la première échéance."""
    plat = re.sub(rf"\b(?:tous les|chaque) ({'|'.join(_JOURS)})s?\b", r"\1", plat)
    plat = re.sub(r"\b(?:tous les|chaque) (matin|soir)s?\b", r"le \1", plat)
    for motif, _ in sorted(_REPETE, key=lambda x: x[1] != "jours ouvrés"):
        plat = re.sub(motif, " ", plat)
    return re.sub(r"\s+", " ", plat).strip()


def echeances(plat: str, maintenant: datetime) -> tuple[list[datetime], str]:
    """(premières échéances, répétition). « Tous les lundis et jeudis » en donne deux. Un rythme inconnu (« tous les deux jours »)
    rend la répétition « ? » : un rappel qui ne sonne qu'une fois, sans le dire, serait un rappel manqué."""
    genre = repetition(plat)
    if not genre:
        if re.search(r"\b(?:tous les|toutes les|chaque)\b", plat):
            return [], "?"
        trouve = quand(plat, maintenant)
        return ([trouve[0]] if trouve else []), ""
    jours = re.findall(rf"\b({'|'.join(_JOURS)})s?\b", plat) if genre == "semaine" else []
    simple = sans_repetition(plat)
    if len(jours) > 1:
        heure = re.sub(rf"\b(?:tous les|chaque|et|les|le)\b|\b(?:{'|'.join(_JOURS)})s?\b", " ", plat)
        cibles = [quand(f"{j} {re.sub(r'[ ]+', ' ', heure).strip()}".strip(), maintenant) for j in dict.fromkeys(jours)]
        return [c[0] for c in cibles if c], genre
    if genre == "jours ouvrés" and (trouve := quand(simple or "a 9 h", maintenant)):
        d = trouve[0]
        return [d if d.weekday() < 5 else suivante(d, genre)], genre
    trouve = quand(simple, maintenant) if simple else (maintenant.replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1), "")
    return ([trouve[0]] if trouve else []), genre


def suivante(d: datetime, genre: str) -> datetime:
    if genre == "semaine":
        return d + timedelta(days=7)
    if genre == "mois":
        return mois_suivant(d)
    if genre == "an":
        try:
            return d.replace(year=d.year + 1)
        except ValueError:
            return d.replace(year=d.year + 1, day=28)
    d += timedelta(days=1)
    while genre == "jours ouvrés" and d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _mois(d: datetime) -> str:
    return _MOIS[d.month - 1].replace('fevrier', 'février').replace('aout', 'août').replace('decembre', 'décembre')


def en_toutes_lettres(d: datetime) -> str:
    return f"{_JOURS[d.weekday()]} {d.day} {_mois(d)} {d.year}"


def lisible(d: datetime, maintenant: datetime) -> str:
    ecart = (d.date() - maintenant.date()).days
    jour = {0: "aujourd'hui", 1: "demain", 2: "après-demain"}.get(ecart)
    if jour is None:
        jour = f"{_JOURS[d.weekday()]} {d.day} {_mois(d)}"
    return f"{jour} à {d.hour} h {d.minute:02d}" if d.minute else f"{jour} à {d.hour} h"


def nomme_un_jour(plat: str) -> bool:
    return bool(re.search(rf"\b(?:demain|aujourd hui|semaine prochaine|week end|dans|{'|'.join(_JOURS)}|{'|'.join(_MOIS)}|le \d{{1,2}})\b", plat))


def nomme_une_heure(plat: str) -> bool:
    plat = _preparer(plat)
    return bool(_HEURE.search(plat) or _MIDI.search(plat) or _MOMENT.search(plat))


def periode(plat: str, maintenant: datetime) -> Optional[tuple[datetime, datetime, str]]:
    """« Demain », « cette semaine », « vendredi » : la période qu'on demande à lire."""
    minuit = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
    if "semaine prochaine" in plat:
        debut = minuit + timedelta(days=7 - minuit.weekday())
        return debut, debut + timedelta(days=7), "La semaine prochaine"
    if "semaine" in plat:
        return minuit, minuit + timedelta(days=7), "Cette semaine"
    if "mois" in plat:
        return minuit, minuit + timedelta(days=31), "Dans le mois"
    trouve = quand(plat, maintenant) if nomme_un_jour(plat) else None
    if trouve is None:
        return None
    debut = trouve[0].replace(hour=0, minute=0, second=0, microsecond=0)
    fin = debut + timedelta(days=2 if "week end" in plat else 1)
    jour = {0: "Aujourd'hui", 1: "Demain", 2: "Après-demain"}.get((debut.date() - maintenant.date()).days, f"{_JOURS[debut.weekday()].capitalize()} {debut.day}")
    return debut, fin, "Ce week-end" if "week end" in plat else jour


def periode_ou_aujourdhui(plat: str, maintenant: datetime) -> tuple[datetime, datetime, str]:
    """Une question d'agenda sans jour dit porte sur aujourd'hui."""
    minuit = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
    return periode(plat, maintenant) or (minuit, minuit + timedelta(days=1), "Aujourd'hui")


def duree_dite(s: int) -> str:
    def compte(n: int, mot: str) -> str:
        return f"{n} {mot}{'s' if n > 1 else ''}"

    if s < 60:
        return compte(s, "seconde")
    m, r = divmod(s, 60)
    if m < 60:
        return compte(m, "minute") + (f" {compte(r, 'seconde')}" if r else "")
    h, m = divmod(m, 60)
    return compte(h, "heure") + (f" {compte(m, 'minute')}" if m else "")
