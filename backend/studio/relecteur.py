"""Regarder ce qui a été rendu, et dire s'il correspond (HOS-191).

## Pourquoi ce module existe

Un rendu qui se termine sans erreur n'est pas un rendu réussi. C'est la
règle centrale de ce dépôt, et elle s'applique à la génération d'images
exactement comme à l'exécution d'une mission : cinq défauts distincts y ont
déjà produit des missions `success: True, 5/5` au-dessus d'un workspace
vide.

Un plan vidéo se termine toujours. ComfyUI rend un MP4 valide même quand le
contenu n'a rien à voir avec la consigne — et à cinq minutes de calcul par
seconde de vidéo, découvrir cela au montage coûte une nuit.

## Le piège que ce module a failli devenir

Interrogé une première fois, le modèle a répondu « matches: true,
confidence: 98 » en énumérant comme présents les trois éléments de la
consigne — dont de la vapeur que l'œil ne trouvait pas sur l'image. Un
relecteur qui approuve tout ne mesure rien : il **fabrique** de la
confiance, ce qui est pire que de n'en fabriquer aucune.

La qualification passe donc par le cas négatif. `qwen3.5-2b` a refusé les
quatre consignes fausses qu'on lui a soumises sur la même image — y compris
la plus proche, une rue de nuit en néons bleus sous la pluie, qui partage
l'ambiance sans partager le sujet — et accepté la vraie. Le banc est
`backend/tests/test_studio_relecteur.py`.

## Ne jamais borner la réponse

`num_predict` à 300 rendait `done_reason=length` et une réponse **vide** :
ce modèle dépense son budget en raisonnement, et la fenêtre se ferme avant
la conclusion. Le prendre pour un refus aurait disqualifié un modèle qui
fonctionne — le défaut exact que `CLAUDE.md` documente sous « ni un échec
sur parole ».
"""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger("hermes_os.studio.relecteur")

#: 2026-11-14 : le relecteur passait par Ollama (`qwen3.5-2b-relecteur`),
#: absent de cette machine depuis le passage sous Omarchy ; aucun plan de
#: nuit n'était plus relu. Il demande désormais le modèle du rôle `vision`
#: de `config/models.yaml`, servi par llama.cpp sous bail : c'est
#: l'opérateur qui choisit ce modèle, pas ce module.
ROLE = "vision"


def modele_du_role() -> tuple[str, Optional[int]]:
    from backend.core.router import ModelRouter

    decision = ModelRouter().decision_for_role(ROLE, ROLE)
    return _repli_faute_de_ram(decision.model) or (decision.model, decision.num_ctx)


#: Ce qui doit rester libre une fois le modèle chargé : ComfyUI et le bureau partagent la même RAM.
MARGE_RAM_GIO = 2.0


def _repli_faute_de_ram(tag: str) -> Optional[tuple[str, int]]:
    """Le `repli_ram` du catalogue quand la RAM libre ne porte pas les experts de `tag`, sinon `None`.

    2026-12-29 : le rôle `vision` passe à Heretic (13,9 Gio de RAM). Pendant un rendu du Studio, ComfyUI tient déjà l'essentiel
    de la RAM : le charger la viderait, alors que Bonsai voit aussi et tient tout sur la carte."""
    from backend.core.config import load_models_config
    from backend.runtime.llamacpp_server import _ram_disponible_gio, get_llamacpp_server_manager

    catalogue = load_models_config().get("llamacpp") or {}
    entree = catalogue.get(tag) or {}
    repli = catalogue.get(entree.get("repli_ram") or "")
    charge = get_llamacpp_server_manager().current_profile
    if not repli or (charge is not None and charge.tag == tag):
        return None
    libre = _ram_disponible_gio()
    if libre is None or libre >= float(entree.get("ram_gb") or 0) + MARGE_RAM_GIO:
        return None
    logger.warning("images : %s demande %s Gio de RAM, %.1f libres ; repli sur %s", tag, entree.get("ram_gb"), libre, entree["repli_ram"])
    return str(entree["repli_ram"]), int(repli["context"])


QUESTION = (
    "You are checking a generated video frame against the prompt that was "
    "supposed to produce it. Report what you actually see, not what the "
    "prompt says.\n\n"
    # Sans cette règle, le verdict portait sur un seuil que la consigne ne
    # fixait pas. Sur un plan réel, deux réglages du **même** modèle ont vu
    # exactement la même chose — rue étroite, nuit, sodium, asphalte
    # mouillé, pas de vapeur — et rendu des verdicts opposés. Ce n'était pas
    # une divergence de perception mais un blanc dans la question. À cinq
    # minutes de calcul par seconde de vidéo, un plan correct rejeté pour un
    # détail d'ambiance coûte aussi cher qu'un plan faux accepté.
    "RULE: answer matches=true when the frame shows the scene the prompt "
    "describes - same subject, same setting, same time of day and lighting. "
    "A secondary detail that is absent goes in \"missing\" and does NOT by "
    "itself make it false. Answer matches=false when the subject, the "
    "setting, the time of day or the lighting is wrong.\n\n"
    "PROMPT: {consigne}\n\n"
    "Answer ONLY with JSON: {{\"matches\": true|false, \"confidence\": 0-100, "
    "\"present\": [\"...\"], \"missing\": [\"...\"], \"defects\": [\"...\"]}}"
)


@dataclass
class Verdict:
    """Ce que le relecteur a vu, ou pourquoi il n'a rien pu dire."""

    #: `None` quand la relecture n'a pas abouti. Jamais confondu avec
    #: `False` : « je n'ai pas pu regarder » n'est pas « ça ne correspond
    #: pas », et traiter les deux pareil ferait rejeter des plans corrects.
    correspond: Optional[bool] = None
    confiance: int = 0
    present: list[str] = field(default_factory=list)
    manquant: list[str] = field(default_factory=list)
    defauts: list[str] = field(default_factory=list)
    images_vues: int = 0
    raison: str = ""

    @property
    def a_pu_juger(self) -> bool:
        return self.correspond is not None


def ffmpeg() -> Optional[str]:
    """Le binaire, ou None. Cherché plutôt que supposé sur le PATH."""
    trouve = shutil.which("ffmpeg")
    if trouve:
        return trouve
    for base in (os.environ.get("LOCALAPPDATA", ""),):
        if not base:
            continue
        racine = os.path.join(base, "Microsoft", "WinGet", "Packages")
        if not os.path.isdir(racine):
            continue
        for dossier, _, fichiers in os.walk(racine):
            if "ffmpeg.exe" in fichiers:
                return os.path.join(dossier, "ffmpeg.exe")
    return None


def ffprobe() -> Optional[str]:
    """Le binaire ffprobe, ou None. Cherché indépendamment de `ffmpeg()`.

    Dériver ce chemin par `ffmpeg().replace("ffmpeg.exe", "ffprobe.exe")`
    — ce que ce module et `montage.py` faisaient — ne fonctionne que sous
    Windows : sous Linux, le binaire s'appelle `ffmpeg` sans extension, le
    remplacement ne correspond à rien, et la sonde exécute silencieusement
    `ffmpeg` avec des options `ffprobe`, ce qui rend une sortie vide plutôt
    qu'une erreur.
    """
    trouve = shutil.which("ffprobe")
    if trouve:
        return trouve
    binaire = ffmpeg()
    if not binaire:
        return None
    candidat = binaire.replace("ffmpeg.exe", "ffprobe.exe").replace(
        "ffmpeg.EXE", "ffprobe.exe")
    return candidat if os.path.exists(candidat) else None


def duree_s(video: str) -> float:
    """La durée du plan en secondes, ou 0.0 si la mesure échoue.

    Lue par ffprobe plutôt que déduite d'un nombre d'images et d'une
    cadence supposée : les plans sortent à 24 ou 25 im/s selon le graphe,
    et une déduction fausse ici décalerait toutes les extractions.
    """
    if not os.path.exists(video):
        return 0.0
    sonde = ffprobe()
    if not sonde:
        return 0.0
    try:
        sortie = subprocess.run(
            [sonde, "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", video],
            capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace",
        ).stdout.strip()
        return max(0.0, float(sortie))
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0.0


#: Où puiser dans le plan, en fraction de sa durée. Ni 0 ni 1 : un plan
#: qui ouvre ou ferme en fondu donnerait des images noires, qu'aucun
#: relecteur ne peut juger et qui condamneraient le plan à tort.
INSTANTS = (0.15, 0.50, 0.85)


def extraire(video: str, combien: int = 3) -> list[str]:
    """Quelques images réparties dans le plan.

    Trois et non une : un plan peut commencer juste et dériver. Prendre
    seulement la première image, c'est relire la couverture d'un livre.

    La première version demandait ces trois images au filtre `thumbnail`,
    qui choisit une image représentative **par lot** de cent. Un plan LTX
    en fait quarante-neuf : elle en rendait donc une seule, en silence,
    tout en documentant qu'elle en rendait trois. Le lot réduit à la
    longueur du plan n'a pas corrigé le défaut — les trois fichiers
    sortaient alors *octet pour octet identiques*, ce que seule une
    empreinte a révélé, les tailles se ressemblant déjà assez pour ne pas
    alerter.

    On demande donc chaque image à un instant précis, et une par appel :
    c'est vérifiable, et ça l'a été.
    """
    if not os.path.exists(video):
        return []

    # Une image fixe **est** son propre cadre. Sans ce cas, `duree_s` rend
    # zéro et la relecture répond « aucune image n'a pu être extraite » —
    # ce qui est vrai au pied de la lettre et faux sur le fond : les sept
    # références SDXL d'une production sont alors toutes `indetermine`,
    # donc jamais confrontées à leur consigne, alors que ce sont elles qui
    # décident du décor de tous les plans qui en découlent.
    from backend.studio.enchainement import IMAGES

    #
    # Tranché avant de chercher ffmpeg : rien n'est à extraire d'une image,
    # et l'exiger rendait `[]` sur toute machine sans ffmpeg (runner CI,
    # 2026-10-07) — la même référence `indetermine` par un autre chemin.
    if os.path.splitext(video)[1].lower() in IMAGES:
        return [video]

    binaire = ffmpeg()
    if not binaire:
        return []

    combien = max(1, min(combien, len(INSTANTS)))
    duree = duree_s(video)
    if duree <= 0:
        return []

    dossier = tempfile.mkdtemp(prefix="hermes_relecture_")
    cadres: list[str] = []
    for rang, fraction in enumerate(INSTANTS[:combien], 1):
        chemin = os.path.join(dossier, f"plan_{rang:03d}.png")
        try:
            subprocess.run(
                [binaire, "-y", "-loglevel", "error",
                 # `-ss` avant `-i` : ffmpeg cherche au lieu de décoder
                 # tout le plan depuis le début, trois fois de suite.
                 "-ss", f"{duree * fraction:.3f}", "-i", video,
                 "-frames:v", "1", chemin],
                capture_output=True, timeout=120, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            logger.debug("extraction impossible à %.2f", fraction, exc_info=True)
            continue
        if os.path.exists(chemin) and os.path.getsize(chemin) > 0:
            cadres.append(chemin)

    return cadres


def _oublier(cadre: str) -> None:
    """Efface une image jugée, et son dossier quand il est vide : `/tmp` est en RAM, 142 dossiers y restaient le 2026-12-29.
    Seulement ce qu'`extraire` a écrit : une image donnée par l'appelant n'est pas à nous."""
    dossier = os.path.dirname(cadre)
    if not os.path.basename(dossier).startswith("hermes_relecture_"):
        return
    try:
        os.unlink(cadre)
        os.rmdir(dossier)
    except OSError:
        pass   # d'autres images y attendent leur tour


def _interroger(modele: str, consigne: str, image: str, delai: float,
                num_ctx: Optional[int] = None) -> dict[str, Any]:
    """Une image, une question, au modèle du rôle vision.

    `LlamaCppClient` prend le bail et met le profil en service ; le bail
    rendu, le rendu suivant arrête ce llama-server resté sans bail avant de
    charger ses poids (`arbitrage._prendre_bail`). C'est ce qui remplace le
    `keep_alive: 0` d'Ollama : mesuré le 2026-08-30, un relecteur resté
    chargé faisait ramper le plan suivant (2 404 s sans aboutir).
    """
    import asyncio

    from backend.connectors.llamacpp_client import LlamaCppClient
    from backend.runtime.execution_lease import _executer

    with open(image, "rb") as f:
        img64 = base64.b64encode(f.read()).decode()

    async def _demander() -> str:
        client = LlamaCppClient(timeout=delai)
        try:
            # Pas de `max_tokens` : borné, un modèle qui raisonne rend une réponse vide.
            r = await asyncio.wait_for(client.chat(
                [{"role": "user", "content": QUESTION.format(consigne=consigne), "images": [img64]}],
                model=modele, num_ctx=num_ctx, think=False), timeout=delai)
            return r.content
        finally:
            await client.aclose()

    brut = (_executer(_demander) or "").strip()
    if not brut:
        return {"tronque": True}
    try:
        return json.loads(brut[brut.index("{"):brut.rindex("}") + 1])
    except (ValueError, json.JSONDecodeError):
        return {"illisible": brut[:160]}


def relire(video: str, consigne: str, *, modele: Optional[str] = None,
           images: int = 3, delai: float = 300.0,
           interroge: Optional[Callable[..., dict]] = None) -> Verdict:
    """Le plan correspond-il à sa consigne ?

    Le verdict est **conjonctif** : une seule image qui ne correspond pas
    condamne le plan. Un plan dont le tiers dérive n'est pas utilisable, et
    une moyenne le ferait passer.
    """
    cadres = extraire(video, images)
    if not cadres:
        return Verdict(raison="aucune image n'a pu être extraite du plan")

    poser = interroge or _interroger
    num_ctx: Optional[int] = None
    if modele is None:
        try:
            modele, num_ctx = modele_du_role()
        except Exception as e:
            return Verdict(raison=f"aucun modèle pour le rôle {ROLE} : {type(e).__name__}: {str(e)[:120]}")
    v = Verdict(images_vues=0)
    accords: list[bool] = []

    for cadre in cadres:
        try:
            r = poser(modele, consigne, cadre, delai, num_ctx)
        except Exception as e:
            v.raison = f"{type(e).__name__}: {str(e)[:120]}"
            continue
        finally:
            _oublier(cadre)

        if r.get("tronque"):
            v.raison = "la fenêtre du modèle s'est fermée avant sa conclusion"
            continue
        if r.get("illisible") is not None:
            v.raison = "réponse non analysable : " + str(r["illisible"])[:80]
            continue
        if not isinstance(r.get("matches"), bool):
            v.raison = "le modèle n'a pas rendu de verdict"
            continue

        v.images_vues += 1
        accords.append(bool(r["matches"]))
        v.confiance = max(v.confiance, int(r.get("confidence") or 0))
        for cle, cible in (("present", v.present), ("missing", v.manquant),
                           ("defects", v.defauts)):
            for x in (r.get(cle) or []):
                if isinstance(x, str) and x not in cible:
                    cible.append(x)

    if not accords:
        v.raison = v.raison or "aucune image n'a pu être jugée"
        return v

    v.correspond = all(accords)
    if not v.correspond:
        v.raison = (f"{accords.count(False)} image(s) sur {len(accords)} "
                    "ne correspondent pas")
    return v
