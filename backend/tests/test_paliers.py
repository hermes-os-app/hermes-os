"""Une flotte par palier, sans chiffre inventé (roadmap commerciale, phase 1.3).

Ce que ces tests empêchent : proposer à un acheteur un modèle que l'admission refusera ensuite, présenter comme
« mesurée » une empreinte relevée sur une autre carte, ou combler un trou par un modèle qui n'a jamais tenu le rôle.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from backend.runtime import paliers as p
from backend.runtime.resources.materiel import AMD, GIO, NVIDIA, Carte, Materiel

RACINE = Path(__file__).resolve().parents[2]

#: Le catalogue du dépôt, lu tel quel : `load_models_config` y superposerait les réglages de la machine qui teste.
DEPOT = yaml.safe_load((RACINE / "config" / "models.yaml").read_text(encoding="utf-8"))

REFERENCE = Materiel("Linux", "x86_64", "i5-13500", 20, 33384742912, None,
                     (Carte(AMD, "Navi 21", 17163091968, 575856640, "sysfs", "73bf", "c3"),))

CONFIG = {
    "roles": {"code": {"model": "gros"}, "standard": {"model": "moyen"}, "vision": {"model": "oeil"},
              "ocr": {"model": "petit"}, "embedding": {"model": "vecteurs", "resident_service": True, "num_ctx": 4096}},
    "routing": {"code_analysis": ["code", "standard"], "ocr": ["ocr"], "vision": ["vision"]},
    "llamacpp": {
        "gros": {"gguf": "gros.gguf", "vram_gb": 13.8, "ram_gb": 6.2, "cache_gb": 15.5, "context": 131072,
                 "lanceur": "strata.sh", "note": "mesuré"},
        "moyen": {"gguf": "moyen.gguf", "vram_gb": 14.0, "context": 131072, "note": "mesuré"},
        "moyen-64k": {"gguf": "moyen.gguf", "vram_gb": 9.9, "context": 65536},
        "moyen-16k": {"gguf": "moyen.gguf", "vram_gb": 6.0, "context": 16384, "note": "mesuré"},
        "oeil": {"gguf": "moyen.gguf", "mmproj": "yeux.gguf", "vram_gb": 13.1, "context": 131072, "note": "mesuré"},
        "petit": {"gguf": "petit.gguf", "vram_gb": 2.23, "context": 8192, "note": "mesuré"}},
}


def _par_role(materiel: Materiel, config=CONFIG) -> dict[str, p.Choix]:
    return {c.role: c for c in p.proposer(materiel, config).choix}


@pytest.mark.parametrize("vram, cle", [(0, "cpu"), (6.0, "cpu"), (7.996, "8"), (10.0, "8"), (11.99, "12"),
                                       (15.98, "16"), (23.99, "24"), (31.84, "32"), (47.5, "48"), (95.6, "96")])
def test_la_capacite_annoncee_n_est_jamais_la_valeur_vendue(vram, cle):
    """Une « 16 Go » annonce 15,98 Gio : un seuil à 16 la rangerait en 12."""
    assert p.palier_pour(vram).cle == cle


def test_un_palier_sans_modele_mesure_dit_a_calibrer():
    choix = _par_role(p.sur_le_papier(p.PALIERS[1]))
    assert choix["code"].statut == p.A_CALIBRER and not choix["code"].modele
    # 6 Gio tiendraient, mais à 16k l'agent n'aurait plus d'outils : ce n'est pas une solution.
    assert choix["standard"].statut == p.A_CALIBRER
    assert choix["ocr"].modele == "petit"


def test_le_meme_fichier_a_une_fenetre_plus_petite_sert_de_releve():
    choix = _par_role(p.sur_le_papier(p.PALIERS[2]))
    assert choix["standard"].modele == "moyen-64k"
    assert choix["code"].modele == "moyen-64k", "la relève du routage : code → standard"


def test_une_variante_sans_projecteur_ne_devient_pas_un_modele_de_vision():
    """Vu en écrivant ce module : Bonsai « Jarvis », même fichier, sans mmproj, proposé pour regarder des images."""
    assert _par_role(p.sur_le_papier(p.PALIERS[2]))["vision"].statut == p.A_CALIBRER


def test_une_empreinte_n_est_mesuree_que_sur_la_machine_des_mesures():
    assert _par_role(REFERENCE)["standard"].empreinte == p.MESUREE
    # Une 6800 XT porte le même identifiant PCI : la révision les distingue.
    xt = Materiel("Linux", "x86_64", "", 8, 32 * GIO, None, (Carte(AMD, "", 16 * GIO, 0, "sysfs", "73bf", "c1"),))
    assert _par_role(xt)["standard"].empreinte == p.ESTIMEE


def test_une_entree_sans_mesure_consignee_reste_estimee_meme_sur_la_reference():
    config = {**CONFIG, "roles": {"standard": {"model": "moyen-64k"}}}
    assert _par_role(REFERENCE, config)["standard"].empreinte == p.ESTIMEE


def test_sur_nvidia_le_strata_compile_ici_n_est_pas_propose():
    """Un lanceur `.sh` est compilé ici, pour AMD : le proposer à une RTX serait promettre un moteur qui n'existe pas."""
    rtx = p.sur_le_papier(p.PALIERS[3], constructeur=NVIDIA)
    assert _par_role(rtx)["code"].modele == "moyen"


def test_un_modele_a_experts_en_ram_respecte_la_reserve_du_pc():
    assert _par_role(replace(REFERENCE, ram_totale=32 * GIO))["code"].modele == "gros"
    assert _par_role(replace(REFERENCE, ram_totale=16 * GIO))["code"].modele == "moyen"


def test_un_moteur_compile_ici_ne_se_propose_a_aucune_autre_carte():
    """Un lanceur `.sh` pointe des fichiers de la machine de référence : toute autre Radeon sous Linux se le voyait proposer."""
    assert _par_role(p.sur_le_papier(p.PALIERS[3], ram_gio=32))["code"].modele == "moyen"


def test_un_modele_retire_du_catalogue_ne_passe_qu_en_dernier():
    llamacpp = {**CONFIG["llamacpp"], "gros": {**CONFIG["llamacpp"]["gros"], "available": False}}
    choix = _par_role(REFERENCE, {**CONFIG, "llamacpp": llamacpp})
    assert choix["code"].modele == "moyen" and choix["code"].servable
    seul = {**CONFIG, "routing": {}, "llamacpp": llamacpp}
    assert _par_role(REFERENCE, seul)["code"].servable is False


def test_un_modele_ecarte_ne_revient_pas_comme_releve():
    """Spark, écarté le 2026-11 pour ses réponses, réapparaissait sur une 8 Go par le chemin de la relève."""
    llamacpp = {**CONFIG["llamacpp"], "moyen-64k": {**CONFIG["llamacpp"]["moyen-64k"], "available": False}}
    choix = _par_role(p.sur_le_papier(p.PALIERS[2]), {**CONFIG, "llamacpp": llamacpp})
    assert choix["standard"].statut == p.A_CALIBRER


def test_un_resident_sur_processeur_vaut_a_tous_les_paliers():
    for palier in p.PALIERS:
        assert _par_role(p.sur_le_papier(palier))["embedding"].empreinte == p.PROCESSEUR


def test_la_reserve_de_ram_est_celle_de_l_admission():
    """La valeur par défaut, pas le réglage du PC qui lance les tests (2 Gio chez l'opérateur depuis le 2026-12-29)."""
    from backend.core.config import Settings

    assert p.RESERVE_RAM_GIO == Settings.model_fields["reserve_ram_gio"].default


def test_tout_ce_qui_est_propose_passe_l_admission_reelle():
    """Sur le vrai catalogue, palier par palier : une proposition que `DefaultAllocationPolicy` refuse est un mensonge."""
    from backend.runtime.resources.allocation_policy import DefaultAllocationPolicy
    from backend.runtime.resources.resource_models import GPUInfo, ResourceSnapshot, ResourceType

    regle = DefaultAllocationPolicy()
    for palier in p.PALIERS[1:]:
        flotte = p.proposer(p.sur_le_papier(palier), DEPOT)
        assert {c.role for c in flotte.choix} == set(DEPOT["roles"])
        total, repos = int(palier.vram_gio * GIO), int(p.REPOS_GIO * GIO)
        releve = ResourceSnapshot(ResourceType.VRAM, total, repos, total - repos)
        carte = GPUInfo(vram_total_bytes=total, vram_used_bytes=repos, vram_free_bytes=total - repos)
        for c in flotte.choix:
            if c.statut == p.RETENU and c.vram_gio:
                assert regle.can_allocate(releve, carte, int(c.vram_gio * GIO)).success, (palier.cle, c)
