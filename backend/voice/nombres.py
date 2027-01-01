"""Les nombres en toutes lettres, pour la synthèse vocale française.

Pocket TTS lit mal les chiffres bruts (« 844 000 », « 5,33 », « 3.5 », « 14h30 ») : il les épelle ou
les avale, et le briefing devient incompréhensible. Comme le dictionnaire de prononciation, cette
passe ne réécrit que le texte **lu** : l'écran, l'historique et le texte envoyé sur Telegram gardent
leurs chiffres.

Pas de dépendance (`num2words` n'est pas dans `requirements.txt`) : la grammaire française des
nombres tient en une cinquantaine de lignes, et elle est testée.
"""
from __future__ import annotations

import re

_UNITES = ["zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "onze",
           "douze", "treize", "quatorze", "quinze", "seize", "dix-sept", "dix-huit", "dix-neuf"]
_DIZAINES = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}
_ECHELLES = [(10**9, "milliard"), (10**6, "million")]
#: Au-delà, un nombre n'est plus une quantité qu'on énonce (identifiant, empreinte) : chiffre à chiffre.
_PLAFOND = 10**12


def _moins_de_cent(n: int) -> str:
    if n < 20:
        return _UNITES[n]
    d, u = divmod(n, 10)
    if d in _DIZAINES:
        base = _DIZAINES[d]
        if u == 0:
            return base
        return f"{base} et un" if u == 1 else f"{base}-{_UNITES[u]}"
    if d == 7:  # soixante-dix… soixante-dix-neuf, « soixante et onze »
        return "soixante et onze" if u == 1 else f"soixante-{_UNITES[10 + u]}"
    if d == 8:
        return "quatre-vingts" if u == 0 else f"quatre-vingt-{_UNITES[u]}"
    return f"quatre-vingt-{_UNITES[10 + u]}"  # 90-99


def _moins_de_mille(n: int, final: bool) -> str:
    """`final` : le « s » de « cents » et de « quatre-vingts » ne s'écrit que s'il termine le nombre."""
    c, reste = divmod(n, 100)
    parts: list[str] = []
    if c:
        parts.append("cent" if c == 1 else f"{_UNITES[c]} cent")
        if reste == 0 and c > 1 and final:
            parts[-1] += "s"
    if reste:
        mot = _moins_de_cent(reste)
        if not final and mot.endswith("quatre-vingts"):
            mot = mot[:-1]
        parts.append(mot)
    return " ".join(parts)


def en_lettres(n: int) -> str:
    """`n` entier positif en français ; au-delà de 10^12, chiffre à chiffre."""
    if n < 0:
        return "moins " + en_lettres(-n)
    if n >= _PLAFOND:
        return " ".join(_UNITES[int(c)] for c in str(n))
    if n == 0:
        return "zéro"
    parts: list[str] = []
    for valeur, nom in _ECHELLES:
        q, n = divmod(n, valeur)
        if q:
            parts.append(f"{_moins_de_mille(q, final=False)} {nom}{'s' if q > 1 else ''}")
    mille, reste = divmod(n, 1000)
    if mille:
        parts.append("mille" if mille == 1 else f"{_moins_de_mille(mille, final=False)} mille")
    if reste:
        parts.append(_moins_de_mille(reste, final=True))
    return " ".join(parts)


def _decimale(frac: str) -> str:
    """Les décimales : un nombre si court et sans zéro en tête (« 33 »), sinon chiffre à chiffre."""
    if len(frac) <= 2 and not frac.startswith("0"):
        return en_lettres(int(frac))
    return " ".join(_UNITES[int(c)] for c in frac)


_ORDINAUX = {1: "premier", 2: "deuxième", 3: "troisième", 4: "quatrième", 5: "cinquième"}
_MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
         "novembre", "décembre"]
_SEP = "[  ]"  # espace, insécable, fine insécable : séparateurs de milliers

_DATE = re.compile(r"(?<![\w/])(\d{1,2})/(\d{1,2})/(\d{4})(?![\w/])")
_HEURE = re.compile(r"(?<![\w.,])(\d{1,2})\s?[hH](?:(\d{2})(?!\d))?(?![\wé])")
_ORDINAL = re.compile(r"(?<![\w.,])(\d+)(er|ère|re|e|ème)(?![\w])")
_NOMBRE = re.compile(rf"(?<![\d.,])(\d{{1,3}}(?:{_SEP}\d{{3}})+(?!\d)|\d+)(?:([.,])(\d+))?")

#: Un nom suivi d'une version puis d'une taille (« Qwen4-27B ») se lisait « quatre-vingt-sept » : le trait d'union
#: collait les deux nombres (briefing du 2026-12-25).
_NOM_ET_TAILLE = re.compile(r"(?<=[A-Za-zÀ-ÿ])[ -]?(\d[\d.]*)-(?=\d+(?:[.,]\d+)?[A-Za-z])")
_TRAIT_ET_CHIFFRE = re.compile(r"(?<=[A-Za-zÀ-ÿ])-(?=\d)|(?<=\d)-(?=[A-Za-zÀ-ÿ])")
_ISO = re.compile(r"(?<![\w-])(\d{4})-(\d{2})-(\d{2})(?![\w-])")
_INTERVALLE = re.compile(r"(?<![\w.,-])(\d+(?:,\d+)?)-(\d+(?:,\d+)?)(?![\w-]|[.,]\d)")
#: « 1.1.1 » se lisait « un point un.1 » : à trois nombres et plus, c'est une version, chaque point se dit.
_VERSION = re.compile(r"(?<![\d.,])\d+(?:\.\d+){2,}(?![\d])")
_V = re.compile(r"\b(?:version\s+)?v(?=\d)", re.IGNORECASE)
_DOLLARS_DEVANT = re.compile(rf"\$\s?(\d+(?:{_SEP}\d{{3}})*(?:[.,]\d+)?)(?:\s?(milliards?|millions?|[MB])\b)?")
_ECHELLE_DOLLARS = {"M": "millions", "B": "milliards"}
_FORUM = re.compile(r"(?<![\w/])r/(?=\w)")

_SUFFIXES = [
    (re.compile(r"\s?(milliards?|millions?)\s?\$"), r" \1 de dollars"),
    (re.compile(r"\s?\$"), " dollars"),
    (re.compile(r"\s?G(?:i?o|iB|B)\b"), " gigaoctets"),
    (re.compile(r"\s?M(?:i?o|iB|B)\b"), " mégaoctets"),
    (re.compile(r"\s?T(?:i?o|iB|B)\b"), " téraoctets"),
    (re.compile(r"\s?GHz\b"), " gigahertz"),
    (re.compile(r"\s?MHz\b"), " mégahertz"),
    (re.compile(r"\s?%"), " pour cent"),
    (re.compile(r"\s?€"), " euros"),
    (re.compile(r"\s?°\s?C\b"), " degrés Celsius"),
    (re.compile(r"\s?°"), " degrés"),
]


#: Signes et unités collés à un nombre, relevés dans cinquante briefings le 2026-12-30 : « -70 % » perdait son « moins »,
#: « 750 W » et « 256k » se lisaient par la lettre, « 2.5x » disait « ixe ».
_SIGNES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<![\w,.])[-−–](?=\d+(?:[.,]\d+)?\s?%)"), "moins "),
    (re.compile(r"(?<!\w)\+\s?(?=\d)"), "plus "),
    (re.compile(r"(?:(?<!\w)#|\bn[°º]\s?)(?=\d)"), "numéro "),
    (re.compile(r"(?<!\w)[~≈]\s?(?=\d)"), "environ "),
    (re.compile(r"\b24/7\b"), "24 heures sur 24"),
    (re.compile(r"(?<=\d)\s?[x×]\s?(?=\d)"), " par "),
    (re.compile(r"(?<!\w)[x×](?=\d)"), "fois "),
    (re.compile(r"(?<=\d)\s?[x×](?!\w)"), " fois"),
    (re.compile(r"(?<=\d)\s?Hz\b"), " hertz"),
    (re.compile(r"(?<=\d)\s?W\b"), " watts"),
    (re.compile(r"(?<=\d)p\b"), " pé"),
    (re.compile(r"(?<=\d)\s?k\b"), " mille"),
    (re.compile(r"(?<=\d)\s?M€"), " millions d'euros"),
    (re.compile(r"(?<=\d)\s?M\s?\$"), " millions de dollars"),
    (re.compile(r"(?<=\d)\s?Mds?\s?\$"), " milliards de dollars"),
    (re.compile(r"(?<=\d)\s?Mds?\s?€"), " milliards d'euros"),
    (re.compile(r"(?<=\d)\s?Mds?\b"), " milliards"),
    (re.compile(r"(?<![\d.,])1\s?M\b"), "1 million"),
    (re.compile(r"(?<=\d)\s?M\b"), " millions"),
    (re.compile(r"(?<=\d)\s?B\s(?:de\s)?(?=param)"), " milliards de "),
]


def _avec_zeros(chiffres: str) -> str:
    """« 2.07.02 » n'est pas « 2.7.2 », et un mode « 0600 » commence par zéro : les zéros de tête se disent."""
    reste = chiffres.lstrip("0")
    return " ".join(["zéro"] * (len(chiffres) - len(reste)) + ([en_lettres(int(reste))] if reste else []))


def _remplacer_nombre(m: re.Match[str]) -> str:
    mots = _avec_zeros(re.sub(_SEP, "", m.group(1)))
    if m.group(3) is not None:
        mots += (" virgule " if m.group(2) == "," else " point ") + _decimale(m.group(3))
    return mots


def _unites_collees(texte: str) -> str:
    """« 20b », « H800 », « Qwen3 » : le nombre se lit, la lettre voisine reste séparée par une espace."""
    texte = re.sub(r"(?<=[A-Za-zÀ-ÿ])(?=\d)", " ", texte)
    return re.sub(r"(?<=\d)(?=[A-Za-zÀ-ÿ])", " ", texte)


def normaliser(texte: str, langue: str = "fr") -> str:
    """Le texte avec ses nombres en lettres. Les autres langues passent telles quelles."""
    if not texte or not langue.lower().startswith("fr") or not re.search(r"\d", texte):
        return texte

    def date(m: re.Match[str]) -> str:
        j, mo, a = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (1 <= j <= 31 and 1 <= mo <= 12):
            return m.group(0)
        jour = "premier" if j == 1 else en_lettres(j)
        return f"{jour} {_MOIS[mo - 1]} {en_lettres(a)}"

    def heure(m: re.Match[str]) -> str:
        h, mn = int(m.group(1)), m.group(2)
        if h > 24:
            return m.group(0)
        compte = en_lettres(h)
        mots = f"{compte}{'e' if compte.endswith('un') else ''} heure{'s' if h > 1 else ''}"  # « vingt et une heures »
        return f"{mots} {en_lettres(int(mn))}" if mn and int(mn) else mots

    def ordinal(m: re.Match[str]) -> str:
        n = int(m.group(1))
        if n == 1:
            return "première" if m.group(2) in ("ère", "re") else "premier"
        base = en_lettres(n)
        if base.endswith("s") and (base.endswith("cents") or base.endswith("vingts")):
            base = base[:-1]
        if base.endswith("e"):
            base = base[:-1]
        elif base.endswith("cinq"):
            base += "u"
        elif base.endswith("neuf"):
            base = base[:-1] + "v"
        return f"{base}ième"

    def dollars(m: re.Match[str]) -> str:
        echelle = m.group(2)
        return f"{m.group(1)} {_ECHELLE_DOLLARS.get(echelle, echelle)} de dollars" if echelle else f"{m.group(1)} $"

    texte = _ISO.sub(lambda m: f"{int(m.group(3))}/{int(m.group(2))}/{m.group(1)}", texte)
    texte = _DATE.sub(date, texte)
    texte = _FORUM.sub("", texte)
    texte = _DOLLARS_DEVANT.sub(dollars, texte)
    for signe, mot in _SIGNES:
        texte = signe.sub(mot, texte)
    texte = _V.sub("version ", texte)
    texte = _NOM_ET_TAILLE.sub(r" \1, ", texte)
    texte = _TRAIT_ET_CHIFFRE.sub(" ", texte)
    texte = _INTERVALLE.sub(r"\1 à \2", texte)
    texte = _VERSION.sub(lambda m: " point ".join(_avec_zeros(n) for n in m.group(0).split(".")), texte)
    texte = _HEURE.sub(heure, texte)
    texte = _ORDINAL.sub(ordinal, texte)
    texte = _unites_collees(texte)

    sortie: list[str] = []
    dernier = 0
    for m in _NOMBRE.finditer(texte):
        sortie.append(texte[dernier:m.start()])
        sortie.append(_remplacer_nombre(m))
        dernier = m.end()
        for rx, mot in _SUFFIXES:
            s = rx.match(texte, dernier)
            if s:
                sortie.append(s.expand(mot))
                dernier = s.end()
                break
    sortie.append(texte[dernier:])
    return "".join(sortie)
