"""Réécrire la phrase de l'opérateur en consigne de rendu, avant de la soumettre (2026-11-14).

## Pourquoi

LTX 2.5 et MiniMax H3 rendent mieux une consigne longue et concrète (sujet,
action dans l'ordre, caméra, lumière, son) qu'une phrase courte : leurs
encodeurs sont des modèles de langue, et ce qu'ils ne lisent pas, ils
l'inventent. L'opérateur écrit « un phare dans la brume » ; le rendu a
besoin de cinq phrases.

## Ce que ce module ne fait pas

Il ne soumet rien et ne remplace rien en silence : il rend une proposition,
que l'écran montre à côté de la phrase d'origine. C'est l'opérateur qui
choisit laquelle part au rendu.

## Quel modèle

`REECRIVAIN`, ou celui du rôle `vision` s'il manque : il voit l'image de départ ou
les références quand il y en a, et décrit donc la scène qui sera vraiment
animée, pas une scène imaginée à côté.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from backend.runtime import question_locale

#: Le guide de chaque moteur. Écrit en anglais : c'est la langue dans laquelle
#: les deux encodeurs ont le plus lu, et le guide de LTX le demande.
_GUIDE_VIDEO = (
    "You write prompts for a text-to-video model that also generates the soundtrack. "
    "Rewrite the user's idea as ONE paragraph of 4 to 7 sentences, in English, present tense:\n"
    "1. the main subject and its look, concretely;\n"
    "2. the action, in chronological order, over about {secondes} seconds;\n"
    "3. the camera: shot size, angle and one movement at most;\n"
    "4. lighting, colour and atmosphere;\n"
    "5. the sound: ambience, effects, and any spoken line in quotes.\n"
    "Keep every element the user asked for, add nothing that contradicts it, no text on screen, "
    "no lists, no title, no comment. Answer with the paragraph only."
)
_GUIDE_IMAGE = (
    "You write prompts for a text-to-image model. Rewrite the user's idea as ONE paragraph of "
    "3 to 5 sentences, in English: subject and look, composition and framing, lighting, colour "
    "and mood, medium or photographic style. Keep every element the user asked for, add nothing "
    "that contradicts it, no text in the image, no lists, no comment. "
    "Answer with the paragraph only."
)


@dataclass
class Proposition:
    consigne: str = ""
    modele: str = ""
    erreur: str = ""

    @property
    def reussie(self) -> bool:
        return bool(self.consigne) and not self.erreur


#: La consigne système des guides de MiniMax, reprise du réécrivain « Gemma 4 Prompt Extend » (Wuli Art) : H3 attend
#: six sections fixes, pas un paragraphe. Rien n'y est ajouté.
_GUIDES = Path(__file__).resolve().parent / "guides"
_GUIDE_H3 = _GUIDES / "h3_ref2va.txt"
#: 2026-12-13 (demande de l'opérateur) : la check-list de la méthode H3 (skill minimax-h3) est donnée au réécrivain avant
#: qu'il écrive. Jusque-là, `controler` ne la relevait qu'après : Bonzai écrivait « eyes », des négations, « slowly ».
_METHODE = _GUIDES / "methode_hermes.txt"
#: Une image clé H3 Image et une image Krea 2 recevaient un paragraphe générique, sans planches citées ni trois blocs.
_GUIDE_PAR_GABARIT = {"h3_image_cle": "h3_image_cle.txt", "krea2_image": "krea2.txt", "krea2_retouche": "krea2.txt",
                      "krea2_passe": "krea2.txt"}


def _est_h3(gabarit: str) -> bool:
    return gabarit == "h3_brouillon"


def guide(sortie: str, secondes: float = 5.0, gabarit: str = "") -> str:
    if _est_h3(gabarit):
        return _GUIDE_H3.read_text(encoding="utf-8") + _METHODE.read_text(encoding="utf-8")
    if gabarit == "ltx_video":
        return (_GUIDES / "ltx.txt").read_text(encoding="utf-8").format(secondes=round(secondes))
    if gabarit in _GUIDE_PAR_GABARIT:
        texte = (_GUIDES / _GUIDE_PAR_GABARIT[gabarit]).read_text(encoding="utf-8")
        return texte + _METHODE.read_text(encoding="utf-8") if gabarit == "h3_image_cle" else texte
    return _GUIDE_IMAGE if sortie == "image" else _GUIDE_VIDEO.format(secondes=round(secondes))


def _demander(*args: Any, **options: Any) -> str:
    """La question part d'un bouton ou du chat du Studio : Jarvis silencieux lui rend la carte."""
    from backend.runtime.execution_lease import pour_l_operateur

    with pour_l_operateur():
        return question_locale.demander(*args, **options)


#: Le réécrivain choisi par l'opérateur le 2026-12-17, à la place du rôle `vision` : sur sept phrases du Studio, Bonzai
#: mettait un gros plan souriant dans une bataille et laissait « Patrocle » en français.
#: 2026-12-30 : Heretic quitte le disque, Swift-Heretic léger le remplace (même famille, 5 Gio de RAM au lieu de 14).
REECRIVAIN = "swift-heretic-35b-262k"


def _modele() -> tuple[str, Optional[int]]:
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile
    from backend.studio.relecteur import modele_du_role

    try:
        return REECRIVAIN, resolve_profile(REECRIVAIN, None).context
    except LlamaCppCatalogError:
        pass  # absent du disque : le rôle `vision` reprend
    return modele_du_role()


def _nettoyer(texte: str) -> str:
    """Le modèle ajoute parfois des guillemets ou un titre malgré la consigne."""
    lignes = [l.strip() for l in texte.strip().splitlines() if l.strip()]
    lignes = [l for l in lignes if not l.lower().startswith(("prompt:", "here is", "voici"))]
    return " ".join(lignes).strip().strip('"“”').strip()


def _nom_de(noms: Optional[list[str]], i: int) -> str:
    """Le nom du fichier dit souvent ce qu'il montre (`furie_decor_trone.png`) : essais du 2026-12-13, sans lui une
    référence de décor restait jamais citée."""
    return f" (file {noms[i - 1]})" if noms and i <= len(noms) else ""


def _contexte_h3(phrase: str, secondes: float, rapport: str, n_images: int, premiere: bool, *,
                 suite_s: float = 0.0, camera: bool = False, derniere: bool = False,
                 noms: Optional[list[str]] = None) -> str:
    """Ce que le guide de H3 exige de recevoir : durée, rapport d'image et rôle de chaque référence.

    La suite d'un clip (« Prolonger ce plan ») et la dernière image passent par des guides du latent, pas par des
    références numérotées : le réécrivain les apprend ici sans pouvoir les citer. La prévisualisation Blender, elle, est
    bien `<Video 1>` (2026-12-11 : elle n'agit qu'avec ce rôle, mouvement de caméra et rythme)."""
    lignes = [f"Effective duration: {secondes:.2f} seconds", f"Aspect ratio: {rapport or '9:16'}"]
    for i in range(1, n_images + 1):
        role = ("exact first frame of the video, and reference" if premiere and i == 1 else "reference image")
        lignes.append(f"<Picture {i}>: {role}{_nom_de(noms, i)}")
    if camera:
        lignes.append("<Video 1>: grey previsualization of the shot; follow its camera movement, framing, subject "
                      "placement and rhythm; ignore its grey materials and mannequins")
    if suite_s:
        lignes.append(f"Video continuation: the first {suite_s:.3f} seconds repeat the last frames of the previous "
                      "shot (same subjects, place, light and camera); describe them as continuing exactly, then start "
                      f"the new action at 00:{suite_s:06.3f}. This source is supplied outside the numbered references: "
                      "cite no <Video N> for it. Use the [video continuation] prefix.")
    if derniere:
        lignes.append("Last frame: the video ends exactly on the last attached image, supplied outside the numbered "
                      "references; describe the action so that it reaches that state at the end, without citing it.")
    return "\n".join(lignes) + f"\n\nUser request:\n{phrase}"


def _contexte_image_cle(phrase: str, n_images: int, pose: bool, noms: Optional[list[str]] = None) -> str:
    lignes = [f"<Picture {i}>: reference (character sheet, place or object){_nom_de(noms, i)}" for i in range(1, n_images + 1)]
    if pose:
        n = n_images + 1
        lignes.append(f"<Picture {n}>: mannequin giving the exact pose and camera angle; cite it in the first sentence "
                      f"and again at the end (\"The position of the arms, hands, legs, torso and head is exactly the pose "
                      f"of the mannequin in <Picture {n}>.\")")
    return ("\n".join(lignes) + "\n\n" if lignes else "") + f"User request:\n{phrase}"


#: Ce que la check-list de l'opérateur écarte d'une consigne H3 (2026-12-11, « sans que j'ai à te le répéter »).
_A_EVITER: tuple[tuple[str, str], ...] = (
    (r"\b(?:no|not|never|without|nowhere|none|doesn't|don't|isn't|aren't)\b", "négation : dis ce qui est là, pas ce qui n'y est pas"),
    # « eye level », « eye contact », « eye line » sont des mots de cadrage, pas les yeux (essais du 2026-12-13).
    (r"\beyes?\b(?![ -](?:level|contact|line))", "« irises » plutôt que « eyes »"),
    (r"\bchest\b", "« collarbone » plutôt que « chest »"),
    (r"\bfilm grain\b", "« film grain » salit l'image : le grain se met au montage"),
    (r"\b(?:cinematic|epic)\b", "« cinematic / epic » ne décrit rien d'observable"),
    (r"\b(?:slowly|gently)\b", "« slowly / gently » ralentit tout le plan"),
)
_SECTIONS = ("subject_definitions:", "summary:", "retention_analysis:", "detailed_description:", "overall_soundscape:",
             "non_diegetic_music:")


def controler(texte: str, gabarit: str, n_references: int = 0) -> list[dict[str, str]]:
    """Les écarts d'une consigne à la méthode H3, sans rien changer ni bloquer : l'opérateur décide.

    Les répliques (`<d>…</d>`) sont ignorées : un personnage a le droit de dire « no ».
    """
    if gabarit not in ("h3_brouillon", "h3_image_cle") or not texte.strip():
        return []
    import re

    # « N/A » et « no words » dans le son sont la forme attendue, pas une négation d'image.
    visible = re.sub(r"<d>.*?</d>", " ", texte, flags=re.S | re.I)
    visible = re.sub(r"overall_soundscape:.*", " ", visible, flags=re.S | re.I) if gabarit == "h3_brouillon" else visible
    constats = []
    for motif, conseil in _A_EVITER:
        trouves = list(dict.fromkeys(m.group(0).lower() for m in re.finditer(motif, visible, re.I)))
        if trouves:
            constats.append({"mots": ", ".join(trouves), "conseil": conseil})
    if gabarit == "h3_brouillon":
        absentes = [x.rstrip(":") for x in _SECTIONS if x not in texte]
        if absentes:
            constats.append({"mots": ", ".join(absentes), "conseil": "sections attendues par H3 et absentes"})
    cites = {int(x) for x in re.findall(r"<Picture (\d+)>", texte)} - {10}
    # La pose de l'image clé suit les références (`_consigne_image_cle`) : elle n'est pas « hors des références ».
    pose = n_references + 1
    if gabarit == "h3_image_cle" and re.search(rf"mannequin in <Picture {pose}>", texte):
        cites.discard(pose)
    hors = sorted(x for x in cites if x > n_references)
    if hors:
        constats.append({"mots": ", ".join(f"<Picture {x}>" for x in hors),
                         "conseil": f"cité dans la consigne, mais {n_references} référence(s) choisie(s)"})
    oubliees = [x for x in range(1, n_references + 1) if x not in cites]
    if oubliees:
        constats.append({"mots": ", ".join(f"<Picture {x}>" for x in oubliees), "conseil": "référence choisie mais jamais citée"})
    return constats


def enrichir(
    phrase: str,
    *,
    sortie: str = "video",
    secondes: float = 5.0,
    images: Optional[list[str]] = None,
    delai: float = 180.0,
    demander: Optional[Callable[..., str]] = None,
    gabarit: str = "",
    rapport: str = "",
    premiere: bool = False,
    suite_s: float = 0.0,
    camera: bool = False,
    derniere: bool = False,
    pose: bool = False,
) -> Proposition:
    """Une consigne détaillée pour `phrase`, ou l'erreur qui l'en a empêché."""
    if not phrase.strip():
        return Proposition(erreur="phrase vide")
    try:
        modele, num_ctx = _modele()
    except Exception as e:
        return Proposition(erreur=f"aucun modèle pour réécrire : {type(e).__name__}: {e}"[:300])

    jointes = []
    for chemin in images or []:
        try:
            jointes.append(base64.b64encode(Path(chemin).read_bytes()).decode())
        except OSError as e:
            return Proposition(modele=modele, erreur=f"image illisible : {chemin} ({e.strerror})")
    utilisateur = phrase.strip()
    noms = [Path(c).name for c in images or []]
    if _est_h3(gabarit):
        n_numerotees = len(jointes) - (1 if derniere and jointes else 0)
        utilisateur = _contexte_h3(utilisateur, secondes, rapport, n_numerotees, premiere, suite_s=suite_s,
                                   camera=camera, derniere=derniere and bool(jointes), noms=noms)
    elif gabarit == "h3_image_cle":
        utilisateur = _contexte_image_cle(utilisateur, len(jointes), pose, noms)
    elif jointes:
        utilisateur += ("\n\nThe attached image(s) are the starting frame or references: "
                        "describe what they really show, and animate that.")
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": guide(sortie, secondes, gabarit)},
        {"role": "user", "content": utilisateur, **({"images": jointes} if jointes else {})},
    ]
    try:
        brut = (demander or _demander)(modele, num_ctx, messages, delai)
    except Exception as e:
        return Proposition(modele=modele, erreur=f"{type(e).__name__}: {str(e)[:200]}")
    # Les six sections de H3 tiennent à leurs retours à la ligne : `_nettoyer` les collerait en un paragraphe.
    structure = _est_h3(gabarit) or gabarit in _GUIDE_PAR_GABARIT  # lignes et blocs à garder
    texte = brut.strip().strip("`").strip() if structure else _nettoyer(brut)
    if not texte:
        return Proposition(modele=modele, erreur="le modèle n'a rien rendu")
    return Proposition(consigne=texte, modele=modele)


__all__ = ["Proposition", "controler", "enrichir", "guide"]
