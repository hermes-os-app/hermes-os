"""Les commandes de Hermes Agent exposées par Hermes OS (2026-10-23).

Incidents : les sauvegardes de `~/.hermes` se faisaient à la main avant chaque risque (migration 0.22.5) ; aucun
audit des dépendances de l'agent ni de ses plugins n'existait ; l'arrêt d'urgence de l'agent n'était pas joignable
depuis Hermes OS ; un `exit 0` de `hermes backup` n'est pas une sauvegarde (CLAUDE.md : vérifier sur le disque).
"""
from __future__ import annotations

import asyncio
import inspect
import json
import time

import pytest

from backend.services import outils_agent as oa


@pytest.fixture
def maison(tmp_path, monkeypatch):
    from backend.core import etat
    from backend.services import routines_agent

    monkeypatch.setattr(etat, "racine", lambda: tmp_path)
    monkeypatch.setattr(routines_agent, "_hermes_home", lambda: tmp_path / "home")
    (tmp_path / "home").mkdir()
    return tmp_path


def test_une_sauvegarde_sans_zip_sur_le_disque_n_est_pas_une_sauvegarde(maison, monkeypatch):
    monkeypatch.setattr(oa, "lancer", lambda *a, **k: {"ok": True, "code": 0, "sortie": "", "erreurs": ""})
    fiche = oa.sauvegarder()
    assert fiche["ok"] is False and fiche["fichier"] is None
    assert oa.sauvegarde_due()


def test_une_sauvegarde_vraie_est_enregistree_et_n_est_plus_due(maison, monkeypatch):
    def faux(*args, **kw):
        cible = args[args.index("-o") + 1]
        open(cible, "wb").write(b"PK\x03\x04zip")
        return {"ok": True, "code": 0, "sortie": "", "erreurs": ""}

    monkeypatch.setattr(oa, "lancer", faux)
    fiche = oa.sauvegarder()
    assert fiche["ok"] is True and fiche["octets"] > 0
    assert oa.derniere_sauvegarde()["fichier"] == fiche["fichier"]
    assert oa.sauvegarde_due() is False
    assert oa.sauvegarde_due(time.time() + oa.SAUVEGARDE_TOUS_LES_S + 1) is True


def test_la_sauvegarde_n_utilise_que_les_options_documentees(maison, monkeypatch):
    vues: list[tuple] = []
    monkeypatch.setattr(oa, "lancer", lambda *a, **k: vues.append(a) or {"ok": False, "code": 1})
    oa.sauvegarder()
    oa.sauvegarder(rapide=True, etiquette="avant")
    complete, rapide = vues
    assert complete[0] == "backup" and "-k" in complete and "--quick" not in complete
    assert "--quick" in rapide and rapide[rapide.index("-l") + 1] == "avant" and "-k" not in rapide


def test_l_arret_d_urgence_se_lit_sur_le_fichier_de_l_agent(maison):
    assert oa.etat_arret_urgence()["engage"] is False
    (maison / "home" / "ESTOP").write_text("raison: test")
    etat = oa.etat_arret_urgence()
    assert etat["engage"] is True and "raison" in etat["detail"]


def test_pause_et_resume_sont_les_commandes_de_l_agent(monkeypatch):
    vues: list[tuple] = []
    monkeypatch.setattr(oa, "lancer", lambda *a, **k: vues.append(a) or {"ok": True})
    assert oa.arret_urgence(True, "essai")["engage"] is True
    assert oa.arret_urgence(False)["engage"] is False
    assert vues[0][:3] == ("pause", "--reason", "essai") and vues[1] == ("resume",)


def test_la_recette_ne_lance_rien_et_refuse_un_chemin_qui_n_est_pas_un_dossier(tmp_path, monkeypatch):
    vues: list[tuple] = []
    monkeypatch.setattr(oa, "lancer", lambda *a, **k: vues.append(a) or {"ok": True, "sortie": json.dumps({"x": 1})})
    assert oa.recette_projet(str(tmp_path / "absent"))["ok"] is False and not vues
    r = oa.recette_projet(str(tmp_path))
    assert r["recette"] == {"x": 1} and "--detect-only" in vues[0]


def test_l_audit_et_les_suggestions_sont_en_lecture_seule(monkeypatch):
    vues: list[tuple] = []
    monkeypatch.setattr(oa, "lancer", lambda *a, **k: vues.append(a) or {"ok": True})
    oa.audit_securite()
    oa.suggestions_approbations()
    assert vues == [("security", "audit"), ("approvals", "suggest", "--days", "7")]


def test_une_commande_qui_depasse_son_delai_est_dite_pas_levee(monkeypatch):
    import subprocess

    def lent(*a, **k):
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(subprocess, "run", lent)
    r = oa.lancer("status", delai=1.0)
    assert r["ok"] is False and "au-delà" in r["raison"]


def test_les_routes_sont_exposees():
    from backend.api.routes import system

    chemins = {r.path for r in system.router.routes}
    for attendu in ("/system/agent/sauvegarde", "/system/agent/audit-securite", "/system/agent/arret-urgence",
                    "/system/agent/approbations-suggerees", "/system/agent/recette-projet"):
        assert attendu in chemins, attendu


def test_la_sauvegarde_hebdomadaire_evite_les_heures_du_briefing_et_les_passages(monkeypatch):
    from backend.runtime import ticker_routines as tr

    source = inspect.getsource(tr.sauvegarde_hebdomadaire)
    assert "4 <= time.localtime().tm_hour < 8" in source and '_etat.get("en_cours")' in source
    assert "await sauvegarde_hebdomadaire()" in inspect.getsource(tr.boucle)

    appels: list[int] = []
    monkeypatch.setattr(oa, "sauvegarde_due", lambda *a: True)
    monkeypatch.setattr(oa, "sauvegarder", lambda *a, **k: appels.append(1) or {})
    tr._etat["en_cours"] = True
    try:
        asyncio.run(tr.sauvegarde_hebdomadaire())
        assert appels == []
    finally:
        tr._etat["en_cours"] = False
