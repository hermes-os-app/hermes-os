"""Le contrôle de méthode avant un rendu : la check-list de l'opérateur, cochée d'après la fiche (2026-12-23, audit D2).

Ses règles vivaient dans trois skills et dans sa mémoire ; il les redisait à chaque plan (« sans que j'ai à te le
répéter », 2026-12-11). Ici, chaque règle vérifiable sur la fiche est vérifiée, dit sa source, et propose sa correction.

Rien ne bloque : une règle ratée est un rappel, et l'opérateur rend quand même s'il le veut. Une règle qui ne se vérifie
pas sur un texte (le raccord, le jeu, le goût) n'est pas ici : elle passerait au vert sans avoir été regardée.

Une correction est soit une valeur prête à poser (`champ`, `valeur`), soit une demande à faire au réécrivain
(`demande`) quand corriger veut dire réécrire : une négation ne se retourne pas en remplaçant un mot.
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable, Optional

from backend.studio import consigne as consignes
from backend.studio import reglages, workflows

H3 = "skill minimax-h3"
MONTAGE = "skill montage-video"
PLANCHE = "skill planche-krea2-foxfur"

#: Le visuel d'une consigne H3 : sans les répliques (un personnage a le droit de dire « no ») ni la piste son.
_REPLIQUES = re.compile(r"<d>.*?</d>", re.S | re.I)
_SON = re.compile(r"overall_soundscape:.*", re.S | re.I)
_REPERE = re.compile(r"\bAt (\d\d):(\d\d(?:\.\d+)?)")
_ANIME = re.compile(r"\banim[eé]\b|\bcel[- ]shad|\bsakuga\b|\b2d animation\b|\bmanga\b", re.I)

_NEGATION = re.compile(r"\b(?:no|not|never|without|nowhere|none|doesn't|don't|isn't|aren't)\b(?:\s+[\w'-]+)?", re.I)
#: Le geste déjà fait ou en cours : dans une image clé, il n'y a plus rien à jouer.
_DEJA_FAIT = re.compile(
    r"\b(?:ha(?:s|ve|d) (?:just|already)|mid-(?:air|swing|strike|leap|jump|fall|flight|motion|stride|punch|kick)|"
    r"at the (?:exact )?(?:moment|instant) of (?:the )?(?:impact|contact)|(?:has|have) (?:struck|landed|exploded|shattered)|"
    r"explod(?:es|ing)|shatter(?:s|ing)|collid(?:es|ing)|crash(?:es|ing))\b", re.I)
_HORS_CHAMP = re.compile(
    r"\b(?:off[- ]?screen|off[- ]?camera|out of (?:the )?(?:frame|shot|view)|outside (?:the )?(?:frame|shot|view)|"
    r"beyond (?:the )?(?:frame|edge of (?:the )?frame)|unseen|behind the camera)\b", re.I)
#: Sortir du cadre se voit, et une lumière venue de derrière la caméra est un effet visible : ni l'un ni l'autre n'est un
#: élément caché (relevé sur les consignes réelles le 2026-12-23).
_SORT = re.compile(r"\b(?:mov|slid|fall|ris|go|step|walk|run|stumbl|withdr|leav|fl|disappear|exit|drift|glid|roll|stretch)\w*\b[^.;]{0,40}$", re.I)
_ECLAIRE = re.compile(r"\b(?:light|daylight|glow|sun|beam)\b[^.;]{0,40}$", re.I)
_EN_BOUCLE = re.compile(r"\b(?:with each step|at each step|again and again|repeatedly|over and over)\b", re.I)
_PRONOM_AU_REPERE = re.compile(r"\bAt \d\d:\d\d(?:\.\d+)?,?\s+(he|she|they|it)\b", re.I)

#: Les cinq éléments de la caméra, et ce qui les trahit dans une phrase qui parle d'elle.
_PHRASE_CAMERA = re.compile(r"[^.\n]*\b(?:camera|lens|framing|framed|(?:wide|medium|close|low|high|long|tracking|crane|"
                            r"full|overhead)[- ]?(?:up|angle|shot)?)\b[^.\n]*", re.I)
_FIXE = re.compile(r"\b(?:static|locked[- ]?off|fixed|stationary|motionless|remains? still|holds? still|tripod)\b", re.I)
_CAMERA: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("position", re.compile(r"\b(?:low|high|eye[- ]level|overhead|waist|chest|knee|ground|shoulder|head)[- ]?(?:angle|level|height)?\b"
                            r"|\bclose[- ]?up\b|\b(?:wide|medium|full|long) (?:shot|framing|view)\b|\bmet(?:er|re)s?\b"
                            r"|\bin front of\b|\bbehind\b|\bbeside\b|\bpositioned\b|\bprofile\b", re.I)),
    ("mouvement", re.compile(r"\b(?:push(?:es|ing)?|pull(?:s|ing)?|track(?:s|ing)?|pan(?:s|ning)?|tilt(?:s|ing)?|doll(?:y|ies|ying)|"
                             r"orbit(?:s|ing)?|crane(?:s|ing)?|glid(?:es|ing)|mov(?:es|ing)|follow(?:s|ing)?|zoom(?:s|ing)?|arc(?:s|ing)?|"
                             r"ris(?:es|ing)|descend(?:s|ing)?|truck(?:s|ing)?|handheld|whip)\b", re.I)),
    ("direction", re.compile(r"\b(?:forwards?|backwards?|left(?:ward)?|right(?:ward)?|up(?:ward)?s?|down(?:ward)?s?|toward?s?|away|"
                             r"around|clockwise|in(?:ward)?|out(?:ward)?|along|alongside|laterally|sideways|closer)\b", re.I)),
    ("vitesse", re.compile(r"\b(?:fast|quick(?:ly)?|rapid(?:ly)?|slow|steady|steadily|constant|speed|pace|real[- ]time|swift(?:ly)?|"
                           r"smooth(?:ly)?|abrupt(?:ly)?|sudden(?:ly)?|brisk(?:ly)?|matching|per second|same rate|walking|running)\b", re.I)),
    ("sujet suivi", re.compile(r"\b(?:follow\w*|track\w*|keep\w*|hold\w*|stay\w*|centered|centred|framing|on|toward?s?|with)\b[^.\n]*"
                               r"(?:<Picture \d+>|\b(?:him|her|them|his|hers|their|the (?:\w+ ){0,3}\w+)\b)", re.I)),
)

#: Un mot de la liste de l'opérateur qui se remplace ou s'enlève sans toucher au sens du reste.
_REMPLACER: tuple[tuple[str, str], ...] = (
    (r"\beyes\b(?![ -](?:level|contact|line))", "irises"),
    (r"\beye\b(?![ -](?:level|contact|line))", "iris"),
    (r"\bchest\b", "collarbone"),
    (r",?\s*\b(?:subtle |fine |light |heavy )?film grain\b", ""),
    (r"\b(?:cinematic|epic|slowly|gently)\b ?", ""),
)

SECONDES_MINI, SECONDES_MAXI = 2.0, 7.0
PIXELS_IMAGE_CLE = 4_000_000
REFERENCES_MAXI = 3


def _regle(id_: str, titre: str, source: str, ok: bool, explication: str = "", *, mots: str = "",
           correction: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    return {"id": id_, "titre": titre, "etat": "ok" if ok else "a_revoir", "mots": "" if ok else mots,
            "explication": "" if ok else explication, "correction": None if ok else correction, "source": source}


def _poser(libelle: str, champ: str, valeur: Any) -> dict[str, Any]:
    return {"libelle": libelle, "champ": champ, "valeur": valeur}


def _demander(demande: str) -> dict[str, Any]:
    return {"libelle": "Demander la correction", "demande": demande}


def _mots(trouves: list[str]) -> str:
    return ", ".join(list(dict.fromkeys(t.strip().lower() for t in trouves))[:6])


def _visible(texte: str) -> str:
    return _SON.sub(" ", _REPLIQUES.sub(" ", texte))


def _corriger_les_mots(texte: str) -> str:
    """Remplace les mots écartés hors des répliques : ce qu'un personnage dit ne se corrige pas."""
    morceaux = re.split(r"(<d>.*?</d>)", texte, flags=re.S | re.I)
    for i in range(0, len(morceaux), 2):
        for motif, par in _REMPLACER:
            morceaux[i] = re.sub(motif, par, morceaux[i], flags=re.I)
    return re.sub(r"[ \t]{2,}", " ", "".join(morceaux)).replace(" ,", ",").replace(" .", ".")


def _defaut(workflow: str, nom: str) -> Any:
    fiche = next((r for r in reglages.REGLAGES.get(workflow, ()) if r.nom == nom), None)
    if fiche is not None and fiche.defaut is not None:
        return fiche.defaut
    try:
        return (workflows.parametres(workflow).get(nom) or {}).get("defaut")
    except (OSError, ValueError, KeyError):
        return None


def taille(workflow: str, p: dict[str, Any]) -> tuple[int, int]:
    """La taille qui sera rendue : celle de la fiche, sinon celle du fichier du workflow."""
    try:
        return int(p.get("largeur") or _defaut(workflow, "largeur") or 0), int(p.get("hauteur") or _defaut(workflow, "hauteur") or 0)
    except (TypeError, ValueError):
        return 0, 0


def _se_voit(mots: str, avant: str) -> bool:
    return bool(_SORT.search(avant) if mots.startswith("out of") else _ECLAIRE.search(avant) if mots == "behind the camera" else False)


def _reperes(texte: str) -> list[float]:
    return [int(m) * 60 + float(s) for m, s in _REPERE.findall(texte)]


# ── Les règles, par sujet ────────────────────────────────────────────────


def _du_texte(workflow: str, texte: str, n_references: int) -> list[dict[str, Any]]:
    visible = _visible(texte) if workflow == "h3_brouillon" else _REPLIQUES.sub(" ", texte)
    regles = []

    trouves = [m.group(0) for m in _NEGATION.finditer(visible)]
    regles.append(_regle(
        "positif", "Consigne positive", f"{H3}, check-list 2", not trouves,
        "Une négation fait souvent apparaître ce qu'elle écarte : dis ce qui est là.", mots=_mots(trouves),
        correction=_demander(f"Réécris la consigne sans négation ({_mots(trouves)}) : décris ce qui est là à la place.")))

    ecartes = [c for c in consignes.controler(texte, workflow, n_references) if not c["conseil"].startswith("négation")]
    lexique = [c for c in ecartes if any(x in c["conseil"] for x in ("irises", "collarbone", "film grain", "cinematic", "slowly"))]
    if workflow == "h3_image_cle":  # les deux yeux d'un portrait se disent, seul le mot change
        lexique = [c for c in lexique if "slowly" not in c["conseil"]]
    mots = ", ".join(c["mots"] for c in lexique)
    regles.append(_regle(
        "lexique", "Mots qui dégradent l'image écartés", f"{H3}, check-list 3, 5 et 6", not lexique,
        " ; ".join(c["conseil"] for c in lexique) + ".", mots=mots,
        correction=_poser("Remplacer ces mots", "consigne", _corriger_les_mots(texte))))

    references = [c for c in ecartes if "référence" in c["conseil"]]
    regles.append(_regle(
        "citations", "Chaque référence citée, et rien d'autre", f"{H3}, « Spécification d'écriture »", not references,
        " ; ".join(c["conseil"] for c in references) + ".", mots=", ".join(c["mots"] for c in references),
        correction=_demander("Cite dans la consigne chaque référence choisie, avec son numéro, et aucune autre.")))

    trouves = [m.group(0) for m in _HORS_CHAMP.finditer(visible) if not _se_voit(m.group(0).lower(), visible[:m.start()])]
    regles.append(_regle(
        "visible", "Seulement ce qui se voit", f"{H3}, check-list 7 (2026-12-19)", not trouves,
        "Ce qui est nommé apparaît à l'image : traduis le hors-champ en effet visible, une lumière par exemple.", mots=_mots(trouves),
        correction=_demander("Retire ce qui est hors champ et remplace-le par son effet visible à l'image (lumière, ombre, souffle).")))
    return regles


def _de_la_camera(texte: str, workflow: str) -> dict[str, Any]:
    phrases = " ".join(_PHRASE_CAMERA.findall(_visible(texte)))
    source = f"{H3}, check-list 4"
    if workflow == "h3_image_cle" or _FIXE.search(phrases):
        # Une image n'a pas de mouvement, et une caméra « static » se dit ainsi : seule sa place reste à donner.
        ok = bool(_CAMERA[0][1].search(phrases))
        return _regle("camera", "Place de la caméra dite", source, ok,
                      "Dis d'où l'on regarde : hauteur, distance ou angle.",
                      correction=_demander("Précise la place de la caméra : hauteur, distance et angle."))
    absents = [nom for nom, motif in _CAMERA if not motif.search(phrases)]
    return _regle("camera", "Caméra en cinq éléments", source, not absents,
                  "Position, mouvement, direction, vitesse et sujet suivi : ce qui manque est inventé par le modèle.",
                  mots="manque : " + ", ".join(absents),
                  correction=_demander(f"Complète la caméra : il manque {', '.join(absents)}."))


def _de_l_image_cle(texte: str, p: dict[str, Any]) -> list[dict[str, Any]]:
    trouves = [m.group(0) for m in _DEJA_FAIT.finditer(_REPLIQUES.sub(" ", texte))]
    l, h = taille("h3_image_cle", p)
    couche = l > h
    return [
        _regle("etat_de_depart", "L'état de départ, avant l'action", f"{H3}, check-list 8 (2026-12-18)", not trouves,
               "L'image clé est la première image du plan : un geste déjà fait ne laisse rien à jouer à la vidéo.", mots=_mots(trouves),
               correction=_demander("Décris l'instant figé juste avant l'action (lame baissée, poing fermé, pied au sol), "
                                    "ni le geste ni son résultat.")),
        _regle("taille_cle", "Image clé d'au moins 4 Mpx", f"{H3}, « Procédure images clés »", not l or l * h >= PIXELS_IMAGE_CLE,
               f"{l}×{h} : le détail perdu ici ne revient pas à la vidéo.",
               correction=_poser("Passer en 4 Mpx", "taille", [2720, 1536] if couche else [1536, 2720])),
    ]


def _du_plan(texte: str, p: dict[str, Any]) -> list[dict[str, Any]]:
    """Ce qui ne vaut que pour une vidéo H3 : durée, repères, sections, gestes, voix."""
    defaut = float(_defaut("h3_brouillon", "secondes") or 5.04)
    choisie = p.get("secondes") not in (None, "")
    try:
        secondes = float(p.get("secondes") or defaut)
    except (TypeError, ValueError):
        secondes = defaut
    reperes = _reperes(texte)
    dernier = max(reperes, default=0.0)
    regles = []

    # Une durée tirée des repères de la consigne vaut mieux qu'un chiffre rond : la dernière action a 1,5 s pour finir.
    visee = min(SECONDES_MAXI, max(SECONDES_MINI, round(dernier + 1.5, 1))) if reperes else None
    source = f"{MONTAGE} §3 bis et 7 bis (2026-12-18)"
    if not choisie:
        regles.append(_regle("duree", "Durée choisie selon l'action", source, False,
                             f"Le plan part sur les {defaut:.0f} s par défaut : 2 à 3 s pour un coup, 4 à 7 s pour un geste ou une réplique.",
                             correction=_poser(f"Mettre {visee or 4:g} s".replace(".", ","), "secondes", visee or 4.0)))
    else:
        bornee = min(SECONDES_MAXI, max(SECONDES_MINI, secondes))
        regles.append(_regle("duree", "Durée de 2 à 7 s", source, bornee == secondes,
                             f"{secondes:g} s : ".replace(".", ",") + ("trop court pour se lire." if secondes < SECONDES_MINI else
                                                    "au-delà de 7 s, coupe en deux plans ou prolonge par continuation."),
                             correction=_poser(f"Mettre {bornee:g} s", "secondes", bornee)))
    if reperes:
        croissants = all(b > a for a, b in zip(reperes, reperes[1:]))
        dedans = dernier < secondes
        regles.append(_regle(
            "reperes", "Repères dans l'ordre et dans le plan", f"{H3}, « Spécification d'écriture »", croissants and dedans,
            "Les repères « At 00:0X » doivent croître." if not croissants else
            f"Le dernier repère tombe à {dernier:g} s, le plan s'arrête à {secondes:g} s : cette action ne sera pas jouée.".replace(".", ","),
            correction=_poser(f"Mettre {visee:g} s".replace(".", ","), "secondes", visee) if croissants and visee and dernier < visee
            else _demander(f"Replace les repères « At 00:0X.000 » dans l'ordre, entre 0 et {secondes:g} s.")))

    sections = [s for s in consignes._SECTIONS if s in texte]
    absentes = [s.rstrip(":") for s in consignes._SECTIONS if s not in texte]
    regles.append(_regle(
        "sections", "Les six sections de H3", f"{H3}, « Le prompt (format Ref2VA) »", not absentes,
        "H3 a été entraîné sur ce format : hors de lui, il invente ce qui manque." if sections else
        "C'est encore une phrase : fais-la réécrire au format de H3 avant de rendre.", mots=", ".join(absentes),
        correction=_demander("Réécris la consigne au format H3, avec ses six sections.")))
    if "detailed_description:" in texte:
        corps = re.split(r"overall_soundscape:", texte.split("detailed_description:", 1)[1], maxsplit=1)[0]
        n = len(corps.split())
        # 350 à 500 mots dans la spécification ; mais les plans gardés de l'opérateur, plus courts, en ont 110 à 280
        # (mesuré sur ses consignes le 2026-12-23). La règle ne parle que loin des deux.
        regles.append(_regle("longueur", "Description assez détaillée", f"{H3}, « Spécification d'écriture »", 100 <= n <= 650,
                             f"{n} mots : le réécrivain officiel en écrit 350 à 500, tes plans en ont souvent 110 à 280.",
                             correction=_demander("Reprends la description détaillée : plus précise si elle est courte, 500 mots au plus.")))

    visible = _visible(texte)
    pronoms = [m.group(0) for m in _PRONOM_AU_REPERE.finditer(visible)]
    regles.append(_regle("qui_agit", "Qui agit, redit à chaque repère", f"{H3}, check-list 5", not pronoms,
                         "Après un repère, un pronom peut désigner n'importe qui : redis le personnage.", mots=_mots(pronoms),
                         correction=_demander("Après chaque repère « At 00:0X », nomme le personnage qui agit au lieu d'un pronom.")))
    boucles = [m.group(0) for m in _EN_BOUCLE.finditer(visible)]
    regles.append(_regle("geste_unique", "Un geste voulu une fois s'écrit une fois", f"{MONTAGE} §3.1", not boucles,
                         "Ces mots font recommencer le geste en boucle.", mots=_mots(boucles),
                         correction=_demander("Écris chaque geste une seule fois, à son repère, sans répétition.")))

    if _REPLIQUES.search(texte):
        ancree = bool(p.get("voix"))
        serre = re.search(r"\b(?:clenched|gritted) teeth\b", visible, re.I)
        regles.append(_regle(
            "voix", "Voix du personnage ancrée", f"{MONTAGE} §3.4", ancree and not serre,
            "Une bouche aux dents serrées ne parle pas." if serre else
            "Sans enregistrement dans « Voix », le timbre change à chaque plan.", mots=serre.group(0) if serre else "",
            correction=_demander("Ouvre la bouche du personnage pendant sa réplique.") if serre else None))
    elif p.get("reference_audio") and not p.get("voix"):
        regles.append(_regle("voix", "Voix du personnage ancrée", f"{MONTAGE} §3.4", False,
                             "Une voix se donne dans « Voix », pas en audio de référence : elle y perd son timbre.",
                             correction=_poser("La déplacer dans « Voix »", "voix", p["reference_audio"])))
    return regles


def _des_loras(workflow: str, p: dict[str, Any]) -> Optional[dict[str, Any]]:
    fiche = next((r for r in reglages.REGLAGES.get(workflow, ()) if r.nom == "loras"), None)
    if fiche is None:
        return None
    dites = "loras" in p and isinstance(p["loras"], list)
    noms = ", ".join(f"{str(l['nom']).rsplit('/', 1)[-1].removesuffix('.safetensors')} {l['force']:g}" for l in fiche.defaut or [])
    return _regle("loras", "LoRA dites pour cette étape", f"{MONTAGE} §2 (2026-12-13), « LoRA par étape » (2026-12-19)", dites,
                  f"Rien n'est choisi : l'étape partira avec {noms or 'aucune LoRA'}. Dis-le pour que le choix soit le tien.",
                  correction=_poser(f"Confirmer : {noms or 'aucune'}", "loras", fiche.defaut or []))


def _du_format(workflow: str, texte: str, p: dict[str, Any], anime: bool) -> Optional[dict[str, Any]]:
    l, h = taille(workflow, p)
    if not l or not h or not (anime or _ANIME.search(texte)):
        return None
    return _regle("format", "Anime en 16:9", "décision du 2026-12-19, « Anime 16:9 »", l > h,
                  f"{l}×{h} est debout, et tes films anime sont en 16:9.", correction=_poser(f"Retourner en {h}×{l}", "taille", [h, l]))


def _de_la_planche(texte: str, p: dict[str, Any], anime: bool, genre: str) -> list[dict[str, Any]]:
    dessine = anime or bool(_ANIME.search(texte))
    regles = []
    if dessine:
        propre = re.sub(r"\(illustration:-[\d.]+\),?\s*", "", texte)
        regles.append(_regle("poids_photo", "Pas de poids « photo » sur un dessin", f"{PLANCHE}, « La consigne »", propre == texte,
                             "(illustration:-1.0) force la photo, et tu demandes un dessin.", mots="(illustration:-1.0)",
                             correction=_poser("Le retirer", "consigne", propre)))
    if genre == "personnage":
        vues = bool(re.search(r"\b(?:three|four|five|multiple|3|4|5)[- ](?:\w+ )?views?\b|character sheet|turnaround|reference sheet", texte, re.I))
        fond = bool(re.search(r"\b(?:plain|solid|uniform|neutral|flat|seamless)\b[^.,;]{0,24}\b(?:background|backdrop)\b|\bgr[ae]y background\b", texte, re.I))
        absents = [n for n, la in (("plusieurs vues", vues), ("fond uni", fond)) if not la]
        regles.append(_regle("planche", "Planche à plusieurs vues sur fond uni", f"{PLANCHE}, « La consigne »", not absents,
                             "Une planche sert de référence à tous les plans : une vue seule ou un décor derrière se recopie partout.",
                             mots="manque : " + ", ".join(absents),
                             correction=_demander("Demande une planche du personnage à cinq vues, sur un fond gris uni.")))
    return regles


def _des_references(p: dict[str, Any]) -> dict[str, Any]:
    refs = [r for r in p.get("references") or [] if r]
    return _regle("references", "Trois références au plus", f"{H3}, check-list 8 et « Chaîne actuelle »", len(refs) <= REFERENCES_MAXI,
                  f"{len(refs)} images : chacune apparaîtra dans le plan, et elles se mélangent au-delà de trois.",
                  correction=_poser("Garder les trois premières", "references", refs[:REFERENCES_MAXI]))


def _de_l_agrandissement(p: dict[str, Any], verdict: Callable[[str], str]) -> list[dict[str, Any]]:
    couleur = str(p.get("couleur") or _defaut("recavsr", "couleur") or "")
    regles = [_regle("couleur", "Couleurs corrigées par ondelettes", f"{MONTAGE} §3.2 (2026-12-10)", couleur in ("", "wavelet"),
                     f"« {couleur} » s'éloigne des couleurs de l'image clé.", correction=_poser("Mettre « wavelet »", "couleur", "wavelet"))]
    video = str(p.get("video") or "")
    if video:
        dit = verdict(video)
        regles.append(_regle("juge", "Un plan jugé avant d'être agrandi", f"{MONTAGE} §0 bis, porte 3", dit in ("ok", "reserve"),
                             "Ce plan est noté « à refaire »." if dit == "refaire" else "Ce plan n'a pas encore ton verdict.",
                             correction=None))
    return regles


def _verdict_de(video: str) -> str:
    from backend.studio import controle, tableau

    if os.path.isabs(video):
        return str(controle.lire(video)["verdict"])
    # Choisi à l'écran, un rendu voyage sous sa copie dans l'entrée de ComfyUI : seul son nom le relie à son verdict.
    nom = tableau._cle_de_nom(video)
    return next((str(v.get("verdict")) for c, v in controle.tous().items() if tableau._cle_de_nom(c) == nom), "absent")


def projet_anime(projet: str) -> bool:
    """Un projet est dessiné quand la plupart de ses consignes le disent : ses plans sans le mot le sont aussi."""
    from backend.studio import tableau

    try:
        t = tableau._lire_brut(os.path.join(tableau._dossier(projet), tableau.NOM))
    except (OSError, ValueError):
        return False
    textes = [c for b in [*t["blocs"], *t["bibliotheque"]] if (c := str((b.get("fiche") or {}).get("consigne") or "").strip())]
    return bool(textes) and sum(bool(_ANIME.search(c)) for c in textes) * 2 >= len(textes)


def controler(workflow: str, consigne: str, parametres: dict[str, Any], *, n_references: Optional[int] = None,
              anime: bool = False, genre: str = "", deja: Optional[Callable[..., Optional[dict[str, Any]]]] = None,
              verdict: Callable[[str], str] = _verdict_de) -> list[dict[str, Any]]:
    """Les règles qui s'appliquent à cette fiche, les ratées d'abord. `n_references` : les images numérotées à l'écran."""
    p = parametres or {}
    texte = consigne or ""
    regles: list[Optional[dict[str, Any]]] = []
    if n_references is None:
        refs = [r for r in p.get("references") or [] if r]
        depart = workflow == "h3_brouillon" and p.get("premiere_image") and p.get("depart_en_reference") is not False
        n_references = len(refs) + (1 if depart else 0)
    if workflow in ("h3_brouillon", "h3_image_cle"):
        if texte.strip():
            regles += _du_texte(workflow, texte, n_references)
            regles.append(_de_la_camera(texte, workflow))
            if workflow == "h3_brouillon":
                regles += _du_plan(texte, p)
        if workflow == "h3_image_cle":
            regles += _de_l_image_cle(texte, p)
        regles += [_des_references(p), _du_format(workflow, texte, p, anime)]
    elif workflow == "krea2_image" and texte.strip():
        regles += _de_la_planche(texte, p, anime, genre)
    elif workflow == "recavsr":
        regles += _de_l_agrandissement(p, verdict)
    regles.append(_des_loras(workflow, p))
    if deja is None:
        from backend.studio.verdicts import deja_refuse as deja
    regles.append(deja(workflow, texte, p))
    return sorted((r for r in regles if r), key=lambda r: r["etat"] == "ok")


__all__ = ["controler", "projet_anime", "taille"]
