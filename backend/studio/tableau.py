"""Le tableau d'un projet : ses plans, une ligne par plan, et sa bibliothèque (2026-12-16, maquette validée par l'opérateur).

Le Studio rangeait les rendus par dossier et l'opérateur tenait de tête quel brouillon venait de quelle image clé. Le
tableau garde ce lien : un **plan** est une ligne, un **bloc** une étape (image, vidéo, suite, finition) avec sa fiche et
ses rendus, et la **bibliothèque** les personnages et décors du projet.

Il vit dans le dossier du projet (`.studio.json`) : renommer ou sauvegarder le projet l'emporte avec lui. Il ne contient
que des renvois vers des fichiers : effacer un bloc n'efface aucun rendu, et un tableau perdu ne perd aucun rush.

Deux appareils l'écrivent (ordinateur et téléphone) : chaque écriture annonce la révision qu'elle a lue, et une écriture
partie d'une révision périmée est refusée plutôt que d'effacer le travail de l'autre.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from typing import Any

from backend.studio import emplacements, projets, rendus, workflows

logger = logging.getLogger("hermes_os.studio.tableau")

NOM = ".studio.json"
MAX_OCTETS = 4 * 1024 * 1024
COLONNES = ("image", "video", "suite", "finition")
#: La colonne où se range le rendu d'un workflow ; `h3_brouillon` devient `suite` quand il prolonge un clip.
COLONNE_DE_L_ETAPE = {"cle": "image", "krea": "image", "image_agrandie": "image", "brouillon": "video",
                      "agrandir": "finition", "visages": "finition"}

_VERROU = threading.RLock()


class TableauInvalide(ValueError):
    pass


def _dossier(projet: str) -> str:
    """Le dossier du projet ; `-` ou vide pour les rendus sans projet."""
    if not projet or projet == "-":
        return emplacements.sous(emplacements.SANS_PROJET)
    dossier = emplacements.sous(emplacements.PROJETS, projets.nom_valide(projet))
    if not os.path.isdir(dossier):
        raise TableauInvalide(f"projet introuvable : « {projet} »")
    return dossier


def vide() -> dict[str, Any]:
    return {"revision": 0, "plans": [], "blocs": [], "bibliotheque": [], "montage": None, "versions": [], "parcours": None}


def _lire_brut(chemin: str) -> dict[str, Any]:
    try:
        with open(chemin, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return vide()
    if not isinstance(d, dict):
        raise TableauInvalide("tableau illisible")
    return {**vide(), **d}


def _ecrire_brut(chemin: str, valeur: dict[str, Any]) -> None:
    texte = json.dumps(valeur, ensure_ascii=False, indent=1)
    if len(texte.encode()) > MAX_OCTETS:
        raise TableauInvalide("tableau trop volumineux (4 Mo au plus)")
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    provisoire = f"{chemin}.{os.getpid()}.{threading.get_ident()}.part"
    with open(provisoire, "w", encoding="utf-8") as f:
        f.write(texte)
    os.replace(provisoire, chemin)


def _valider(t: Any) -> dict[str, Any]:
    if not isinstance(t, dict):
        raise TableauInvalide("forme refusée")
    for cle in ("plans", "blocs", "bibliotheque", "versions"):
        if not isinstance(t.get(cle, []), list) or not all(isinstance(x, dict) and x.get("id") for x in t.get(cle, [])):
            raise TableauInvalide(f"« {cle} » doit être une liste d'objets identifiés")
    connus = {p["id"] for p in t.get("plans", [])}
    for b in t.get("blocs", []):
        if b.get("colonne") not in COLONNES:
            raise TableauInvalide(f"colonne inconnue : {b.get('colonne')}")
        if b.get("plan") not in connus:
            raise TableauInvalide(f"le bloc {b['id']} n'appartient à aucun plan")
    return {k: t.get(k, v) for k, v in vide().items()}


def lire(projet: str) -> dict[str, Any]:
    """Le tableau, chaque bloc complété des fichiers que ses rendus ont laissés (même rendus navigateur fermé)."""
    dossier = _dossier(projet)
    t = _lire_brut(os.path.join(dossier, NOM))
    # Deux films ont chacun leur « Plan_2_Video » : le nom seul ramenait ici la vidéo d'un autre (2026-12-30). Le dossier tranche.
    par_identifiant: dict[str, dict[str, Any]] = {}
    ailleurs: dict[str, str] = {}
    for r in rendus.lire():
        nom, dernier = str(r.get("identifiant") or ""), str((r.get("fichiers") or [""])[-1])
        if os.path.realpath(dernier).startswith(os.path.realpath(dossier) + os.sep):
            par_identifiant.setdefault(nom, r)
        elif dernier:
            ailleurs[dernier] = nom
    for b in [*t["blocs"], *t["bibliotheque"]]:
        ses_rendus = b.get("rendus") or []
        # Déjà ramené par erreur : il porte le nom d'un rendu que ce bloc a bien fait ici. Un rush pris ailleurs exprès reste.
        fichiers = [f for f in b.get("fichiers") or [] if os.path.isfile(f)
                    and not (ailleurs.get(f) in ses_rendus and ailleurs[f] in par_identifiant)]
        for i in ses_rendus:
            r = par_identifiant.get(i)
            dernier = (r.get("fichiers") or [""])[-1] if r else ""
            if dernier and dernier not in fichiers and os.path.isfile(dernier):
                fichiers.append(dernier)
        b["fichiers"] = fichiers
        if b.get("choisi") not in fichiers:
            b["choisi"] = fichiers[-1] if fichiers else ""
    return t


def _garder_les_absents(avant: dict[str, Any], apres: dict[str, Any]) -> None:
    """L'écran ne voit pas les fichiers partis à la corbeille ; les oublier ici les détacherait de leur plan au retour."""
    anciens = {b["id"]: b for b in [*avant["blocs"], *avant["bibliotheque"]]}
    for b in [*apres["blocs"], *apres["bibliotheque"]]:
        for f in (anciens.get(b["id"]) or {}).get("fichiers") or []:
            if f not in (b.get("fichiers") or []) and not os.path.isfile(f):
                b.setdefault("fichiers", []).insert(0, f)


def ecrire(projet: str, valeur: Any, revision: int) -> dict[str, Any]:
    """Remplace le tableau. Rend la nouvelle révision, ou `perime` si un autre appareil a écrit entre-temps."""
    propre = _valider(valeur)
    chemin = os.path.join(_dossier(projet), NOM)
    with _VERROU:
        avant = _lire_brut(chemin)
        actuelle = int(avant.get("revision") or 0)
        if revision != actuelle:
            return {"success": False, "raison": "perime", "error": "le tableau a changé sur un autre appareil",
                    "revision": actuelle}
        _garder_les_absents(avant, propre)
        propre["revision"] = actuelle + 1
        _ecrire_brut(chemin, propre)
    return {"success": True, "revision": propre["revision"]}


def _tous() -> list[str]:
    racine = emplacements.sous(emplacements.PROJETS)
    try:
        noms = os.listdir(racine)
    except OSError:
        noms = []
    candidats = [os.path.join(racine, n, NOM) for n in noms] + [emplacements.sous(emplacements.SANS_PROJET, NOM)]
    return [c for c in candidats if os.path.isfile(c)]


def suivre(correspondances: dict[str, str]) -> int:
    """Un fichier ou dossier déplacé, renommé : chaque tableau qui le cite le suit. Rend le nombre de tableaux changés."""
    if not correspondances:
        return 0
    changes = 0
    with _VERROU:
        for chemin in _tous():
            try:
                avant = _lire_brut(chemin)
                apres = rendus.remplacer(avant, correspondances)
                if apres != avant:
                    apres["revision"] = int(avant.get("revision") or 0) + 1
                    _ecrire_brut(chemin, apres)
                    changes += 1
            except (OSError, ValueError):
                logger.warning("tableau non suivi : %s", chemin, exc_info=True)
    return changes


def noms() -> dict[str, str]:
    """Le nom que l'opérateur a donné à chaque rendu : celui de son plan, de son personnage ou de son décor.

    Les fichiers se nomment d'après leur identifiant, souvent tronqué à l'écran (« Promethee_agrandi… ») : dix rushes se
    ressemblaient (2026-12-23). Clé : le chemin réel du fichier, ou l'identifiant soumis à la file.
    """
    sortie: dict[str, str] = {}
    for chemin in _tous():
        try:
            t = _lire_brut(chemin)
        except (OSError, ValueError):
            continue
        plans = {p["id"]: str(p.get("nom") or "") for p in t["plans"] if isinstance(p, dict) and p.get("id")}
        for b in [*t["blocs"], *t["bibliotheque"]]:
            nom = plans.get(str(b.get("plan") or "")) or str(b.get("nom") or "")
            if nom:
                sortie |= {os.path.realpath(f): nom for f in b.get("fichiers") or []} | {str(i): nom for i in b.get("rendus") or []}
    return sortie


# ── Ranger : des lignes d'après les recettes ─────────────────────────────

_FINS = re.compile(r"(_(brouillon|video|suite|visages?|agrandie?|hd|x2|cle|image|recolle|v\d+|\d{1,2}))+$", re.I)


def _titre(identifiant: str) -> str:
    """Un nom de plan lisible, d'après l'identifiant du premier rendu de la ligne."""
    base = _FINS.sub("", identifiant) or identifiant
    texte = base.replace("_", " ").strip()
    return texte[:1].upper() + texte[1:60]


def _genre(identifiant: str, parametres: dict[str, Any]) -> str:
    """Personnage, décor ou accessoire, d'après le nom puis le format : seuls les décors se rendent en panoramique (2560×1088)."""
    if re.search(r"accessoire|arme|objet|[eé]p[eé]e|sabre|katana", identifiant, re.I):
        return "accessoire"
    if re.search(r"d[eé]cor|lieu|salle|fond", identifiant, re.I):
        return "decor"
    return "decor" if float(parametres.get("largeur") or 1) >= 2 * float(parametres.get("hauteur") or 1) else "personnage"


def _sources(r: dict[str, Any], par_fichier: dict[str, str], par_nom: dict[str, str]) -> list[str]:
    """Les rendus dont celui-ci part, dans l'ordre de certitude : le réglage enchaîné, puis le clip prolongé."""
    p = r.get("parametres") or {}
    lien = workflows.enchainement(str(r.get("workflow") or ""))
    trouves = []
    for cle in dict.fromkeys([lien[0] if lien else "", "suite", "premiere_image", "video", "image"]):
        v = p.get(cle)
        if isinstance(v, str) and v:
            # Un rendu choisi à l'écran voyage sous sa copie dans l'entrée de ComfyUI : seul son nom le relie.
            parent = par_fichier.get(os.path.realpath(v)) if os.path.isabs(v) else par_nom.get(_cle_de_nom(v))
            if parent and parent != r.get("identifiant"):
                trouves.append(parent)
    return trouves


_DEPOSE = re.compile(r"^studio_(.+)_[0-9a-f]{8}$")  # `file_de_nuit.deposer` : nom tronqué à 60 caractères, puis une marque


def _cle_de_nom(nom: str) -> str:
    base = os.path.splitext(os.path.basename(nom))[0]
    depose = _DEPOSE.match(base)
    return (depose.group(1) if depose else base)[:60].removesuffix("-audio").lower()


def ranger(projet: str) -> dict[str, Any]:
    """Ajoute au tableau les rendus du projet qui n'y sont pas encore, chacun sur la ligne de ce dont il part.

    Seul ce qui porte une recette se range : un fichier sans recette ne dit pas d'où il vient, et deviner son plan
    d'après une ressemblance de nom mélangerait des films. Rien de ce que l'opérateur a placé n'est bougé.
    """
    catalogue = {n: str(d.get("etape") or "") for n, d in workflows.DESCRIPTIONS.items()}
    base = os.path.realpath(_dossier(projet)) + os.sep
    with _VERROU:
        t = lire(projet)
        tous = [*t["blocs"], *t["bibliotheque"]]
        places = {f for b in tous for f in b["fichiers"]}
        connus = {i: b for b in tous for i in b.get("rendus") or []}
        connus_fichiers = {f: b for b in t["blocs"] for f in b["fichiers"]}
        lignes = [r for r in rendus.lire()[::-1] if r.get("identifiant") and r.get("fichiers")]
        par_fichier = {os.path.realpath(f): str(r["identifiant"]) for r in lignes for f in r["fichiers"]}
        par_nom = {_cle_de_nom(f): str(r["identifiant"]) for r in lignes for f in r["fichiers"]}
        ajoutes = 0
        for r in lignes:
            ident, workflow = str(r["identifiant"]), str(r.get("workflow") or "")
            fichier = r["fichiers"][-1]
            colonne = COLONNE_DE_L_ETAPE.get(catalogue.get(workflow, ""))
            if (not colonne or ident in connus or fichier in places or not os.path.isfile(fichier)
                    or not os.path.realpath(fichier).startswith(base)):
                continue
            p = r.get("parametres") or {}
            commun = {"workflow": workflow, "rendus": [ident], "fichiers": [fichier], "choisi": fichier,
                      "fiche": {"nom": ident, "consigne": str(r.get("consigne") or ""), "source": "", "minutes": "",
                                "parametres": {k: v for k, v in p.items() if k != "prefixe"}}}
            if workflow == "krea2_image":
                # Une planche ou un décor sert à tous les plans : sa place est dans la bibliothèque, pas sur une ligne.
                t["bibliotheque"].append({**commun, "id": _libre({b["id"] for b in t["bibliotheque"]}, "fiche"),
                                          "nom": _titre(ident), "genre": _genre(ident, p)})
                connus[ident] = t["bibliotheque"][-1]
                ajoutes += 1
                continue
            if workflow == "h3_brouillon" and p.get("suite"):
                colonne = "suite"
            parent = next((connus[s] for s in _sources(r, par_fichier, par_nom) if s in connus and "plan" in connus[s]), None) \
                or next((connus_fichiers[v] for v in p.values() if isinstance(v, str) and v in connus_fichiers), None)
            if parent:
                plan = parent["plan"]
            else:
                plan = _libre({x["id"] for x in t["plans"]}, "plan")
                t["plans"].append({"id": plan, "nom": _titre(ident)})
            bloc = {**commun, "id": _libre({b["id"] for b in t["blocs"]}, "bloc"), "plan": plan, "colonne": colonne,
                    "source": parent["id"] if parent else ""}
            t["blocs"].append(bloc)
            connus[ident] = connus_fichiers[fichier] = bloc
            ajoutes += 1
        if ajoutes:
            t["revision"] = int(t.get("revision") or 0) + 1
            _ecrire_brut(os.path.join(_dossier(projet), NOM), t)
    return {"ajoutes": ajoutes, "tableau": t}


def _libre(pris: set[str], tete: str) -> str:
    n = len(pris) + 1
    while f"{tete}_{n}" in pris:
        n += 1
    return f"{tete}_{n}"


__all__ = ["COLONNES", "NOM", "TableauInvalide", "ecrire", "lire", "noms", "ranger", "suivre", "vide"]
