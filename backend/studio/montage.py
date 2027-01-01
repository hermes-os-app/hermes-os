"""Assembler des plans retenus en une vidéo finie (HOS-191).

## Ce que ce module fait, et ce qu'il refuse de faire

Il enchaîne des plans, pose une narration, incruste des sous-titres, et
**vérifie le fichier obtenu**. Il ne choisit pas l'ordre des plans, n'écrit
pas le texte et ne décide pas du rythme : cela vient de l'appelant, comme
les graphes viennent de l'appelant dans `comfyui.py`. La règle qui prime
sur tout dans ce dépôt réserve ces décisions à Hermes Agent.

## Pourquoi la vérification n'est pas facultative

`ffmpeg` sort avec le code 0 dans des cas où le résultat n'est pas ce qu'on
croit : une liste de concaténation dont un fichier manque produit un
fichier plus court, sans erreur. Un filtre de sous-titres dont la police
est introuvable rend une vidéo **sans sous-titres**, sans erreur non plus.

On relit donc la durée du fichier produit et on la compare à la somme des
plans. C'est la transposition directe de la règle centrale : `exit 0`
n'est pas une preuve.

## Le décalage entre l'image et la voix

Une narration plus longue que les plans est le cas normal — on écrit le
texte avant de savoir combien de plans on gardera. Ce module ne l'étire
pas et ne le coupe pas en silence : il **le rapporte**. Étirer changerait
la voix, couper perdrait la fin, et les deux se découvriraient au
visionnage.
"""

from __future__ import annotations

import logging
import os
import shutil
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any, Optional

from backend.studio.relecteur import duree_s, ffmpeg, ffprobe

#: Alias : `animer` prend un parametre nomme `duree_s`, qui masquerait la
#: fonction dans son corps. Le renommer ici plutot que la, pour que la
#: signature reste lisible cote appelant.
duree_s_de = duree_s

logger = logging.getLogger("hermes_os.studio.montage")

#: Au-delà, l'écart entre l'image et la voix s'entend. En deçà, il tient
#: au fait qu'un plan dure un nombre entier d'images et pas la narration.
TOLERANCE_S = 0.5


@dataclass
class Montage:
    """Le fichier produit, et ce qu'on a pu en vérifier."""

    chemin: str = ""
    reussi: bool = False
    duree_s: float = 0.0
    duree_attendue_s: float = 0.0
    duree_narration_s: float = 0.0
    plans: int = 0
    sous_titres: bool = False
    #: Un lit sonore a bien été mixé sous la voix (HOS-211). Faux quand il
    #: était demandé mais introuvable — un `avertissement` le dit alors.
    ambiance: bool = False
    #: Le son que les plans portaient (H3 et LTX en génèrent) est gardé dans le montage.
    son_des_plans: bool = False
    #: La taille de sortie, quand elle diffère de celle des plans.
    echelle: tuple[int, int] | None = None
    #: Écart entre la narration et l'image. Positif : la voix déborde.
    ecart_voix_s: float = 0.0
    #: Sonie intégrée et crête vraie mesurées sur le fichier livré (None : pas de son, ou non mesuré).
    lufs: Optional[float] = None
    crete_dbtp: Optional[float] = None
    avertissements: list[str] = field(default_factory=list)
    erreur: str = ""

    @property
    def duree_conforme(self) -> bool:
        """La vidéo dure-t-elle ce que les plans annonçaient ?

        Faux aussi quand la durée n'a pas pu être lue : affirmer la
        conformité sans l'avoir mesurée serait le succès sur parole que
        ce module existe pour empêcher.
        """
        if not self.duree_s or not self.duree_attendue_s:
            return False
        return abs(self.duree_s - self.duree_attendue_s) <= TOLERANCE_S


#: Écrit dans chaque film monté, lisible par un programme (AI Act, article 50, en vigueur depuis le 2026-08-02). L'adresse est
#: le terme IPTC des images produites par un modèle. Une métadonnée se perd si une plateforme réencode : elle ne remplace pas
#: l'étiquette IA à déclarer à la mise en ligne, ni une marque signée (C2PA), qui demande un certificat.
SOURCE_IA = "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
MARQUE_IA = ("-metadata", f"comment=AI-generated content / Contenu généré par IA. digitalSourceType={SOURCE_IA}")


def libass_disponible() -> bool:
    """ffmpeg sait-il incruster des sous-titres ?

    Le filtre `subtitles` **est** libass : sans lui, ffmpeg refuse le
    graphe et le code de retour le dit. C'est donc une précondition qui
    se vérifie, là où l'absence de polices, elle, produirait une vidéo
    sans texte avec le code 0 — le cas qu'aucun appel ne rapporte.

    Vérifié sur cette machine le 2026-08-27 : la build Gyan porte
    `--enable-libass`, `--enable-fontconfig` et `--enable-libfreetype`, et
    l'incrustation a été constatée en comparant l'empreinte d'une image du
    montage à la même image du montage sans sous-titres.
    """
    binaire = ffmpeg()
    if not binaire:
        return False
    try:
        sortie = subprocess.run([binaire, "-hide_banner", "-filters"],
                                capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return False
    return any(ligne.split()[1:2] == ["subtitles"]
               for ligne in (sortie.stdout or "").splitlines()
               if len(ligne.split()) > 1)


def ecrire_srt(segments: list[dict], chemin: str) -> int:
    """Écrire un SRT, et rendre le nombre de sous-titres écrits.

    Chaque segment porte `debut`, `fin`, `texte`. Les segments dont la fin
    précède le début sont écartés : `ffmpeg` accepte un SRT incohérent et
    affiche alors des sous-titres qui ne disparaissent jamais.
    """
    lignes: list[str] = []
    rang = 0
    for s in segments:
        debut, fin = float(s.get("debut", 0)), float(s.get("fin", 0))
        texte = str(s.get("texte") or "").strip()
        if fin <= debut or not texte:
            continue
        rang += 1
        lignes.append(f"{rang}\n{_horodatage(debut)} --> {_horodatage(fin)}\n"
                      f"{texte}\n")

    os.makedirs(os.path.dirname(chemin) or ".", exist_ok=True)
    with open(chemin, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes))
    return rang


def _horodatage(secondes: float) -> str:
    """`HH:MM:SS,mmm` — la virgule est celle du format SRT, pas un point."""
    ms = int(round(max(0.0, secondes) * 1000))
    h, reste = divmod(ms, 3_600_000)
    m, reste = divmod(reste, 60_000)
    s, ms = divmod(reste, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _taille(video: str) -> Optional[tuple[int, int]]:
    """Largeur et hauteur du premier flux vidéo, ou None si la sonde échoue."""
    sonde = ffprobe()
    if not sonde:
        return None
    try:
        sortie = subprocess.run(
            [sonde, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height", "-of", "csv=p=0:s=x", video],
            capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace").stdout.strip()
        largeur, hauteur = (int(x) for x in sortie.splitlines()[0].split("x")[:2])
        return (largeur, hauteur)
    except Exception:
        return None


def _a_du_son(video: str) -> bool:
    """Le plan porte-t-il une piste audio ? Faux si la sonde échoue."""
    sonde = ffprobe()
    if not sonde:
        return False
    try:
        sortie = subprocess.run(
            [sonde, "-v", "error", "-select_streams", "a:0", "-show_entries",
             "stream=index", "-of", "csv=p=0", video],
            capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace").stdout.strip()
        return bool(sortie)
    except Exception:
        return False


#: En dessous, une coupe ne laisse plus voir le plan ; un fondu n'en prend jamais plus de la moitié.
PLAN_MIN_S = 0.25


def chronologie(plans: list[str], coupes: Optional[list[Any]] = None,
                fondus: Optional[list[float]] = None) -> tuple[list[tuple[float, float]], list[float], list[float], float]:
    """Où tombe chaque plan du montage : (début lu, durée gardée) par plan, départs, fondus retenus, durée totale.

    Une seule définition pour l'assemblage, les répliques posées « sous le plan 3 » et les sous-titres : recalculée à
    trois endroits, une coupe décalerait la voix sans décaler son texte. Une durée illisible vaut 0.
    """
    gardes: list[tuple[float, float]] = []
    for i, p in enumerate(plans):
        entiere = duree_s(p)
        c = (coupes or [])[i] if i < len(coupes or []) else None
        debut, fin = (max(0.0, float(c[0])), float(c[1]) or entiere) if c else (0.0, entiere)
        fin = min(fin, entiere)
        if c and entiere and fin - debut < PLAN_MIN_S:
            raise ValueError(f"{os.path.basename(p)} : la coupe {debut:.2f} à {fin:.2f} s ne laisse rien à voir")
        gardes.append((round(debut, 3), round(fin - debut, 3)))
    retenus = []
    for i in range(max(0, len(plans) - 1)):
        f = float((fondus or [])[i]) if i < len(fondus or []) else 0.0
        retenus.append(round(min(max(0.0, f), gardes[i][1] / 2, gardes[i + 1][1] / 2), 3))
    departs, t = [], 0.0
    for i, (_, d) in enumerate(gardes):
        departs.append(round(t, 3))
        t += d - (retenus[i] if i < len(retenus) else 0.0)
    return gardes, departs, retenus, round(t, 3)


def assembler(
    plans: list[str],
    sortie: str,
    *,
    narration: Optional[str] = None,
    srt: Optional[str] = None,
    fps: float = 24.0,
    ambiance: Optional[str] = None,
    volume_ambiance: float = 0.18,
    echelle: Optional[tuple[int, int]] = None,
    son_des_plans: bool = True,
    volume_plans_sous_voix: float = 0.35,
    normaliser: bool = True,
    bruitages: Optional[list[tuple[str, float, float]]] = None,
    coupes: Optional[list[Any]] = None,
    fondus: Optional[list[float]] = None,
) -> Montage:
    """Enchaîner les plans, poser la voix, incruster le texte, vérifier.

    Un seul passage ffmpeg : concaténer puis ré-encoder deux fois abîme
    l'image sans rien apporter. Le filtre `concat` exige une même
    résolution : des plans de workflows différents sont ramenés à la plus
    grande avant l'enchaînement.

    `ambiance` est un lit sonore mixé **sous** la voix (HOS-211). Il est
    bouclé et coupé sur la durée de l'image, jamais l'inverse : une
    ambiance plus courte que la vidéo laisserait un silence, et une plus
    longue allongerait le montage d'un écran noir. La voix reste à plein
    niveau — `volume_ambiance` n'agit que sur le lit.

    `echelle` agrandit à la sortie, en lanczos et en un seul passage. Ce
    n'est **pas** un upscale : 704 × 1280 vers 1080 × 1920 est un facteur
    1,53 sans information nouvelle. C'est ce que demandent les plateformes,
    qui ré-encodent de toute façon ; l'appeler autrement serait mentir sur
    ce qu'on livre.

    `son_des_plans` garde le son que portent les plans, plan par plan, sous
    la voix à `volume_plans_sous_voix` s'il y en a une, à plein niveau sinon.

    `coupes` garde (début, fin) de chaque plan, `None` pour le garder entier ; `fondus` enchaîne deux plans voisins
    en les superposant, donc raccourcit le montage d'autant. Les deux viennent de l'écran de montage (2026-12-16).
    """
    m = Montage(chemin=sortie, plans=len(plans))

    existants = [p for p in plans if os.path.exists(p)]
    if len(existants) != len(plans):
        # Ne pas assembler ce qui reste : la vidéo sortirait plus courte,
        # avec le code 0, et l'absence se verrait au visionnage.
        m.erreur = (f"{len(plans) - len(existants)} plan(s) introuvable(s) "
                    "— rien n'est assemblé plutôt qu'un montage amputé")
        return m
    if not existants:
        m.erreur = "aucun plan à assembler"
        return m

    try:
        gardes, _, joints, m.duree_attendue_s = chronologie(existants, coupes, fondus)
    except ValueError as e:
        m.erreur = str(e)
        return m
    if not m.duree_attendue_s:
        m.erreur = "durée des plans illisible — l'assemblage ne serait pas vérifiable"
        return m

    if narration:
        m.duree_narration_s = duree_s(narration)
        m.ecart_voix_s = round(m.duree_narration_s - m.duree_attendue_s, 2)
        if abs(m.ecart_voix_s) > TOLERANCE_S:
            # Rapporté, jamais corrigé en silence : étirer changerait la
            # voix, couper perdrait la fin, et l'appelant est le seul à
            # savoir lequel des deux il préfère.
            m.avertissements.append(
                f"la narration dure {m.duree_narration_s:.1f} s pour "
                f"{m.duree_attendue_s:.1f} s d'image "
                f"({m.ecart_voix_s:+.1f} s)")

    if ambiance and not os.path.isfile(ambiance):
        m.avertissements.append(f"ambiance introuvable : {ambiance}")
        ambiance = None

    entrees: list[str] = []
    for i, (p, (debut, duree)) in enumerate(zip(existants, gardes)):
        coupe = (coupes or [])[i] if i < len(coupes or []) else None
        entrees += [*(["-ss", f"{debut:.3f}", "-t", f"{duree:.3f}"] if coupe else []), "-i", p]
    n = len(existants)
    i_narration = i_ambiance = -1
    if narration:
        i_narration = n + len(entrees) * 0  # posé juste après les plans
        i_narration = n
        entrees += ["-i", narration]
    if ambiance:
        i_ambiance = n + (1 if narration else 0)
        # `-stream_loop -1` : l'ambiance tourne en boucle et c'est le
        # `-shortest` de l'image qui la coupe. Sans la boucle, un lit plus
        # court que la vidéo laisserait un silence à la fin — que rien
        # dans la durée du fichier ne signalerait.
        entrees += ["-stream_loop", "-1", "-i", ambiance]
    # 2026-12-13 (montage-video §5) : un bruitage se cale à l'image près sur l'action ; (fichier, début en s, volume).
    poses = []
    for chemin, debut, volume in bruitages or []:
        if not os.path.isfile(chemin):
            m.avertissements.append(f"bruitage introuvable, ignoré : {os.path.basename(chemin)}")
            continue
        poses.append((n + (1 if narration else 0) + (1 if ambiance else 0) + len(poses), max(0.0, float(debut)),
                      min(2.0, max(0.0, float(volume)))))
        entrees += ["-i", chemin]

    tailles = [_taille(p) for p in existants]
    cible = (max(tailles, key=lambda t: t[0] * t[1])
             if all(tailles) and len(set(tailles)) > 1 else None)
    if cible:
        # `concat` refuse deux résolutions : le 2026-11-16, un plan H3 (768×448)
        # suivi d'un plan LTX (1280×704) ne sortait rien du tout. Chaque plan est
        # ramené à la plus grande, proportions gardées, bandes noires au besoin.
        largeur, hauteur = cible
        filtre = "".join(
            f"[{i}:v:0]scale={largeur}:{hauteur}:force_original_aspect_ratio=decrease"
            f":flags=lanczos,pad={largeur}:{hauteur}:(ow-iw)/2:(oh-ih)/2,setsar=1[n{i}];"
            for i in range(n))
        filtre += _enchainer_images([f"[n{i}]" for i in range(n)], gardes, joints, fps)
        m.avertissements.append(
            f"plans de tailles différentes : tous ramenés à {largeur}×{hauteur}")
    else:
        filtre = _enchainer_images([f"[{i}:v:0]" for i in range(n)], gardes, joints, fps)

    nettoyer: list[str] = []
    if srt and not os.path.exists(srt):
        m.avertissements.append(f"sous-titres demandés mais introuvables : {srt}")
    elif srt and not libass_disponible():
        # Le cas silencieux que ce module doit intercepter : sans libass,
        # `subtitles` n'existe pas et ffmpeg refuse le graphe ; mais une
        # version qui l'a sans polices rendrait la vidéo **sans texte**,
        # code 0 et durée juste. Refuser d'annoncer des sous-titres qu'on
        # n'a pas pu produire vaut mieux que de les promettre.
        m.avertissements.append(
            "ffmpeg n'a pas libass : la vidéo sortira sans sous-titres")
        srt = None
    if srt and os.path.exists(srt):
        # `subtitles` veut un chemin échappé à sa façon : deux-points et
        # antislashs sont des séparateurs de filtre. Copier le SRT à côté
        # du travail et n'en donner que le nom évite toute cette syntaxe.
        dossier = tempfile.mkdtemp(prefix="hermes_montage_")
        local = os.path.join(dossier, "st.srt")
        with open(srt, encoding="utf-8") as src, \
                open(local, "w", encoding="utf-8") as dst:
            dst.write(src.read())
        nettoyer.append(dossier)
        filtre += ";[v]subtitles=st.srt[vs]"
        sortie_v = "[vs]"
        m.sous_titres = True
    else:
        sortie_v = "[v]"

    if echelle:
        # Après les sous-titres : les incruster puis agrandir les rendrait
        # flous, alors que les poser sur l'image agrandie les garde nets.
        filtre += (f";{sortie_v}scale={int(echelle[0])}:{int(echelle[1])}"
                   f":flags=lanczos[vf]")
        sortie_v = "[vf]"
        m.echelle = (int(echelle[0]), int(echelle[1]))

    sonores = [_a_du_son(p) for p in existants] if son_des_plans else []
    if any(sonores):
        # 2026-11-18 : H3 et LTX rendent chacun leur son (lames, impacts), et
        # `concat … a=0` le jetait : un combat monté sortait muet. Chaque piste
        # est mise au même format et coupée à la durée de son plan ; sans cela,
        # quelques centièmes d'écart par plan décaleraient le son des suivants.
        # Un plan muet reçoit du silence, pour que les autres restent à leur place.
        for i, (p, sonore) in enumerate(zip(existants, sonores)):
            source = (f"[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp"
                      ":channel_layouts=stereo,apad" if sonore
                      else "anullsrc=r=48000:cl=stereo")
            filtre += f";{source},atrim=duration={gardes[i][1]:.3f},asetpts=PTS-STARTPTS[s{i}]"
        filtre += ";" + _enchainer_sons([f"[s{i}]" for i in range(n)], joints)
        m.son_des_plans = True

    piste_audio: Optional[str] = None
    # 2026-12-13 (montage-video §5) : la voix est mise à −16 LUFS avant tout mélange, et le lit (ambiance ou musique)
    # s'efface sous elle par sidechain au lieu d'un volume fixe : à 0,18 constant, il couvrait les phrases calmes et
    # disparaissait dans les silences.
    voix = f"[{i_narration}:a:0]"
    if narration and normaliser:
        filtre += (f";{voix}loudnorm=I={VOIX_LUFS}:TP=-1.5:LRA=11,aresample=48000,"
                   "aformat=sample_fmts=fltp:channel_layouts=stereo[voixn]")
        voix = "[voixn]"
    if narration and ambiance:
        # `duration=first` : la voix commande la durée du mix, l'ambiance
        # n'a pas à la prolonger. `dropout_transition=0` évite la remontée
        # de gain automatique d'`amix`, qui ferait respirer le lit à
        # chaque silence de la narration.
        if normaliser:
            filtre += (f";{voix}asplit=2[voixa][voixsc];[{i_ambiance}:a:0]aresample=48000,"
                       f"aformat=sample_fmts=fltp:channel_layouts=stereo,volume={volume_ambiance:.3f}[ambv];"
                       f"[ambv][voixsc]sidechaincompress=threshold={SIDECHAIN_SEUIL}:ratio={SIDECHAIN_RATIO}"
                       ":attack=20:release=400[amb];"
                       "[voixa][amb]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]")
        else:
            filtre += (f";[{i_ambiance}:a:0]volume={volume_ambiance:.3f}[amb];"
                       f"{voix}[amb]amix=inputs=2:duration=first"
                       f":dropout_transition=0[a]")
        piste_audio = "[a]"
        m.ambiance = True
    elif narration:
        piste_audio = voix if normaliser else f"{i_narration}:a:0"
    elif ambiance:
        filtre += f";[{i_ambiance}:a:0]volume={volume_ambiance:.3f}[a]"
        piste_audio = "[a]"
        m.ambiance = True

    if m.son_des_plans:
        if piste_audio:
            # `normalize=0` : sans lui, `amix` divise chaque entrée par leur nombre
            # et la voix perdrait la moitié de son niveau.
            # Sous une voix, le son des plans s'efface ; sous une ambiance seule, il reste devant.
            dessus = piste_audio if piste_audio.startswith("[") else f"[{piste_audio}]"
            volume = volume_plans_sous_voix if narration else 1.0
            filtre += (f";[sp]volume={volume:.3f}[spv];{dessus}[spv]"
                       "amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[am]")
            piste_audio = "[am]"
        else:
            piste_audio = "[sp]"

    if piste_audio or poses:
        for k, (i, debut, volume) in enumerate(poses):
            ms = int(round(debut * 1000))
            filtre += (f";[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                       f"volume={volume:.3f},adelay={ms}|{ms}[bt{k}]")
        bruits = "".join(f"[bt{k}]" for k in range(len(poses)))
        # L'image commande : une voix plus courte se complète de silence, une plus longue est coupée. `-shortest` seul
        # coupait l'image (trois plans de 6,0 s et une voix de 5,4 s rendaient 5,4 s), et `apad`, sans fin, fait échouer
        # ffmpeg au hasard après un mélange (« No space left on device », disques à moitié vides). Vu le 2026-12-13 avec
        # des bruitages et corrigé pour eux seuls ; le 2026-12-24, une voix sur des plans sonores : 4 échecs sur 15 sur
        # un seul processeur, 3 passages de CI sur 3. Un lit silencieux de la durée de l'image ouvre donc tout mélange
        # et en fixe la fin (`duration=first`).
        filtre += f";anullsrc=r=48000:cl=stereo,atrim=duration={m.duree_attendue_s:.3f}[lit]"
        dessous = ""
        if piste_audio:
            dessous = piste_audio if piste_audio.startswith("[") else f"[{piste_audio}]"
        filtre += (f";[lit]{dessous}{bruits}amix=inputs={len(poses) + 1 + (1 if dessous else 0)}:duration=first"
                   ":dropout_transition=0:normalize=0[ap]")
        piste_audio = "[ap]"

    args = [*entrees, "-filter_complex", filtre, "-map", sortie_v]
    if piste_audio:
        args += ["-map", piste_audio, "-c:a", "aac", "-b:a", "192k",
                 "-shortest"]
    args += ["-r", str(fps), "-c:v", "libx264", "-preset", "medium",
             "-crf", "18", "-pix_fmt", "yuv420p", *MARQUE_IA, sortie]

    os.makedirs(os.path.dirname(sortie) or ".", exist_ok=True)
    # `cwd` sur le dossier du SRT : c'est ce qui permet de n'en donner que
    # le nom au filtre.
    try:
        ok, detail = _monter(args, nettoyer[0] if nettoyer else None)
    finally:
        for dossier in nettoyer:   # `/tmp` est en RAM : 288 copies de sous-titres y restaient le 2026-12-29
            shutil.rmtree(dossier, ignore_errors=True)
    if not ok:
        m.erreur = detail
        return m

    # ── La vérification, qui est le point de ce module ────────────────
    if not os.path.exists(sortie) or os.path.getsize(sortie) == 0:
        m.erreur = "ffmpeg a rendu 0 mais aucun fichier n'existe"
        return m

    m.duree_s = duree_s(sortie)
    if not m.duree_s:
        m.erreur = "durée du montage illisible — rien ne prouve qu'il est bon"
        return m
    if not m.duree_conforme:
        m.erreur = (f"le montage dure {m.duree_s:.2f} s pour "
                    f"{m.duree_attendue_s:.2f} s de plans")
        return m

    if piste_audio and normaliser:
        mesure = normaliser_sonie(sortie)
        if mesure.get("erreur"):
            m.avertissements.append(f"sonie non normalisée : {mesure['erreur']}")
        else:
            m.lufs, m.crete_dbtp = mesure["lufs"], mesure["crete_dbtp"]

    m.reussi = True
    return m


def _enchainer_images(flux: list[str], gardes: list[tuple[float, float]], joints: list[float], fps: float) -> str:
    """Le filtre qui met les plans bout à bout dans `[v]`, avec un fondu là où on en demande un."""
    n = len(flux)
    if not any(joints):
        return "".join(flux) + f"concat=n={n}:v=1:a=0[v]"
    # `xfade` refuse deux flux dont la cadence ou la base de temps diffèrent, et `concat` change la sienne.
    net = f"fps={fps},settb=AVTB,format=yuv420p"
    filtre = "".join(f"{f}{net}[f{i}];" for i, f in enumerate(flux))
    courant, duree = "[f0]", gardes[0][1]
    for i in range(1, n):
        sortie = "[v]" if i == n - 1 else f"[x{i}]"
        d = joints[i - 1]
        filtre += (f"{courant}[f{i}]xfade=transition=fade:duration={d:.3f}:offset={duree - d:.3f},{net}{sortie};" if d
                   else f"{courant}[f{i}]concat=n=2:v=1:a=0,{net}{sortie};")
        duree += gardes[i][1] - d
        courant = sortie
    return filtre.rstrip(";")


def _enchainer_sons(flux: list[str], joints: list[float]) -> str:
    """Le même enchaînement pour le son des plans, dans `[sp]` : un fondu d'image sans celui du son décalerait la suite."""
    n = len(flux)
    if not any(joints):
        return "".join(flux) + f"concat=n={n}:v=0:a=1[sp]"
    filtre, courant = "", flux[0]
    for i in range(1, n):
        sortie = "[sp]" if i == n - 1 else f"[y{i}]"
        d = joints[i - 1]
        filtre += f"{courant}{flux[i]}" + (f"acrossfade=d={d:.3f}" if d else "concat=n=2:v=0:a=1") + f"{sortie};"
        courant = sortie
    return filtre.rstrip(";")


#: Cibles de montage-video §5, mesurées sur les Shorts publiés : à −22 LUFS, une vidéo est inaudible face aux autres.
VOIX_LUFS = -16
FINAL_LUFS = -14
FINAL_CRETE_DBTP = -1.5
#: Le lit descend d'environ ×0,22 quand la voix parle (seuil ≈ −30 dBFS de voix).
SIDECHAIN_SEUIL = 0.03
SIDECHAIN_RATIO = 8


def _loudnorm_mesure(chemin: str, filtre: str) -> Optional[dict]:
    """Les mesures que `loudnorm` imprime en JSON à la fin de sa passe."""
    import json
    import re
    import subprocess

    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostats", "-i", chemin, "-map", "0:a:0", "-af", filtre,
                        "-f", "null", "-"], capture_output=True, text=True, timeout=1800, encoding="utf-8", errors="replace")
    bloc = re.findall(r"\{[^{}]*\}", r.stderr)
    if r.returncode != 0 or not bloc:
        return None
    try:
        return json.loads(bloc[-1])
    except ValueError:
        return None


def normaliser_sonie(video: str, *, cible: float = FINAL_LUFS, crete: float = FINAL_CRETE_DBTP) -> dict:
    """Mettre le son d'une vidéo à `cible` LUFS sans dépasser `crete` dBTP, en deux passes, image copiée.

    Une passe unique de `loudnorm` corrige en dynamique et pompe sur un son court ; la mesure d'abord permet le gain
    linéaire. Le résultat est remesuré sur le fichier écrit : la valeur rendue est celle du disque, pas la consigne.
    """
    import shutil
    import subprocess

    base = f"loudnorm=I={cible}:TP={crete}:LRA=11:print_format=json"
    avant = _loudnorm_mesure(video, base)
    if not avant:
        return {"erreur": "mesure de sonie illisible"}
    # La crête visée est prise 0,5 dB sous la cible : l'encodage AAC rajoute des dépassements (−1,4 dBTP mesuré pour
    # −1,5 demandé au premier essai depuis l'écran, 2026-12-13).
    applique = f"loudnorm=I={cible}:TP={crete - 0.5}:LRA=11:print_format=json"
    filtre = (f"{applique}:measured_I={avant['input_i']}:measured_TP={avant['input_tp']}"
              f":measured_LRA={avant['input_lra']}:measured_thresh={avant['input_thresh']}"
              f":offset={avant['target_offset']}:linear=true")
    tmp = video + ".sonie.mp4"
    r = subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", video, "-map", "0:v:0", "-map", "0:a:0",
                        "-c:v", "copy", "-af", f"{filtre},aresample=48000", "-c:a", "aac", "-b:a", "192k",
                        "-movflags", "+faststart", tmp], capture_output=True, text=True, timeout=1800, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not os.path.exists(tmp):
        if os.path.exists(tmp):
            os.remove(tmp)
        return {"erreur": (r.stderr or "ffmpeg a échoué")[:300]}
    apres = _loudnorm_mesure(tmp, base)
    if not apres:
        os.remove(tmp)
        return {"erreur": "sonie du fichier normalisé illisible"}
    shutil.move(tmp, video)
    return {"lufs": float(apres["input_i"]), "crete_dbtp": float(apres["input_tp"]),
            "avant_lufs": float(avant["input_i"])}


def _monter(args: list[str], dossier: Optional[str]) -> tuple[bool, str]:
    binaire = ffmpeg()
    if not binaire:
        return False, "ffmpeg introuvable"
    try:
        r = subprocess.run([binaire, "-y", "-loglevel", "error", *args],
                           capture_output=True, text=True, timeout=3600,
                           cwd=dossier, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"{type(e).__name__}: {str(e)[:200]}"
    if r.returncode != 0:
        return False, (r.stderr or "").strip()[:400]
    return True, ""


#: Sous-titres : `large-v3-turbo`, pas le `small` de la voix interactive.
#: Mesuré le 2026-09-28 (`experiments/asr-candidats/`, 140 clips) : WER
#: 3,3 % contre 5,5 %, jamais pire d'une voix à l'autre à un mot près, à
#: 4,7× le temps réel sur CPU — un sous-titre incrusté se relit, une
#: seconde de plus ne se voit pas. La voix de l'Assistant garde `small`
#: (0,77 s contre 2,85 s par énoncé : là, la latence se voit).
MODELE_SOUS_TITRES = "large-v3-turbo"


#: Un silence plus long coupe le sous-titre : sur une narration posée sous ses plans, il y en a de 8 s entre deux
#: répliques, et le segment de Whisper les enjambait (essai Icare, 2026-12-13).
SILENCE_COUPE_S = 0.6
#: Deux lignes de téléphone, ~21 caractères chacune en 1080×1920.
CARACTERES_MAX = 42
#: Un mot plus long a été étiré par Whisper sur le silence qui le précède (« but » : 11 s sur la narration d'Icare) :
#: on le fait commencer à cette durée de sa fin, ce qui rend le silence visible.
MOT_MAX_S = 0.7


def _oreille(modele: str) -> Any:
    """Le modèle demandé s'il est sur ce PC, sinon celui de la dictée : `large-v3-turbo` se téléchargeait (1,6 Go) sans un mot (2026-12-28)."""
    from faster_whisper import WhisperModel

    try:
        return WhisperModel(modele, device="cpu", compute_type="int8", local_files_only=True)
    except Exception:  # noqa: BLE001 - absent : huggingface_hub et ctranslate2 le disent chacun à leur façon
        return WhisperModel("small", device="cpu", compute_type="int8")


def decouper_en_sous_titres(mots: list[dict]) -> list[dict]:
    """Des sous-titres depuis des mots horodatés (`debut`, `fin`, `mot`) : coupure au silence, à la fin de phrase et
    à `CARACTERES_MAX`."""
    sous_titres: list[dict] = []
    courant: list[dict] = []

    def clore() -> None:
        if courant:
            sous_titres.append({"debut": courant[0]["debut"], "fin": courant[-1]["fin"],
                                "texte": " ".join(m["mot"].strip() for m in courant).strip()})
            courant.clear()

    for m in mots:
        mot = str(m.get("mot") or "").strip()
        if not mot:
            continue
        m = {**m, "debut": max(float(m["debut"]), float(m["fin"]) - MOT_MAX_S)}
        if courant:
            texte = " ".join(x["mot"].strip() for x in courant)
            if (m["debut"] - courant[-1]["fin"] > SILENCE_COUPE_S or courant[-1]["mot"].rstrip().endswith((".", "!", "?"))
                    or len(texte) + 1 + len(mot) > CARACTERES_MAX):
                clore()
        courant.append({"debut": float(m["debut"]), "fin": float(m["fin"]), "mot": mot})
    clore()
    lisibles: list[dict] = []
    for s in sous_titres:  # un dernier mot seul passait en un quart de seconde : il reste avec sa phrase (2026-12-28)
        avant = lisibles[-1] if lisibles else None
        if (avant and not avant["texte"].endswith((".", "!", "?", "…")) and s["fin"] - s["debut"] < 0.7 and s["debut"] - avant["fin"] < 0.1
                and len(avant["texte"]) + len(s["texte"]) < CARACTERES_MAX + 14):
            avant["fin"], avant["texte"] = s["fin"], f"{avant['texte']} {s['texte']}"
        else:
            lisibles.append(s)
    return lisibles


def transcrire_en_segments(audio: str, langue: str = "fr",
                           modele: str = MODELE_SOUS_TITRES) -> list[dict]:
    """Les segments d'une narration, avec leurs bornes.

    `faster-whisper` rend nativement des bornes par mot ; mesuré sur cette
    machine le 2026-08-27, trente et un mots sans un seul recul, sans
    durée nulle et sans dépassement, à 4,2 fois le temps réel sur CPU.
    Une bibliothèque d'alignement supplémentaire n'apporterait rien ici.
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        logger.debug("faster-whisper absent", exc_info=True)
        return []

    if not os.path.exists(audio):
        return []

    try:
        m = _oreille(modele)
        segments, _ = m.transcribe(audio, language=langue,
                                   word_timestamps=True)
        return _sous_titres_des_segments(list(segments))
    except Exception:
        logger.debug("transcription impossible", exc_info=True)
        return []


def _sous_titres_des_segments(segments: list) -> list[dict]:
    mots: list[dict] = []
    for w in (w for s in segments for w in (s.words or [])):
        if mots and w.word[:1] in ("'", "’", "-"):  # Whisper coupe « s'illumine » et « rendez-vous » en deux mots
            mots[-1] = {**mots[-1], "fin": float(w.end), "mot": mots[-1]["mot"] + w.word}
        else:
            mots.append({"debut": float(w.start), "fin": float(w.end), "mot": w.word})
    if mots:
        return decouper_en_sous_titres(mots)
    return [{"debut": float(s.start), "fin": float(s.end),
             "texte": s.text.strip()} for s in segments]


#: En deçà, Whisper invente des mots sur du bruit. Mesuré le 2026-12-16 sur les plans d'Icare : la réplique de Dédale est
#: lue à −0,04 à −0,12 ; le vent, les rires et les cris donnent des phrases (« What happened to you? ») de −0,61 à −1,58.
PAROLE_SURE = -0.5


def _meme_parole(a: str, b: str) -> bool:
    from difflib import SequenceMatcher
    mots = [re.findall(r"\w+", t.lower()) for t in (a, b)]
    return SequenceMatcher(None, *mots).ratio() > 0.6


def sous_titres_du_montage(voix: list[tuple[str, float]], plans: list[tuple[Any, ...]], langue: str = "fr",
                           modele: str = MODELE_SOUS_TITRES) -> tuple[list[dict], list[str]]:
    """Les sous-titres de tout ce qui se dit dans un montage, et ce qui a été entendu sans être retenu.

    `voix` : (fichier, instant de départ) ; `plans` : (fichier, instant de départ, durée[, début lu dans le fichier]) des plans dont le son est gardé.
    Le 2026-12-13, seule la voix off était lue : Dédale parlait à l'image sans un seul sous-titre. Chaque fichier est lu
    à part puis décalé : un long silence entre deux répliques ne trompe plus Whisper. Le son d'un plan contient surtout
    du bruit : la détection de parole et `PAROLE_SURE` écartent ce qui n'en est pas, et l'appelant le dit.
    """
    try:
        m = _oreille(modele)
    except Exception:
        logger.warning("sous-titres impossibles : Whisper ne se charge pas", exc_info=True)
        return [], []

    sortie: list[dict] = []
    ecartes: list[str] = []

    def ecouter(chemin: str, **options: Any) -> list:
        try:
            return list(m.transcribe(chemin, language=langue, word_timestamps=True, **options)[0])
        except Exception as e:  # noqa: BLE001 — un son illisible ne doit pas coûter les sous-titres des autres
            ecartes.append(f"{os.path.basename(chemin)} illisible ({type(e).__name__})")
            return []

    for chemin, debut in voix:
        sortie += [{**s, "debut": s["debut"] + debut, "fin": s["fin"] + debut}
                   for s in _sous_titres_des_segments(ecouter(chemin))]
    dites = list(sortie)
    for chemin, debut, duree, *coupe in plans:
        surs = []
        lu = float(coupe[0]) if coupe else 0.0
        for s in ecouter(chemin, vad_filter=True, condition_on_previous_text=False):
            if s.avg_logprob >= PAROLE_SURE:
                surs.append(s)
            elif s.text.strip():
                ecartes.append(f"{os.path.basename(chemin)} « {s.text.strip()[:60]} »")
        for s in _sous_titres_des_segments(surs):
            if s["fin"] <= lu or s["debut"] >= lu + duree:
                continue  # dit dans la partie coupée du plan
            s = {**s, "debut": max(0.0, s["debut"] - lu) + debut, "fin": min(s["fin"] - lu, duree) + debut}
            # Un plan rendu avec une voix guide redit la voix off : un seul sous-titre pour les deux.
            if not any(d["debut"] - 1 < s["fin"] and s["debut"] < d["fin"] + 1 and _meme_parole(d["texte"], s["texte"])
                       for d in dites):
                sortie.append(s)
    return sorted(sortie, key=lambda s: s["debut"]), ecartes


def placer_repliques(repliques: list[tuple[str, float]], duree: float, sortie: str) -> Montage:
    """Une piste de voix de la durée du montage, chaque réplique à son instant (en secondes).

    Le 2026-12-13, il avait fallu un `ffmpeg` à la main (`adelay` 0,6 / 15,08 / 21,88 s) pour poser trois répliques sous
    leurs plans. Ce qui ne tient pas est dit : deux répliques qui se chevauchent, une fin coupée par celle de l'image.
    """
    m = Montage(chemin=sortie, plans=len(repliques), duree_attendue_s=round(duree, 3))
    manquantes = [c for c, _ in repliques if not os.path.isfile(c)]
    if manquantes or not repliques:
        m.erreur = f"{len(manquantes)} réplique(s) introuvable(s)" if repliques else "aucune réplique à placer"
        return m

    ordre = sorted(((c, max(0.0, float(d))) for c, d in repliques), key=lambda x: x[1])
    fin_avant, nom_avant = 0.0, ""
    for chemin, debut in ordre:
        nom, fin = os.path.basename(chemin), debut + duree_s_de(chemin)
        if debut >= duree:
            m.erreur = f"la réplique {nom} commence à {debut:.1f} s, après la fin de l'image ({duree:.1f} s)"
            return m
        if debut < fin_avant - 0.05:
            m.avertissements.append(f"{nom} commence à {debut:.1f} s, avant la fin de {nom_avant} ({fin_avant:.1f} s)")
        if fin > duree + 0.05:
            m.avertissements.append(f"{nom} finit à {fin:.1f} s : coupée à la fin de l'image ({duree:.1f} s)")
        if fin > fin_avant:
            fin_avant, nom_avant = fin, nom

    entrees: list[str] = []
    filtre = f"anullsrc=r=48000:cl=mono,atrim=duration={duree:.3f}[lit]"
    for i, (chemin, debut) in enumerate(ordre):
        entrees += ["-i", chemin]
        filtre += (f";[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=mono,"
                   f"adelay={int(round(debut * 1000))}[r{i}]")
    filtre += (";[lit]" + "".join(f"[r{i}]" for i in range(len(ordre)))
               + f"amix=inputs={len(ordre) + 1}:duration=first:dropout_transition=0:normalize=0[a]")
    os.makedirs(os.path.dirname(sortie) or ".", exist_ok=True)
    ok, detail = _monter([*entrees, "-filter_complex", filtre, "-map", "[a]", "-c:a", "pcm_s16le", sortie], None)
    m.duree_s = duree_s_de(sortie) if ok and os.path.exists(sortie) else 0.0
    m.reussi = ok and m.duree_conforme
    if not m.reussi:
        m.erreur = detail or f"la voix placée dure {m.duree_s:.2f} s pour {duree:.2f} s attendues"
    return m


def sonde() -> dict[str, object]:
    """De quoi le montage dispose réellement sur cette machine.

    Existe pour que l'écran puisse dire « ffmpeg manque » plutôt que de
    laisser un montage échouer sans explication au bout d'une nuit.
    """
    binaire = ffmpeg()
    sortie: dict[str, object] = {"ffmpeg": binaire or ""}
    sortie["ffprobe"] = ffprobe() or ""
    sortie["libass"] = libass_disponible()
    try:
        import faster_whisper  # noqa: F401
        sortie["transcription"] = True
    except ImportError:
        sortie["transcription"] = False
    return sortie


__all__ = ["Montage", "assembler", "chronologie", "ecrire_srt", "libass_disponible", "sonde",
           "transcrire_en_segments", "decouper_en_sous_titres", "placer_repliques", "sous_titres_du_montage",
           "TOLERANCE_S"]


# ── La voix, recollée avec ses respirations (HOS-211) ─────────────────

#: Une pause de narration par défaut. Mesurée à l'oreille sur l'ancienne voix
#: clonée (Chatterbox, retirée le 2026-11-14) : en deçà, la phrase suivante s'enchaîne comme une lecture ;
#: au-delà, le silence devient un trou.
PAUSE_PAR_DEFAUT_S = 0.55


def coller_voix(segments: list[str], sortie: str, *,
                pauses_s: Optional[list[float]] = None,
                pause_par_defaut_s: float = PAUSE_PAR_DEFAUT_S) -> Montage:
    """Enchaîner des répliques en une narration, avec des silences entre.

    `synthetiser` rend un fichier par réplique. Une narration continue
    demande de les recoller — et c'est le seul endroit où les respirations
    d'un texte peuvent exister : la voix ne les produit pas, elle lit ce
    qu'on lui donne.

    `pauses_s[i]` est le silence **après** la réplique `i`. Une liste plus
    courte est complétée au défaut ; la dernière valeur est ignorée, une
    narration ne se termine pas sur un silence.

    La durée obtenue est vérifiée contre la somme attendue : un `concat`
    audio dont une entrée manque rend un fichier plus court avec le code 0,
    et il faudrait écouter jusqu'au bout pour s'en apercevoir.
    """
    m = Montage(chemin=sortie, plans=len(segments))
    manquants = [s for s in segments if not os.path.isfile(s)]
    if manquants:
        m.erreur = (f"{len(manquants)} réplique(s) introuvable(s) — rien "
                    "n'est collé plutôt qu'une narration amputée")
        return m
    if not segments:
        m.erreur = "aucune réplique à coller"
        return m

    ff = ffmpeg()
    if not ff:
        m.erreur = "ffmpeg introuvable"
        return m

    pauses = list(pauses_s or [])
    pauses += [pause_par_defaut_s] * max(0, len(segments) - 1 - len(pauses))
    pauses = pauses[:max(0, len(segments) - 1)]

    attendue = sum(duree_s_de(s) for s in segments) + sum(pauses)
    if not attendue:
        m.erreur = "durée des répliques illisible — le collage ne serait pas vérifiable"
        return m
    m.duree_attendue_s = round(attendue, 3)

    entrees: list[str] = []
    for chemin in segments:
        entrees += ["-i", chemin]
    # Les silences sont des entrées `lavfi` à part entière, et non un
    # `apad` : `apad` allonge la dernière réplique et le décalage
    # s'accumulerait sans qu'aucune durée ne le dise.
    indices: list[str] = []
    n_silences = 0
    for i in range(len(segments)):
        indices.append(f"[{i}:a:0]")
        if i < len(pauses):
            entrees += ["-f", "lavfi", "-t", f"{pauses[i]:.3f}",
                        "-i", "anullsrc=channel_layout=mono:sample_rate=24000"]
            indices.append(f"[{len(segments) + n_silences}:a:0]")
            n_silences += 1

    filtre = "".join(indices) + f"concat=n={len(indices)}:v=0:a=1[a]"
    args = [*entrees, "-filter_complex", filtre, "-map", "[a]",
            "-c:a", "pcm_s16le", "-ar", "24000", "-ac", "1", sortie]

    os.makedirs(os.path.dirname(sortie) or ".", exist_ok=True)
    ok, detail = _monter(args, None)
    if not ok:
        m.erreur = detail
        return m

    if not os.path.exists(sortie) or not os.path.getsize(sortie):
        m.erreur = "ffmpeg a rendu 0 mais aucun fichier n'existe"
        return m
    m.duree_s = duree_s_de(sortie)
    if not m.duree_s:
        m.erreur = "durée du collage illisible"
        return m
    if not m.duree_conforme:
        m.erreur = (f"la narration collée dure {m.duree_s:.2f} s pour "
                    f"{m.duree_attendue_s:.2f} s attendues")
        return m

    m.reussi = True
    return m
