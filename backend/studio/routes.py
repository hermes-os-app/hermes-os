"""Les routes du Studio (HOS-190).

Quatre verbes : dire l'état, lister ce qui est chargeable, soumettre un
rendu, suivre la file.

Ce module ne compose aucun graphe. Le graphe vient de l'appelant — Hermes
Agent par ses outils MCP, ou le Studio Center par un gabarit. La règle qui
prime sur tout dans ce dépôt interdit qu'une seconde boucle décide à la
place de l'agent, et un « service qui construit le bon workflow » serait
exactement cela.

Ce qu'il apporte, en revanche, et que ni ComfyUI ni l'agent ne peuvent
apporter : **l'arbitrage de la carte**. ComfyUI ignore qu'un modèle de
langage occupe la VRAM ; Ollama ignore qu'un rendu est en cours. Les deux
allouent jusqu'à ce que ROCm complète en mémoire système, sans lever
d'erreur — dix-sept fois le temps, mesuré. Hermes OS est le seul à voir
les deux.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import threading
from contextlib import ExitStack
from typing import Any

from fastapi import APIRouter, Body, File, UploadFile

from backend.studio import emplacements
from backend.studio.arbitrage import (BESOIN_RENDU_OCTETS, carte_reservee,
                                      pic_gpu_du_processus)
from backend.studio.comfyui import ComfyUI, en_demarrage, pid_du_serveur

logger = logging.getLogger("hermes_os.studio.routes")

router = APIRouter(prefix="/studio", tags=["studio"])

#: Une seule definition, dans `arbitrage` : c'est le module qui
#: raisonne sur la carte. L'alias garde le nom que les routes et
#: les tests emploient deja.
BESOIN_DEFAUT = BESOIN_RENDU_OCTETS


#: L'issue du dernier rendu soumis par `/render`. Avant le 2026-11-15 elle
#: n'était gardée nulle part : un rendu échoué laissait le panneau sur
#: « Prêt », comme s'il n'avait jamais été lancé.
_DERNIER_RENDU: dict[str, Any] = {}


def dernier_rendu() -> dict[str, Any]:
    return dict(_DERNIER_RENDU)


def tenir_jusqu_a_la_fin(pile: ExitStack, comfy: ComfyUI, identifiant: str,
                         minutes: float = 90.0) -> threading.Thread:
    """Le bail suit le rendu, pas la requête.

    `/render` rend la main dès la soumission ; avant le 2026-11-14 la carte
    était rendue au même instant, pendant que ComfyUI calculait encore. Un
    fil attend la fin du rendu, puis ComfyUI rend ses poids et le bail part.
    """
    _DERNIER_RENDU.clear()
    _DERNIER_RENDU.update(prompt_id=identifiant, etat="en_cours", erreur="")

    def _attendre() -> None:
        etat, erreur = "echec", "suivi du rendu interrompu"
        try:
            r = comfy.attendre(identifiant, minutes=minutes)
            etat, erreur = ("reussi", "") if r.acheve and not r.erreur else ("echec", r.erreur)
        except Exception as e:
            erreur = f"suivi du rendu interrompu : {e}"[:300]
            logger.warning("attente du rendu %s interrompue", identifiant, exc_info=True)
        finally:
            pile.close()
            if _DERNIER_RENDU.get("prompt_id") == identifiant:
                _DERNIER_RENDU.update(etat=etat, erreur=erreur)

    fil = threading.Thread(target=_attendre, name=f"studio-rendu-{identifiant[:8]}", daemon=True)
    fil.start()
    return fil


def rendre_en_etapes(pile: ExitStack, comfy: ComfyUI, graphe: dict[str, Any],
                     minutes: float = 90.0) -> str:
    """Le suivi d'un rendu en étapes : l'identifiant rendu tout de suite est celui de la série, pas d'une étape."""
    import uuid

    from backend.studio.etapes import soumettre_en_etapes

    serie = "etapes-" + uuid.uuid4().hex[:8]
    _DERNIER_RENDU.clear()
    _DERNIER_RENDU.update(prompt_id=serie, etat="en_cours", erreur="")

    def _derouler() -> None:
        etat, erreur = "echec", "suivi du rendu interrompu"
        try:
            dernier = soumettre_en_etapes(comfy, graphe, minutes_rendu=minutes)
            r = comfy.attendre(dernier, minutes=minutes)
            etat, erreur = ("reussi", "") if r.acheve and not r.erreur else ("echec", r.erreur)
        except Exception as e:
            erreur = str(e)[:300]
            logger.warning("rendu en étapes %s interrompu", serie, exc_info=True)
        finally:
            pile.close()
            if _DERNIER_RENDU.get("prompt_id") == serie:
                _DERNIER_RENDU.update(etat=etat, erreur=erreur)

    threading.Thread(target=_derouler, name=f"studio-{serie}", daemon=True).start()
    return serie


def _comfy() -> ComfyUI:
    return ComfyUI()


@router.get("/state")
def etat() -> dict[str, Any]:
    """ComfyUI est-il là, et dans quelle configuration.

    `attention_sub_quadratique` est lu et non supposé : sans ce drapeau,
    un rendu à 16 384 jetons réclame 20,16 Gio sur une carte de 15,98 et
    met 3 226 ms au lieu de 187. L'écran doit pouvoir le dire.
    """
    e = _comfy().etat()
    return {
        "joignable": e.joignable,
        "demarre": not e.joignable and en_demarrage(),
        "version": e.version,
        "vram_totale": e.vram_totale,
        "vram_libre": e.vram_libre,
        "attention_sub_quadratique": e.attention_sub_quadratique,
        "detail": e.detail,
        "file": _comfy().file() if e.joignable else {"en_cours": 0, "en_attente": 0},
        "dernier_rendu": dernier_rendu() or None,
    }


@router.get("/models")
def modeles() -> dict[str, Any]:
    """Ce que les chargeurs voient réellement sur le disque.

    Proposer une liste plutôt qu'un champ libre : un nom de fichier mal
    tapé produit un refus de graphe que rien ne rattache à la faute de
    frappe.
    """
    c = _comfy()
    return {
        "diffusion": c.modeles("unet_name"),
        "encodeurs": c.modeles("clip_name"),
        "vae": c.modeles("vae_name"),
        # Les modèles d'image sont des *checkpoints*. Sans cette ligne,
        # SDXL — installé et mesuré — n'apparaissait nulle part dans
        # l'écran, et l'on pouvait croire qu'il n'était pas là.
        "checkpoints": c.modeles("ckpt_name"),
    }


@router.post("/render")
def rendre(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Soumettre un graphe, la carte réservée.

    Rend immédiatement après la soumission : un rendu dure des minutes et
    une requête HTTP ne doit pas les attendre. Le suivi passe par
    `/studio/queue` et par les événements.

    La réservation, elle, n'est **pas** tenue pendant le rendu : le verrou
    protège la décision de lancer, pas la durée du travail. Le tenir plus
    longtemps bloquerait le processus web entier. C'est une limite connue
    et écrite plutôt que masquée — le jour où deux appelants soumettent
    coup sur coup, la file de ComfyUI les sérialise, mais rien n'empêche
    Ollama de recharger entre-temps.
    """
    graphe = payload.get("graphe")

    # Deux façons d'arriver ici, et une seule décide de quelque chose.
    #
    # `graphe` : l'appelant a composé lui-même — c'est la voie de Hermes
    # Agent, et elle reste intacte.
    #
    # `gabarit` + `parametres` : la voie du Studio Center. Le gabarit est
    # figé, les paramètres sont explicites, rien n'est inféré. C'est un
    # formulaire, pas une seconde boucle — la distinction est écrite en
    # tête de `gabarits.py`.
    if not graphe and payload.get("gabarit"):
        from backend.studio.gabarits import GabaritInvalide, composer

        parametres = payload.get("parametres") or {}
        if not isinstance(parametres, dict):
            return {"success": False, "error": "parametres doit être un objet"}
        try:
            graphe = composer(str(payload["gabarit"]),
                              str(payload.get("consigne") or ""), **parametres)
        except GabaritInvalide as e:
            return {"success": False, "error": str(e),
                    "raison": "gabarit_invalide"}

    if not isinstance(graphe, dict) or not graphe:
        return {"success": False,
                "error": "il faut un `graphe` ou un `gabarit`"}

    from backend.studio.workflows import manquants

    absents = manquants(graphe)
    if absents:
        return {"success": False, "raison": "modeles_absents", "manquants": absents,
                "error": "modèles absents de ComfyUI : " + ", ".join(absents)}

    besoin = int(payload.get("besoin_octets") or BESOIN_DEFAUT)

    comfy = _comfy()
    pile = ExitStack()
    occ = pile.enter_context(carte_reservee(besoin, rendre=comfy.liberer))
    if not occ.obtenu:
        pile.close()
        return {"success": False, "error": occ.detail,
                "raison": "carte_occupee"}
    if occ.liberation_douteuse:
        # Refuser plutôt que rendre en débordant. Un rendu qui déborde
        # aboutit — c'est bien le problème : il aboutit dix-sept fois
        # plus lentement, et l'opérateur accuse le modèle.
        pile.close()
        return {"success": False, "error": occ.detail,
                "raison": "vram_insuffisante",
                "modeles_decharges": occ.modeles_decharges}

    from backend.studio.etapes import a_etapes

    if a_etapes(graphe):
        # LTX encode, rend et décode en trois passages, ComfyUI relancé entre chacun (`etapes.py`) :
        # plusieurs minutes, que le fil de suivi porte à la place de la requête.
        identifiant = rendre_en_etapes(pile, comfy, graphe)
        return {"success": True, "prompt_id": identifiant, "etapes": True,
                "modeles_decharges": occ.modeles_decharges, "vram_liberee_octets": occ.libere_octets}

    try:
        identifiant = comfy.soumettre(graphe)
    except Exception as e:
        pile.close()
        return {"success": False, "error": str(e)[:800],
                "raison": "graphe_refuse" if isinstance(e, ValueError) else "comfyui_injoignable"}

    tenir_jusqu_a_la_fin(pile, comfy, identifiant)
    return {
        "success": True,
        "prompt_id": identifiant,
        "modeles_decharges": occ.modeles_decharges,
        "vram_liberee_octets": occ.libere_octets,
    }


@router.get("/templates")
def gabarits() -> dict[str, Any]:
    """Ce que le Studio Center sait composer, et avec quels paramètres.

    Décrit ici et non dupliqué dans le frontend : deux listes du même
    fait finissent par diverger, et c'est toujours celle qu'on ne regarde
    pas qui se trompe.
    """
    from backend.studio.gabarits import (CATALOGUE, COUT_FIXE_S,
                                         COUT_PAR_MPX_IMAGE_S, FORMATS,
                                         IMAGES_MAX, PAS_IMAGES)

    from backend.studio import workflows
    from backend.studio.gabarits import composer

    # 2026-11-14 : l'écran proposait trois gabarits dont les modèles ne sont
    # pas sur cette machine (LTX Q5_K_M, encodeur int8, SDXL). Chacun dit
    # maintenant ce qui lui manque, et les workflows ComfyUI sont servis.
    from backend.studio import rendus
    verifie = os.path.isdir(emplacements.modeles_comfy() or "\0")
    durees = rendus.minutes_typiques()
    fiches = workflows.catalogue()
    for nom, fiche in fiches.items():
        fiche["minutes_mesurees"] = durees.get(nom)
    anciens = {}
    for nom, fiche in CATALOGUE.items():
        absents = workflows.manquants(composer(nom, "x"))
        # 2026-12-11 : LTX est retiré depuis le 2026-12-05 (décision de l'opérateur) et SDXL n'est plus sur le disque.
        # Un gabarit dont les fichiers manquent n'est plus servi ; il revient seul si ses modèles reviennent.
        if absents and verifie:
            continue
        anciens[nom] = {**fiche, "manquants": absents, "pret": (not absents) if verifie else None}
    return {
        "gabarits": anciens,
        "workflows": fiches,
        "formats": {nom: {"largeur": l, "hauteur": h}
                    for nom, (l, h) in FORMATS.items()},
        # La contrainte de longueur de LTX (`8k + 1`) vient d'ici et non
        # d'une constante recopiée dans l'écran : c'est elle qui permet au
        # formulaire de proposer une durée en secondes tout en n'envoyant
        # que des longueurs que le modèle accepte.
        "images": {"pas": PAS_IMAGES, "max": IMAGES_MAX},
        # Le coût de calcul, ajusté sur les trois rendus réels. Servi plutôt
        # que recopié pour la même raison que le reste : la mesure vit à
        # côté des autres mesures, pas dans le composant qui l'affiche.
        "cout": {"fixe_s": COUT_FIXE_S, "par_mpx_image_s": COUT_PAR_MPX_IMAGE_S},
    }


@router.get("/queue")
def file() -> dict[str, Any]:
    c = _comfy()
    e = c.etat()
    return {"joignable": e.joignable, **c.file()}


#: Où la file de nuit consigne son rapport. Sur E: avec les rendus : le
#: rapport et les fichiers qu'il décrit doivent voyager ensemble, sinon on
#: se retrouve à lire un verdict sur un plan qu'on ne trouve plus.
JOURNAL_NUIT = emplacements.travail("nuit", "rapport.json")

#: Le fil de la nuit en cours. Un seul : deux files se disputeraient la
#: carte, et l'arbitrage ne protège que d'un rendu à la fois, pas de deux
#: files qui se relanceraient l'une l'autre.
_nuit: Any = None

#: Les plans de cette file, auxquels `ajouter` en joint d'autres pendant qu'elle tourne.
_file: Any = None


def _deposer_medias(gabarit: str, parametres: dict[str, Any]) -> dict[str, Any]:
    """Remplace chaque rendu choisi à l'écran (chemin sous les générations) par sa copie dans l'entrée de ComfyUI.

    `LoadImage` et les siens ne lisent que leur dossier d'entrée. Un nom simple y est déjà ; un chemin qui sort des
    générations est refusé.
    """
    from backend.studio import reglages
    from backend.studio.file_de_nuit import deposer

    genres = {r.nom: r.genre for r in reglages.REGLAGES.get(gabarit, ())}

    def un(valeur: Any) -> Any:
        if not isinstance(valeur, str) or not os.path.isabs(valeur):
            return valeur
        absolu = _dans_les_generations(valeur)
        if not absolu:
            raise ValueError(f"fichier introuvable sous les générations : {valeur}")
        return deposer(absolu, gabarit)

    sortie = dict(parametres)
    for nom, valeur in parametres.items():
        if genres.get(nom) in ("image", "audio", "video"):
            sortie[nom] = un(valeur)
        elif genres.get(nom) == "images" and isinstance(valeur, list):
            sortie[nom] = [un(v) for v in valeur]
    return sortie


def _deja_rendu(gabarit: str, identifiant: str) -> dict[str, Any]:
    """Ce qu'un plan attend de `identifiant` (image ou vidéo), si ce plan-là est déjà sur le disque."""
    from backend.studio import rendus, workflows

    lien = workflows.enchainement(gabarit)
    r = next((x for x in rendus.lire() if x.get("identifiant") == identifiant), None)
    if not lien or not r:
        return {}
    fichier = (r.get("fichiers") or [""])[-1]
    if not fichier or not os.path.isfile(fichier):
        return {}
    if lien[1] == "image" and _GENRES.get(os.path.splitext(fichier)[1].lower()) != "image":
        return {}
    return {lien[0]: fichier}


@router.post("/night")
def nuit(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Lancer une file de plans et rendre la main aussitôt.

    Une nuit dure des heures — trois plans de quatre secondes en 704×1280
    coûtent une heure de calcul. Aucune requête HTTP ne peut l'attendre :
    l'appelant reçoit le chemin du journal, que `GET /studio/night` relit.

    Deux façons de décrire un plan, et une seule décide de quelque chose.

    `graphe` : l'appelant a composé lui-même — c'est la voie de Hermes
    Agent, et elle reste intacte.

    `gabarit` + `parametres` : la voie du Studio Center (HOS-206). Le
    gabarit est figé, les paramètres explicites, rien n'est inféré —
    exactement le même arrangement que `/render`, pour la même raison. Un
    écran qui ne sait pas composer de graphe ne pouvait pas lancer de
    nuit, et l'onglet Nuit n'affichait donc qu'un rapport qu'aucun bouton
    ne permettait de produire.

    `ajouter` joint les plans à la file qui tourne au lieu d'être refusé (2026-12-11) ; s'il n'y en a pas, il en
    lance une. `minutes` borne un plan à part des autres.
    """
    import threading

    from backend.studio.file_de_nuit import Plan, atelier
    from backend.studio.gabarits import GabaritInvalide, composer

    global _nuit, _file
    ajouter = bool(payload.get("ajouter"))
    en_cours = _nuit is not None and _nuit.is_alive()
    if en_cours and not ajouter:
        return {"success": False, "raison": "nuit_en_cours",
                "error": "une file de nuit tourne déjà",
                "journal": JOURNAL_NUIT}

    bruts = payload.get("plans")
    if not isinstance(bruts, list) or not bruts:
        return {"success": False, "error": "aucun plan"}

    if payload.get("enchainer"):
        # Chaque plan repart de la dernière image du précédent, sauf `coupe` : une séquence continue au lieu de
        # plans de 5 s sans rapport (demandé le 2026-11-18). Seul un workflow qui accepte une image de départ
        # s'enchaîne ; un plan qui nomme déjà sa source la garde.
        from backend.studio import workflows as _wf
        bruts = [dict(b or {}) for b in bruts]
        for i, b in enumerate(bruts):
            if i == 0 or b.get("coupe") or b.get("depend_de") or b.get("graphe"):
                continue
            gabarit = str(b.get("gabarit") or "")
            if gabarit in _wf.lister() and _wf.parametre_de_depart(gabarit):
                b.setdefault("identifiant", f"plan_{i}")
                bruts[i - 1].setdefault("identifiant", f"plan_{i - 1}")
                b["depend_de"] = bruts[i - 1]["identifiant"]

    # 2026-12-12 : une continuation d'un clip agrandi reçoit son plan ReCaVSR, et se recolle après lui.
    from backend.studio.continuation import ajouter_agrandissements
    bruts = ajouter_agrandissements(bruts)
    # 2026-12-16 : un correcteur de visages sans visage à corriger prenait 11 min pour rien ; il se dit avant de partir.
    from backend.studio.visages import rien_a_corriger
    for i, b in enumerate(bruts):
        if (b or {}).get("gabarit") == "h3_visages" and not b.get("depend_de"):
            rien = rien_a_corriger(b.get("parametres") or {})
            if rien:
                return {"success": False, "raison": "sans_visage", "error": f"plan {b.get('identifiant') or i} : {rien}"}
    # 2026-12-13 : un plan trop lourd pour la RAM passe au correcteur de visages par morceaux, recollés ensuite.
    from backend.studio.visages import decouper
    bruts = decouper(bruts)

    plans: list[Plan] = []
    identifiants: list[str] = [p.identifiant for p in _file.plans] if en_cours and _file else []
    for i, b in enumerate(bruts):
        b = b or {}
        graphe = b.get("graphe")
        gabarit = str(b.get("gabarit") or "")
        consigne = str(b.get("consigne") or "")
        depend_de = str(b.get("depend_de") or "")
        parametres = b.get("parametres") or {}
        if not isinstance(parametres, dict):
            return {"success": False,
                    "error": f"plan {i} : parametres doit être un objet"}
        projet = b.get("projet") or payload.get("projet")
        if projet and "prefixe" in parametres:
            # 2026-12-12 : le rendu part dans Projets/<projet>/<type>/ au lieu de Studio-sans-projet/<type>/.
            from backend.studio.projets import ProjetInvalide, prefixe_pour
            try:
                parametres = {**parametres, "prefixe": prefixe_pour(parametres["prefixe"], projet)}
            except ProjetInvalide as e:
                return {"success": False, "raison": "projet_invalide", "error": f"plan {i} : {e}"}
        if "prompt" in parametres:
            # 2026-12-12 : le prompt se lit dans `consigne` ; passé dans les paramètres, il était refusé comme manquant.
            prompt = str(parametres.pop("prompt") or "")
            consigne = consigne or prompt
        if gabarit and not graphe:
            if depend_de and depend_de not in identifiants:
                # Le plan dont il dépend a fini entre-temps, et sa file s'est fermée : on prend son résultat.
                fourni = _deja_rendu(gabarit, depend_de)
                if fourni:
                    parametres, depend_de = {**parametres, **fourni}, ""
            try:
                parametres = _deposer_medias(gabarit, parametres)
            except (OSError, ValueError) as e:
                return {"success": False, "raison": "media_introuvable", "error": f"plan {i} : {e}"}

        if not graphe and gabarit and not depend_de:
            # Composé tout de suite quand rien n'en dépend : une consigne
            # fautive doit être refusée à la soumission, pas découverte à
            # trois heures du matin. Un plan enchaîné, lui, ne peut pas
            # l'être — son image de départ n'existe pas encore.
            try:
                graphe = composer(gabarit, consigne, **parametres)
            except GabaritInvalide as e:
                return {"success": False, "raison": "gabarit_invalide",
                        "error": f"plan {i} : {e}"}
        elif not graphe and gabarit:
            # Enchaîné : composé à blanc, avec un nom de fichier factice à la place de ce que le plan précédent
            # fournira. Une graine fautive se dit maintenant, pas après le rendu de l'image clé.
            from backend.studio import workflows as _wf
            lien = _wf.enchainement(gabarit)
            if lien:
                factice = "x.png"
                try:
                    composer(gabarit, consigne, **{**parametres, lien[0]: factice})
                except GabaritInvalide as e:
                    return {"success": False, "raison": "gabarit_invalide", "error": f"plan {i} : {e}"}

        if not isinstance(graphe, dict) or not graphe:
            if not gabarit:
                return {"success": False,
                        "error": f"plan {i} : il faut un `graphe` ou un `gabarit`"}
            graphe = None

        identifiant = str(b.get("identifiant") or f"plan_{i}")
        if identifiant in identifiants:
            # Deux plans homonymes rendraient `depend_de` ambigu, et la
            # file résoudrait sur le premier venu sans rien dire.
            return {"success": False, "raison": "identifiant_double",
                    "error": f"plan {i} : « {identifiant} » est déjà pris"}
        if depend_de and depend_de not in identifiants:
            # Refusé ici plutôt qu'à l'exécution : une dépendance vers
            # l'aval, ou vers un plan inexistant, n'aboutira jamais — la
            # dire maintenant coûte une requête, la découvrir la nuit
            # coûte la nuit.
            return {"success": False, "raison": "dependance_inconnue",
                    "error": (f"plan {i} : dépend de « {depend_de} », qui ne "
                              "figure pas parmi les plans déjà décrits")}
        identifiants.append(identifiant)

        plans.append(Plan(
            identifiant=identifiant,
            # La consigne sert au relecteur. Sans elle il n'a rien à quoi
            # comparer, et le plan finira `indetermine` — ce qui est
            # correct, mais coûte un rendu pour rien.
            consigne=consigne,
            graphe=graphe,
            gabarit=gabarit,
            parametres=parametres,
            depend_de=depend_de,
            minutes=max(0.0, float(b.get("minutes") or 0.0)),
            minutes_prevues=max(0.0, float(b.get("minutes_prevues") or 0.0)),
            # Un morceau intermédiaire du correcteur de visages ne part pas : seul le recollé du dernier part.
            envoyer=bool(b.get("envoyer") or payload.get("envoyer"))
            and not (parametres.get("visages_de") and not parametres.get("visages_morceaux"))))

    minutes = float(payload.get("minutes_par_plan") or 45.0)
    besoin = int(payload.get("besoin_octets") or BESOIN_DEFAUT)

    from backend.studio.file_de_nuit import ARRET, FileVivante
    if en_cours and _file is not None and not ARRET.is_set() and _file.ajouter(plans):
        return {"success": True, "plans": len(plans), "journal": JOURNAL_NUIT, "ajoutes": True}
    if en_cours:
        # La file vient de rendre son dernier plan, ou on l'arrête : laisser son fil finir avant d'en ouvrir une.
        _nuit.join(timeout=30)
        if _nuit.is_alive():
            return {"success": False, "raison": "nuit_en_cours",
                    "error": "la file est en train de s'arrêter : réessaie dans un instant"}
        if any(p.depend_de and p.depend_de not in {q.identifiant for q in plans} for p in plans):
            return {"success": False, "raison": "dependance_inconnue",
                    "error": "la file vient de se terminer : le plan dont celui-ci dépend n'y est plus"}
    ARRET.clear()
    _file = vivante = FileVivante(plans)
    _nuit = threading.Thread(
        target=lambda: atelier(plans, minutes_par_plan=minutes,
                               besoin_octets=besoin, journal=JOURNAL_NUIT, file=vivante),
        name="studio-nuit", daemon=True)
    _nuit.start()

    return {"success": True, "plans": len(plans), "journal": JOURNAL_NUIT}


def _situer(plans: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """Le projet et le nom de plan de chaque rendu : la file est commune, et l'écran montrait ceux de Bleach dans Prométhée."""
    from backend.studio import tableau
    from backend.studio.projets import projet_de

    racine, noms = os.path.realpath(emplacements.generations()), tableau.noms()
    situations = {}
    for p in plans:
        prefixe = str((p.get("parametres") or {}).get("prefixe") or "")
        fichier = next((f for f in reversed(p.get("fichiers") or []) if isinstance(f, str)), "")
        identifiant = str(p.get("identifiant") or "")
        situations[identifiant] = {
            "projet": projet_de(prefixe) or (projet_de(os.path.relpath(os.path.realpath(fichier), racine)) if fichier else ""),
            "plan": noms.get(identifiant, "")}
    return situations


@router.post("/night/stop")
def arreter_la_nuit() -> dict[str, Any]:
    """Arrêter la file : plus aucun plan ne part, et le rendu en cours est coupé.

    `/interrupt` n'est lu qu'entre deux pas d'échantillonnage (rien arrêté en 2 min sur un FILM figé, 2026-11-18) :
    ComfyUI est relancé, ce qui libère aussi sa mémoire. Les plans restants finissent `abandonne`, rapport écrit.
    """
    from backend.studio.file_de_nuit import ARRET

    if _nuit is None or not _nuit.is_alive():
        return {"success": False, "raison": "aucune_nuit", "error": "aucune file de nuit ne tourne"}
    ARRET.set()
    comfy = _comfy()
    comfy.interrompre()
    relance = comfy.relancer(seulement_s_il_tourne=True)
    return {"success": True, "comfyui_relance": bool(relance)}


@router.post("/comfyui/restart")
def redemarrer_comfyui(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Redémarrer ComfyUI à la demande de l'opérateur, et dire ce que la carte a rendu (2026-12-16).

    Après une coupure, le modèle reste parfois chargé sans qu'aucun rendu ne tourne. Un rendu en cours n'est coupé
    qu'avec `forcer`, une fois l'opérateur prévenu. La VRAM est celle de la carte entière : le compteur du processus
    disparaît avec lui et ne prouverait rien.
    """
    from backend.runtime.resources.vram_physique import occupation_physique_octets

    comfy = _comfy()
    file_active = _nuit is not None and _nuit.is_alive()
    f = comfy.file()
    occupe = file_active or f.get("en_cours") or f.get("en_attente") or dernier_rendu().get("etat") == "en_cours"
    if occupe and not payload.get("forcer"):
        en_cours = next((p.identifiant for p in _file.plans if p.etat.value == "en_cours"), "") if file_active and _file else ""
        return {"success": False, "raison": "rendu_en_cours",
                # `derouler` relance une fois un plan dont ComfyUI a disparu ; hors de la file, personne ne le fait.
                "error": (f"« {en_cours} » repartira de zéro, une seule fois ; la suite de la file est gardée." if en_cours
                          else "une file tourne : le plan en préparation peut échouer, la suite est gardée." if file_active
                          else "le rendu en cours sera perdu : il a été lancé hors de la file.")}
    avant = occupation_physique_octets()
    if not comfy.relancer_et_attendre():
        return {"success": False, "raison": "comfyui_muet",
                "error": "ComfyUI n'est pas revenu : voir le journal du service hermes-os-comfyui"}
    return {"success": True, "vram_avant": avant, "vram_apres": occupation_physique_octets()}


@router.post("/night/retry")
def relancer_un_plan(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Remettre dans la file un plan échoué ou pas lancé, avec ceux qui l'attendaient (2026-12-16).

    Après le plantage du 2026-12-13, il fallait tout repréparer à la main. Les réglages viennent du journal.
    """
    from backend.studio.relance import a_relancer

    rapport = rapport_nuit().get("rapport") or {}
    try:
        bruts = a_relancer(str(payload.get("identifiant") or ""), rapport.get("plans") or [], _graphes_du_journal())
    except ValueError as e:
        return {"success": False, "raison": "plan_engage", "error": str(e)}
    return {**nuit({"plans": bruts, "ajouter": True}), "identifiants": [b["identifiant"] for b in bruts]}


def _graphes_du_journal() -> dict[str, Any]:
    import json
    try:
        with open(JOURNAL_NUIT, encoding="utf-8") as f:
            return {p["identifiant"]: p.get("graphe") for p in json.load(f).get("plans") or []}
    except (OSError, ValueError, KeyError):
        return {}


@router.post("/advice")
def avis_avant_rendu(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Ce qu'il vaut mieux savoir avant de lancer : durée de la vidéo de référence, visages à corriger (2026-12-16)."""
    from backend.studio.avis import donner

    parametres = payload.get("parametres")
    return {"avis": donner(str(payload.get("workflow") or ""), parametres if isinstance(parametres, dict) else {})}


@router.post("/night/cancel")
def retirer_de_la_nuit(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Retirer de la file un plan qui n'a pas commencé ; les autres continuent."""
    identifiant = str(payload.get("identifiant") or "")
    if _nuit is None or not _nuit.is_alive() or _file is None:
        return {"success": False, "raison": "aucune_nuit", "error": "aucune file ne tourne"}
    if not _file.retirer(identifiant):
        return {"success": False, "raison": "plan_engage", "error": f"« {identifiant} » n'attend plus dans la file"}
    return {"success": True}


@router.get("/night")
def rapport_nuit() -> dict[str, Any]:
    """Le rapport du matin, tel qu'il est sur le disque.

    Relu du fichier et non d'un état en mémoire : le journal est écrit
    après chaque plan, et il survit à un redémarrage du backend là où une
    variable ne survivrait pas. Une nuit coupée à la sixième heure doit
    laisser lisibles les cinq premières.

    `en_cours` dit « **ce** backend a lancé une nuit qui tourne encore »,
    et non « une nuit tourne quelque part ». Un script lancé à côté n'y
    figure pas — comme le verrou de `carte_reservee`, qui est un objet de
    processus, et pour la même raison. Le journal, lui, reste vrai dans
    les deux cas : c'est pourquoi c'est lui qu'on lit.
    """
    import json
    import os

    en_cours = _nuit is not None and _nuit.is_alive()
    if not os.path.exists(JOURNAL_NUIT):
        return {"en_cours": en_cours, "rapport": None,
                "raison": "aucune nuit n'a encore été consignée"}
    try:
        with open(JOURNAL_NUIT, encoding="utf-8") as f:
            rapport = json.load(f)
        # Le graphe reste dans le journal, pour reprendre une nuit coupée ; à l'écran, il pèserait plus que le reste.
        for p in rapport.get("plans") or []:
            p.pop("graphe", None)
        if en_cours and _file is not None:
            # Le journal n'est écrit qu'entre deux plans : un plan ajouté ou retiré à l'instant n'y est pas encore.
            rapport["plans"] = [{k: v for k, v in vars(p).items() if k != "graphe"} | {"etat": p.etat.value}
                                for p in list(_file.plans)]
        elif not (rapport.get("fin") or _comfy().file().get("en_cours")):
            # Le backend s'est arrêté pendant la file : le journal garde « en cours » pour toujours, et l'écran affichait
            # une barre qui n'avançait plus. ComfyUI ne rend rien : c'est donc fini.
            for p in rapport.get("plans") or []:
                if p.get("etat") == "en_cours":
                    p.update(etat="echoue", raison="interrompu : Hermes OS s'est arrêté pendant ce rendu")
                elif p.get("etat") == "en_attente":
                    p.update(etat="abandonne", raison="pas lancé : Hermes OS s'est arrêté avant")
        return {"en_cours": en_cours, "rapport": rapport, "situations": _situer(rapport.get("plans") or [])}
    except (OSError, json.JSONDecodeError) as e:
        return {"en_cours": en_cours, "rapport": None,
                "raison": f"journal illisible : {str(e)[:120]}"}


#: Où la narration écrit quand l'écran ne précise pas de dossier — la
#: voie MCP, elle, reçoit toujours `output_dir` de l'agent explicitement
#: (voir `mcp_server/server.py:studio_narrate`). Un sous-dossier horodaté
#: évite qu'un deuxième essai écrase le premier sans qu'on l'ait demandé.
DOSSIER_NARRATION = emplacements.sous(emplacements.SANS_PROJET, "narration")


@router.get("/voices")
def voix_du_studio() -> dict[str, Any]:
    """Les voix de la voix off : un dossier par voix sous `Bibliotheque/voix/drama` (`drama3.py`)."""
    from backend.studio import narration

    return {"voix": narration.voix_connues(), "defaut": narration.voix_par_defaut()}


@router.post("/narrate")
def narrer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Faire jouer des répliques par Drama 3, sur la carte.

    Même fonction que l'outil MCP `studio_narrate` : les deux appellent
    `narration.synthetiser`. Sans `voix`, c'est celle de la chaîne. Une
    réplique peut porter des consignes de jeu entre crochets.
    """
    import datetime

    from backend.studio.narration import VoixIndisponible, synthetiser

    lignes = payload.get("lignes")
    if not isinstance(lignes, list) or not lignes:
        return {"success": False, "error": "il faut au moins une réplique"}

    textes = [(str((l or {}).get("id") or i), str((l or {}).get("texte") or ""))
              for i, l in enumerate(lignes)]
    if not any(t.strip() for _, t in textes):
        return {"success": False, "error": "chaque réplique doit avoir un texte"}

    dossier = str(payload.get("dossier") or "").strip() or os.path.join(
        DOSSIER_NARRATION, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    if not os.path.isabs(dossier):
        # « Projets/Essai-Icare/voix » s'écrivait sous le répertoire du backend, dans le dépôt (2026-12-13) : un chemin
        # relatif se range sous la racine des rendus, comme les préfixes des plans.
        if ".." in Path(dossier).parts:
            return {"success": False, "error": "dossier de sortie hors de la racine des rendus"}
        dossier = emplacements.sous(dossier)

    try:
        n = synthetiser(textes, dossier, voix=payload.get("voix") or None)
    except VoixIndisponible as e:
        return {"success": False, "error": str(e), "raison": "voix_absente"}

    return {
        "success": n.reussie, "voix": n.voix, "appareil": n.appareil, "charge_s": n.charge_s,
        "erreur": n.erreur, "dossier": dossier, "complete": n.complete,
        "segments": [{"id": s.identifiant, "reussi": s.reussi,
                      "chemin": s.chemin, "duree_s": s.duree_s, "prises": s.prises,
                      "erreur": s.erreur} for s in n.segments],
    }


#: Où ComfyUI lit les images d'entrée. C'est le seul dossier que
#: `LoadImage` sait nommer, donc le seul endroit où déposer une image de
#: départ. Déduit du processus plutôt que codé en dur serait plus robuste,
#: mais l'installation est fixe sur cette machine et un chemin lisible
#: vaut mieux qu'une déduction qui échoue en silence.
DOSSIER_ENTREE_COMFY = emplacements.entree_comfy()


def _sortie_sous_les_generations(sortie: str) -> str:
    """Un chemin de sortie relatif se résout sous les générations, ou `""` s'il en sort.

    Avant le 2026-11-15, `montage/x.mp4` se résolvait contre le répertoire
    courant du backend, c'est-à-dire le dépôt : le montage était écrit à côté
    du code et n'apparaissait jamais dans les rushes. Un chemin absolu reste
    accepté tel quel (la file de nuit et Hermes Agent en donnent).
    """
    if os.path.isabs(sortie):
        return sortie
    racine = os.path.realpath(emplacements.generations())
    chemin = os.path.realpath(os.path.join(racine, sortie))
    return chemin if chemin.startswith(racine + os.sep) else ""


@router.post("/assemble")
def assembler_montage(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Monter des plans en une vidéo finie (HOS-211).

    `montage.assembler` existait depuis HOS-191 mais n'était joignable que
    depuis Python : une production lancée la nuit ne pouvait donc pas se
    terminer toute seule. C'était la dernière étape manuelle.

    N'occupe pas la carte : ffmpeg travaille sur le processeur. Le passer
    par `carte_reservee` ferait attendre un montage derrière un rendu sans
    aucune raison.
    """
    import tempfile

    from backend.studio.montage import _a_du_son, assembler, chronologie, duree_s, ecrire_srt, placer_repliques, sous_titres_du_montage
    from backend.studio.projets import ProjetInvalide, prefixe_pour

    plans = payload.get("plans")
    if not isinstance(plans, list) or not plans:
        return {"success": False, "error": "il faut au moins un plan"}
    sortie = str(payload.get("sortie") or "").strip()
    if not sortie:
        return {"success": False, "error": "il faut un chemin de sortie"}
    try:
        # 2026-12-13 : le montage sortait dans Studio-sans-projet alors que ses plans étaient dans Projets/Essai-Icare.
        sortie = prefixe_pour(sortie, payload.get("projet"))
    except ProjetInvalide as e:
        return {"success": False, "raison": "projet_invalide", "error": str(e)}
    sortie = _sortie_sous_les_generations(sortie)
    if not sortie:
        return {"success": False, "error": "la sortie doit rester sous les générations"}

    echelle = payload.get("echelle")
    if echelle is not None:
        if (not isinstance(echelle, (list, tuple)) or len(echelle) != 2):
            return {"success": False,
                    "error": "echelle doit être [largeur, hauteur]"}
        echelle = (int(echelle[0]), int(echelle[1]))

    narration = str(payload["narration"]) if payload.get("narration") else None
    son_des_plans = bool(payload.get("son_des_plans", True))
    durees = [duree_s(str(p)) for p in plans]
    illisibles = [os.path.basename(str(p)) for p, d in zip(plans, durees) if not d]
    if illisibles:
        return {"success": False, "error": "plan introuvable ou illisible : " + ", ".join(illisibles)}
    coupes = [(float(c.get("debut_s") or 0), float(c.get("fin_s") or 0)) if isinstance(c, dict) else None
              for c in payload.get("coupes") or []]
    fondus = [float(x or 0) for x in payload.get("fondus") or []]
    try:
        gardes, departs, _, totale = chronologie([str(p) for p in plans], coupes, fondus)
    except ValueError as e:
        return {"success": False, "raison": "coupe_invalide", "error": str(e)}
    repliques: list[tuple[str, float]] = []
    for r in payload.get("repliques") or []:
        # `plan` : le numéro affiché à l'écran (1 pour le premier) ; sans lui, `debut_s` compte depuis le début.
        rang = int(r.get("plan") or 0)
        if not 0 <= rang <= len(plans):
            return {"success": False, "error": f"réplique posée sous le plan {rang} : il y en a {len(plans)}"}
        chemin = _dans_les_generations(str(r.get("chemin") or ""))
        if not chemin:
            return {"success": False, "error": f"réplique introuvable sous les générations : {r.get('chemin')}"}
        repliques.append((chemin, (departs[rang - 1] if rang else 0.0) + max(0.0, float(r.get("debut_s") or 0))))
    if repliques and narration:
        return {"success": False, "error": "une voix continue ou des répliques placées, pas les deux"}

    srt = str(payload["srt"]) if payload.get("srt") else None
    avertissements: list[str] = []
    if payload.get("sous_titres") and not srt:
        srt = os.path.splitext(sortie)[0] + ".srt"
        segments, ecartes = sous_titres_du_montage(
            repliques or ([(narration, 0.0)] if narration else []),
            [(str(p), d, duree, lu) for p, d, (lu, duree) in zip(plans, departs, gardes) if _a_du_son(str(p))]
            if son_des_plans else [],
            str(payload.get("langue") or "fr"))
        if not ecrire_srt(segments, srt):
            return {"success": False, "error": "aucune parole nette à sous-titrer (audio illisible, ou Whisper absent)"
                    + (" ; entendu : " + ", ".join(ecartes[:4]) if ecartes else "")}
        if ecartes:
            avertissements.append("sons de plans laissés sans sous-titre (pas une parole nette) : " + ", ".join(list(dict.fromkeys(ecartes))[:6]))
    volumes = {k: min(1.0, max(0.0, float(payload[k]))) for k in ("volume_ambiance", "volume_plans_sous_voix")
               if payload.get(k) is not None}

    placee = None
    if repliques:
        placee = tempfile.NamedTemporaryFile(prefix="hermes_repliques_", suffix=".wav", delete=False).name
        piste = placer_repliques(repliques, totale, placee)
        if not piste.reussi:
            os.unlink(placee)
            return {"success": False, "error": piste.erreur}
        narration = placee
        avertissements += piste.avertissements

    try:
        m = assembler(
            [str(p) for p in plans], sortie, narration=narration,
            srt=srt, son_des_plans=son_des_plans, **volumes,
            ambiance=(str(payload["ambiance"]) if payload.get("ambiance") else None),
            fps=float(payload.get("fps") or 24.0),
            echelle=echelle, normaliser=bool(payload.get("normaliser", True)), coupes=coupes, fondus=fondus,
            # Un bruitage hors des générations n'est pas lu : il arrive au montage comme absent, et l'avertissement le dit.
            bruitages=[(_dans_les_generations(str(b.get("chemin") or "")) or f"(hors des générations) {b.get('chemin')}",
                        float(b.get("debut_s") or 0), float(b.get("volume") if b.get("volume") is not None else 1.0))
                       for b in (payload.get("bruitages") or []) if isinstance(b, dict)])
    finally:
        if placee:
            os.unlink(placee)
    m.avertissements += avertissements

    # Porte 4 (montage-video §0 bis) : dit, ne bloque pas ; un montage d'essai reste possible.
    from backend.studio.controle import sans_verdict_ok
    non_relus = sans_verdict_ok([str(p) for p in plans])
    if non_relus:
        m.avertissements.append(f"{len(non_relus)} plan(s) sans verdict OK à la planche de contrôle : "
                                + ", ".join(os.path.basename(v) for v in non_relus[:6]))
    return {"success": m.reussi, "chemin": m.chemin, "duree_s": m.duree_s,
            "duree_attendue_s": m.duree_attendue_s, "plans": m.plans,
            "sous_titres": m.sous_titres, "ambiance": m.ambiance,
            "echelle": list(m.echelle) if m.echelle else None,
            "ecart_voix_s": m.ecart_voix_s, "lufs": m.lufs, "crete_dbtp": m.crete_dbtp,
            "avertissements": m.avertissements, "error": m.erreur}


@router.post("/sounds/find")
def bruitage_trouver(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Le son d'une action (montage-video §5) : banque locale, puis Openverse CC0, puis earshot, classés à l'écoute."""
    from backend.studio import bruitage

    try:
        return {"success": True, **bruitage.trouver(str(payload.get("description") or ""),
                                                    categorie=str(payload.get("categorie") or "divers"),
                                                    en_ligne=bool(payload.get("en_ligne", True)),
                                                    fabriquer_si_rien=bool(payload.get("fabriquer", True)),
                                                    toujours_en_ligne=bool(payload.get("toujours_en_ligne")))}
    except (bruitage.BruitageImpossible, OSError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:  # une panne d'Openverse ne doit pas faire tomber la route
        return {"success": False, "error": f"{type(e).__name__}: {e}"[:300]}


@router.get("/control")
def controle_planche(chemin: str) -> dict[str, Any]:
    """La planche de contrôle d'un rendu (douze images numérotées), les questions de la porte 3 et son verdict."""
    from backend.studio import controle

    video = _dans_les_generations(chemin)
    if not video or _GENRES.get(os.path.splitext(video)[1].lower()) != "video":
        return {"success": False, "error": "vidéo introuvable sous les générations"}
    try:
        return {"success": True, **controle.planche(video)}
    except controle.ControleImpossible as e:
        return {"success": False, "error": str(e)}


@router.post("/control")
def controle_verdict(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import controle

    video = _dans_les_generations(str(payload.get("chemin") or ""))
    if not video:
        return {"success": False, "error": "vidéo introuvable sous les générations"}
    try:
        return {"success": True, **controle.ecrire(video, str(payload.get("verdict") or ""),
                                                   str(payload.get("note") or ""), str(payload.get("intention") or ""))}
    except controle.ControleImpossible as e:
        return {"success": False, "error": str(e)}


@router.get("/calibration")
def calibration() -> dict[str, Any]:
    """Ce que le decodeur a reellement mesure sur cette machine (HOS-210).

    L'ecran s'en sert pour dire, avant le clic, si le reglage du plan
    visee a ete **eprouve** ou s'il repose encore sur les paliers ecrits
    dans le code — lesquels se sont deja reveles faux deux fois.
    """
    from backend.studio.calibration import lire_table

    table = lire_table()
    return {
        "mesures": table,
        "compte": len(table),
        # Les paliers de repli, pour que l'ecran puisse dire d'ou vient la
        # valeur qu'il affiche.
        "paliers": [{"volume_max": p, "tuile": t}
                    for p, t in _paliers()],
    }


def _paliers() -> list[tuple[float, int]]:
    from backend.studio.gabarits import PALIERS_TUILE
    return PALIERS_TUILE


@router.post("/calibration")
def calibrer_decodeur(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Mesurer la plus grande tuile qui decode ce plan d'un seul bloc.

    Decode un latent **vide** aux dimensions visees : la memoire du
    decodeur ne depend que des dimensions, jamais du contenu, donc l'essai
    predit exactement ce qui se passera au vrai rendu, sans charger un
    seul modele de diffusion. La recherche part du palier ecrit dans le
    code, puis monte tant que ca passe et descend au premier debordement
    — un a trois essais dans le cas courant.

    Passe par l'arbitrage de la carte comme un rendu : un essai a blanc
    occupe la VRAM tout autant, et le laisser partir pendant qu'une
    mission tient la carte fausserait sa propre mesure.
    """
    from backend.studio.calibration import calibrer, connue

    largeur = int(payload.get("largeur") or 0)
    hauteur = int(payload.get("hauteur") or 0)
    images = int(payload.get("images") or 0)
    moteur = str(payload.get("moteur") or "ltx")
    if moteur not in ("ltx", "h3"):
        return {"success": False, "error": f"moteur inconnu : {moteur}"}
    if not (largeur and hauteur and images):
        return {"success": False,
                "error": "il faut `largeur`, `hauteur` et `images`"}

    if not payload.get("refaire"):
        deja = connue(largeur, hauteur, images, moteur)
        if deja:
            return {"success": True, "tuile": deja, "deja_mesure": True}

    with carte_reservee(BESOIN_DEFAUT, rendre=_comfy().liberer) as occ:
        if not occ.obtenu:
            return {"success": False, "raison": "carte_occupee",
                    "error": occ.detail}
        resultat = calibrer(largeur, hauteur, images, moteur=moteur)

    if not resultat.get("tuile"):
        # Ne jamais dire « aucune tuile ne passe » quand la recherche s'est
        # arretee sur une non-mesure : c'est cette confusion entre « la
        # carte ne peut pas » et « je n'ai pas su lire » qui a produit trois
        # faux resultats pendant la campagne HOS-207.
        raison = resultat.get("raison")
        explications = {
            "aucune_tuile": "aucune tuile ne decode ce plan d'un seul bloc",
            "delai": "l'essai n'a pas abouti dans le temps imparti — un "
                     "decodage qui deborde rampe sur la memoire partagee "
                     "au lieu d'echouer. La mesure est inconnue, pas "
                     "negative, et la carte peut rester occupee : un tel "
                     "decodage ne repond pas a la demande d'arret",
        }
        return {"success": False, "raison": raison,
                "error": explications.get(
                    raison, f"la mesure n'a pas abouti ({raison})"),
                "tentatives": resultat.get("tentatives", [])}
    return {"success": True, **resultat}


@router.get("/vram")
def vram() -> dict[str, Any]:
    """Ce que le processus de rendu détient vraiment sur la carte.

    Pas ce que PyTorch déclare : sous ROCm, `memory_allocated()` a annoncé
    20,16 Gio sur une carte de 15,98 pendant un débordement, sans erreur.
    Le compteur du processus est la seule mesure qui distingue « tient sur
    la carte » de « complète en RAM ».
    """
    pid = pid_du_serveur()
    if not pid:
        return {"mesure": False, "raison": "ComfyUI n'écoute pas sur 8188"}

    octets = pic_gpu_du_processus(pid)
    if octets is None:
        # Non mesuré n'est pas zéro : l'écran doit écrire « non mesuré »
        # et non « 0 Gio », qui se lirait comme « rien ne tourne ».
        return {"mesure": False, "pid": pid,
                "raison": "compteur GPU indisponible"}
    return {"mesure": True, "pid": pid, "octets": octets}


@router.post("/enrich")
def enrichir_consigne(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Proposer une consigne détaillée pour la phrase de l'opérateur (2026-11-14).

    Rien n'est soumis : l'écran montre la proposition à côté de la phrase,
    et l'opérateur choisit. `images` nomme des fichiers du dossier d'entrée
    de ComfyUI (ceux que `LoadImage` lira), jamais un chemin libre.
    """
    from backend.studio.consigne import enrichir

    phrase = str(payload.get("phrase") or "").strip()
    if not phrase:
        return {"success": False, "error": "il faut une phrase"}
    racine = emplacements.entree_comfy()
    chemins = []
    for nom in payload.get("images") or []:
        nom = str(nom or "")
        if os.path.isabs(nom) and _dans_les_generations(nom):
            chemins.append(_dans_les_generations(nom))
            continue
        if not racine or not nom or os.path.basename(nom) != nom or nom.startswith("."):
            return {"success": False, "error": f"image refusée : {nom!r}"}
        chemins.append(os.path.join(racine, nom))
    p = enrichir(phrase, sortie=str(payload.get("sortie") or "video"),
                 secondes=float(payload.get("secondes") or 5.0), images=chemins,
                 gabarit=str(payload.get("gabarit") or ""), rapport=str(payload.get("rapport") or ""),
                 premiere=bool(payload.get("premiere")), suite_s=float(payload.get("suite_s") or 0.0),
                 camera=bool(payload.get("camera")), derniere=bool(payload.get("derniere")), pose=bool(payload.get("pose")))
    return {"success": p.reussie, "consigne": p.consigne, "modele": p.modele, "error": p.erreur}


@router.post("/decortiquer")
def decortiquer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Décortiquer une vidéo de référence plan par plan (2026-12-20) ; l'analyse tourne en fond et se lit par GET."""
    from backend.studio import decortiqueur

    try:
        fin = payload.get("fin")
        if payload.get("url"):
            return decortiqueur.lancer_depuis_lien(str(payload.get("projet") or ""), str(payload["url"]),
                                                   vision=bool(payload.get("vision", True)), personnages=str(payload.get("personnages") or ""))
        return decortiqueur.lancer(str(payload.get("projet") or ""), str(payload.get("chemin") or ""),
                                   float(payload.get("debut") or 0), float(fin) if fin not in (None, "") else None,
                                   bool(payload.get("vision", True)), str(payload.get("personnages") or ""))
    except decortiqueur.DecortiqueurRefuse as e:
        return {"success": False, "error": str(e)}


@router.get("/decortiquer")
def analyses_decortiquees(projet: str = "") -> dict[str, Any]:
    from backend.studio import decortiqueur

    return {"analyses": decortiqueur.lister(projet) if projet else []}


@router.post("/check")
def controler_consigne(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Les écarts d'une consigne à la méthode H3. Rien n'est corrigé ni bloqué : l'écran les montre."""
    from backend.studio.consigne import controler

    return {"constats": controler(str(payload.get("consigne") or ""), str(payload.get("gabarit") or ""),
                                  int(payload.get("references") or 0))}


_GENRES = {".mp4": "video", ".webm": "video", ".mov": "video", ".png": "image", ".jpg": "image",
           ".jpeg": "image", ".webp": "image", ".wav": "audio", ".mp3": "audio", ".flac": "audio"}


def _dans_les_generations(relatif: str) -> str:
    """Le chemin absolu d'un fichier sous les générations, ou `""` s'il en sort."""
    racine = os.path.realpath(emplacements.generations())
    chemin = os.path.realpath(os.path.join(racine, relatif))
    return chemin if chemin.startswith(racine + os.sep) and os.path.isfile(chemin) else ""


#: Les dossiers racine qu'on peut parcourir en entier ; les Archives n'apparaissent que demandées.
_DOSSIERS_OUVRABLES = (*emplacements.VISIBLES, "Archives")

#: Dossiers de travail des étapes et vignettes : rien à y montrer.
_DOSSIERS_TUS = {"latents", "conditionnement", ".vignettes", ".travail"}


@router.get("/outputs")
def rushes(limite: int = 40, genre: str = "", cherche: str = "", projet: str = "", dossier: str = "") -> dict[str, Any]:
    """Les derniers fichiers rendus, narrés ou montés, du plus récent au plus ancien (2026-11-14).

    Lus sur le disque et non dans l'historique de ComfyUI : l'historique
    s'efface au redémarrage, et la narration et le montage n'y passent pas.

    Chaque rendu du Studio porte sa `recette` (workflow, consigne, réglages, latent) depuis le 2026-12-11.
    """
    from backend.studio import rendus

    racine = emplacements.generations()
    if not os.path.isdir(racine):
        # Le dossier que Hermes OS crée au premier rendu n'est pas une panne ; un dossier choisi à la main qui manque en est une.
        return {"racine": racine, "fichiers": [], **({"error": "dossier des générations introuvable"} if emplacements.choisi() else {})}
    from backend.studio.projets import projet_de

    trouves = []
    mots = cherche.lower().split()
    # 2026-12-12 : la racine est le dossier YouTube entier ; seuls les dossiers du Studio s'y lisent. `projet` : un nom
    # de projet, ou `-` pour les rendus sans projet.
    # 2026-12-13 : `dossier` ouvre un dossier racine entier (Essais, Archives…). Sans lui, seuls les 60 derniers rendus
    # du Studio s'offraient au choix d'un plan, sur près d'un millier : un essai d'un mois ne se retrouvait plus.
    if dossier:
        departs = [emplacements.sous(os.path.basename(dossier))] if os.path.basename(dossier) in _DOSSIERS_OUVRABLES else []
    elif projet == "-":
        departs = [emplacements.sous(emplacements.SANS_PROJET)]
    elif projet:
        departs = [emplacements.sous(emplacements.PROJETS, os.path.basename(projet))]
    else:
        departs = [emplacements.sous(d) for d in emplacements.VISIBLES]
    for dossier, sous, fichiers in (x for depart in departs for x in os.walk(depart)):
        sous[:] = [d for d in sous if d not in _DOSSIERS_TUS and not d.startswith(".")]
        presents = set(fichiers)
        for nom in fichiers:
            base, ext = os.path.splitext(nom)
            g = _GENRES.get(ext.lower())
            if not g or (genre and g != genre):
                continue
            # Une vidéo sonore laisse à côté d'elle sa jumelle muette et sa première image : un seul rendu, trois lignes.
            if f"{base}-audio.mp4" in presents:
                continue
            chemin = os.path.join(dossier, nom)
            relatif = os.path.relpath(chemin, racine)
            if mots and not all(m in relatif.lower() for m in mots):
                continue
            try:
                st = os.stat(chemin)
            except OSError:
                continue
            trouves.append({"chemin": relatif, "absolu": chemin, "genre": g, "projet": projet_de(relatif),
                            "octets": st.st_size, "modifie": st.st_mtime})
    trouves.sort(key=lambda f: f["modifie"], reverse=True)
    total = len(trouves)
    trouves = trouves[:max(1, min(int(limite), 2000))]
    from backend.studio import tableau

    recettes, noms = rendus.par_fichier(), tableau.noms()
    for f in trouves:
        r = recettes.get(os.path.realpath(f["absolu"]))
        nom = noms.get(os.path.realpath(f["absolu"])) or noms.get(str((r or {}).get("identifiant") or ""))
        if nom:
            f["plan"] = nom
        if r:
            f["recette"] = {k: r.get(k) for k in ("identifiant", "workflow", "consigne", "parametres", "jeton", "duree_s")}
    return {"racine": racine, "fichiers": trouves, "total": total}


@router.get("/projects")
def projets_lister() -> dict[str, Any]:
    from backend.studio import projets
    return {"projets": projets.lister(), "types": list(emplacements.SOUS_DOSSIERS)}


@router.post("/projects")
def projets_creer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import projets
    try:
        return {"success": True, "nom": projets.creer(payload.get("nom"))}
    except (projets.ProjetInvalide, OSError) as e:
        return {"success": False, "error": str(e)}


@router.post("/projects/rename")
def projets_renommer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import projets
    try:
        return {"success": True, "nom": projets.renommer(payload.get("ancien"), payload.get("nouveau"))}
    except (projets.ProjetInvalide, OSError) as e:
        return {"success": False, "error": str(e)}


@router.post("/outputs/move")
def rush_deplacer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Ranger un rush dans un autre projet ou sous-dossier ; sa jumelle muette, sa vignette et sa recette suivent."""
    from backend.studio import projets
    try:
        return {"success": True, "chemins": projets.deplacer(str(payload.get("chemin") or ""), payload.get("projet") or "",
                                                            payload.get("type") or "")}
    except (projets.ProjetInvalide, OSError) as e:
        return {"success": False, "error": str(e)}


@router.get("/inputs")
def entrees(limite: int = 60, genre: str = "image", cherche: str = "") -> dict[str, Any]:
    """Les fichiers déjà dans le dossier d'entrée de ComfyUI : fiches, décors et voix des scènes précédentes."""
    racine = DOSSIER_ENTREE_COMFY
    if not racine or not os.path.isdir(racine):
        return {"fichiers": [], "error": "le dossier d'entrée de ComfyUI n'est pas connu"}
    mots = cherche.lower().split()
    trouves = []
    with os.scandir(racine) as contenu:
        for e in contenu:
            if (e.is_file() and _GENRES.get(os.path.splitext(e.name)[1].lower()) == genre
                    and all(m in e.name.lower() for m in mots)):
                trouves.append({"nom": e.name, "genre": genre, "modifie": e.stat().st_mtime})
    trouves.sort(key=lambda f: f["modifie"], reverse=True)
    return {"fichiers": trouves[:max(1, min(int(limite), 200))]}


def _media(chemin: str, entree: str) -> str:
    """Le fichier demandé à l'écran, des générations ou de l'entrée de ComfyUI ; 404 partout ailleurs."""
    from fastapi import HTTPException

    if entree and os.path.isabs(entree):  # « C:\\… » arrivait ici comme un nom de fichier : aucune image ne s'affichait
        chemin, entree = entree, ""
    if entree:
        racine = os.path.realpath(DOSSIER_ENTREE_COMFY) if DOSSIER_ENTREE_COMFY else ""
        absolu = os.path.realpath(os.path.join(racine, os.path.basename(entree))) if racine else ""
        # Un lien du dossier d'entrée ne sert que s'il mène à un rendu ; ailleurs, il ouvrirait tout le disque.
        if absolu and os.path.dirname(absolu) != racine:
            absolu = _dans_les_generations(absolu) or ""
        absolu = absolu if absolu and os.path.isfile(absolu) else ""
    else:
        absolu = _dans_les_generations(chemin)
    if not absolu or os.path.splitext(absolu)[1].lower() not in _GENRES:
        raise HTTPException(status_code=404, detail="fichier introuvable")
    return absolu


@router.get("/thumb")
def vignette(chemin: str = "", entree: str = ""):
    """Une vignette de 360 px : les images clés pèsent 5 à 10 Mo, illisibles par dizaines sur un téléphone."""
    import subprocess

    from fastapi import HTTPException
    from fastapi.responses import FileResponse

    from backend.studio import vignettes

    source = _media(chemin, entree)
    if _GENRES[os.path.splitext(source)[1].lower()] == "audio":
        raise HTTPException(status_code=404, detail="pas de vignette pour un son")
    try:
        cible = vignettes.fabriquer(source)
    except (OSError, subprocess.SubprocessError, vignettes.VignetteImpossible) as e:
        raise HTTPException(status_code=503 if "ffmpeg introuvable" in str(e) else 404, detail="vignette impossible") from e
    return FileResponse(cible, headers={"Cache-Control": "private, max-age=604800"})


#: Ce que l'écran garde côté serveur : préparer un plan au téléphone et le retrouver sur l'ordinateur.
#: `notifications` : {"quand": "chaque" | "fin" | "echec" | "jamais"}, lu par `rendus.prevenir`.
_CARNETS = {"prereglages": dict, "sequence": list, "notifications": dict}
CARNET_MAX_OCTETS = 2 * 1024 * 1024


@router.get("/store/{nom}")
def lire_carnet(nom: str) -> dict[str, Any]:
    import json

    from fastapi import HTTPException

    if nom not in _CARNETS:
        raise HTTPException(status_code=404, detail="carnet inconnu")
    try:
        with open(emplacements.travail("nuit", f"{nom}.json"), encoding="utf-8") as f:
            valeur = json.load(f)
    except FileNotFoundError:
        valeur = None
    except (OSError, json.JSONDecodeError) as e:
        raise HTTPException(status_code=500, detail=f"carnet illisible : {str(e)[:120]}") from e
    return {"valeur": valeur if isinstance(valeur, _CARNETS[nom]) else _CARNETS[nom]()}


@router.put("/store/{nom}")
def ecrire_carnet(nom: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    import json

    from fastapi import HTTPException

    if nom not in _CARNETS:
        raise HTTPException(status_code=404, detail="carnet inconnu")
    valeur = payload.get("valeur")
    if not isinstance(valeur, _CARNETS[nom]):
        return {"success": False, "error": "forme refusée"}
    texte = json.dumps(valeur, ensure_ascii=False, indent=1)
    if len(texte.encode()) > CARNET_MAX_OCTETS:
        return {"success": False, "error": "trop volumineux (2 Mo au plus)"}
    cible = emplacements.travail("nuit", f"{nom}.json")
    os.makedirs(os.path.dirname(cible), exist_ok=True)
    provisoire = f"{cible}.{threading.get_ident()}.part"
    with open(provisoire, "w", encoding="utf-8") as f:
        f.write(texte)
    os.replace(provisoire, cible)
    return {"success": True}


#: Au-delà, le lecteur de l'écran reçoit une copie de lecture (2026-12-12). Un plan agrandi fait 2176×3840 à 51 Mb/s :
#: décodé en logiciel, il demande 3,9 s par 5,2 s de vidéo sur un fil, et l'avant/après en lit deux à la fois, pour
#: un cadre de 460 px de haut. Les plans lisibles tels quels (brouillons, 544×960 à 8 Mb/s) sont servis sans copie.
APERCU_HAUTEUR_MAX = 1920
APERCU_DEBIT_MAX = 16_000_000


def _a_besoin_d_apercu(source: str) -> bool:
    import json
    import subprocess

    from backend.studio.relecteur import ffmpeg

    ff = ffmpeg()
    probe = os.path.join(os.path.dirname(ff), "ffprobe") if ff else "ffprobe"
    try:
        sortie = subprocess.run([probe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                 "stream=width,height:format=bit_rate", "-of", "json", source],
                                capture_output=True, text=True, timeout=20, encoding="utf-8", errors="replace").stdout
        info = json.loads(sortie or "{}")
        flux = (info.get("streams") or [{}])[0]
        debit = int((info.get("format") or {}).get("bit_rate") or 0)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return max(int(flux.get("width") or 0), int(flux.get("height") or 0)) > APERCU_HAUTEUR_MAX or debit > APERCU_DEBIT_MAX


@router.get("/preview")
def apercu_video(chemin: str = "", entree: str = ""):
    """La copie de lecture d'une vidéo pour l'écran ; l'original reste ce que servent Télécharger et Telegram."""
    import hashlib
    import subprocess

    from fastapi import HTTPException
    from fastapi.responses import FileResponse

    from backend.studio.relecteur import ffmpeg

    source = _media(chemin, entree)
    if _GENRES[os.path.splitext(source)[1].lower()] != "video" or not _a_besoin_d_apercu(source):
        return FileResponse(source)
    marque = hashlib.sha1(f"{source}:{os.path.getmtime(source)}".encode()).hexdigest()
    cible = emplacements.travail("apercus", f"{marque}.mp4")
    if not os.path.isfile(cible):
        ff = ffmpeg()
        if not ff:
            return FileResponse(source)
        os.makedirs(os.path.dirname(cible), exist_ok=True)
        provisoire = f"{cible}.{threading.get_ident()}.mp4"
        boite = f"{APERCU_HAUTEUR_MAX}:{APERCU_HAUTEUR_MAX}"
        subprocess.run([ff, "-v", "error", "-i", source, "-map", "0:v:0", "-map", "0:a?",
                        "-vf", f"scale={boite}:force_original_aspect_ratio=decrease:force_divisible_by=2",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-y", provisoire],
                       capture_output=True, timeout=600)
        if not os.path.isfile(provisoire) or not os.path.getsize(provisoire):
            raise HTTPException(status_code=500, detail="copie de lecture impossible")
        os.replace(provisoire, cible)
    return FileResponse(cible, media_type="video/mp4", headers={"Cache-Control": "private, max-age=604800"})


@router.post("/continuation/stitch")
def recoller_une_continuation(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Recoller une suite (agrandie ou non) derrière son clip source, depuis les rushes : la voie de qualité quand le
    clip est agrandi, la suite passant d'abord par ReCaVSR. Le fichier recollé rejoint le dossier de la suite."""
    from backend.studio import continuation

    source = _media(str(payload.get("source") or ""), "")
    suite = _media(str(payload.get("suite") or ""), "")
    if _GENRES[os.path.splitext(source)[1].lower()] != "video" or _GENRES[os.path.splitext(suite)[1].lower()] != "video":
        return {"success": False, "error": "deux vidéos attendues"}
    try:
        recouvrement = int(payload.get("recouvrement") or 22)
        r = continuation.recoller(source, suite, continuation.nom_de_sortie(suite, payload.get("taille") == "suite"), recouvrement=recouvrement,
                                  debut_s=float(payload.get("debut_s") or 0), fin_s=float(payload.get("fin_s") or 0),
                                  seulement_nouveau=bool(payload.get("seulement_nouveau")),
                                  a_la_taille_de_la_suite=payload.get("taille") == "suite")
    except (ValueError, RuntimeError, OSError) as e:
        return {"success": False, "error": str(e)[:300]}
    return {"success": True, **r}


@router.get("/progress")
def progression_rendu() -> dict[str, Any]:
    """Nœud et pas du rendu que ComfyUI exécute ; vide tant que rien n'a tourné depuis le démarrage du backend."""
    from backend.studio import progression

    return progression.etat()


@router.post("/open")
def ouvrir_dans_le_lecteur(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Ouvrir un rendu dans le lecteur par défaut du bureau (omaview sous Omarchy), sur la machine du backend.

    Demande de l'opérateur, 2026-12-12 : le lecteur du navigateur saccade là où celui d'Omarchy lit parfaitement.
    `uwsm-app` lance le lecteur dans sa propre unité : un redémarrage du backend ne le ferme pas."""
    import shutil
    import subprocess

    chemin = str(payload.get("chemin") or "")
    source = _media(chemin, "")
    if os.name == "nt":
        from backend.core import bureau_windows

        try:
            bureau_windows.ouvrir_fichier(source)
        except OSError as exc:
            return {"ouvert": False, "raison": str(exc)}
        return {"ouvert": True}
    if not os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
        return {"ouvert": False, "raison": "aucun bureau graphique pour le backend"}
    ouvreur = shutil.which("xdg-open")
    if not ouvreur:
        return {"ouvert": False, "raison": "xdg-open introuvable"}
    lanceur = shutil.which("uwsm-app")
    commande = [lanceur, "--", ouvreur, source] if lanceur else [ouvreur, source]
    subprocess.Popen(commande, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return {"ouvert": True}


@router.get("/file")
def fichier_rendu(chemin: str = "", entree: str = ""):
    """Servir un rendu à l'écran, ou un fichier de l'entrée de ComfyUI ; jamais un fichier d'ailleurs."""
    from fastapi.responses import FileResponse

    return FileResponse(_media(chemin, entree))


@router.post("/telegram")
def envoyer_sur_telegram(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Un rendu des générations part chez l'opérateur, en fichier natif, par le bot du briefing (2026-12-11)."""
    from pathlib import Path

    from backend.services import telegram

    absolu = _media(str(payload.get("chemin") or ""), "")
    return telegram.envoyer_fichier(Path(absolu), os.path.basename(absolu))


#: Une photo de téléphone tient sous 20 Mo ; au-delà, ce n'est pas une image de départ.
TELEVERSEMENT_MAX_OCTETS = 25 * 1024 * 1024
#: Une voix guide ou un clip à prolonger pèse davantage.
TELEVERSEMENT_MEDIA_MAX_OCTETS = 300 * 1024 * 1024
_IMAGES_ACCEPTEES = {".png", ".jpg", ".jpeg", ".webp"}
_MEDIAS_ACCEPTES = {".wav", ".mp3", ".flac", ".mp4", ".webm", ".mov"}


@router.post("/upload")
async def televerser_image(fichier: UploadFile = File(...)) -> dict[str, Any]:
    """Déposer une image, une voix ou un clip là où ComfyUI les lira (2026-11-14, voix et clips le 2026-12-11).

    Par le backend et non par ComfyUI : l'opérateur prépare sa nuit depuis
    son téléphone, ComfyUI arrêté, et ne le démarre qu'au rendu.
    """
    import re
    import time as _time

    racine = DOSSIER_ENTREE_COMFY
    if not racine:
        return {"success": False, "error": "le dossier d'entrée de ComfyUI n'est pas connu"}
    base, ext = os.path.splitext(os.path.basename(fichier.filename or "image.png"))
    if ext.lower() not in _IMAGES_ACCEPTEES | _MEDIAS_ACCEPTES:
        return {"success": False, "error": f"format refusé : {ext or 'aucun'} (png, jpg, webp, wav, mp3, flac, mp4, webm, mov)"}
    limite, quoi = ((TELEVERSEMENT_MAX_OCTETS, "image") if ext.lower() in _IMAGES_ACCEPTEES
                    else (TELEVERSEMENT_MEDIA_MAX_OCTETS, "fichier"))
    contenu = await fichier.read(limite + 1)
    if len(contenu) > limite:
        return {"success": False, "error": f"{quoi} trop lourd(e) ({limite // 1024 // 1024} Mo au plus)"}
    nom = f"{re.sub(r'[^A-Za-z0-9_-]+', '_', base).strip('_')[:48] or 'image'}_{int(_time.time())}{ext.lower()}"
    os.makedirs(racine, exist_ok=True)
    with open(os.path.join(racine, nom), "wb") as f:
        f.write(contenu)
    return {"success": True, "nom": nom, "octets": len(contenu)}


from backend.studio.routes_canevas import router as _canevas  # noqa: E402 — après les routes ci-dessus, qu'il appelle

router.include_router(_canevas)

from backend.studio.routes_assistant import router as _assistant  # noqa: E402 — même raison

router.include_router(_assistant)
