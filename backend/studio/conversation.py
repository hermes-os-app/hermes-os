"""La conversation du Studio : « refais le plan 4 plus sombre » devient des actions à valider (2026-12-23, audit D1).

L'opérateur dictait ses retouches à un agent extérieur, qui relisait tout le projet à chaque fois. Ici, le réécrivain
déjà servi pour le Studio (`consigne.py`, même modèle, même chemin, donc même bail) reçoit le projet ouvert et répond par
une phrase et des **actions proposées** : réécrire une consigne, changer un réglage, créer un plan, mettre un rendu en file.

Ce module n'agit pas. Ce n'est pas une boucle d'agent : un message, un appel, une réponse. Chaque action est contrôlée
contre le tableau et les bornes des réglages, montrée avec son avant et son après, et c'est l'écran qui l'applique, sur un
clic, par les mêmes fonctions que ses propres boutons (donc avec « Annuler »). Un rendu ne part jamais sans ce clic.

L'historique vit dans le dossier du projet (`.studio-chat.json`) : renommer ou sauvegarder le projet l'emporte.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from typing import Any, Callable, Optional

from backend.studio import consigne as consignes
from backend.studio import controle, emplacements, methode, projets, reglages, rendus, tableau, verdicts, workflows

logger = logging.getLogger("hermes_os.studio.conversation")

NOM = ".studio-chat.json"
MESSAGES_GARDES = 400
#: Ce que le modèle relit de la conversation : au-delà, un vieux message fait revenir une demande déjà réglée.
MESSAGES_RELUS = 12
TEXTE_MAXI = 4000
DELAI_S = 240.0
ACTIONS_MAXI = 8
ETATS_ACTION = ("proposee", "appliquee", "ecartee")
#: Ce qu'un plan neuf peut porter comme première étape.
_SORTES_DE_FICHE = {"personnage": "Nouveau personnage", "decor": "Nouveau décor", "accessoire": "Nouvel accessoire"}
_PREMIERES_ETAPES = ("h3_image_cle", "h3_brouillon", "ltx_video", "krea2_image")
_MEDIAS = {"image", "images", "audio", "video"}

_VERROU = threading.RLock()
_OCCUPE = threading.Lock()


class ConversationImpossible(ValueError):
    pass


# ── L'historique ─────────────────────────────────────────────────────────


def _chemin(projet: str) -> str:
    return os.path.join(tableau._dossier(projet), NOM)


def lire(projet: str) -> list[dict[str, Any]]:
    try:
        with open(_chemin(projet), encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return []
    messages = d.get("messages") if isinstance(d, dict) else None
    return [m for m in messages or [] if isinstance(m, dict) and m.get("id")]


def _ecrire(projet: str, messages: list[dict[str, Any]]) -> None:
    chemin = _chemin(projet)
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    provisoire = f"{chemin}.{os.getpid()}.{threading.get_ident()}.part"
    with open(provisoire, "w", encoding="utf-8") as f:
        json.dump({"messages": messages[-MESSAGES_GARDES:]}, f, ensure_ascii=False, indent=1)
    os.replace(provisoire, chemin)


def _ajouter(projet: str, message: dict[str, Any]) -> dict[str, Any]:
    complet = {"id": uuid.uuid4().hex[:12], "quand": time.time(), **message}
    with _VERROU:
        _ecrire(projet, [*lire(projet), complet])
    return complet


def marquer(projet: str, message: str, action: str, etat: str) -> dict[str, Any]:
    """L'action a été appliquée ou écartée par l'opérateur : l'historique le garde, et le modèle le saura."""
    if etat not in ETATS_ACTION:
        raise ConversationImpossible(f"état inconnu : {etat}")
    with _VERROU:
        messages = lire(projet)
        for m in messages:
            for a in m.get("actions") or []:
                if m["id"] == message and a.get("id") == action:
                    a["etat"] = etat
                    _ecrire(projet, messages)
                    return a
    raise ConversationImpossible("cette proposition n'existe plus")


def effacer(projet: str) -> None:
    with _VERROU:
        _ecrire(projet, [])


def suivre(correspondances: dict[str, str]) -> None:
    """Les fichiers cités par les actions suivent un déplacement, comme dans le tableau."""
    if not correspondances:
        return
    racine = emplacements.sous(emplacements.PROJETS)
    dossiers = [os.path.join(racine, n) for n in (os.listdir(racine) if os.path.isdir(racine) else [])]
    with _VERROU:
        for dossier in [*dossiers, emplacements.sous(emplacements.SANS_PROJET)]:
            chemin = os.path.join(dossier, NOM)
            try:
                with open(chemin, encoding="utf-8") as f:
                    avant = json.load(f)
                apres = rendus.remplacer(avant, correspondances)
                if apres != avant:
                    with open(chemin + ".part", "w", encoding="utf-8") as f:
                        json.dump(apres, f, ensure_ascii=False, indent=1)
                    os.replace(chemin + ".part", chemin)
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                logger.warning("conversation non suivie : %s", chemin, exc_info=True)


# ── Ce que le modèle reçoit ──────────────────────────────────────────────

_ROLE = """Tu es l'assistant du Studio vidéo. Tu aides l'opérateur à fabriquer son film plan par plan. Tu ne fais rien toi-même :
tu proposes des actions, il les applique ou non d'un clic.

Règles de conduite :
- Réponds en français, tutoie-le, en une à trois phrases courtes. Dis ce que tu changes et pourquoi, sans promettre le résultat.
- Un plan à la fois : ne propose jamais plus d'un rendu par réponse. Après un rendu, attends son verdict.
- Ne change que ce qu'il demande. Pour une retouche, repars de la consigne existante et garde tout le reste mot pour mot.
- Si la demande est ambiguë (quel plan, quel sens), pose une seule question et ne propose aucune action.
- Tu ne vois ni les images ni les vidéos : n'affirme rien sur leur contenu. Appuie-toi sur les verdicts et les raisons écrites.
- N'invente ni bloc, ni réglage, ni fichier : seuls ceux de la fiche du projet existent.
- Un réglage déjà refusé avec sa raison ne se repropose pas.

Réponds par UN SEUL objet JSON, sans rien autour :
{"reponse": "ta phrase", "actions": [ ... ]}
Les actions possibles (liste vide si aucune) :
- {"type": "consigne", "bloc": "<id du bloc>", "consigne": "<la consigne entière, en anglais>", "raison": "<pourquoi, en français>"}
- {"type": "reglage", "bloc": "<id du bloc>", "reglages": {"<nom>": <valeur>}, "raison": "..."}
- {"type": "plan", "nom": "<nom court, en français>", "texte": "<ce que la voix off dit sous ce plan ; vide si elle se tait>",
   "apres": "<id du plan précédent>", "etape": "h3_image_cle", "consigne": "<ce qu'on y voit, en anglais>", "raison": "..."}
- {"type": "fiche", "genre": "personnage | decor | accessoire", "nom": "<son nom>", "consigne": "<sa description, en anglais>", "raison": "..."}
- {"type": "rendu", "bloc": "<id du bloc>", "raison": "..."}
Une planche, une fiche ou un « plan de personnage » (ou de décor, d'objet) est une action "fiche" : elle va avec les personnages et décors,
jamais dans les plans du film.
"""


def _outil_present(nom: str) -> bool:
    fiche = workflows.catalogue().get(nom)
    return fiche is not None and fiche.get("pret") is not False


def _image_de_depart() -> str:
    """H3 Image, ou Krea 2 quand ses modèles manquent (carte de 8 Go, Union européenne) : l'assistant proposait un rendu impossible."""
    return "krea2_image" if not _outil_present("h3_image_cle") and _outil_present("krea2_image") else "h3_image_cle"


def _systeme() -> str:
    """La partie qui ne change jamais, en tête : le modèle la garde en cache d'un message à l'autre."""
    guides = consignes._GUIDES
    lus = {n: (guides / f"{n}.txt").read_text(encoding="utf-8") for n in ("h3_image_cle", "h3_ref2va", "krea2", "methode_hermes")}
    return "\n\n".join((
        _ROLE.replace('"etape": "h3_image_cle"', f'"etape": "{_image_de_depart()}"'),
        "Les guides qui suivent disent comment écrire le champ `consigne`. Leur demande de « répondre avec la consigne seule » ne "
        "s'applique pas ici : la consigne va dans le JSON.",
        f"=== Consigne d'un bloc h3_image_cle ===\n{lus['h3_image_cle']}",
        f"=== Consigne d'un bloc h3_brouillon ===\n{lus['h3_ref2va']}",
        *([f"=== Consigne d'un bloc ltx_video ===\n{consignes.guide('video', 5, 'ltx_video')}"] if _outil_present("ltx_video") else []),
        f"=== Consigne d'un bloc krea2_image ===\n{lus['krea2']}",
        f"=== Règles de la maison ===\n{lus['methode_hermes']}",
        "=== Réglages modifiables ===\n" + "\n".join(_reglages_de(w) for w in workflows.DESCRIPTIONS if w != "ltx_video" or _outil_present(w))))


def _reglages_de(workflow: str) -> str:
    lignes = []
    for r in reglages.REGLAGES.get(workflow, ()):
        if r.genre in _MEDIAS or r.dossier:
            continue
        bornes = f" {r.mini:g} à {r.maxi:g}" if r.mini is not None and r.maxi is not None else ""
        choix = f" parmi {', '.join(r.choix[:12])}" if r.choix else ""
        lignes.append(f"{r.nom} ({r.libelle}, {r.genre}{bornes}{choix})")
    return f"{workflow} : " + " ; ".join(lignes)


def _images_citees(b: dict[str, Any]) -> list[str]:
    p = (b.get("fiche") or {}).get("parametres") or {}
    refs = [str(r) for r in p.get("references") or [] if r]
    depart = str(p.get("premiere_image") or "")
    if b.get("workflow") == "h3_brouillon" and depart and p.get("depart_en_reference") is not False:
        refs = [depart, *[r for r in refs if r != depart]]
    return [os.path.basename(r) for r in refs]


def _vises(t: dict[str, Any], textes: list[str], bloc_ouvert: str) -> set[str]:
    """Les plans dont on parle : numéro (« plan 4 »), nom, ou bloc ouvert à l'écran. Eux seuls sont donnés en entier."""
    tout = " ".join(textes).casefold()
    rangs = {int(n) for n in re.findall(r"\bplans?\s*(?:n°\s*)?(\d{1,3})\b", tout)}
    vises = {p["id"] for i, p in enumerate(t["plans"], 1)
             if i in rangs or (len(str(p.get("nom") or "")) > 3 and str(p["nom"]).casefold() in tout)}
    return vises | {str(b.get("plan") or b["id"]) for b in [*t["blocs"], *t["bibliotheque"]] if b["id"] == bloc_ouvert}


def _court(texte: str, n: int) -> str:
    propre = " ".join(str(texte or "").split())
    return propre if len(propre) <= n else propre[:n] + "…"


def _decrire_bloc(b: dict[str, Any], entier: bool, ouvert: bool) -> str:
    fiche = b.get("fiche") or {}
    p = {k: v for k, v in (fiche.get("parametres") or {}).items() if k != "prefixe" and v not in (None, "", [])}
    lignes = [f"  - bloc {b['id']}{' (ouvert à l’écran)' if ouvert else ''} : {b.get('workflow')}"]
    if b.get("choisi"):
        jugement = controle.lire(b["choisi"])
        dit = {"ok": "gardé", "reserve": "réserve", "refaire": "à refaire"}.get(jugement["verdict"], "pas encore jugé")
        lignes[0] += (f", rendu {os.path.basename(b['choisi'])} ({len(b.get('fichiers') or [])} essai(s)), verdict : {dit}"
                      + (f" — {jugement['note']}" if jugement["note"] else ""))
    else:
        lignes[0] += ", pas encore rendu"
    if b.get("source"):
        lignes[0] += f", part de {b['source']}"
    images = _images_citees(b)
    if images:
        lignes.append("    images : " + ", ".join(f"<Picture {i}> = {n}" for i, n in enumerate(images, 1)))
    autres = {k: v for k, v in p.items() if k not in ("references", "premiere_image")}
    if autres:
        lignes.append("    réglages : " + _court(json.dumps(autres, ensure_ascii=False), 1500 if entier else 300))
    if fiche.get("consigne"):
        lignes.append("    consigne : " + (str(fiche["consigne"]).strip() if entier else _court(fiche["consigne"], 220)))
    return "\n".join(lignes)


def _en_file(projet: str) -> list[str]:
    """Les plans du projet encore en file, ou échoués, lus dans le journal : rien n'est demandé à ComfyUI."""
    try:
        with open(emplacements.travail("nuit", "rapport.json"), encoding="utf-8") as f:
            plans = json.load(f).get("plans") or []
    except (OSError, ValueError, AttributeError):
        return []
    dits = {"en_attente": "en attente", "en_cours": "en cours", "echoue": "échoué"}
    return [f"{p.get('identifiant')} : {dits[p['etat']]}" + (f" ({_court(p.get('raison'), 160)})" if p.get("raison") else "")
            for p in plans if p.get("etat") in dits and projets.projet_de(str((p.get("parametres") or {}).get("prefixe") or "")) == projet][:30]


def contexte(projet: str, t: dict[str, Any], textes: list[str], bloc_ouvert: str = "") -> str:
    """La fiche du projet ouvert, telle que le tableau la garde : histoire, bibliothèque, plans, rendus et verdicts."""
    vises = _vises(t, textes, bloc_ouvert)
    lignes = [f"PROJET : {projet or 'Sans projet'} ({len(t['plans'])} plans)", "", "PERSONNAGES ET DÉCORS :"]
    for b in t["bibliotheque"]:
        lignes.append(f"- {b.get('nom')} ({b.get('genre')})")
        lignes.append(_decrire_bloc(b, b["id"] in vises, b["id"] == bloc_ouvert))
    lignes += ["", "PLANS, dans l'ordre du film :"]
    for i, p in enumerate(t["plans"], 1):
        lignes.append(f"Plan {i} — {p.get('nom') or 'sans nom'} (id {p['id']})" + (f" ; voix off : « {_court(p['texte'], 600)} »" if p.get("texte") else ""))
        lignes += [_decrire_bloc(b, p["id"] in vises, b["id"] == bloc_ouvert) for b in t["blocs"] if b["plan"] == p["id"]]
    file = _en_file(projet)
    if file:
        lignes += ["", "FILE DE RENDU :", *(f"- {x}" for x in file)]
    juges = [v for v in verdicts.lire(projet=projet) if v.get("note")][:12]
    if juges:
        lignes += ["", "SES DERNIERS VERDICTS :", *(f"- {v.get('identifiant') or os.path.basename(v['chemin'])} ({v['verdict']}) : "
                                                    f"{_court(v['note'], 240)}" for v in juges)]
    return "\n".join(lignes)


def _relus(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Les derniers échanges. Une proposition revient en note, avec ce que l'opérateur en a fait : pas en ordre à refaire."""
    sortie = []
    for m in messages[-MESSAGES_RELUS:]:
        if m.get("erreur"):
            continue
        if m["role"] == "moi":
            sortie.append({"role": "user", "content": str(m["texte"])})
            continue
        faits = [f"{a['titre']} : {'appliqué' if a['etat'] == 'appliquee' else 'écarté' if a['etat'] == 'ecartee' else 'pas encore décidé'}"
                 for a in m.get("actions") or []]
        sortie.append({"role": "assistant", "content": json.dumps(
            {"reponse": m["texte"], "actions": [], **({"note": "propositions déjà faites — " + " ; ".join(faits)} if faits else {})}, ensure_ascii=False)})
    return sortie


# ── Ce que le modèle rend ────────────────────────────────────────────────


def extraire_json(brut: str) -> Optional[dict[str, Any]]:
    """Le premier objet JSON complet du texte. Le modèle l'entoure parfois d'une phrase ou d'une clôture de code."""
    decodeur = json.JSONDecoder(strict=False)  # un retour à la ligne nu dans une consigne reste lisible
    for m in re.finditer(r"\{", brut or ""):
        try:
            d, _ = decodeur.raw_decode(brut, m.start())
        except ValueError:
            continue
        if isinstance(d, dict):
            return d
    return None


def _dire(v: Any) -> str:
    if v in (None, ""):
        return "réglage du fichier"
    if isinstance(v, bool):
        return "oui" if v else "non"
    if isinstance(v, list):
        return ", ".join(f"{os.path.basename(str(x.get('nom')))} {x.get('force', 1):g}" if isinstance(x, dict) else str(x) for x in v) or "aucune"
    return f"{v:g}".replace(".", ",") if isinstance(v, float) else str(v)


def _action(t: dict[str, Any], brut: dict[str, Any]) -> dict[str, Any]:
    """L'action contrôlée, avec son avant et son après. Lève `ConversationImpossible` si elle ne peut pas s'appliquer."""
    genre = brut.get("type")
    commun = {"id": uuid.uuid4().hex[:8], "type": genre, "etat": "proposee", "raison": _court(brut.get("raison") or "", 300)}
    noms = {p["id"]: (i, str(p.get("nom") or "sans nom")) for i, p in enumerate(t["plans"], 1)}

    if genre == "plan":
        nom = _court(brut.get("nom") or "", 60)
        if not nom:
            raise ConversationImpossible("un plan proposé sans nom")
        etape = brut.get("etape") or "h3_image_cle"
        if etape == "h3_image_cle":
            etape = _image_de_depart()
        if etape not in _PREMIERES_ETAPES:
            raise ConversationImpossible(f"« {etape} » ne peut pas ouvrir un plan")
        if not _outil_present(etape):
            raise ConversationImpossible(f"« {nom} » demande un modèle qui n'est pas installé sur ce PC")
        apres = str(brut.get("apres") or "")
        if apres not in noms:
            apres = t["plans"][-1]["id"] if t["plans"] else ""
        texte, consigne = str(brut.get("texte") or "").strip()[:2000], str(brut.get("consigne") or "").strip()[:20000]
        return {**commun, "titre": f"Nouveau plan « {nom} »", "nom": nom, "texte": texte, "consigne": consigne, "workflow": etape,
                "apres_plan": apres, "avant": f"{len(t['plans'])} plans" + (f", après « {noms[apres][1]} »" if apres else ""),
                "apres": "\n".join(x for x in (f"Plan « {nom} »", f"Voix off : {texte}" if texte else "", consigne) if x)}

    if genre == "fiche":
        nom, sorte = _court(brut.get("nom") or "", 60), str(brut.get("genre") or "")
        if sorte not in _SORTES_DE_FICHE:
            raise ConversationImpossible(f"fiche inconnue : « {sorte} »")
        if not nom:
            raise ConversationImpossible("une fiche proposée sans nom")
        consigne = str(brut.get("consigne") or "").strip()[:20000]
        titre = f"{_SORTES_DE_FICHE[sorte]} « {nom} »"
        return {**commun, "titre": titre, "nom": nom, "genre": sorte, "consigne": consigne,
                "avant": f"{len(t['bibliotheque'])} fiches", "apres": f"{titre}\n{consigne}".strip()}

    bloc = next((b for b in [*t["blocs"], *t["bibliotheque"]] if b["id"] == brut.get("bloc")), None)
    if bloc is None:
        raise ConversationImpossible(f"bloc inconnu : « {brut.get('bloc')} »")
    workflow, fiche = str(bloc.get("workflow") or ""), bloc.get("fiche") or {}
    p = fiche.get("parametres") or {}
    etape = str((workflows.DESCRIPTIONS.get(workflow) or {}).get("titre") or workflow).split(" — ")[0]
    lieu = f"plan {noms[bloc['plan']][0]}, « {noms[bloc['plan']][1]} »" if bloc.get("plan") in noms else f"« {bloc.get('nom')} »"
    commun |= {"bloc": bloc["id"], "plan": str(bloc.get("plan") or ""), "workflow": workflow}

    if genre == "consigne":
        neuve = str(brut.get("consigne") or "").strip()
        if not neuve:
            raise ConversationImpossible("une consigne vide")
        if neuve == str(fiche.get("consigne") or "").strip():
            raise ConversationImpossible(f"la consigne proposée pour {lieu} est déjà la tienne")
        ecarts = [r for r in methode.controler(workflow, neuve, p, genre=str(bloc.get("genre") or "")) if r["etat"] != "ok"
                  and r["id"] not in ("loras", "duree", "references", "taille_cle")]  # ceux-là tiennent à la fiche, pas à ce texte
        return {**commun, "titre": f"Consigne, {etape}, {lieu}", "avant": str(fiche.get("consigne") or ""), "apres": neuve,
                "ecarts": [{"titre": r["titre"], "mots": r["mots"], "explication": r["explication"]} for r in ecarts]}

    if genre == "reglage":
        voulus = brut.get("reglages")
        connus = {r.nom: r for r in reglages.REGLAGES.get(workflow, ())}
        if not isinstance(voulus, dict) or not voulus:
            raise ConversationImpossible("aucun réglage nommé")
        for k in voulus:
            if k not in connus or connus[k].genre in _MEDIAS or connus[k].dossier and connus[k].genre != "loras":
                # Un fichier se choisit à l'écran : un nom de modèle ou d'image inventé échouerait trois heures plus tard.
                raise ConversationImpossible(f"« {k} » ne se change pas d'ici pour {etape}")
        try:
            propres = reglages.valider(workflow, voulus)
            if "loras" in propres:
                propres["loras"] = _loras_connues(workflow, propres["loras"], p)
        except reglages.ReglageInvalide as e:
            raise ConversationImpossible(str(e)) from None
        propres = {k: v for k, v in propres.items() if v != p.get(k)}
        if not propres:
            raise ConversationImpossible(f"ces réglages sont déjà ceux de {lieu}")
        return {**commun, "titre": f"Réglages, {etape}, {lieu}", "reglages": propres,
                "avant": "\n".join(f"{connus[k].libelle} : {_dire(p.get(k, connus[k].defaut))}" for k in propres),
                "apres": "\n".join(f"{connus[k].libelle} : {_dire(v)}" for k, v in propres.items())}

    if genre == "rendu":
        minutes = rendus.minutes_typiques().get(workflow) or (workflows.DESCRIPTIONS.get(workflow) or {}).get("minutes")
        essais = len(bloc.get("fichiers") or [])
        return {**commun, "titre": f"Rendre, {etape}, {lieu}", "avant": f"{essais} essai{'s' if essais > 1 else ''}",
                "apres": "un rendu de plus dans la file" + (f", environ {minutes:g} min".replace(".", ",") if minutes else ""), "minutes": minutes}

    raise ConversationImpossible(f"action inconnue : « {genre} »")


def _loras_connues(workflow: str, voulues: Any, p: dict[str, Any]) -> list[dict[str, Any]]:
    """Le modèle peut changer la force d'une LoRA déjà en place, ou l'enlever ; il n'en ajoute pas, faute de les connaître."""
    fiche = next(r for r in reglages.REGLAGES[workflow] if r.nom == "loras")
    presentes = {str(l["nom"]) for l in [*(p.get("loras") or []), *(fiche.defaut or [])] if isinstance(l, dict) and l.get("nom")}
    propres = [{"nom": n, "force": f} for n, f in reglages._loras(voulues)]
    inconnues = [l["nom"] for l in propres if l["nom"] not in presentes]
    if inconnues:
        raise ConversationImpossible(f"LoRA à choisir à l'écran : {', '.join(os.path.basename(n) for n in inconnues)}")
    return propres


def _lire_reponse(t: dict[str, Any], brut: str) -> dict[str, Any]:
    d = extraire_json(brut)
    if d is None or not isinstance(d.get("reponse", ""), str):
        # La réponse brute est montrée : la jeter en silence ferait croire que le modèle n'a rien dit.
        return {"texte": brut.strip()[:TEXTE_MAXI] or "Je n'ai rien reçu du modèle.", "actions": [], "refus": []}
    actions, refus, rendus_vus = [], [], 0
    for x in (d.get("actions") if isinstance(d.get("actions"), list) else [])[:ACTIONS_MAXI]:
        try:
            a = _action(t, x if isinstance(x, dict) else {})
        except ConversationImpossible as e:
            refus.append(str(e))
            continue
        if a["type"] == "rendu":
            rendus_vus += 1
            if rendus_vus > 1:
                refus.append(f"{a['titre']} : un plan à la fois, donne d'abord ton verdict sur le premier")
                continue
        actions.append(a)
    texte = d.get("reponse", "").strip() or ("Voici ce que je propose." if actions else "Je n'ai pas de proposition.")
    return {"texte": texte[:TEXTE_MAXI], "actions": actions, "refus": refus}


def _raison(e: Exception) -> str:
    from backend.runtime.execution_lease import BailRefuse

    if isinstance(e, BailRefuse):
        return f"La carte est prise : réessaie quand le rendu ou l'autre modèle a fini. ({_court(e, 160)})"
    if isinstance(e, TimeoutError):
        return f"Le modèle n'a pas répondu en {DELAI_S / 60:.0f} min."
    return f"Le modèle n'a pas pu répondre : {type(e).__name__} : {_court(e, 200)}"


def envoyer(projet: str, texte: str, *, bloc: str = "", demander: Optional[Callable[..., str]] = None) -> dict[str, Any]:
    """Un message, un appel au réécrivain, une réponse. Rend les deux messages ajoutés à l'historique."""
    texte = str(texte or "").strip()
    if not texte:
        raise ConversationImpossible("message vide")
    if len(texte) > TEXTE_MAXI:
        raise ConversationImpossible(f"message trop long ({TEXTE_MAXI} caractères au plus)")
    t = tableau.lire(projet)
    if not _OCCUPE.acquire(blocking=False):
        raise ConversationImpossible("je réponds encore au message précédent")
    try:
        anciens = lire(projet)
        moi = _ajouter(projet, {"role": "moi", "texte": texte, **({"bloc": bloc} if bloc else {})})
        recents = [str(m["texte"]) for m in anciens if m["role"] == "moi"][-1:]
        modele = ""
        try:
            modele, num_ctx = consignes._modele()
            brut = (demander or consignes._demander)(modele, num_ctx, [
                {"role": "system", "content": _systeme()},
                *_relus(anciens),
                {"role": "user", "content": f"{contexte(projet, t, [*recents, texte], bloc)}\n\nDEMANDE :\n{texte}"}], DELAI_S)
            reponse = {"role": "studio", "modele": modele, **_lire_reponse(t, brut)}
        except Exception as e:  # noqa: BLE001 - la panne se lit dans la conversation, elle ne la casse pas
            logger.warning("réponse du Studio impossible", exc_info=True)
            reponse = {"role": "studio", "modele": modele, "texte": "", "erreur": _raison(e), "actions": [], "refus": []}
        return {"messages": [moi, _ajouter(projet, reponse)]}
    finally:
        _OCCUPE.release()


__all__ = ["ConversationImpossible", "NOM", "contexte", "effacer", "envoyer", "extraire_json", "lire", "marquer", "suivre"]
