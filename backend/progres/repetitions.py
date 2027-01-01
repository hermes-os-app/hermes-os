"""Ce que l'opérateur redemande, et la proposition de s'en charger (2026-12-30).

Trois jours différents au moins : la même question posée cinq fois dans l'heure est une question mal comprise, pas une habitude.
Aucun modèle ici : deux demandes sont la même quand leurs mots se recouvrent. Rien n'est créé sans un clic, et « jamais » vaut pour
toujours. Une demande à heure régulière devient une routine, un rappel devient une règle sans modèle, le reste un brouillon de
compétence ; les trois gardent leur propre accord d'Aegis.
"""
from __future__ import annotations

import hashlib
import logging
import re
import statistics
import time
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.progres import magasin
from backend.progres.echecs import _quand

logger = logging.getLogger("hermes_os.progres")
JOURS = 45
JOURS_DISTINCTS = 3
PROCHES = 0.6
REGULIER_MIN = 75
PLUS_TARD_JOURS = 14
EN_ATTENTE_MAX = 3
NOMS_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
VIDES = frozenset("le la les un une des de du d l et ou à a au aux en dans sur pour par avec que qui quoi quel quelle est ce c cet cette ces "
                  "mon ma mes ton ta tes son sa ses moi me m te t se s je j tu il elle on nous vous y ne n pas plus peux peut veux voudrais "
                  "fais fait faire dis donne stp merci ok oui non hermes jarvis salut bonjour the of to and".split())
FINIS = ("acceptee", "jamais", "arretee")


def _mots(texte: str) -> frozenset[str]:
    return frozenset(m for m in re.findall(r"[a-zà-öø-ÿœ]+", texte.lower().replace("’", "'")) if m not in VIDES and len(m) > 1)


def _depuis() -> float:
    """Le premier passage. Avant lui, les conversations archivées ne comptent pas : ce sont surtout des essais rangés d'un bloc."""
    with magasin.verrou:
        d = magasin.lire("repetitions", {})
        if not d.get("depuis"):
            d["depuis"] = time.time()
            magasin.ecrire("repetitions", d)
        return float(d["depuis"])


def _demandes(maintenant: float) -> list[dict[str, Any]]:
    depuis = _depuis()
    sortie = []
    for r in magasin.requete("hermes.db", "SELECT m.content, m.timestamp, s.archived_at, s.metadata_json, m.session_id FROM conversation_message m "
                             "JOIN conversation_session s ON s.session_id = m.session_id WHERE m.role = 'user' ORDER BY m.id DESC LIMIT 4000"):
        quand, texte = _quand(r["timestamp"]), " ".join(str(r["content"] or "").split())
        if (quand < maintenant - JOURS * 86_400 or not 8 <= len(texte) <= 600 or texte.startswith(("/", "["))
                or '"travail_de_fond": true' in str(r["metadata_json"] or "") or (r["archived_at"] and quand < depuis)):
            continue
        mots = _mots(texte)
        if len(mots) >= 2:
            sortie.append({"texte": texte, "mots": mots, "quand": quand, "session_id": r["session_id"]})
    return sorted(sortie, key=lambda x: x["quand"])


def _groupes(demandes: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    groupes: list[list[dict[str, Any]]] = []
    for d in demandes:
        for g in groupes:
            if len(g[0]["mots"] & d["mots"]) / len(g[0]["mots"] | d["mots"]) >= PROCHES:
                g.append(d)
                break
        else:
            groupes.append([d])
    return groupes


def _horaire(instants: list[float]) -> Optional[tuple[str, list[int]]]:
    """`(HH:MM, jours)` si les demandes tombent à la même heure. `jours` vide : tous les jours."""
    dates = [datetime.fromtimestamp(i) for i in instants]
    minutes = [d.hour * 60 + d.minute for d in dates]
    milieu = statistics.median(minutes)
    if any(min(abs(m - milieu), 1440 - abs(m - milieu)) > REGULIER_MIN for m in minutes):
        return None
    jours = sorted({d.weekday() for d in dates})
    semaines = {d.isocalendar()[:2] for d in dates}
    # Un seul jour de la semaine, trois semaines de suite : c'est ce jour-là. Moins net, on propose tous les jours et il corrige.
    return f"{int(milieu) // 60:02d}:{int(milieu) % 60 // 5 * 5:02d}", jours if len(jours) == 1 and len(semaines) >= 3 else []


def cron(heure: str, jours: list[int]) -> str:
    h, m = heure.split(":")
    return f"{int(m)} {int(h)} * * {','.join(str((j + 1) % 7) for j in sorted(jours)) or '*'}"


def _quand_dit(heure: str, jours: list[int]) -> str:
    return ("tous les jours" if not jours or len(jours) == 7 else "le " + ", le ".join(NOMS_JOURS[j] for j in jours)) + f" à {heure.replace(':', ' h ')}"


def _ident(mots: frozenset[str]) -> str:
    return hashlib.sha256(" ".join(sorted(mots)).encode()).hexdigest()[:12]


def _durees() -> dict[str, float]:
    sortie: dict[str, list[float]] = {}
    for r in magasin.requete("hermes.db", "SELECT session_id, debut, fin FROM conversation_tour WHERE statut = 'termine' AND fin IS NOT NULL"):
        sortie.setdefault(r["session_id"], []).append(max(0.0, _quand(r["fin"]) - _quand(r["debut"])))
    return {k: statistics.mean(v) for k, v in sortie.items()}


def chercher(maintenant: Optional[float] = None) -> int:
    """Une passe : combien de propositions neuves. Une proposition écartée n'est jamais refaite, une remise à plus tard attend."""
    t = maintenant if maintenant is not None else time.time()
    durees, neuves = _durees(), 0
    groupes = [g for g in _groupes(_demandes(t)) if len({datetime.fromtimestamp(d["quand"]).date() for d in g}) >= JOURS_DISTINCTS]
    with magasin.verrou:
        d = magasin.lire("repetitions", {})
        props: list[dict[str, Any]] = d.setdefault("propositions", [])
        for g in sorted(groupes, key=len, reverse=True):
            connue = next((p for p in props if len(set(p["mots"]) & g[0]["mots"]) / len(set(p["mots"]) | g[0]["mots"]) >= PROCHES), None)
            instants = [x["quand"] for x in g]
            if connue is not None:
                nouvelles = [i for i in instants if i > float(connue.get("dernier") or 0)]
                connue["fois"], connue["dernier"] = int(connue["fois"]) + len(nouvelles), max([*instants, float(connue.get("dernier") or 0)])
                # Il la redemande à la main alors que Hermes s'en charge : elle ne lui sert pas telle quelle.
                if connue["etat"] == "acceptee":
                    connue["redemandee"] = int(connue.get("redemandee") or 0) + sum(i > float(connue.get("decide_le") or 0) for i in nouvelles)
                elif connue["etat"] == "plus_tard" and nouvelles and t > float(connue["decide_le"]) + PLUS_TARD_JOURS * 86_400:
                    connue["etat"] = "proposee"
                continue
            if sum(p["etat"] == "proposee" for p in props) >= EN_ATTENTE_MAX:
                break
            regulier, dernier = _horaire(instants), g[-1]
            rappel = re.match(r"(?i)\s*rappelle[- ]moi\s+(?:de\s+|d')?(.+)", dernier["texte"])
            genre = "regle" if rappel and regulier else "routine" if regulier else "competence"
            temps = [durees[x["session_id"]] for x in g if x["session_id"] in durees]
            props.append({
                "id": _ident(g[0]["mots"]), "genre": genre, "mots": sorted(g[0]["mots"]), "titre": dernier["texte"][:90],
                "consigne": rappel[1] if genre == "regle" else dernier["texte"], "heure": regulier[0] if regulier else "",
                "jours": regulier[1] if regulier else [], "fois": len(g), "exemples": [{"quand": i} for i in instants[-6:]], "premier": instants[0],
                "dernier": instants[-1], "session_id": dernier["session_id"], "duree_s": round(statistics.mean(temps)) if temps else 0,
                "etat": "proposee", "cree": t})
            neuves += 1
        d["passe_le"] = t
        magasin.ecrire("repetitions", d)
    return neuves


def lister() -> list[dict[str, Any]]:
    return [_vue(p) for p in magasin.lire("repetitions", {}).get("propositions") or []]


def _vue(p: dict[str, Any]) -> dict[str, Any]:
    v = {k: x for k, x in p.items() if k != "mots"}
    if p.get("heure"):
        v["quand"] = _quand_dit(p["heure"], p["jours"])
        v["essai"] = essai(p)
    if p["etat"] == "acceptee":
        n = _passages(p)
        v["passages"], v["gagne_s"] = n, n * int(p.get("duree_s") or 0)
        v["inutile"] = int(p.get("redemandee") or 0) >= 3
    return v


def _passages(p: dict[str, Any]) -> int:
    """Combien de fois elle a dû tourner depuis l'accord : le nombre d'échéances passées. Une estimation, dite comme telle à l'écran."""
    if not p.get("heure") or not p.get("decide_le"):
        return 0
    return len(_echeances(p, float(p["decide_le"]), time.time()))


def _echeances(p: dict[str, Any], debut: float, fin: float) -> list[float]:
    h, m = (int(x) for x in p["heure"].split(":"))
    j, sortie = datetime.fromtimestamp(debut).replace(hour=h, minute=m, second=0, microsecond=0), []
    while j.timestamp() <= fin:
        if j.timestamp() >= debut and (not p["jours"] or j.weekday() in p["jours"]):
            sortie.append(j.timestamp())
        j += timedelta(days=1)
    return sortie


def essai(p: dict[str, Any], maintenant: Optional[float] = None) -> list[dict[str, Any]]:
    """Ce qu'elle aurait fait les sept derniers jours, et si l'opérateur l'avait demandé ce jour-là. Rien n'est lancé."""
    t = maintenant if maintenant is not None else time.time()
    jours = {datetime.fromtimestamp(e["quand"]).date() for e in p.get("exemples") or []}
    return [{"quand": e, "demandee": datetime.fromtimestamp(e).date() in jours} for e in _echeances(p, t - 7 * 86_400, t)]


def _changer(ident: str, **champs: Any) -> dict[str, Any]:
    with magasin.verrou:
        d = magasin.lire("repetitions", {})
        p = next((x for x in d.get("propositions") or [] if x["id"] == ident), None)
        if p is None:
            raise LookupError("cette proposition n'existe plus")
        p.update(champs)
        magasin.ecrire("repetitions", d)
        return dict(p)


def modifier(ident: str, *, consigne: str = "", heure: str = "", jours: Optional[list[int]] = None) -> dict[str, Any]:
    p = _changer(ident)
    if p["etat"] not in ("proposee", "plus_tard"):
        raise ValueError("elle est déjà décidée")
    if heure and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", heure):
        raise ValueError("une heure comme 18:30 est attendue")
    neuf: dict[str, Any] = {"consigne": " ".join(consigne.split())[:2000] or p["consigne"], "heure": heure or p["heure"],
                            "jours": p["jours"] if jours is None else sorted({int(j) for j in jours if 0 <= int(j) <= 6})}
    if neuf["heure"] and p["genre"] == "competence":
        neuf["genre"] = "routine"
    return _vue(_changer(ident, **neuf))


def repondre(ident: str, reponse: str) -> dict[str, Any]:
    if reponse == "oui":
        return _accepter(ident)
    if reponse not in ("plus_tard", "jamais"):
        raise ValueError("réponse inconnue")
    return _vue(_changer(ident, etat=reponse, decide_le=time.time()))


def _accepter(ident: str) -> dict[str, Any]:
    p = _changer(ident)
    if p["etat"] in FINIS:
        raise ValueError("elle est déjà décidée")
    if p["genre"] == "regle":
        from backend.automatismes import regles

        r = regles.enregistrer({"quand": "horaire", "heure": p["heure"], "jours": p["jours"], "alors": "telephone", "texte": p["consigne"][:300]})
        return _vue(_changer(ident, etat="acceptee", decide_le=time.time(), cible=r["id"]))
    if p["genre"] == "routine":
        from backend.services import routines_agent

        r = routines_agent.creer(p["titre"][:60], cron(p["heure"], p["jours"]), p["consigne"])
        if r["statut"] == "creee":
            return _vue(_changer(ident, etat="acceptee", decide_le=time.time(), cible=r["id"]))
        if r["statut"] == "approbation_requise":
            return _vue(_changer(ident, etat="accord"))
        raise ValueError(str(r.get("raison") or "la création est refusée"))
    from backend.skills import depuis_travail

    b = depuis_travail.rediger("conversation", p["session_id"])
    return _vue(_changer(ident, etat="acceptee", decide_le=time.time(), cible=b["id"]))


def apres_accord(nom: str, horaire: str) -> bool:
    """L'accord donné dans la Garde reprend la création : la tentative identique, celle qu'il vient d'accepter, et aucune autre."""
    for p in magasin.lire("repetitions", {}).get("propositions") or []:
        if p["etat"] == "accord" and p["titre"][:60].strip() == nom and cron(p["heure"], p["jours"]) == horaire:
            return _accepter(p["id"])["etat"] == "acceptee"
    return False


def arreter(ident: str) -> dict[str, Any]:
    p = _changer(ident)
    if p["etat"] != "acceptee":
        raise ValueError("elle ne tourne pas")
    if p["genre"] == "regle":
        from backend.automatismes import regles

        regles.retirer(p["cible"])
    elif p["genre"] == "routine":
        from backend.services import routines_agent

        routines_agent.suspendre(p["cible"], "arrêtée depuis « Ce que Hermes a appris »")
    return _vue(_changer(ident, etat="arretee", decide_le=time.time()))
