"""Étape 4 : le profil « Toi » se corrige par l'écriture de l'agent, sur une copie jetable de USER.md."""
from __future__ import annotations

import pytest

from backend.memory import toi

pytestmark = pytest.mark.skipif(not toi.AGENT_PYTHON.exists(), reason="Hermes Agent absent")


@pytest.fixture
def racine(tmp_path):
    d = tmp_path / "memories"
    d.mkdir()
    (d / "USER.md").write_text("Préférences : français\n§\nTravail de 8h à 16h", encoding="utf-8")
    return d


def test_lecture_avec_source_par_ligne(racine):
    l = toi.lire(racine)
    assert [x["texte"] for x in l] == ["Préférences : français", "Travail de 8h à 16h"]
    assert l[1]["source"] == "USER.md · entrée 2"


def test_corriger_passe_par_le_magasin_de_l_agent(racine):
    l = toi.modifier(0, "Préférences : français", "Préférences : français, tutoiement", racine)
    assert l[0]["texte"] == "Préférences : français, tutoiement" and len(l) == 2


def test_retirer_une_ligne(racine):
    assert [x["texte"] for x in toi.retirer(1, "Travail de 8h à 16h", racine)] == ["Préférences : français"]


def test_ligne_changee_entre_temps_est_refusee_sans_ecriture(racine):
    with pytest.raises(toi.ToiRefuse):
        toi.modifier(0, "texte périmé", "x", racine)
    assert toi.lire(racine)[0]["texte"] == "Préférences : français"


def test_deductions_viennent_des_souvenirs_et_restent_etiquetees(tmp_path):
    from backend.memory import episodic
    from backend.memory.confiance import Origine, Provenance
    from backend.memory.db import init_db, make_engine, make_session_factory

    engine = make_engine(str(tmp_path / "m.db"))
    init_db(engine)
    with make_session_factory(engine)() as s:
        episodic.add_memory(s, type_="preference", content="réponses en français",
                            provenance=Provenance.depuis(Origine.HUMAIN, "t"))
        episodic.add_memory(s, type_="decision", content="autre chose",
                            provenance=Provenance.depuis(Origine.HUMAIN, "t"))
        d = toi.deductions(s)
    assert [x["texte"] for x in d] == ["réponses en français"]
    assert d[0]["deduit"] is True and d[0]["source"].startswith("souvenir ")
