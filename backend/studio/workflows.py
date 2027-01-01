"""Les workflows ComfyUI du Studio, édités dans ComfyUI et remplis ici (2026-11-13).

## Pourquoi un fichier JSON et pas un gabarit Python

L'opérateur veut lancer un rendu depuis le Studio **et** retoucher le graphe
dans ComfyUI. Deux sources du même graphe finissent par diverger (c'est ce
que `gabarits.py` dit déjà de ses listes). La source est donc l'export API
de ComfyUI, rangé dans `workflows/` : on l'ouvre dans ComfyUI, on le
modifie, on le réexporte au même nom. Ce module ne construit rien, il
remplit un formulaire, comme `gabarits.py`.

## Le contrat avec le fichier

- Un nœud titré `$nom` est un paramètre. Une primitive reçoit `value`, un
  `LoadImage` reçoit `image`. `$nom?` est facultatif : sans valeur, le
  nœud est retiré.
- Ce qui ne dépend que d'un nœud retiré est retiré avec lui (le
  prétraitement d'une image absente n'a rien à traiter).
- Un nœud titré `~entree` s'efface au lieu de disparaître : ses
  consommateurs reçoivent ce qui arrivait sur `entree` (l'ancrage d'image
  de LTX sans image de départ laisse passer le latent vide).
- Un nœud titré `?…` accepte de perdre une entrée facultative (une référence
  de H3).
- Un nœud titré `?~entree:a,b` fait les deux : il garde celles de `a` et `b`
  qui restent, et s'efface quand il n'en reste aucune (l'ancrage de H3 sans
  image de départ ni voix).

Rien n'est inféré : un paramètre inconnu est refusé, un paramètre requis
manquant aussi.
"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any, Optional

from backend.studio import profil_leger

DOSSIER = Path(__file__).resolve().parent / "workflows"

#: Le champ que reçoit un nœud de chargement titré `$nom`. `VHS_LoadVideo` : la vidéo de contrôle d'un IC-LoRA
#: (profondeur des mannequins Blender, 2026-11-19).
_CHAMP = {"LoadImage": "image", "VHS_LoadVideo": "video", "LoadVideo": "file", "LoadAudio": "audio"}

#: Entrées à liste de choix (COMBO) : ComfyUI y refuse un lien venu d'un nœud texte (« return type mismatch ») et veut
#: la valeur elle-même. Les huit musiques de l'épisode ont été refusées ainsi le 2026-11-19 (tonalité d'ACE-Step).
_COMBOS = {("TextEncodeAceStepAudio1.5", "keyscale")}


class WorkflowInvalide(ValueError):
    pass


def lister() -> list[str]:
    return sorted(p.name.removesuffix(".api.json") for p in DOSSIER.glob("*.api.json"))


def _charger(nom: str) -> dict[str, Any]:
    chemin = DOSSIER / f"{nom}.api.json"
    if not chemin.is_file():
        raise WorkflowInvalide(f"workflow inconnu : {nom!r} — attendus {lister()}")
    graphe = json.loads(chemin.read_text(encoding="utf-8"))
    return profil_leger.adapter(nom, graphe) if profil_leger.actif() else graphe


def _titre(noeud: dict) -> str:
    return (noeud.get("_meta") or {}).get("title", "")


def parametres(nom: str) -> dict[str, dict[str, Any]]:
    """Les paramètres d'un workflow, leur défaut et s'ils sont requis.

    Ceux du fichier (`$nom`), puis ceux que `reglages.py` pose dans une entrée à liste de choix ou traduit.
    """
    from backend.studio import reglages

    graphe = _charger(nom)
    sortie: dict[str, dict[str, Any]] = {}
    for noeud in graphe.values():
        titre = _titre(noeud)
        if not titre.startswith("$"):
            continue
        facultatif = titre.endswith("?")
        champ = _CHAMP.get(noeud["class_type"], "value")
        defaut = noeud["inputs"].get(champ)
        sortie[titre[1:].rstrip("?")] = {
            "defaut": defaut,
            "requis": not facultatif and defaut in ("", None),
        }
    for reglage in reglages.presents(nom, graphe):
        sortie.setdefault(reglage.nom, {"defaut": reglages.defaut(reglage, graphe), "requis": reglage.requis})
    return sortie


def _est_lien(valeur: Any) -> bool:
    return isinstance(valeur, list) and len(valeur) == 2 and isinstance(valeur[0], str)


def _retirer(graphe: dict[str, Any], depart: str) -> None:
    a_retirer = [depart]
    while a_retirer:
        nid = a_retirer.pop()
        if nid not in graphe:
            continue
        del graphe[nid]
        for cid, noeud in list(graphe.items()):
            entrees = noeud["inputs"]
            perdues = [k for k, v in entrees.items() if _est_lien(v) and v[0] == nid]
            if not perdues:
                continue
            titre = _titre(noeud)
            if titre.startswith("?~"):
                passante, _, optionnelles = titre[2:].partition(":")
                for k in perdues:
                    del entrees[k]
                if any(k in entrees for k in optionnelles.split(",")):
                    continue
                titre = f"~{passante}"
            if titre.startswith("~"):
                passe = entrees.get(titre[1:])
                for autre in graphe.values():
                    for k, v in autre["inputs"].items():
                        if _est_lien(v) and v[0] == cid:
                            autre["inputs"][k] = passe
                del graphe[cid]
            elif titre.startswith("?"):
                for k in perdues:
                    del entrees[k]
            else:
                a_retirer.append(cid)


def remplir(nom: str, **valeurs: Any) -> dict[str, Any]:
    """Le graphe prêt à soumettre, ou une erreur qui nomme ce qui ne va pas."""
    from backend.studio import reglages

    graphe = copy.deepcopy(_charger(nom))
    connus = parametres(nom)
    inconnus = sorted(set(valeurs) - set(connus))
    if inconnus:
        raise WorkflowInvalide(f"paramètre(s) inconnu(s) pour {nom} : {inconnus}")
    manquants = sorted(k for k, p in connus.items() if p["requis"] and valeurs.get(k) in ("", None))
    if manquants:
        raise WorkflowInvalide(f"paramètre(s) requis pour {nom} : {manquants}")

    for nid, noeud in list(graphe.items()):
        titre = _titre(noeud)
        if nid not in graphe or not titre.startswith("$"):
            continue
        cle = titre[1:].rstrip("?")
        valeur = valeurs.get(cle)
        champ = _CHAMP.get(noeud["class_type"], "value")
        if valeur is None or valeur == "":
            if titre.endswith("?"):
                _retirer(graphe, nid)
            continue
        noeud["inputs"][champ] = valeur
    for reglage in reglages.REGLAGES.get(nom, ()):
        valeur = valeurs.get(reglage.nom)
        if valeur is None or valeur == "":
            continue
        for nid, entree in reglage.cibles:
            if nid in graphe:
                graphe[nid]["inputs"][entree] = valeur
    for noeud in graphe.values():
        for entree, lien in list(noeud["inputs"].items()):
            if (noeud["class_type"], entree) in _COMBOS and isinstance(lien, list) and lien[0] in graphe:
                source = graphe[lien[0]]
                noeud["inputs"][entree] = source["inputs"][_CHAMP.get(source["class_type"], "value")]
    for noeud in graphe.values():
        noeud.pop("_meta", None)
    return graphe


#: Ce que l'écran dit de chaque workflow. `etape` le range dans un nœud du canevas ; `minutes` est la durée mesurée sur
#: la RX 6800 (`comparatif-furie/temps.jsonl`), remplacée par la médiane des derniers rendus dès qu'il y en a.
DESCRIPTIONS: dict[str, dict[str, Any]] = {
    "h3_image_cle": {
        "titre": "Image clé — MiniMax H3 Image", "moteur": "H3 Image", "sortie": "image", "etape": "cle", "minutes": 9,
        "note": "1536×2720, 6 pas, LCM et Sharp Details : le réglage validé le 2026-12-09. Garde exactement le personnage "
                "de ses références.",
    },
    "h3_brouillon": {
        "titre": "Brouillon vidéo et son — MiniMax H3", "moteur": "MiniMax H3", "sortie": "video", "etape": "brouillon",
        "minutes": 13,
        "note": "544×960, 4 pas, LoRA cuites, son généré, depuis l'image clé et les références. Sert aussi à prolonger un plan.",
    },
    "ltx_video": {
        "titre": "Vidéo et son — LTX 2.5", "moteur": "LTX 2.5", "sortie": "video", "etape": "brouillon",
        "minutes": 6,
        "note": "L'autre moteur de vidéo, autorisé en Europe : 8 pas, son généré, depuis une image clé, une voix ou un simple texte. "
                "Il ne prend pas les planches en référence : l'image de départ porte seule les personnages.",
    },
    "recavsr": {
        "titre": "Agrandir — ReCaVSR", "moteur": "ReCaVSR", "sortie": "video", "etape": "agrandir", "minutes": 6,
        "note": "×4 avec correction des couleurs par ondelettes : la voie validée le 2026-12-10, pour un plan réaliste "
                "comme pour un plan dessiné.",
    },
    "kandinsky_image": {
        "titre": "Agrandir une image — Kandinsky ImageSR", "moteur": "Kandinsky", "sortie": "image", "etape": "image_agrandie",
        "minutes": 7,
        "note": "Le détail : ×2 de 1536×2720 en 6 min 52, textures redessinées. ReCaVSR va plus vite, en plus doux.",
    },
    "recavsr_image": {
        "titre": "Agrandir une image — ReCaVSR rapide", "moteur": "ReCaVSR", "sortie": "image", "etape": "image_agrandie",
        "minutes": 3,
        "note": "Rapide et doux : quatre tuiles recollées en fondu, 2 min 56 l'image à ×2 (7 min au premier passage), "
                "couleurs d'origine, peau plus lisse que Kandinsky.",
    },
    "h3_visages": {
        "titre": "Corriger les petits visages — H3", "moteur": "MiniMax H3", "sortie": "video", "etape": "visages", "minutes": 17,
        "note": "Redessine le visage d'un plan déjà rendu d'après la photo du personnage, sans refaire le plan : nettement mieux "
                "sur les visages de 60 à 110 px. 512 et 4 pas : environ 5,6 s par image, plus 2 min de réglage de la carte "
                "à la première passe après un redémarrage de ComfyUI.",
    },
    "krea2_image": {
        "titre": "Planche ou décor — Krea 2", "moteur": "Krea 2", "sortie": "image", "etape": "krea", "minutes": 4,
        "note": "Ray Artshoot ou Noct V4, chaîne FoxFur en deux passes, 2 Mpx. Pour les fiches personnages et les décors.",
    },
    "krea2_retouche": {
        "titre": "Retoucher une image — Krea 2 Identity Edit", "moteur": "Krea 2", "sortie": "image", "etape": "krea", "minutes": 4,
        "note": "Change une image d'après la consigne, avec la planche d'un personnage si tu en donnes une.",
    },
    "krea2_passe": {
        "titre": "Affiner une image — passe Krea 2", "moteur": "Krea 2", "sortie": "image", "etape": "krea", "minutes": 9,
        "note": "Noct V4 à débruitage léger : rend la texture sans changer la composition.",
    },
}

#: Les paires de dimensions qu'un format retourne. LTX en a deux : la passe
#: basse et la taille finale doivent tourner ensemble, sinon l'agrandisseur
#: reçoit un latent couché pour une sortie debout.
_PAIRES = (("largeur", "hauteur"), ("largeur_finale", "hauteur_finale"))
FORMATS = ("16:9", "9:16")

_EXTENSIONS = (".gguf", ".safetensors", ".ckpt", ".pt", ".pth", ".bin")


def _orienter(nom: str, format_: Any, valeurs: dict[str, Any]) -> None:
    if format_ in (None, "", "16:9"):
        return
    if format_ != "9:16":
        raise WorkflowInvalide(f"format inconnu : {format_!r} — attendus {list(FORMATS)}")
    connus = parametres(nom)
    for l, h in _PAIRES:
        if l in connus and h in connus:
            largeur = int(valeurs.get(l) or connus[l]["defaut"])
            hauteur = int(valeurs.get(h) or connus[h]["defaut"])
            valeurs[l], valeurs[h] = min(largeur, hauteur), max(largeur, hauteur)


def composer(nom: str, consigne: str, **valeurs: Any) -> dict[str, Any]:
    """Même signature que `gabarits.composer` : la consigne est le `$prompt`.

    `format="9:16"` met l'image debout (vidéo verticale) ; les dimensions
    données explicitement gardent leur valeur, seule l'orientation change.
    """
    from backend.studio import reglages

    _orienter(nom, valeurs.pop("format", None), valeurs)
    try:
        consigne, valeurs, reste = reglages.preparer(nom, consigne, valeurs)
    except reglages.ReglageInvalide as exc:
        raise WorkflowInvalide(str(exc)) from exc
    # Un gabarit sans `$prompt` (agrandissement, musique) refusait toute file de nuit (2026-11-19, « paramètre
    # inconnu : prompt ») : sa consigne ne sert alors qu'au relecteur, qui la reçoit à part.
    if "prompt" in parametres(nom):
        valeurs["prompt"] = consigne
    return reglages.finir(nom, remplir(nom, **valeurs), reste)


def enchainement(nom: str) -> Optional[tuple[str, str]]:
    """Le paramètre qu'un plan enchaîné reçoit du précédent, et ce qu'il en reçoit : `image` ou `video`."""
    from backend.studio import reglages

    return reglages.ENCHAINEMENT.get(nom)


def parametre_de_depart(nom: str) -> Optional[str]:
    """Le paramètre qui reçoit l'image dont un plan repart, s'il repart d'une image."""
    lien = enchainement(nom)
    return lien[0] if lien and lien[1] == "image" else None


def taille_finale(nom: str, valeurs: dict[str, Any]) -> dict[str, int]:
    """Largeur et hauteur de la sortie, format compris, pour recadrer une image de départ."""
    v = dict(valeurs)
    _orienter(nom, v.pop("format", None), v)
    connus = parametres(nom)
    for l, h in reversed(_PAIRES):
        if l in connus and h in connus:
            return {"largeur": int(v.get(l) or connus[l]["defaut"]),
                    "hauteur": int(v.get(h) or connus[h]["defaut"])}
    return {}


def fichiers_requis(graphe: dict[str, Any]) -> list[str]:
    """Les fichiers de modèles qu'un graphe charge, lus dans ses nœuds."""
    return sorted({
        v for n in graphe.values() for k, v in n.get("inputs", {}).items()
        if (k.endswith("_name") or k == "transformer") and isinstance(v, str) and v.lower().endswith(_EXTENSIONS)
    })


def presents(dossier: str) -> set[str]:
    """Les noms de fichiers rangés sous `models` de ComfyUI, liens compris."""
    if not dossier or not os.path.isdir(dossier):
        return set()
    # Nom nu et chemin relatif au dossier de type (`loras/civitai/h3image/x` → `civitai/h3image/x`) : ComfyUI nomme
    # ainsi un modèle rangé en sous-dossier, et le nom nu seul le déclarait absent (LoRA Sharp Details, 2026-12-07).
    vus: set[str] = set()
    for racine, _, fichiers in os.walk(dossier, followlinks=True):
        rel = os.path.relpath(racine, dossier).split(os.sep)[1:]
        for f in fichiers:
            vus.add(f)
            if rel:
                vus.add("/".join(rel + [f]))
    return vus


def manquants(graphe: dict[str, Any], dossier: Optional[str] = None) -> list[str]:
    """Ce qu'un graphe chargerait et que l'installation n'a pas.

    Un graphe soumis avec un fichier absent n'échoue qu'au moment où
    ComfyUI l'exécute ; le dire avant évite une nuit perdue à le découvrir.
    """
    if dossier is None:
        from backend.studio import emplacements
        dossier = emplacements.modeles_comfy()
    if not dossier or not os.path.isdir(dossier):
        # Installation inconnue : ne pas savoir n'est pas « tout manque ».
        return []
    sur_disque = presents(dossier)
    absents = [f for f in fichiers_requis(graphe) if f not in sur_disque]
    # Kandinsky ImageSR se charge d'un dossier (transformer, VAE, configs), pas d'un fichier nommé.
    for n in graphe.values():
        if n.get("class_type") == "LoadKandinskyImageSR":
            modele = str(n["inputs"].get("model") or "")
            if not os.path.isdir(modele if os.path.isabs(modele) else os.path.join(dossier, modele)):
                absents.append(modele)
    return absents


def catalogue(dossier: Optional[str] = None) -> dict[str, dict[str, Any]]:
    """Chaque workflow, ses paramètres, et s'il peut tourner sur cette machine."""
    if dossier is None:
        from backend.studio import emplacements
        dossier = emplacements.modeles_comfy()
    verifie = bool(dossier) and os.path.isdir(dossier)
    from backend.studio import reglages

    leger = profil_leger.actif()
    tailles = profil_leger.TAILLES if leger else reglages.TAILLES
    sortie: dict[str, dict[str, Any]] = {}
    for nom in lister():
        if leger and nom not in profil_leger.WORKFLOWS:
            continue
        graphe = _charger(nom)
        fiches = reglages.fiches(nom, graphe, dossier if verifie else "")
        absents = manquants(graphe, dossier)
        connus = parametres(nom)
        # L'ordre de l'écran est celui de `reglages.py`, pas celui des nœuds dans le fichier.
        ordre = [k for k in connus if k not in fiches] + [k for k in fiches if k in connus]
        sortie[nom] = {
            **DESCRIPTIONS.get(nom, {"titre": nom, "sortie": "video", "note": ""}),
            "parametres": {k: {**connus[k], **fiches.get(k, {}), "requis": connus[k]["requis"]} for k in ordre
                           if not re.fullmatch(r"reference_\d+", k)},
            "tailles": [{"libelle": t, "largeur": l, "hauteur": h} for t, l, h in tailles.get(nom, ())],
            "variantes": [{"libelle": t, "note": n, "valeurs": v} for t, n, v in (() if leger else reglages.VARIANTES.get(nom, ()))],
            "enchaine": enchainement(nom),
            "formats": list(FORMATS),
            "manquants": absents,
            # `None` : l'installation de ComfyUI n'est pas connue, rien n'a été vérifié.
            "pret": (not absents) if verifie else None,
        }
    return sortie


__all__ = ["DESCRIPTIONS", "DOSSIER", "FORMATS", "WorkflowInvalide", "catalogue", "composer",
           "enchainement", "fichiers_requis", "lister", "manquants", "parametre_de_depart", "parametres", "remplir",
           "taille_finale"]
