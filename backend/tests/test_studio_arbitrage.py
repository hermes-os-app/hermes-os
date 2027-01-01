"""Qui occupe la carte, et ce qui arrive quand on se trompe (HOS-190).

Le défaut que l'arbitrage empêche ne se manifeste **jamais** comme une
erreur. ROCm ne lève pas quand une allocation dépasse la VRAM : il complète
en mémoire système. Mesuré le 2026-08-27 sur cette machine, attention à
16 384 jetons — 3 226 ms en débordement contre 187 ms sur la carte, résultat
identique, journal muet.

Ces tests portent donc moins sur le chemin heureux que sur les trois façons
de croire à tort que la carte est libre : le verrou qu'on n'a pas obtenu, le
déchargement qui n'a rien rendu, et la sonde qui n'a rien mesuré.
"""

from __future__ import annotations

import threading

import pytest
from types import SimpleNamespace

from backend.runtime.execution_lease import BailRefuse
from backend.studio import arbitrage
from backend.studio.arbitrage import (
    Occupation,
    carte_reservee,
    vram_libre_octets,
)

GIO = 2**30


class FauxOrdonnanceur:
    """L'ordonnanceur des baux, sans carte : ce qu'il accorde, refuse et reprend."""

    def __init__(self, refuse: bool = False, tenu: object = None):
        self.refuse, self.tenu = refuse, tenu
        self.accordes: list[dict] = []
        self.liberes: list[object] = []

    def accorder(self, **demande):
        if self.refuse:
            raise BailRefuse("une mission tient la carte")
        self.accordes.append(demande)
        return object()

    def liberer(self, bail):
        self.liberes.append(bail)

    def llama_server_tenu(self):
        return self.tenu


@pytest.fixture(autouse=True)
def _ordonnanceur(monkeypatch):
    faux = FauxOrdonnanceur()
    monkeypatch.setattr(arbitrage, "_ordonnanceur_par_defaut", lambda: faux)
    return faux


def test_la_carte_libre_ne_decharge_rien():
    """Assez de place : personne ne doit être dérangé.

    Décharger « par précaution » coûterait le rechargement du modèle de
    mission — plusieurs dizaines de secondes — pour rien.
    """
    appels: list[str] = []
    with carte_reservee(
        4 * GIO,
        sonde_vram=lambda: 15 * GIO,
        sonde_residents=lambda: ["gpt-oss-20b-128k"],
        decharge=lambda m: appels.append(m) or True,
    ) as occ:
        assert occ.obtenu
        assert occ.modeles_decharges == []
        assert not occ.liberation_douteuse
    assert appels == [], "un modèle a été déchargé alors que la place suffisait"


def test_la_carte_pleine_decharge_puis_verifie():
    """Le chemin nominal : on libère, et on constate que c'est libéré."""
    etat = {"libre": 2 * GIO}

    def decharge(modele: str) -> bool:
        etat["libre"] = 15 * GIO
        return True

    with carte_reservee(
        11 * GIO,
        sonde_vram=lambda: etat["libre"],
        sonde_residents=lambda: ["gpt-oss-20b-128k"],
        decharge=decharge,
        pause_s=0,
    ) as occ:
        assert occ.modeles_decharges == ["gpt-oss-20b-128k"]
        assert not occ.liberation_douteuse
        assert occ.libere_octets == 13 * GIO


def test_un_dechargement_sans_effet_est_signale_et_non_avale():
    """Le cas qui compte.

    Ollama rend `success: true` dès que la requête aboutit, pas quand la
    mémoire est rendue. Un arbitrage qui s'en contenterait laisserait
    partir un rendu qui déborde — c'est-à-dire dix-sept fois plus lent,
    sans erreur, et attribué au modèle plutôt qu'à la mémoire.
    """
    with carte_reservee(
        11 * GIO,
        sonde_vram=lambda: 2 * GIO,           # rien n'a bougé
        sonde_residents=lambda: ["un-modele"],
        decharge=lambda m: True,               # le serveur a dit oui
        pause_s=0,
    ) as occ:
        assert occ.obtenu
        assert occ.modeles_decharges == ["un-modele"]
        assert occ.liberation_douteuse, (
            "un déchargement sans effet a été pris pour un succès : c'est "
            "exactement le succès sur parole que ce projet refuse"
        )
        assert "2.00" in occ.detail and "11.00" in occ.detail


def test_une_sonde_muette_ne_declare_pas_la_carte_pleine():
    """Zéro veut dire « non mesuré », jamais « rien de libre ».

    Confondre les deux ferait décharger le modèle de mission à chaque
    rendu sur une machine où la sonde ne répond pas — un remède pire que
    le mal.
    """
    appels: list[str] = []
    with carte_reservee(
        11 * GIO,
        sonde_vram=lambda: 0,                  # non mesurable
        sonde_residents=lambda: ["gpt-oss"],
        decharge=lambda m: appels.append(m) or True,
        pause_s=0,
    ) as occ:
        assert occ.obtenu
        assert not occ.liberation_douteuse, (
            "une mesure absente a été lue comme une mémoire pleine"
        )
    assert appels == []


def test_deux_travaux_lourds_ne_partagent_pas_la_carte():
    """Le verrou est la raison d'être du module.

    Sans lui, deux rendus concurrents allouent chacun 10,73 Gio de poids
    sur une carte de 15,98 — et ROCm les sert tous les deux, en mémoire
    système.
    """
    dedans = threading.Event()
    relacher = threading.Event()
    second: dict = {}

    def premier():
        with carte_reservee(GIO, sonde_vram=lambda: 15 * GIO) as occ:
            assert occ.obtenu
            dedans.set()
            relacher.wait(timeout=5)

    fil = threading.Thread(target=premier, daemon=True)
    fil.start()
    assert dedans.wait(timeout=5)

    with carte_reservee(GIO, sonde_vram=lambda: 15 * GIO) as occ:
        second["obtenu"] = occ.obtenu
        second["detail"] = occ.detail

    relacher.set()
    fil.join(timeout=5)

    assert second["obtenu"] is False
    assert "réservée" in second["detail"]


def test_le_verrou_est_rendu_meme_si_le_travail_echoue():
    """Un rendu qui lève ne doit pas confisquer la carte.

    Le mode de panne serait silencieux et durable : plus aucun rendu ne
    passerait jusqu'au redémarrage, sans que rien n'explique pourquoi.
    """
    try:
        with carte_reservee(GIO, sonde_vram=lambda: 15 * GIO):
            raise RuntimeError("le rendu a échoué")
    except RuntimeError:
        pass

    with carte_reservee(GIO, sonde_vram=lambda: 15 * GIO) as occ:
        assert occ.obtenu, "le verrou n'a pas été rendu après une exception"


def test_les_sondes_reelles_ne_levent_jamais():
    """Sur une machine sans GPU ni Ollama, elles rendent zéro et une liste
    vide — un Studio Center doit pouvoir afficher « indisponible » au lieu
    de planter."""
    assert isinstance(vram_libre_octets(), int)


def test_occupation_refusee_ne_pretend_rien_avoir_libere():
    occ = Occupation(obtenu=False, detail="occupée")
    assert occ.modeles_decharges == []
    assert occ.libere_octets == 0


def test_un_rendu_prend_un_bail_hors_llama_server(_ordonnanceur):
    """Avant le 2026-11-14, un rendu ne prenait qu'un verrou de processus : il
    partait pendant qu'une mission, Jarvis ou la Factory tenait la carte."""
    with carte_reservee(9 * GIO, sonde_vram=lambda: 15 * GIO) as occ:
        assert occ.obtenu
    demande = _ordonnanceur.accordes[0]
    assert demande["runtime_id"] == "comfyui" and demande["resource_bytes"] == 9 * GIO
    assert len(_ordonnanceur.liberes) == 1


def test_un_bail_refuse_refuse_le_rendu_et_rend_le_verrou(monkeypatch):
    refuse = FauxOrdonnanceur(refuse=True, tenu=object())
    with carte_reservee(9 * GIO, ordonnanceur=refuse) as occ:
        assert not occ.obtenu and "mission" in occ.detail
    assert refuse.liberes == []
    with carte_reservee(GIO, sonde_vram=lambda: 15 * GIO) as occ:
        assert occ.obtenu, "le verrou est resté pris après un refus"


def test_comfyui_rend_ses_poids_avant_que_le_bail_parte(_ordonnanceur):
    """ComfyUI garde ses poids entre deux graphes : un bail rendu sur une carte
    encore pleine ferait déborder le modèle suivant sans erreur."""
    ordre: list[str] = []
    _ordonnanceur.liberer = lambda b: ordre.append("bail")
    with carte_reservee(GIO, sonde_vram=lambda: 15 * GIO, rendre=lambda: ordre.append("free")):
        pass
    assert ordre == ["free", "bail"]


def test_un_llama_server_sans_bail_est_rendu_avant_d_attendre(monkeypatch):
    """Le 2026-11-18, le relecteur restait chargé après chaque plan de nuit : le plan suivant attendait quinze
    minutes un bail que rien ne rendrait, puis seulement arrêtait le serveur. Il doit l'arrêter tout de suite."""
    attentes, arrets = [], []

    class Ordo(FauxOrdonnanceur):
        def accorder(self, **demande):
            attentes.append(demande["attente_s"])
            if not arrets:
                raise BailRefuse("carte pleine")
            return object()

    from backend.runtime import execution_lease, llamacpp_server
    monkeypatch.setattr(execution_lease, "_executer", lambda f: f())
    monkeypatch.setattr(llamacpp_server, "get_llamacpp_server_manager",
                        lambda: SimpleNamespace(stop=lambda: arrets.append(1)))
    bail, refus = arbitrage._prendre_bail(GIO, 900.0, Ordo())
    assert bail is not None and refus == ""
    assert attentes[0] <= 5.0 and arrets == [1]


def test_un_bail_tenu_est_attendu_sans_arreter_son_serveur(monkeypatch):
    attentes = []

    class Ordo(FauxOrdonnanceur):
        def accorder(self, **demande):
            attentes.append(demande["attente_s"])
            if len(attentes) == 1:
                raise BailRefuse("une mission tient la carte")
            return object()

    from backend.runtime import llamacpp_server
    monkeypatch.setattr(llamacpp_server, "get_llamacpp_server_manager",
                        lambda: pytest.fail("le serveur d'une mission en cours a été arrêté"))
    bail, _ = arbitrage._prendre_bail(GIO, 900.0, Ordo(tenu=object()))
    assert bail is not None and attentes == [5.0, 5.0]


def test_un_modele_delaisse_pendant_l_attente_est_rendu(monkeypatch):
    """2026-12-26 : la voix du briefing a demandé la carte pendant un tour de chat. Le tour fini, son modèle restait chargé,
    et la voix attendait quinze minutes un bail que rien ne rendrait."""
    essais, arrets = [], []

    class Ordo(FauxOrdonnanceur):
        def accorder(self, **demande):
            essais.append(1)
            if not arrets:
                raise BailRefuse("carte pleine")
            return object()

        def llama_server_tenu(self):
            return object() if len(essais) < 3 else None

    from backend.runtime import execution_lease, llamacpp_server
    monkeypatch.setattr(arbitrage.time, "sleep", lambda s: None)
    monkeypatch.setattr(execution_lease, "_executer", lambda f: f())
    monkeypatch.setattr(llamacpp_server, "get_llamacpp_server_manager",
                        lambda: SimpleNamespace(stop=lambda: arrets.append(len(essais))))
    bail, _ = arbitrage._prendre_bail(GIO, 900.0, Ordo())
    assert bail is not None and arrets == [3] and len(essais) == 4
