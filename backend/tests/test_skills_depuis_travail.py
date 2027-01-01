"""Une réussite devient une compétence (audit F6) : rédigée, relue, accordée. Jamais validée par l'agent lui-même."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.security.aegis_engine import Verdict
from backend.skills import depuis_travail as D
from backend.skills import installation

BON = """---
name: publier-un-site
description: Mettre un site statique en ligne. À utiliser quand on demande de publier un dossier.
---

# Publier un site

## Étapes
1. Construire le dossier avec la commande du projet, puis vérifier que la page d'accueil existe sur le disque.
2. Copier le dossier vers le serveur et relire l'adresse publique.
## Vérifier
Ouvrir l'adresse et comparer le titre de la page avec celui du dossier construit.
"""


@pytest.fixture(autouse=True)
def _dossiers(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "_dossier", lambda: tmp_path / "brouillons")
    monkeypatch.setattr("backend.skills.registre.racine_des_competences", lambda *a: tmp_path / "agent")
    monkeypatch.setattr("backend.runtime.question_locale.modele_disponible", lambda: ("m", 65536))
    monkeypatch.setitem(D.MATIERES, "travail", lambda s: ("Site du club", "faits"))
    return tmp_path


def _aegis(monkeypatch, verdict):
    vus = []
    monkeypatch.setattr(installation, "_aegis", lambda: SimpleNamespace(evaluate=lambda a: (vus.append(a), SimpleNamespace(verdict=verdict, reason="r"))[1]))
    return vus


def test_le_modele_entoure_le_fichier_de_politesses_et_rien_n_en_reste():
    b = D.rediger("travail", "t1", demander=lambda *a: f"Voici la compétence :\n```markdown\n{BON.strip()}\n```")
    assert b["texte"] == BON and b["defauts"] == []
    assert D.lister()[0]["id"] == b["id"]


def test_rien_n_est_ecrit_chez_l_agent_sans_accord(_dossiers, monkeypatch):
    b = D.rediger("travail", "t1", demander=lambda *a: BON)
    vus = _aegis(monkeypatch, Verdict.REQUIRE_HUMAN_VALIDATION)
    assert D.installer(b["id"])["statut"] == installation.APPROBATION_REQUISE
    assert not (_dossiers / "agent").exists()
    # L'accord vaut pour ce texte : le corriger après coup redemande.
    D.corriger(b["id"], BON.replace("serveur", "serveur de production"))
    D.installer(b["id"])
    assert vus[0].discriminants != vus[1].discriminants


def test_l_accord_pose_le_texte_relu_et_une_correction_le_remplace(_dossiers, monkeypatch):
    b = D.rediger("travail", "t1", demander=lambda *a: BON)
    _aegis(monkeypatch, Verdict.ALLOW)
    assert D.installer(b["id"]) == {"statut": installation.POSEE, "skill": "publier-un-site"}
    pose = _dossiers / "agent" / D.RAYON / "publier-un-site" / "SKILL.md"
    assert pose.read_text() == BON
    D.corriger(b["id"], BON.replace("Copier", "Envoyer"))
    assert D.installer(b["id"])["statut"] == installation.POSEE
    assert "Envoyer" in pose.read_text()


def test_une_competence_existante_n_est_jamais_ecrasee(_dossiers, monkeypatch):
    autre = _dossiers / "agent" / "devops" / "publier-un-site"
    autre.mkdir(parents=True)
    (autre / "SKILL.md").write_text("celle de l'agent")
    _aegis(monkeypatch, Verdict.ALLOW)
    with pytest.raises(D.BrouillonRefuse, match="déjà une compétence"):
        D.installer(D.rediger("travail", "t1", demander=lambda *a: BON)["id"])


@pytest.mark.parametrize("texte, motif", [("Pas d'en-tête", "en-tête"), (BON.replace("publier-un-site", "../../etc"), "minuscules"), (BON.split("# Publier")[0], "trop court")])
def test_un_brouillon_inutilisable_dit_pourquoi(monkeypatch, texte, motif):
    b = D.rediger("travail", "t1", demander=lambda *a: texte)
    assert any(motif in d for d in b["defauts"])
    _aegis(monkeypatch, Verdict.ALLOW)
    with pytest.raises(D.BrouillonRefuse):
        D.installer(b["id"])


def test_un_travail_non_verifie_n_enseigne_rien(monkeypatch):
    from backend.factory import rapport, service

    monkeypatch.setattr(service, "orchestrateur", lambda: SimpleNamespace(store=SimpleNamespace(lire=lambda t: {"demande": "x"})))
    monkeypatch.setattr(rapport, "construire", lambda *a, **k: {"succes": True, "qualite": "non_mesuree", "titre": "t"})
    with pytest.raises(D.BrouillonRefuse, match="pas un succès vérifié"):
        D.matiere_du_travail("t1")
