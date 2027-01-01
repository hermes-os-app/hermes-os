"""Rendre en deux étapes : encoder la consigne, relancer ComfyUI, rendre sans l'encodeur (2026-11-18).

## Pourquoi

Avec la VRAM dynamique, ComfyUI projette en mémoire tous les poids d'un graphe et les garde jusqu'à sa sortie.
LTX 2.5 projette ainsi 13 Go de transformeur **et** 9 Go d'encodeur Gemma, qui ne sert que quinze secondes au
début du rendu. Sur 31 Go de RAM, avec ComfyUI et le système, cela ne tient pas : le noyau envoyait la mémoire
de travail de ComfyUI dans le zram, 11 500 défauts de page majeurs par seconde, kswapd à 100 %. Le même graphe
témoin est passé de 245 à 1 076 s d'échantillonnage dans la journée, et c'est dans cet état que FILM, les purges
mémoire et `/free` se figeaient. Interdire le swap au service n'a fait que déplacer le problème : le noyau a
sorti LTX du cache et le relisait sur le disque.

Encoder à part, puis redémarrer ComfyUI, rend les 9 Go de Gemma avant que LTX ne charge : 187 s
d'échantillonnage et 76 000 défauts de page, contre 23 millions.

Le décodage suit la même règle. Dans le graphe du rendu, il passait après une purge qui figeait ComfyUI des
minutes, puis durait 7 min 30. Seul, depuis les latents sauvés, il prend 76 s. Les latents (2,6 Mo de vidéo,
68 Ko de son) restent sur le disque : si le décodage échoue, l'échantillonnage n'est pas à refaire.

## Le contrat

`ENCODAGE` nomme, par classe, le nœud dont les sorties sont le conditionnement prêt pour le guide. L'étape A
garde ce nœud et ses ancêtres, et sauve chaque sortie. L'étape B remplace chaque lien vers ce nœud par un
chargeur (et, pour H3, son latent par un latent vide de même taille), et retire ce qui ne servait qu'à l'encodage.

H3 suit la même règle, par des nœuds de Hermes OS (`packaging/comfyui/noeuds/hermes_etapes`) : son
conditionnement porte des dictionnaires, son latent audio-vidéo est un tenseur imbriqué, et ni `SaveConditioning`
ni `SaveLatent` ne savent les écrire. Rien n'est deviné : un graphe
qui n'a pas ce nœud est rendu d'un bloc, comme avant.
"""

from __future__ import annotations

import copy
import glob
import logging
import os
import shutil
import uuid
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

#: Les nœuds d'encodage, par classe : combien de sorties de conditionnement, quel couple de nœuds les sauve et
#: les relit, et l'indice de la sortie latente s'il y en a une. Le latent de H3 n'est qu'un latent vide à la
#: taille du plan : l'étape B le recrée au lieu de le sauver.
ENCODAGE: dict[str, tuple[int, tuple[str, str], Optional[int]]] = {
    "LTXVConditioning": (2, ("SaveConditioning", "ConditioningLoader"), None),
    # Le conditionnement de H3 porte ses images clés en dictionnaires, que SaveConditioning refuse :
    # nœuds de Hermes OS (packaging/comfyui/noeuds/hermes_etapes).
    "MiniMaxH3ImageToVideo": (1, ("HermesSauverConditionnement", "HermesLireConditionnement"), 1),
    "MiniMaxH3ReferenceToVideo": (1, ("HermesSauverConditionnement", "HermesLireConditionnement"), 1),
    # H3 Image (2026-12-11) : encodeur (11,6 Gio) et DiT (20 Gio) projetés ensemble dépassent la RAM ; le 2026-12-05
    # la carte est restée à 1 % pendant 24 min.
    "MiniMaxH3ImageConditioning": (1, ("HermesSauverConditionnement", "HermesLireConditionnement"), 1),
}

#: Les nœuds dont le latent de départ se sauve au lieu d'être recréé vide : celui de H3 Image n'a pas de nœud
#: « latent vide » à lui, et les images clés d'Orphée sont toutes passées par ce latent sauvé.
_LATENT_SAUVE = {"MiniMaxH3ImageConditioning"}

_SOUS_DOSSIER = ".travail/conditionnement"
_SOUS_DOSSIER_LATENTS = ".travail/latents"


class EtapeEchouee(RuntimeError):
    pass


def _est_lien(v: Any) -> bool:
    return isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)


def _ancetres(graphe: dict[str, Any], depart: str) -> set[str]:
    vus, pile = set(), [depart]
    while pile:
        nid = pile.pop()
        if nid in vus or nid not in graphe:
            continue
        vus.add(nid)
        pile.extend(v[0] for v in graphe[nid]["inputs"].values() if _est_lien(v))
    return vus


def noeud_d_encodage(graphe: dict[str, Any]) -> Optional[str]:
    """Le nœud d'encodage du graphe s'il en a un connu, sinon None.

    Reconnu à sa classe, pas au nom du workflow : un graphe composé reste un dict de nœuds.
    """
    for nid, n in graphe.items():
        if n.get("class_type") in ENCODAGE:
            return nid
    return None


def _descendants(graphe: dict[str, Any], depart: str) -> set[str]:
    vus, pile = set(), [depart]
    while pile:
        nid = pile.pop()
        for k, n in graphe.items():
            if k not in vus and any(_est_lien(v) and v[0] == nid for v in n["inputs"].values()):
                vus.add(k)
                pile.append(k)
    return vus


#: Ce que sauve l'étape de rendu, selon le nœud après lequel il n'y a plus que du décodage : les sorties gardées,
#: leurs suffixes, et le couple de nœuds qui les écrit et les relit.
_DECODAGE: dict[str, tuple[tuple[str, ...], tuple[str, str]]] = {
    "LTXVSeparateAVLatent": (("video", "audio"), ("SaveLatent", "LoadLatent")),
    # Le latent audio-vidéo de H3 est un `NestedTensor`, que `SaveLatent` ne sait pas écrire : le 2026-11-18, un
    # décodage H3 a planté (faute d'accès mémoire du GPU) et emporté 18 min d'échantillonnage.
    "SamplerCustomAdvanced": (("av",), ("HermesSauverLatent", "HermesLireLatent")),
}


def _sans_echantillonneur_apres(graphe: dict[str, Any], nid: str) -> bool:
    return not any(graphe[d]["class_type"] == "SamplerCustomAdvanced" for d in _descendants(graphe, nid))


def noeud_de_decodage(graphe: dict[str, Any]) -> Optional[str]:
    """Le nœud d'après lequel il n'y a plus que du décodage, ou None.

    LTX : la dernière séparation audio-vidéo, celle dont aucun échantillonneur ne dépend (les deux passes en ont une
    par passe). H3 : son dernier échantillonneur, dont seule la première sortie sert.
    """
    for nid, n in graphe.items():
        if n.get("class_type") == "LTXVSeparateAVLatent" and _sans_echantillonneur_apres(graphe, nid):
            return nid
    if not any(str(n.get("class_type", "")).startswith("MiniMaxH3") for n in graphe.values()):
        return None
    for nid, n in graphe.items():
        if n.get("class_type") != "SamplerCustomAdvanced" or not _sans_echantillonneur_apres(graphe, nid):
            continue
        sorties = {v[1] for m in graphe.values() for v in m["inputs"].values() if _est_lien(v) and v[0] == nid}
        if sorties == {0}:
            return nid
    return None


def separer_decodage(graphe: dict[str, Any], noeud: str, jeton: str) -> tuple[dict, dict, list[str]]:
    """Le rendu jusqu'aux latents sauvés, le décodage depuis les latents relus, et les préfixes des latents."""
    suffixes, (sauveur, lecteur) = _DECODAGE[graphe[noeud]["class_type"]]
    rendu = {k: copy.deepcopy(graphe[k]) for k in _ancetres(graphe, noeud)}
    prefixes = [f"{_SOUS_DOSSIER_LATENTS}/{jeton}_{suffixe}" for suffixe in suffixes]
    for i, prefixe in enumerate(prefixes):
        rendu[f"sauve_latent_{i}"] = {"class_type": sauveur,
                                      "inputs": {"samples": [noeud, i], "filename_prefix": prefixe}}
    decodage = {k: copy.deepcopy(graphe[k]) for k in set(graphe) - _ancetres(graphe, noeud)}
    for i, prefixe in enumerate(prefixes):
        decodage[f"charge_latent_{i}"] = {"class_type": lecteur,
                                          "inputs": {"latent": os.path.basename(prefixe) + ".latent"}}
    for n in decodage.values():
        for k, v in n["inputs"].items():
            if _est_lien(v) and v[0] == noeud:
                n["inputs"][k] = [f"charge_latent_{v[1]}", 0]
    # Ce que le décodage lit encore du rendu : ce qui se **charge** (VAE, vidéo, réglages) revient avec ses ancêtres ; ce
    # qui se **calcule** passe par un fichier. Le correcteur de visages recolle avec le masque de SAM3 et le recadrage
    # du suivi : les recalculer coûtait 1 min 45 de plus par passe sur 175 images (2026-12-11).
    portes: dict[tuple[str, int], str] = {}
    for n in list(decodage.values()):
        for k, v in n["inputs"].items():
            if _est_lien(v) and v[0] not in decodage and v[0] in rendu and not _se_charge(graphe[v[0]]):
                if tuple(v) not in portes:
                    prefixe = f"{_SOUS_DOSSIER_LATENTS}/{jeton}_obj_{v[0]}_{v[1]}"
                    rendu[f"sauve_obj_{v[0]}_{v[1]}"] = {"class_type": "HermesSauverObjet",
                                                         "inputs": {"valeur": list(v), "filename_prefix": prefixe}}
                    decodage[f"lit_obj_{v[0]}_{v[1]}"] = {"class_type": "HermesLireObjet",
                                                          "inputs": {"objet": os.path.basename(prefixe) + _EXT_OBJET}}
                    portes[tuple(v)] = prefixe
                n["inputs"][k] = [f"lit_obj_{v[0]}_{v[1]}", 0]
    prefixes += list(portes.values())
    manquants = {v[0] for n in decodage.values() for v in n["inputs"].values() if _est_lien(v) and v[0] not in decodage}
    while manquants:
        nid = manquants.pop()
        decodage[nid] = copy.deepcopy(graphe[nid])
        manquants |= {v[0] for v in decodage[nid]["inputs"].values() if _est_lien(v) and v[0] not in decodage}
    return rendu, decodage, prefixes


_EXT_OBJET = ".objet"


def _se_charge(noeud: dict[str, Any]) -> bool:
    """Un chargeur ou une valeur : moins cher à refaire qu'à écrire, et un VAE ne s'écrit pas."""
    classe = str(noeud.get("class_type", ""))
    return "Load" in classe or classe.startswith("Primitive") or not any(_est_lien(v) for v in noeud["inputs"].values())


def separer(graphe: dict[str, Any], noeud: str, jeton: str) -> tuple[dict, dict, list[str]]:
    """L'étape A (encoder et sauver), l'étape B (relire et rendre), et les préfixes des fichiers de A."""
    sorties, (sauveur, lecteur), latent = ENCODAGE[graphe[noeud]["class_type"]]
    a = {k: copy.deepcopy(graphe[k]) for k in _ancetres(graphe, noeud)}
    prefixes = [f"{_SOUS_DOSSIER}/{jeton}_{i}" for i in range(sorties)]
    for i, prefixe in enumerate(prefixes):
        a[f"sauve_cond_{i}"] = {"class_type": sauveur,
                                "inputs": {"conditioning": [noeud, i], "filename_prefix": prefixe}}

    b = copy.deepcopy(graphe)
    remplacants = {i: f"charge_cond_{i}" for i in range(sorties)}
    for i in range(sorties):
        b[f"charge_cond_{i}"] = {"class_type": lecteur,
                                 "inputs": {"conditioning_name": f"{jeton}_{i}.safetensors"}}
    if latent is not None and graphe[noeud]["class_type"] in _LATENT_SAUVE:
        prefixe = f"{_SOUS_DOSSIER_LATENTS}/{jeton}_img"
        a["sauve_lat_img"] = {"class_type": "HermesSauverLatent",
                              "inputs": {"samples": [noeud, latent], "filename_prefix": prefixe}}
        prefixes.append(prefixe)
        b["charge_lat_img"] = {"class_type": "HermesLireLatent", "inputs": {"latent": f"{jeton}_img.latent"}}
        remplacants[latent] = "charge_lat_img"
    elif latent is not None and any(_est_lien(v) and v[0] == noeud and v[1] == latent
                                    for n in graphe.values() for v in n["inputs"].values()):
        # Seulement si un nœud le lit : le correcteur de visages part du plan encodé, pas d'un latent vide.
        entrees = graphe[noeud]["inputs"]
        b["latent_vide"] = {"class_type": "EmptyMiniMaxH3LatentAV",
                            "inputs": {k: copy.deepcopy(entrees[k]) for k in ("width", "height", "length")}}
        remplacants[latent] = "latent_vide"
    for nid, n in b.items():
        for k, v in n["inputs"].items():
            if _est_lien(v) and v[0] == noeud:
                n["inputs"][k] = [remplacants[v[1]], 0]
    # Retirer ce qui ne servait qu'à l'encodage : un nœud de A que plus rien ne consomme dans B.
    a_retirer = set(a) - {f"sauve_cond_{i}" for i in range(sorties)} - {"sauve_lat_img"}
    while True:
        consommes = {v[0] for n in b.values() for v in n["inputs"].values() if _est_lien(v)}
        orphelins = [k for k in a_retirer if k in b and k not in consommes]
        if not orphelins:
            break
        for k in orphelins:
            del b[k]
    return a, b, prefixes


def _ranger(sortie: str, cible: str, prefixes: list[str], extension: str = ".safetensors") -> None:
    """Copier ce qu'une étape a sauvé là où l'étape suivante sait le lire."""
    os.makedirs(cible, exist_ok=True)
    for prefixe in prefixes:
        trouves = sorted(glob.glob(os.path.join(sortie, prefixe + "_*" + extension)))
        if not trouves:
            raise EtapeEchouee(f"l'étape précédente n'a pas écrit {prefixe} dans {sortie}")
        shutil.copy(trouves[-1], os.path.join(cible, os.path.basename(prefixe) + extension))


def _copies_perimees(dossier: str, age_s: float = 6 * 3600) -> None:
    """Retirer les copies d'étape de plus de six heures : leur rendu est fini, l'original reste dans la sortie."""
    import re
    import time
    motif = re.compile(r"^[0-9a-f]{12}_(\d+\.safetensors|video\.latent|audio\.latent|av\.latent|img\.latent|obj_.+\.objet)$")
    try:
        noms = os.listdir(dossier)
    except OSError:
        return
    for nom in noms:
        chemin = os.path.join(dossier, nom)
        try:
            if motif.match(nom) and time.time() - os.path.getmtime(chemin) > age_s:
                os.remove(chemin)
        except OSError:
            pass


def purger_travail(sortie: str, jours: float | None = None) -> int:
    """Supprimer les latents et conditionnements originaux de plus de `jours` jours (`.travail/` de la sortie).

    Ils servent à reprendre un décodage ou agrandir un brouillon depuis son latent ; au-delà d'une semaine, ils
    ne servaient plus et pesaient 6,6 Go (2026-12-12). Désactivée sans `HERMES_STUDIO_PURGE_TRAVAIL_JOURS` : supprimer
    attend l'accord de l'opérateur. Rend le nombre de fichiers supprimés.
    """
    import time
    if jours is None:
        try:
            jours = float(os.environ.get("HERMES_STUDIO_PURGE_TRAVAIL_JOURS", "0") or 0)
        except ValueError:
            jours = 0.0
    if jours <= 0 or not sortie:
        return 0
    limite, retires = time.time() - jours * 86400, 0
    for sous in (_SOUS_DOSSIER, _SOUS_DOSSIER_LATENTS):
        dossier = os.path.join(sortie, sous)
        try:
            noms = os.listdir(dossier)
        except OSError:
            continue
        for nom in noms:
            chemin = os.path.join(dossier, nom)
            try:
                if os.path.isfile(chemin) and os.path.getmtime(chemin) < limite:
                    os.remove(chemin)
                    retires += 1
            except OSError:
                pass
    return retires


def _remettre_en_place(graphe: dict[str, Any], sortie: str, embeddings: str, entree: str) -> None:
    """Recopier pour ComfyUI le latent et la consigne d'un ancien brouillon que le graphe relit.

    Agrandir un brouillon de la veille : ses copies d'étape ont été purgées au bout de six heures, mais les originaux
    sont toujours dans la sortie. Sans eux, l'erreur est dite ici et non par ComfyUI (« value not in list »).
    """
    for n in graphe.values():
        if n.get("class_type") == "HermesLireLatent":
            nom, cible, sous, ext = n["inputs"].get("latent"), entree, _SOUS_DOSSIER_LATENTS, ".latent"
        elif n.get("class_type") == "HermesLireConditionnement":
            nom, cible, sous, ext = n["inputs"].get("conditioning_name"), embeddings, _SOUS_DOSSIER, ".safetensors"
        else:
            continue
        if isinstance(nom, str) and not os.path.isfile(os.path.join(cible, nom)):
            _ranger(sortie, cible, [f"{sous}/{nom.removesuffix(ext)}"], extension=ext)


#: Le jeton des latents de chaque rendu en étapes, par identifiant rendu : il est noté avec le rendu
#: (`rendus.jsonl`) pour retrouver ses latents. Borné : seul le rendu qui vient de finir intéresse l'appelant.
_JETONS: dict[str, str] = {}


def jeton_de(identifiant: str) -> str:
    return _JETONS.get(identifiant, "")


def _soumettre_dernier(comfy: Any, graphe: dict, jeton: str) -> str:
    identifiant = comfy.soumettre(graphe)
    while len(_JETONS) > 64:
        _JETONS.pop(next(iter(_JETONS)))
    _JETONS[identifiant] = jeton
    return identifiant


def _attendre_etape(attendre: Callable[[str], Any], comfy: Any, graphe: dict, quoi: str) -> None:
    rendu = attendre(comfy.soumettre(graphe))
    if not getattr(rendu, "acheve", False) or getattr(rendu, "erreur", ""):
        raise EtapeEchouee(f"{quoi} : {getattr(rendu, 'erreur', '') or 'non achevé'}")


def _relancer(comfy: Any, apres: str) -> None:
    if not comfy.liberer():
        raise EtapeEchouee(f"ComfyUI n'a pas pu être relancé après {apres} : sa mémoire resterait prise")


def a_etapes(graphe: dict[str, Any]) -> bool:
    return bool(noeud_d_encodage(graphe) or noeud_de_decodage(graphe))


def soumettre_en_etapes(comfy: Any, graphe: dict[str, Any], *,
                        embeddings: Optional[str] = None, entree: Optional[str] = None,
                        attendre_etape: Optional[Callable[[str], Any]] = None,
                        minutes_rendu: float = 45.0) -> str:
    """Soumettre un graphe ; s'il a des étapes, les enchaîner. Rend l'identifiant de la dernière.

    Bloque pendant l'encodage et le rendu : à appeler depuis un fil, jamais depuis une requête HTTP.
    `attendre_etape` est injecté pour les tests.
    """
    encodage, decodage = noeud_d_encodage(graphe), noeud_de_decodage(graphe)
    if not encodage and not decodage:
        return comfy.soumettre(graphe)
    from backend.studio import emplacements
    if embeddings is None:
        racine = emplacements.modeles_comfy()
        embeddings = os.path.join(racine, "embeddings") if racine else ""
    if entree is None:
        entree = emplacements.entree_comfy()
    sortie = comfy.dossier_sortie()
    if not embeddings or not entree or not sortie:
        # Sans savoir où ComfyUI écrit et lit, l'étape suivante ne retrouverait pas ce que la précédente a sauvé.
        logger.warning("rendu en étapes impossible (dossiers de ComfyUI inconnus) : rendu d'un bloc")
        return comfy.soumettre(graphe)

    # Les copies faites pour ComfyUI (2,8 Mo de latents, 0,3 Mo de conditionnement par plan) ne servent qu'à
    # l'étape suivante ; les originaux restent dans la sortie pour reprendre un décodage.
    _copies_perimees(embeddings)
    _copies_perimees(entree)
    purger_travail(sortie)
    _remettre_en_place(graphe, sortie, embeddings, entree)
    jeton = uuid.uuid4().hex[:12]
    attendre = attendre_etape or (lambda i: comfy.attendre(i, minutes=minutes_rendu))
    if encodage:
        a, graphe, prefixes = separer(graphe, encodage, jeton=jeton)
        _attendre_etape(attendre, comfy, a, "encodage de la consigne")
        _ranger(sortie, embeddings, [p for p in prefixes if p.startswith(_SOUS_DOSSIER + "/")])
        _ranger(sortie, entree, [p for p in prefixes if p.startswith(_SOUS_DOSSIER_LATENTS + "/")], extension=".latent")
        _relancer(comfy, "l'encodage")
    if not decodage:
        return _soumettre_dernier(comfy, graphe, jeton)
    rendu, graphe, prefixes = separer_decodage(graphe, decodage, jeton=jeton)
    _attendre_etape(attendre, comfy, rendu, "rendu jusqu'aux latents")
    _ranger(sortie, entree, [p for p in prefixes if "_obj_" not in p], extension=".latent")
    _ranger(sortie, entree, [p for p in prefixes if "_obj_" in p], extension=_EXT_OBJET)
    _relancer(comfy, "le rendu")
    return _soumettre_dernier(comfy, graphe, jeton)


__all__ = ["ENCODAGE", "EtapeEchouee", "a_etapes", "jeton_de", "noeud_d_encodage", "noeud_de_decodage", "separer",
           "separer_decodage", "soumettre_en_etapes"]
