"""Aucune fin sans son mot de preuve, et un dossier qui la montre (2026-12-31)."""
from __future__ import annotations

import asyncio
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from backend import activites as A
from backend import preuves as P
from backend.mobile import notifications

T = 1_800_000_000.0
TESTS_VERTS = {"measured": True, "tests": {"ran": True, "passed": True}, "created": ["a.py"], "modified": ["b.py"]}


def _travail(**k):
    return {"id": "f1", "titre": "Un minuteur", "statut": "COMPLETED", "cree_le": T - 900, "fini_le": T - 60, "workspace": "/home/a/p",
            "changements": {"qualite": "verifiee", "verification": TESTS_VERTS}, **k}


def _relever(**sources):
    pleines = {"factory/travaux": [], "cockpit/overview?recentes=20": {}, "assistant/travaux": {}, "studio/night": {}, "automatismes": {}} | sources

    async def lire(chemin):
        return pleines[chemin.removeprefix("/api/v1/")]

    return asyncio.run(A.relever(lire, maintenant=T))


@pytest.mark.parametrize("qualite, mot", [("verifiee", P.VERIFIE), ("partielle", P.PARTIEL), ("contredite", P.CONTREDIT),
                                          ("non_mesuree", P.NON_VERIFIE), (None, P.NON_VERIFIE), ("inconnue", P.NON_VERIFIE)])
def test_sans_controle_rien_n_est_dit_verifie(qualite, mot):
    assert P.de_qualite(qualite) == mot


def test_chaque_fin_porte_son_mot_quelle_que_soit_la_source():
    r = _relever(**{
        "factory/travaux": [_travail(), _travail(id="f2", changements={}), _travail(id="banc", workspace="/x/essais-factory/y"),
                            _travail(id="vieux", fini_le=T - 200_000), _travail(id="f3", en_cours=True, statut="BUILDING", fini_le=None)],
        "cockpit/overview?recentes=20": {"travail": {"actives": [], "recentes": [
            {"id": "m1", "titre": "Ranger", "phase": "terminee", "qualite": "contredite", "fini_le": "2027-01-15T07:59:00+00:00", "verification": {}},
            {"id": "m2", "titre": "[REVIEWER] Un minuteur", "phase": "terminee", "qualite": "verifiee", "fini_le": "2027-01-15T07:59:00+00:00"}]}},
        "assistant/travaux": {"travaux": [{"id": "d1", "texte": "Cherche", "statut": "fini", "cree": T - 90, "modifie": T - 30},
                                          {"id": "d2", "texte": "Atteins", "statut": "fini", "cree": T - 90, "modifie": T - 20, "raison": "vérifié par un tour de contrôle"}]},
        "studio/night": {"en_cours": False, "situations": {"p": {"projet": "Film", "plan": "Le phare"}},
                         "rapport": {"plans": [{"identifiant": "p", "etat": "retenu", "debut": T - 99, "fin": T - 40}]}},
        "automatismes": {"regles": [], "passages": [{"regle": "r", "le": T - 10, "sujet": "Pluie", "fait": True, "detail": "envoyé"}]}})
    assert [x["cible"] for x in r["en_cours"]] == ["f3"] and r["illisibles"] == []
    mots = {x["cible"]: x["preuve"] for x in r["finies"]}
    assert mots == {"r-1799999990": P.VERIFIE, "d2": P.PARTIEL, "d1": P.NON_VERIFIE, "p": P.PARTIEL, "f1": P.VERIFIE, "f2": P.NON_VERIFIE, "m1": P.CONTREDIT}
    assert all(x["preuve"] for x in r["finies"] if x["etat"] == "fini")


def test_une_source_illisible_se_dit():
    assert _relever(**{"studio/night": None})["illisibles"] == ["Studio"]


def test_le_telephone_ne_dit_plus_que_tout_a_abouti_quand_le_disque_dit_non():
    corps = notifications._mission_terminee({"failed": 0, "qualite": "contredite"})[2]
    assert "abouti" not in corps and corps.startswith("Le contrôle dit non")
    assert notifications._mission_terminee({"failed": 0})[2].startswith("Non vérifié")
    assert notifications._mission_terminee({"failed": 0, "qualite": "verifiee"})[2].startswith("Vérifié")
    assert "2 tâches" in notifications._mission_terminee({"failed": 2, "qualite": "verifiee"})[2]


def test_le_dossier_montre_les_preuves_sans_secret_ni_lien_sortant(tmp_path, monkeypatch):
    rendu = tmp_path / "projet" / ".hermes" / "rendu"
    rendu.mkdir(parents=True)
    (rendu / "accueil.png").write_bytes(b"png")
    (tmp_path / "prive.png").write_bytes(b"prive")
    (rendu / "piege.png").symlink_to(tmp_path / "prive.png")
    t = _travail(demande="Fais un minuteur", workspace=str(tmp_path / "projet"))
    t["changements"] |= {"diff": "+cle = 'sk-" + "a" * 40 + "'\n", "essai_reel": {"ran": True, "sortie": "ok"}}
    monkeypatch.setattr("backend.factory.service.orchestrateur", lambda: SimpleNamespace(store=SimpleNamespace(lire=lambda tid: t)))
    monkeypatch.setattr("backend.factory.rapport.construire", lambda store, tid, detail: {
        "qualite": "verifiee", "criteres": [{"critere": "il sonne", "etat": "lien_probable"}], "fichiers": {"crees": ["a.py"], "modifies": [], "supprimes": []},
        "findings_ouverts": [], "modeles": {"bonsai": 2}, "decisions": []})
    nom, contenu = P.dossier_atelier("f1")
    z = zipfile.ZipFile(io.BytesIO(contenu))
    assert nom == "preuves-un-minuteur.zip"
    assert set(z.namelist()) == {"rapport.md", "rapport.json", "diff.patch", "tests.log", "captures/accueil.png"}
    assert "sk-aaaa" not in z.read("diff.patch").decode()
    rapport = z.read("rapport.md").decode()
    assert "**Vérifié** : les tests passent, 2 fichiers changés sur le disque." in rapport and "il sonne" in rapport
    assert json.loads(z.read("rapport.json"))["qualite"] == "verifiee"
