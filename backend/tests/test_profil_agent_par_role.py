"""Les schémas d'outils inutiles ne sont plus payés à chaque requête d'un rôle de la Factory.

Rejeu fact_5fc1b42e3c38 (2026-10-22) : 41 957 caractères de schémas d'outils (~12 000 jetons) dans chaque requête
d'une fenêtre de 64k, dont ~16 000 pour des suites que le garde-fou refusait déjà à l'appel (delegation, coffre
d'identifiants du navigateur, memory, tts, clarify). Seule `agent.disabled_toolsets` les retire de la requête.
"""
from __future__ import annotations

import yaml

from backend.factory.roles import TOOLSETS_INUTILES, registre
from backend.ral.adapters import lanceur_agent


def _profil(dossier) -> dict:
    return yaml.safe_load((dossier / "config.yaml").read_text(encoding="utf-8"))


def test_aucun_role_de_la_factory_n_envoie_les_suites_inutiles():
    for r in registre().roles.values():
        assert set(TOOLSETS_INUTILES) <= set(r.toolsets_desactives), r.id
        assert ("web" in r.toolsets_desactives) == r.revue, r.id
        assert ("vision" in r.toolsets_desactives) == (r.role_routage != "vision"), r.id


def test_le_profil_de_role_ne_change_que_les_suites_retirees(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setattr(etat, "chemin", lambda *p: _creer(tmp_path.joinpath(*p)))
    dossier = lanceur_agent.profil_pour_role(("memory", "tts"))
    profil, base = _profil(__import__("pathlib").Path(dossier)), _profil(
        __import__("pathlib").Path(lanceur_agent.dossier_execution_gouvernee()))
    assert set(profil["agent"]["disabled_toolsets"]) == set(base["agent"]["disabled_toolsets"]) | {"memory", "tts"}
    profil["agent"].pop("disabled_toolsets"), base["agent"].pop("disabled_toolsets")
    assert profil == base
    assert lanceur_agent.dossier_profil_role(dossier) == dossier


def _creer(chemin):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    return chemin


def test_un_profil_de_role_plus_permissif_est_refuse(tmp_path):
    """Le lanceur n'accepte qu'un profil strictement plus fermé : sans hooks, ou rouvrant `code_execution`,
    il retombe sur le profil partagé."""
    base = lanceur_agent.dossier_execution_gouvernee()
    config = yaml.safe_load(open(f"{base}/config.yaml", encoding="utf-8"))
    sans_hooks = {**config, "hooks": {}}
    rouvert = {**config, "agent": {**config["agent"], "disabled_toolsets": []}}
    for i, c in enumerate((sans_hooks, rouvert)):
        d = tmp_path / str(i)
        d.mkdir()
        (d / "config.yaml").write_text(yaml.safe_dump(c), encoding="utf-8")
        assert lanceur_agent.dossier_profil_role(str(d)) == base
    assert lanceur_agent.dossier_profil_role("") == base
    assert lanceur_agent.dossier_profil_role(str(tmp_path / "absent")) == base


def test_le_profil_gouverne_regle_le_contexte_des_missions():
    """Rejeu fact_5fc1b42e3c38 : 188 compactions depuis le 23 septembre, 20 `no_progress`."""
    profil = yaml.safe_load(open(f"{lanceur_agent.dossier_execution_gouvernee()}/config.yaml", encoding="utf-8"))
    # Contrat remplacé le 2026-10-29 (décision de l'opérateur) : `auto_load == []` devient « Karpathy seul ».
    # Un second skill épinglé ferait rater ce test : chaque skill épinglé coûte des jetons à chaque session de mission
    # (`agent-reach` : 5 000 caractères, rejeu fact_5fc1b42e3c38).
    assert profil["skills"]["auto_load"] == ["karpathy-guidelines"]
    assert profil["compression"]["protect_last_n"] <= 6
    assert profil["compression"]["proactive_prune_tokens"] > 0


def test_un_role_de_la_factory_ne_recoit_ni_memoire_ni_profil_de_l_operateur(tmp_path, monkeypatch):
    """Banc du 2026-11-06 : le foyer, le briefing et la messagerie partaient dans le prompt de chaque rôle, pour rien."""
    from pathlib import Path

    from backend.core import etat

    monkeypatch.setattr(etat, "chemin", lambda *p: _creer(tmp_path.joinpath(*p)))
    dossier = lanceur_agent.profil_pour_role(("tts",), sans_memoire=True)
    assert _profil(Path(dossier))["memory"]["user_profile_enabled"] is False
    assert lanceur_agent.dossier_profil_role(dossier) == dossier


def test_le_cadrage_d_un_projet_neuf_n_envoie_aucun_outil_de_lecture(tmp_path):
    """m9 du 2026-11-07, workspace vide : le spécifieur a cherché 501 s avant d'écrire, pour 60 s de rédaction, alors que
    sa consigne lui disait de n'appeler aucun outil. Le disque décide, à l'ouverture de la session partagée du cadrage."""
    from backend.factory.roles import TOOLSETS_DE_LECTURE, TOOLSETS_HORS_FACTORY
    from backend.ral.adapters import sessions_de_mission as sm

    vide, existant = tmp_path / "vide", tmp_path / "existant"
    (vide / ".hermes").mkdir(parents=True)
    existant.mkdir()
    (existant / "app.py").write_text("print(1)\n", encoding="utf-8")
    neuf = set(sm._toolsets_desactives("travail:fact_1:CADRAGE", str(vide)))
    assert set(TOOLSETS_DE_LECTURE) <= neuf
    assert not set(TOOLSETS_DE_LECTURE) & set(sm._toolsets_desactives("travail:fact_1:CADRAGE", str(existant)))
    # Le constructeur d'un projet neuf lit ce qu'il vient d'écrire : la lecture ne se retire qu'au cadrage.
    assert "file" not in sm._toolsets_desactives("travail:fact_1:FACTORY_BUILDER", str(vide))
    for r in registre().roles.values():
        assert bool(set(TOOLSETS_HORS_FACTORY) & set(r.toolsets_desactives)) == (r.declenchement != "jarvis"), r.id


def test_un_role_sans_memoire_ne_recoit_pas_l_ame_de_l_operateur(tmp_path, monkeypatch):
    """2026-11-12 : `SOUL.md` (7 600 caractères, contrat de conversation et foyer de l'opérateur) ouvrait chaque fenêtre
    d'un rôle de la Factory, que `sans_memoire` avait pourtant privé de la mémoire pour la même raison."""
    import sys
    import types
    from pathlib import Path

    from backend.core import etat

    appels: list[dict] = []
    faux = types.ModuleType("agent.prompt_builder")
    faux.load_soul_md = lambda *a, **k: "Foyer : …"
    faux.build_context_files_prompt = lambda *a, **k: appels.append(k) or ""
    monkeypatch.setitem(sys.modules, "agent", types.ModuleType("agent"))
    monkeypatch.setitem(sys.modules, "agent.prompt_builder", faux)
    monkeypatch.setattr(etat, "chemin", lambda *p: _creer(tmp_path.joinpath(*p)))

    assert lanceur_agent.couper_l_ame_de_l_operateur(lanceur_agent.dossier_execution_gouvernee()) == "SOUL.md gardé"
    assert faux.load_soul_md() == "Foyer : …"
    role = lanceur_agent.profil_pour_role(("tts",), sans_memoire=True)
    assert "coupé" in lanceur_agent.couper_l_ame_de_l_operateur(lanceur_agent.profil_avec_pythonpath(role))
    assert faux.load_soul_md() is None
    faux.build_context_files_prompt(cwd="/w", skip_soul=False)
    assert appels == [{"cwd": "/w", "skip_soul": True}]
    assert Path(role).is_dir()
