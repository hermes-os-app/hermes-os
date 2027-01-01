"""Le Studio sur 8 Go (2026-12-23) : mêmes graphes que la chaîne complète, chargeurs et tailles changés."""
import json

import pytest

from backend.studio import profil_leger, reglages, workflows


@pytest.fixture
def leger(monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_PROFIL", "leger")


def test_sans_reglage_une_carte_de_8_go_prend_le_profil_leger(monkeypatch):
    from types import SimpleNamespace

    from backend.runtime.resources import materiel

    monkeypatch.delenv("HERMES_STUDIO_PROFIL", raising=False)
    for vram, attendu in ((8, True), (16, False), (None, False)):
        profil_leger._detecte.cache_clear()
        carte = SimpleNamespace(vram_totale=vram and vram * 1024**3)
        monkeypatch.setattr(materiel, "detecter", lambda c=carte: SimpleNamespace(carte_de_service=c))
        assert profil_leger.actif() is attendu
    profil_leger._detecte.cache_clear()


@pytest.mark.parametrize("nom", profil_leger.WORKFLOWS)
def test_aucun_lien_ne_pointe_vers_un_noeud_retire(leger, nom):
    graphe = workflows._charger(nom)
    perdus = [(i, k) for i, n in graphe.items() for k, v in n["inputs"].items()
              if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in graphe]
    assert perdus == []


@pytest.mark.parametrize("nom", profil_leger.WORKFLOWS)
def test_rien_de_propre_a_la_carte_amd_ne_part_sur_une_rtx(leger, nom):
    classes = {n["class_type"] for n in workflows._charger(nom).values()}
    assert not classes & {"RDNA2Attention", "OTUNetLoaderW8A8"}


def test_chaque_modele_demande_est_installe_par_l_installeur(leger):
    fournis = {m.fichier for m in (*profil_leger.MODELES, *profil_leger.MODELES_LTX)} | {"wan2.2_vae.safetensors"}  # retiré par `finir` avec FlashDecoder
    for nom in profil_leger.WORKFLOWS:
        assert set(workflows.fichiers_requis(workflows._charger(nom))) <= fournis


def test_aucun_fichier_hors_de_l_installeur_n_est_ajoute_d_office(leger):
    """La LoRA Sharp Details, défaut des images clés de l'opérateur, faisait refuser chaque rendu d'une machine neuve."""
    fournis = {m.fichier for m in profil_leger.MODELES}
    for nom, vals in (("h3_image_cle", {"reference_1": "a.png"}), ("h3_brouillon", {"premiere_image": "a.png"}), ("krea2_image", {}),
                      ("recavsr", {"video": "a.mp4"})):
        assert set(workflows.fichiers_requis(workflows.composer(nom, "un essai", **vals))) <= fournis


def test_l_ecran_propose_les_modeles_du_profil(leger, tmp_path):
    for m in profil_leger.MODELES:
        (tmp_path / m.dossier).mkdir(exist_ok=True)
        (tmp_path / m.dossier / m.fichier).touch()
    catalogue = workflows.catalogue(str(tmp_path))
    assert set(catalogue) == set(profil_leger.WORKFLOWS)
    assert profil_leger.VIDEO in catalogue["h3_brouillon"]["parametres"]["modele"]["choix"]
    assert profil_leger.IMAGE_CLE in catalogue["h3_image_cle"]["parametres"]["modele"]["choix"]
    assert catalogue["h3_brouillon"]["tailles"][0]["largeur"] == 480


def test_une_lora_choisie_s_ajoute_apres_la_turbo(leger):
    graphe = workflows.composer("h3_brouillon", "un essai", premiere_image="a.png", loras=[{"nom": "style.safetensors", "force": 0.8}])
    ajoutees = [n for n in graphe.values() if n["inputs"].get("lora_name") == "style.safetensors"]
    assert len(ajoutees) == 1 and graphe[ajoutees[0]["inputs"]["model"][0]]["inputs"]["lora_name"] == profil_leger.TURBO


def test_la_chaine_complete_ne_change_pas(monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_PROFIL", "complet")
    for nom in workflows.lister():
        assert workflows._charger(nom) == json.loads((workflows.DOSSIER / f"{nom}.api.json").read_text(encoding="utf-8"))


def test_h3_ne_s_installe_pas_sans_accord_a_part():
    """Sa licence exclut l'Union européenne : l'accepter avec les autres ne suffit pas."""
    from installer import studio_windows

    sans = {f.local for _, f in studio_windows.fichiers(h3=False)}
    assert sans and not any("h3" in f.lower() for f in sans)
    assert all(len(f.sha256) == 64 and f.octets for _, f in studio_windows.fichiers())
