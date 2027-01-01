"""Dictionnaire, contextes, laboratoire A/B, diagnostics (Voice Center, passe 3)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.voice import contextes, prononciation as pr
from backend.voice import routes as vr


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(vr.router)
    return TestClient(app)


def regle(motif, rempl, **kw):
    return {"motif": motif, "remplacement": rempl, **kw}


# -- dictionnaire --------------------------------------------------------

def test_une_seule_passe_ne_boucle_ni_ne_chaine():
    """A→B et B→A : chaque remplacement n'est jamais relu par une autre règle."""
    regles = pr.valider([regle("Hermes", "Ermès"), regle("Ermès", "Hermes")])
    assert pr.appliquer("Hermes et Ermès", "fr", regles) == "Ermès et Hermes"


def test_le_motif_est_un_litteral_pas_une_expression():
    regles = pr.valider([regle("a.*b", "X")])
    assert pr.appliquer("a.*b et aXXb", "fr", regles) == "X et aXXb"


def test_mot_entier_et_casse_et_langue():
    regles = pr.valider([regle("API", "a p i", langue="fr"), regle("ok", "d'accord", langue="en", mot_entier=False)])
    assert pr.appliquer("une api, rapide", "fr", regles) == "une a p i, rapide"
    assert pr.appliquer("une api", "en", regles) == "une api"
    assert pr.appliquer("look", "en", regles) == "lod'accord"


def test_la_premiere_regle_gagne_au_meme_endroit():
    regles = pr.valider([regle("New York", "Niou Yorke"), regle("New", "Neuf")])
    assert pr.appliquer("New York", "en", regles) == "Niou Yorke"


@pytest.mark.parametrize("mauvais", [
    "pas une liste", [{"motif": "", "remplacement": "x"}], [{"motif": "a"}],
    [regle("a", "b"), regle("A", "c")], [regle("a" * 61, "x")], [regle("a", "x", langue="zz")],
    [regle(str(i), "x") for i in range(201)],
])
def test_regles_invalides_refusees(mauvais):
    with pytest.raises(pr.RegleInvalide):
        pr.valider(mauvais)


def test_le_dictionnaire_ne_reecrit_que_le_texte_lu(client, monkeypatch):
    """Le texte de l'appelant (historique) n'est pas touché : seul l'argument de
    `synthesize` change."""
    client.put("/voice/prononciation", json={"regles": [regle("GPU", "gé pé u")]})
    vus = []

    class Faux:
        def is_available(self): return True
        def get_name(self): return "faux"
        def synthesize(self, texte, voix, langue):
            vus.append(texte)
            return b"RIFF"

    from backend.voice import moteurs
    monkeypatch.setattr(vr, "_choix_de_voix", lambda contexte=None: moteurs.Choix(Faux(), "x", None, "fr", None))
    texte = "Le GPU chauffe"
    assert client.post("/voice/speak", json={"texte": texte}).status_code == 200
    assert vus == ["Le gé pé u chauffe"]


def test_dictionnaire_corrompu_se_dit(client, tmp_path):
    (tmp_path / "voix").mkdir(exist_ok=True)
    (tmp_path / "voix" / "prononciation.json").write_text("{tronqué")
    assert "illisible" in client.get("/voice/prononciation").json()["erreur"]


def test_revision_perimee_du_dictionnaire(client):
    client.put("/voice/prononciation", json={"regles": [regle("a", "b")]})
    r = client.put("/voice/prononciation", json={"regles": [], "revision_attendue": 0})
    assert r.status_code == 422 and "ailleurs" in r.json()["detail"]


# -- contextes -----------------------------------------------------------

def test_un_contexte_inconnu_n_est_pas_lu_comme_quotidien():
    with pytest.raises(contextes.ContexteInvalide):
        contextes.appliquer("noct", object())


def test_un_contexte_change_voix_et_debit_sans_deviner(client):
    from backend.voice.preferences import lire
    base = lire()
    assert contextes.appliquer(None, base) == (base, None)
    client.put("/voice/contextes", json={"contextes": {"nuit": {"voix_serveur": "pocket/alba", "debit": 0.8}}})
    p, info = contextes.appliquer("nuit", base)
    assert p.voix_serveur == "pocket/alba" and p.debit == 0.8
    assert info["change"] == ["debit", "voix_serveur"] and info["profil_applique"] is False


@pytest.mark.parametrize("corps", [
    {"jour": {}}, {"nuit": {"voix_serveur": "pocket/../../x"}}, {"nuit": {"debit": 9}},
    {"nuit": {"profil_id": "0" * 32}},
])
def test_contextes_invalides(client, corps):
    assert client.put("/voice/contextes", json={"contextes": corps}).status_code in (404, 422)


def test_un_profil_cite_par_un_contexte_ne_se_supprime_pas(client):
    p = client.post("/voice/profils", json={"nom": "A", "origine": "description", "description": "x"}).json()["profil"]
    client.post("/voice/profils", json={"nom": "B", "origine": "description", "description": "x"})
    client.put("/voice/contextes", json={"contextes": {"alerte": {"profil_id": p["id"]}}})
    r = client.delete(f"/voice/profils/{p['id']}")
    assert r.status_code == 409 and "contexte" in r.json()["detail"]


# -- labo et diagnostics -------------------------------------------------

def test_labo_valide_ses_entrees(client):
    assert client.post("/voice/labo", json={"texte": "", "a": {}, "b": {}}).status_code == 422
    assert client.post("/voice/labo", json={"texte": "x", "a": {"voix": "pocket/F1"}}).status_code == 422
    r = client.post("/voice/labo", json={"texte": "x", "a": {"voix": "inconnue/x"}, "b": {"voix": "pocket/x"}})
    assert r.status_code == 422


def test_labo_sequentiel_et_mesures(client, monkeypatch):
    ordre = []

    def faux(texte, voix, debit, langue):
        ordre.append(voix)
        return {"voix": voix, "rtf": 0.1}
    monkeypatch.setattr(vr, "_synthese_mesuree", faux)
    r = client.post("/voice/labo", json={"texte": "salut", "a": {"voix": "pocket/a"}, "b": {"voix": "pocket/b", "debit": 1.2}})
    assert r.status_code == 200 and ordre == ["pocket/a", "pocket/b"] and set(r.json()) == {"a", "b"}


def test_diagnostic_dit_non_mesure_plutot_qu_ok(client):
    d = client.get("/voice/diagnostics/pocket_tts").json()
    assert d["etapes"]["synthese_essai"] == "non mesuré" and d["etapes"]["latence_s"] == "non mesuré"
    assert d["etapes"]["statut"]["resultat"] == "dependance_manquante"
    assert client.get("/voice/diagnostics/inconnu").status_code == 404
