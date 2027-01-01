"""Ce que chaque moteur de synthèse sait faire — mesuré, jamais supposé.

## Pourquoi ce module

Avant lui, le frontend décidait seul des contrôles à montrer : débit et
hauteur étaient toujours affichés, alors que Piper (retiré depuis) ignorait le débit et
qu'aucun moteur n'applique la hauteur. La liste des voix, des langues et des
fonctions vivait à trois endroits, qui divergeaient. Un moteur annonce
maintenant **ses** capacités, et `/voice/state` les transporte : l'interface
n'a plus de liste à tenir.

## Statuts

`disponible` n'est rendu que si le chemin de synthèse peut réellement
tourner (bibliothèque **et** tous les fichiers que le chargement ouvre).
`dependance_manquante` distingue « il manque un paquet ou un modèle » de
`erreur` (il est là et il a échoué) et de `non_verifie` (on n'a pas regardé).
Aucun statut n'est déduit de l'absence d'une mesure.

Rien ici ne charge un modèle : un rapport de capacités qui paierait neuf
secondes de chargement ne serait plus appelé.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from typing import Any

logger = logging.getLogger("hermes_os.voice")

STATUTS = ("disponible", "indisponible", "dependance_manquante", "installation",
           "initialisation", "erreur", "non_verifie")


@dataclass
class CapacitesMoteur:
    """Les fonctions que le moteur **applique réellement**.

    Un paramètre accepté puis ignoré est `False` : l'interface le désactive
    et dit pourquoi, au lieu de promettre un réglage sans effet.
    """

    debit: bool = False
    hauteur: bool = False
    style: bool = False
    streaming: bool = False
    annulation: bool = False
    voix_predefinies: bool = True
    conception: bool = False   # créer une voix depuis une description
    clonage: bool = False      # créer une voix depuis un échantillon
    #: Codes courts (`fr`, `en`…) que le moteur sait lire. Une langue hors de
    #: cette liste n'est pas « presque supportée » : elle est annoncée comme
    #: un repli, jamais comme une réussite.
    langues: list[str] = field(default_factory=list)


@dataclass
class EtatMoteur:
    id: str
    nom: str
    genre: str                 # "synthese"
    ou: str                    # "serveur"
    statut: str
    detail: str
    capacites: CapacitesMoteur
    #: Ce que le moteur ne peut pas faire, dit en une phrase par fonction —
    #: texte affiché tel quel à côté du contrôle désactivé.
    limites: dict[str, str] = field(default_factory=dict)

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


def _etat_pocket() -> EtatMoteur:
    """Pocket TTS, seul moteur du chat et de Jarvis : les voix des profils, et la voix toute faite de Kyutai."""
    from backend.voice import pocket_tts

    manque, detail = pocket_tts.statut()
    pretes = pocket_tts.voix_pretes()
    if manque != "dependance_manquante":
        manque, detail = ("disponible", "Pocket TTS sur CPU : 0 de VRAM.") if pretes else ("non_verifie", "installé, aucune voix prête")
    return EtatMoteur(
        id="pocket_tts", nom="Pocket TTS (Kyutai)", genre="synthese", ou="serveur",
        statut=manque, detail=detail,
        capacites=CapacitesMoteur(clonage=True, debit=True, voix_predefinies=True, langues=pocket_tts.langues() or ["fr"]),
        limites={"hauteur": "Pocket TTS n'expose pas de réglage de hauteur.",
                 "streaming": "Le WAV complet est construit avant d'être servi.",
                 "voix": "Parle avec un profil dont l'empreinte est prête, ou avec la voix toute faite."})


def etats_synthese() -> list[EtatMoteur]:
    """Les moteurs de synthèse, l'un après l'autre, sans rien charger."""
    return [_etat_pocket()]


def etat_de(identifiant: str) -> EtatMoteur | None:
    """L'état du moteur d'une voix `famille/nom`."""
    famille = (identifiant or "").partition("/")[0]
    return _etat_pocket() if famille in ("profil", "pocket") else None


@dataclass
class Choix:
    """La voix qui va parler, et ce qui s'est passé pour en arriver là."""

    fournisseur: Any | None
    #: La voix que les préférences demandaient.
    voulue: str
    #: Pourquoi une autre voix a parlé ; `None` si c'est celle demandée.
    repli: str | None
    #: La langue réellement prononcée, et pourquoi elle diffère de la demande.
    langue: str
    langue_repli: str | None
    #: Le contexte appliqué (voir `contextes.appliquer`), sinon `None`.
    contexte: dict | None = None


def choisir_synthese(preferences: Any) -> Choix:
    """Résoudre la voix et la langue de **synthèse** à partir des préférences
    persistées — et dire tout repli, qui n'était auparavant visible nulle part
    (`synthese_choisie` changeait de voix sans un mot)."""
    from backend.voice import locale

    voulue = locale.construire_synthese(preferences.voix_serveur, preferences.debit)
    etat = etat_de(preferences.voix_serveur)
    if voulue.is_available():
        fournisseur, repli, nom = voulue, None, preferences.voix_serveur
    else:
        fournisseur = locale.voix_de_secours(preferences.voix_serveur, preferences.debit)
        # Un moteur en ordre dont une voix manque : c'est la voix qu'il faut nommer, pas l'état du moteur.
        raison = etat.detail if etat and fournisseur is None else "cette voix n'est pas prête"
        repli = f"{preferences.voix_serveur} indisponible ({raison})" if fournisseur else None
        nom = fournisseur.get_name() if fournisseur else preferences.voix_serveur
    langue = preferences.langue_synthese[:2].lower()
    pris = etat_de(nom)
    langues = pris.capacites.langues if pris else []
    if langues and langue not in langues:
        return Choix(fournisseur, preferences.voix_serveur, repli,
                     langues[0] if "fr" not in langues else "fr",
                     f"{langue} non prise en charge par {pris.nom}")
    if fournisseur is not None and repli is None and fournisseur._empreinte(langue) is None:
        repli = f"{nom} ne parle pas cette langue : la voix toute faite la lit"
    return Choix(fournisseur, preferences.voix_serveur, repli, langue, None)


def etats_creation() -> list[EtatMoteur]:
    """Les moteurs qui **créent** des voix (jamais ceux du chat vocal).

    Qwen3-TTS : à la demande, sous bail, jamais résident. Pocket TTS, qui parle avec ces voix, est dans
    `etats_synthese`."""
    from backend.voice import qwen3tts

    statut, detail = qwen3tts.statut()
    return [
        EtatMoteur(
            id="qwen3_tts", nom="Qwen3-TTS", genre="creation", ou="serveur",
            statut=statut, detail=detail,
            capacites=CapacitesMoteur(voix_predefinies=False, conception=True, clonage=True,
                                      langues=["fr", "en"]),
            limites={"residence": "Démarre pour une création puis s'arrête (bail GPU).",
                     "chat_vocal": "N'est jamais utilisé pour la conversation vocale."},
        ),
    ]
