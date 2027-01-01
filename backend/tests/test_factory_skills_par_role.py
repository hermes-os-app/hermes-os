"""Chaque rôle de la Factory sait quelles skills de la bibliothèque lui servent.

Test du site de présentation, 2026-10-21 : le constructeur n'ouvrait ni
`static-site-build` ni `ui-ux-pro-max` — il voit ~90 skills et rien ne lui dit
laquelle sert à son rôle — alors qu'un site construit dans le chat, où
l'opérateur les nomme, réussissait.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.factory import consignes
from backend.factory.roles import ROLES_ATTENDUS, registre

BIBLIOTHEQUES = (Path.home() / ".hermes" / "skills",)


def test_chaque_role_a_ses_skills_et_la_consigne_les_dit(bibliotheque_des_roles):
    for rid in ROLES_ATTENDUS:
        role = registre().role(rid)
        if role.declenchement == "jarvis":
            # Sans skills, par mesure : un 1,7B boucle sur `skill_view` sans agir (`Role.toolsets_desactives`).
            assert "skills" in role.toolsets_desactives
            continue
        assert role.skills, f"{rid} : aucune skill associée"
        texte = consignes.consigne(rid)
        for nom in role.skills:
            assert nom in texte, f"{rid} : {nom} absente de la consigne"
        assert "aucune n'est obligatoire" in texte


def test_le_brainstorming_n_est_associe_a_aucun_role():
    # Charger de lui-même cette skill faisait répondre l'agent par une question
    # au lieu du livrable (travaux réels du 2026-10-21) : SANS_INTERLOCUTEUR
    # l'interdit déjà, la suggérer le contredirait.
    for rid in ROLES_ATTENDUS:
        assert "brainstorming" not in registre().role(rid).skills
        assert "grill-me" not in registre().role(rid).skills


def test_les_skills_nommees_existent_dans_la_bibliotheque_de_l_agent():
    connues = {p.parent.name for b in BIBLIOTHEQUES if b.is_dir() for p in b.rglob("SKILL.md")}
    # Un dossier vide compte pour une absence : sur GitHub, un autre test le crée et celui-ci échouait à chaque push.
    if not connues:
        pytest.skip("bibliothèque de skills absente de cette machine")
    for rid in ROLES_ATTENDUS:
        for nom in registre().role(rid).skills:
            assert nom in connues, f"{rid} nomme une skill inexistante : {nom}"


def test_une_skill_de_plugin_est_citee_sous_son_nom_qualifie(tmp_path):
    """Rejeu fact_5fc1b42e3c38 (2026-10-22) : `skill_view('test-driven-development')` → « not found », car Hermes
    Agent ne résout les skills de plugin que sous `plugin:skill`. La consigne doit donc les qualifier."""
    base = tmp_path / "skills"
    (base / "web" / "claude-design").mkdir(parents=True)
    (base / "web" / "claude-design" / "SKILL.md").write_text("x")
    plug = tmp_path / "plugins" / "superpowers" / "skills" / "test-driven-development"
    plug.mkdir(parents=True)
    (plug / "SKILL.md").write_text("x")
    assert consignes.qualifier_skill("test-driven-development", base, tmp_path / "plugins") == "superpowers:test-driven-development"
    assert consignes.qualifier_skill("claude-design", base, tmp_path / "plugins") == "claude-design"
    assert consignes.qualifier_skill("inconnue", base, tmp_path / "plugins") == "inconnue"
    assert consignes.qualifier_skill("superpowers:writing-plans", base, tmp_path / "plugins") == "superpowers:writing-plans"


def test_la_consigne_du_constructeur_cite_tdd_sous_son_nom_nu(bibliotheque_des_roles):
    """Superpowers retiré (2026-10-29) : `tdd` et `diagnosing-bugs` (Pocock) vivent dans `~/.hermes/skills`, donc nus.
    Une consigne qui qualifierait encore `superpowers:` enverrait l'agent vers un plugin qui n'existe plus."""
    texte = consignes.consigne("FACTORY_BUILDER")
    assert "superpowers:" not in texte
    assert "tdd" in texte


def test_le_constructeur_ne_doit_rien_installer():
    """Rejeu fact_5fc1b42e3c38 : `apt-get install chromium`, `npm install playwright` — la Factory fournit déjà le rendu."""
    for rid in ("FACTORY_BUILDER", "TARGETED_REPAIR"):
        texte = consignes.consigne(rid)
        assert "n'installe aucun navigateur" in texte and "{INTERDIT_INSTALLER}" not in texte


def test_une_revue_ne_consulte_pas_internet_et_personne_n_ouvre_le_coffre():
    """Rejeu fact_5fc1b42e3c38 (2026-10-22) : UI_REVIEW a injecté 18 235 caractères d'un `web_search` hors
    sujet. Le coffre d'identifiants du navigateur n'a d'usage pour aucun rôle de la Factory."""
    from backend.factory.roles import registre

    for r in registre().roles.values():
        refuses = set(r.outils_refuses)
        assert {"browser_vault_fill", "browser_vault_list", "browser_vault_unlock"} <= refuses, r.id
        assert ({"web_search", "web_extract"} <= refuses) == r.revue, r.id


def test_une_revue_ne_relit_pas_ce_que_le_diff_lui_donne():
    """Même rejeu : le diff portait index.html et styles.css en entier, UI_REVIEW les a relus (40 453 caractères)."""
    from backend.factory import consignes

    assert "Ne relis pas avec read_file" in consignes.consigne("UI_REVIEW", visuel=True)
    assert "Ne relis pas avec read_file" in consignes.consigne("CODE_REVIEW")
    assert "Ne relis pas avec read_file" not in consignes.consigne("FACTORY_BUILDER")


def test_un_role_factory_ne_relit_pas_le_journal_du_projet(monkeypatch, tmp_path):
    """Rejeu fact_5fc1b42e3c38 : UI_REVIEW recevait les entrées des rôles précédents du même travail et
    « Ne le refais pas » ; la Factory lui donne déjà changements et diff."""
    from types import SimpleNamespace

    from backend.core.bootstrap import service_registry
    from backend.mission import journal, routes

    monkeypatch.setattr(service_registry, "_workspace_project_for", lambda _t: ("p", str(tmp_path)))
    monkeypatch.setattr(journal, "relire", lambda _w: "## entrée")
    missions = {"mf": SimpleNamespace(metadata={"factory_role": "UI_REVIEW"}), "mm": SimpleNamespace(metadata={})}
    monkeypatch.setattr(routes, "get_mission_by_id", lambda mid: missions.get(mid))
    assert service_registry._journal_du_projet(SimpleNamespace(mission_id="mf")) is None
    assert "## entrée" in service_registry._journal_du_projet(SimpleNamespace(mission_id="mm"))


def test_une_session_par_tache_garde_les_restrictions_de_son_role():
    """La clé d'une session par tâche (`travail:<id>:FACTORY_BUILDER:t2`) gardait le rôle au dernier segment : l'identifiant de
    tâche passait pour le rôle, et la session perdait ses outils refusés et ses suites retirées sans un message."""
    from backend.ral.adapters import sessions_de_mission as sm

    assert sm._role_de_la_cle("travail:fact_1:FACTORY_BUILDER") == "FACTORY_BUILDER"
    assert sm._role_de_la_cle("travail:fact_1:FACTORY_BUILDER:t2") == "FACTORY_BUILDER"
    assert sm._outils_refuses("travail:fact_1:FACTORY_BUILDER:t2") == sm._outils_refuses("travail:fact_1:FACTORY_BUILDER")
    assert "delegate_task" in sm._outils_refuses("travail:fact_1:FACTORY_BUILDER:t2")
    assert sm._toolsets_desactives("travail:fact_1:CODE_REVIEW") and sm._outils_refuses("mission:x") == ()
