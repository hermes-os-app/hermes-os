"""backend/conversation/actions_proposees.py — chantier Laya, 2026-09-27.

The classification proposes, the operator confirms, Aegis decides. Each
test names the way that chain could break: an action run without
confirmation, a confirmation replayed, a proposal for something that
cannot succeed.
"""
from __future__ import annotations

from backend.conversation.actions_proposees import DUREE_DE_VIE_S, RegistreDePropositions


class _Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _registre(executions=None, horloge=None):
    executions = executions if executions is not None else []

    def _executer(nom):
        executions.append(nom)
        return {"name": nom, "executed": True, "verified": True}

    return RegistreDePropositions(
        lister_themes=lambda: ["tokyo-night", "nord", "Catppuccin Latte"],
        executer_theme=_executer,
        horloge=horloge or _Horloge(),
    ), executions


def test_proposing_executes_nothing():
    reg, executions = _registre()
    p = reg.proposer("passe au thème nord")
    assert p is not None and p.arguments == {"name": "nord"}
    assert executions == []


def test_confirmation_executes_once_and_only_once():
    reg, executions = _registre()
    p = reg.proposer("change le thème en tokyo night")
    assert reg.confirmer(p.id)["executed"] is True
    assert reg.confirmer(p.id)["executed"] is False
    assert executions == ["tokyo-night"]


def test_english_phrasing_and_installed_spelling():
    reg, _ = _registre()
    p = reg.proposer("switch the theme to catppuccin latte")
    assert p.arguments == {"name": "Catppuccin Latte"}


def test_a_theme_that_is_not_installed_is_never_proposed():
    reg, _ = _registre()
    assert reg.proposer("passe au thème dracula") is None


def test_an_ordinary_sentence_is_not_a_command():
    reg, _ = _registre()
    assert reg.proposer("explique-moi comment fonctionne le thème nord") is None


def test_an_expired_proposal_does_not_execute():
    horloge = _Horloge()
    reg, executions = _registre(horloge=horloge)
    p = reg.proposer("passe au thème nord")
    horloge.t += DUREE_DE_VIE_S + 1
    assert reg.confirmer(p.id)["executed"] is False
    assert executions == []


def test_an_unknown_id_does_not_execute():
    reg, executions = _registre()
    assert reg.confirmer("inconnu")["executed"] is False
    assert executions == []


def test_confirmed_execution_goes_through_the_aegis_gated_omarchy_path(monkeypatch):
    """The default executor is the same `omarchy_theme_set` the /omarchy
    route and the chat tool use — where OmarchyCommandExecutor consults
    Aegis. A refusal there stays a refusal after confirmation."""
    from backend.conversation import actions_proposees
    from backend.integrations.omarchy import mcp as omarchy_mcp

    appels = []
    monkeypatch.setattr(omarchy_mcp, "omarchy_theme_set",
                        lambda nom: appels.append(nom) or {"executed": False, "reason": "aegis: deny"})
    reg = actions_proposees.RegistreDePropositions(lister_themes=lambda: ["nord"])
    p = reg.proposer("passe au thème nord")
    assert reg.confirmer(p.id) == {"executed": False, "reason": "aegis: deny"}
    assert appels == ["nord"]


def test_aegis_pending_validation_keeps_the_proposal_retryable():
    """Measured live 2026-09-27: every `omarchy` command is a
    system_command Aegis sends to human validation. The card's click is
    not that validation — the proposal must survive until Aegis's own
    approval exists, then the same click lets Aegis consume it."""
    reponses = [
        {"executed": False, "mutation": {"verdict": "require_human_validation"}},
        {"executed": True, "verified": True, "mutation": {"verdict": "allow"}},
    ]
    reg = RegistreDePropositions(lister_themes=lambda: ["Nord"],
                                 executer_theme=lambda nom: reponses.pop(0),
                                 horloge=_Horloge())
    p = reg.proposer("passe au thème nord")
    premier = reg.confirmer(p.id)
    assert premier["en_attente_aegis"] is True and premier["executed"] is False
    assert reg.confirmer(p.id)["executed"] is True
    assert reg.confirmer(p.id)["executed"] is False  # consumed


def test_installed_themes_are_read_from_disk_not_the_cli(tmp_path, monkeypatch):
    """`omarchy theme list` itself queues an Aegis approval; listing must
    not, or every command-looking message fills the Security queue."""
    from backend.conversation import actions_proposees

    config = tmp_path / "home" / ".config" / "omarchy" / "themes"
    (config / "my-custom").mkdir(parents=True)
    paquet = tmp_path / "omarchy" / "themes"
    (paquet / "tokyo-night").mkdir(parents=True)
    import pathlib

    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setenv("OMARCHY_PATH", str(tmp_path / "omarchy"))
    assert actions_proposees._themes_installes() == ["My Custom", "Tokyo Night"]
