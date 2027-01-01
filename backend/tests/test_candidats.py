"""De la veille à l'essai (audit E8) : savoir avant de télécharger, essayer la nuit, garder la réponse brute."""
from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from backend.candidats import essai, fiche, suivi

GIO = fiche.GIO
DEPOT = {"tags": ["gguf", "license:apache-2.0"], "cardData": {}, "gated": False, "gguf": {"architecture": "qwen2moe", "context_length": 262144},
         "siblings": [{"rfilename": "M-BF16-00001-of-00002.gguf", "size": 30 * GIO}, {"rfilename": "M-BF16-00002-of-00002.gguf", "size": 30 * GIO},
                      {"rfilename": "M-Q8_0.gguf", "size": 20 * GIO}, {"rfilename": "M-UD-IQ3_S.gguf", "size": 12 * GIO}, {"rfilename": "M-Q2_K.gguf", "size": 9 * GIO},
                      {"rfilename": "mmproj-F16.gguf", "size": GIO}, {"rfilename": "README.md", "size": 10}]}


@pytest.fixture(autouse=True)
def _etat(tmp_path, monkeypatch):
    monkeypatch.setattr(suivi, "_fichier", lambda: tmp_path / "suivi.json")
    monkeypatch.setattr(suivi, "dossier_des_modeles", lambda: tmp_path / "modeles")


def test_la_fiche_regroupe_les_morceaux_et_conseille_le_plus_gros_qui_tient():
    f = fiche.fiche("a/m", 16 * GIO, lambda *_: DEPOT)
    assert [(x["quant"], x["gio"], x["tient"]) for x in f["fichiers"]] == [("BF16", 60.0, False), ("Q8_0", 20.0, False), ("UD-IQ3_S", 12.0, True), ("Q2_K", 9.0, True)]
    assert len(f["fichiers"][0]["morceaux"]) == 2
    assert f["conseille"] == "M-UD-IQ3_S.gguf" and f["licence"] == {"nom": "apache-2.0", "libre": True}


def test_un_modele_que_le_moteur_ne_connait_pas_n_est_pas_telecharge(tmp_path, monkeypatch):
    """Nemotron Dory 2.0 (2026-12-22) : 7,7 Go à télécharger, et un refus à l'ouverture."""
    moteur = tmp_path / "bin" / "llama-server"
    moteur.parent.mkdir()
    moteur.write_bytes(b"\0qwen2moe\0lfm2moe\0")
    assert fiche.moteur_connait("qwen2moe", str(moteur)) is True
    assert fiche.moteur_connait("dory2", str(moteur)) is False
    moteur.write_bytes(b"un binaire qui ne nomme rien")
    assert fiche.moteur_connait("dory2", str(moteur)) is None  # illisible : on ne conclut pas

    c = suivi.garder("Dory")
    suivi._changer(c["id"], fiche={"connue": False, "fichiers": [{"nom": "x.gguf", "tient": True}]})
    with pytest.raises(suivi.SuiviRefuse, match="ne connaît pas"):
        suivi.programmer(c["id"], "x.gguf")


def test_le_nom_d_une_page_ou_d_une_phrase_devient_une_recherche():
    assert fiche.nom_de_recherche("https://huggingface.co/nvidia/Dory-GGUF") == "nvidia/Dory-GGUF"
    vues = []

    def lire(chemin, params):
        vues.append(params["search"])
        return [] if len(vues) == 1 else [{"id": "nvidia/Dory2.0-GGUF", "downloads": 3}]
    assert fiche.chercher("Nemotron Labs Dory 2.0 (4B)", lire)[0]["depot"] == "nvidia/Dory2.0-GGUF"
    assert vues[1] == "Nemotron Labs Dory"


def test_les_epreuves_se_verifient_et_gardent_la_reponse_brute():
    """Un échec se relit avant d'y croire : cinq défauts de mesure sur huit produisaient de faux échecs."""
    def demander(base, corps, delai=0):
        q = corps["messages"][0]["content"]
        rep = "48213" if "coffre" in q else "5B + 5 = 45, donc B = 8.\n\n21" if "rendus" in q else '{"ville": "Lyon", "habitants": 520000}' if "Lyon" in q \
            else "Un index est une structure qui accélère la recherche dans la table. Il évite de lire les lignes une par une."
        m = {"content": rep}
        if corps.get("tools"):
            m = {"content": "", "tool_calls": [{"function": {"name": "lire_fichier", "arguments": '{"chemin": "src/main.py"}'}}]}
        return {"choices": [{"message": m, "finish_reason": "stop"}]}
    notes = essai.epreuves("", demander)
    assert [n["reussi"] for n in notes] == [True] * 5
    assert "21" in notes[2]["reponse"] and "lire_fichier" in notes[3]["reponse"]

    def panne(*a, **k):
        raise TimeoutError("240 s")
    assert all(not n["reussi"] and "240 s" in n["reponse"] for n in essai.epreuves("", panne))


def test_pas_de_telechargement_qui_remplirait_le_disque(tmp_path, monkeypatch):
    monkeypatch.setattr(essai.shutil, "disk_usage", lambda d: SimpleNamespace(free=25 * GIO))
    with pytest.raises(essai.EssaiImpossible, match="pas assez de place"):
        essai.telecharger("a/m", ["m.gguf"], 10 * GIO, tmp_path / "d")


def test_la_carte_prise_ne_lance_rien(tmp_path, monkeypatch):
    f = tmp_path / "m.gguf"
    f.write_bytes(b"GGUF")
    monkeypatch.setattr(essai.subprocess, "Popen", lambda *a, **k: pytest.fail("lancé sans la carte"))
    with pytest.raises(essai.EssaiImpossible, match="la carte est prise"):
        essai.mesurer(f, tmp_path / "j", reserver=lambda o: nullcontext(SimpleNamespace(obtenu=False, detail="un rendu tourne")))


def test_un_essai_echoue_se_dit_et_un_redemarrage_le_reprogramme(monkeypatch):
    c = suivi.garder("Dory")
    suivi._changer(c["id"], fiche={"depot": "a/m", "fichiers": []}, choisi={"morceaux": ["m.gguf"], "octets": 1}, etat="nuit")
    monkeypatch.setattr(essai, "telecharger", lambda *a, **k: (_ for _ in ()).throw(essai.EssaiImpossible("pas assez de place")))
    assert suivi.essayer(c["id"])["etat"] == "echec"
    assert suivi.lister()[0]["erreur"] == "pas assez de place"
    suivi._changer(c["id"], etat="essai")
    suivi.rattraper()
    assert suivi.lister()[0]["etat"] == "nuit"


def test_la_cause_du_refus_est_la_premiere_erreur():
    j = "0.00 I srv load\n0.01 E llama_model_load: error loading model: unknown model architecture: 'dory2'\n0.02 E srv exiting due to model loading error"
    assert "unknown model architecture: 'dory2'" in essai.cause_du_refus(j)


def test_le_verdict():
    m = lambda n, v: {"ecriture_tok_s": v, "epreuves": [{"reussi": i < n} for i in range(5)]}  # noqa: E731
    assert essai.verdict(m(5, 60)).startswith("À passer")
    assert essai.verdict(m(3, 60)).startswith("Moyen")
    assert essai.verdict(m(5, 4)) == "Trop lent ici" and essai.verdict(m(1, 60)) == "Pas assez fiable"
