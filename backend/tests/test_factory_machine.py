"""La Factory et la machine qu'elle partage : RAM, cache d'experts, Jarvis (Factory v4, phase 1)."""
from __future__ import annotations


def test_le_conteneur_de_l_atelier_cede_la_ram_au_cache_de_gyro(monkeypatch):
    """Décision Q17 du 2026-11-12 : un conteneur de tests de 8 Gio prenait la RAM où Gyro garde ses experts (33 → 7 tok/s)."""
    from types import SimpleNamespace

    from backend.factory import atelier
    from backend.runtime import llamacpp_server

    def servi(tag):
        monkeypatch.setattr(llamacpp_server, "get_llamacpp_server_manager",
                            lambda: SimpleNamespace(current_profile=SimpleNamespace(tag=tag) if tag else None))

    servi("qwen3.8-flash-gyro-s-262k")
    assert atelier.memoire_conteneur() == "4g"
    servi("tiel-coder-35b-a3b-mtp")
    assert atelier.memoire_conteneur() == "8g"
    servi(None)
    assert atelier.memoire_conteneur() == "8g"


def test_un_debit_effondre_est_signale_avec_la_ram_du_moment(monkeypatch):
    """2026-11-12 : Gyro tombé de 33 à 7 tok/s sans une erreur, le zram avait pris la RAM de son cache d'experts. Rien ne
    le disait : un rôle lent accusait le modèle, et l'auto-réglage aurait proposé de déclarer 7 tok/s."""
    import time

    from backend.factory import autoreglage, conduite, evenements, telemetrie

    publies = []
    monkeypatch.setattr(evenements, "publier", lambda nom, charge: publies.append((nom, charge)))
    monkeypatch.setattr(conduite, "_debits", {})
    monkeypatch.setattr(conduite, "_alertes_debit", conduite.deque(maxlen=50))
    monkeypatch.setattr(conduite, "_derniere_alerte", {})
    monkeypatch.setattr(conduite, "_machine", lambda: {"ram_dispo_gio": 9.1, "zram_gio": 8.5})
    gyro = "qwen3.8-flash-gyro-s-262k"  # déclaré à 33 tok/s dans config/factory_conduite.yaml

    conduite.noter_debit(gyro, 800, 31.0)
    assert conduite.alertes_debit() == [] and publies == []
    conduite.noter_debit(gyro, 800, 7.0)
    (alerte,) = conduite.alertes_debit()
    assert alerte["modele"] == gyro and alerte["tok_s"] == 7.0 and alerte["sain_tok_s"] == 33.0
    assert alerte["ram_dispo_gio"] == 9.1 and alerte["zram_gio"] == 8.5
    assert publies[0][0] == "debit_effondre"
    conduite.noter_debit(gyro, 800, 6.5)  # une par modèle et par dix minutes
    assert len(conduite.alertes_debit()) == 1

    # La famine ne devient pas la norme : pas de proposition de débit pour un modèle affamé pendant la fenêtre.
    appel = {"nature": "", "modele": gyro, "role": "FACTORY_BUILDER", "fin": "stop", "derniere_sortie": "",
             "plafond_raisonnement": 0, "plafond_sortie": 0}
    monkeypatch.setattr(telemetrie, "appels", lambda **_: [appel] * 30)
    monkeypatch.setattr(telemetrie, "debit_median", lambda *a, **k: 7.0)
    monkeypatch.setattr(autoreglage, "_editions", lambda m: [])
    monkeypatch.setattr(autoreglage, "_illisibles", lambda *a: [])
    props = autoreglage.calculer(depuis=time.time() - 3600)
    assert not any(p["chemin"][-1] == "debit_tok_s" for p in props)


def test_un_conteneur_de_l_atelier_qui_depasse_son_delai_est_retire(monkeypatch):
    """2026-11-13 : un pytest d'acceptation d'un travail annulé tournait encore 4 h 19 après son délai. `timeout` tuait le
    client docker, jamais le conteneur."""
    import subprocess

    import pytest

    from backend.factory import atelier

    appels = []

    def run(argv, **kw):
        appels.append(list(argv))
        if argv[1] == "run":
            raise subprocess.TimeoutExpired(argv, kw.get("timeout"))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(atelier.subprocess, "run", run)
    with pytest.raises(subprocess.TimeoutExpired):
        atelier._executer_conteneur(["docker", "run", "--rm", "image", "pytest"], 5)
    lance, retire = appels
    nom = lance[lance.index("--name") + 1]
    assert nom.startswith("hermes-atelier-") and retire == ["docker", "rm", "-f", nom]


def test_un_role_en_lecture_seule_le_sait_avant_d_essayer_d_ecrire():
    """86 sessions de rôles en lecture seule ont tenté d'écrire (SPEC_WRITER 11, CODE_REVIEW 10, TEST_DESIGNER 7…) : le
    refus du crochet arrivait après coup, un tour de modèle perdu à chaque fois (décision Q19)."""
    from backend.factory import consignes

    for role in ("SPEC_WRITER", "CODE_REVIEW", "TEST_DESIGNER", "MISSION_PLANNING"):
        assert consignes.consigne(role).startswith(consignes.LECTURE_SEULE), role
        assert consignes.consigne(role, neuf=True).startswith(consignes.LECTURE_SEULE), role
    assert consignes.LECTURE_SEULE not in consignes.consigne("FACTORY_BUILDER")


def test_l_activite_du_relais_prouve_qu_un_modele_genere_quel_que_soit_le_moteur(monkeypatch):
    """Strata (Gyro) ne dit pas à `/slots` combien de jetons il a décodés : la sonde de `vivacite` ne voyait aucun progrès
    et un constructeur sur Gyro était coupé « sans progression » après 20 min de génération sans écriture."""
    import time

    from backend.runtime import relais_agent

    monkeypatch.setattr(relais_agent, "_activite", {})
    assert relais_agent.activite_sous("fact_x:FACTORY_BUILDER") is None
    maintenant = time.monotonic()
    relais_agent._activite["travail:fact_x:FACTORY_BUILDER:t3"] = maintenant
    relais_agent._activite["travail:fact_y:FACTORY_BUILDER"] = maintenant + 5  # un autre travail
    assert relais_agent.activite_sous("fact_x:FACTORY_BUILDER") == maintenant
    assert relais_agent.activite_sous("") is None
