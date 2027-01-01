"""TaskTypeResolver (backend/core/task_type_resolver.py), measured.

Incident (2026-09-26): "j'ai l'impression que le routage charge toujours
ornith1.5 peu importe la demande". Measured on the two labelled sets below:
the previous classifier (classify_chat_task_type, removed) got 40 % of
CASES right and sent 27 of 45 to `conversation` → `standard` → Ornith.

The rules are written against CASES; HOLDOUT was written *before* them and
never used to tune them — it is the honest number. Measured when this was
written: rules alone 96 % on CASES, 94 % on HOLDOUT, precision 100 % on
every message a rule claims (the rest fall to `conversation`, the safe
default). Laya (backend/integrations/laya) was measured on the messages
the rules leave: an 11-way choice never beat "always conversation" (it read
"Quels plugins Omarchy sont installés" as web research at 0.96); yes/no
questions at 0.9 added one correct decision with no false positive. It is
therefore a high-threshold safety net, exercised here through a fake.
"""
from __future__ import annotations

import pytest
import yaml
from pathlib import Path

from backend.core.task_type_resolver import classify_by_rules, resolve_task_type

from backend.learning.jeux import ROUTAGE_CONTROLE as HOLDOUT
from backend.learning.jeux import ROUTAGE_REGLAGE as CASES

_N = {"summary": "summary_short"}
RACINE = Path(__file__).resolve().parents[2]


def _routing_keys() -> set[str]:
    with (RACINE / "config" / "models.yaml").open(encoding="utf-8") as f:
        return set(yaml.safe_load(f)["routing"])


def _score(data):
    ok = claimed = claimed_ok = 0
    for msg, lab in data:
        r = resolve_task_type(msg)
        good = r.task_type == _N.get(lab, lab)
        ok += good
        if r.source == "rules":
            claimed += 1
            claimed_ok += good
    return ok / len(data), claimed_ok / max(1, claimed)


def test_rules_beat_the_old_classifier_on_the_training_set():
    acc, precision = _score(CASES)
    assert acc >= 0.9, acc
    assert precision == 1.0, precision


def test_rules_generalise_to_the_holdout_they_were_not_written_on():
    acc, precision = _score(HOLDOUT)
    assert acc >= 0.9, acc
    assert precision == 1.0, "a rule that fires must not misroute"


def test_every_output_is_a_real_routing_key():
    """A task type the router doesn't know raises UnknownTaskTypeError —
    worse than the default it would replace (guard kept from the removed
    classify_chat_task_type test)."""
    keys = _routing_keys()
    produced = {resolve_task_type(m).task_type for m, _ in CASES + HOLDOUT}
    produced |= {resolve_task_type("x", has_image=True).task_type}
    assert produced <= keys, produced - keys


def test_the_incident_message_is_not_misrouted():
    assert resolve_task_type("Quels plugins Omarchy sont installés sur ma machine ?").task_type == "conversation"


def test_an_image_is_vision_whatever_the_text():
    r = resolve_task_type("résume ce document", has_image=True)
    assert (r.task_type, r.source) == ("vision", "explicit")


def test_rules_win_over_laya():
    r = resolve_task_type("Traduis ce message en espagnol", laya=lambda m: ("research", 0.99))
    assert (r.task_type, r.source) == ("rephrase", "rules")


def test_laya_decides_what_the_rules_leave():
    r = resolve_task_type("J'ai une segfault dans ce programme C, aide-moi",
                          laya=lambda m: ("code_analysis", 0.97))
    assert (r.task_type, r.source) == ("code_analysis", "laya")
    assert r.confidence == pytest.approx(0.97)


@pytest.mark.parametrize("laya", [lambda m: None, lambda m: (_ for _ in ()).throw(TimeoutError())])
def test_laya_absent_or_failing_falls_back_to_conversation(laya):
    r = resolve_task_type("Coucou Hermes, quoi de neuf ?", laya=laya)
    assert (r.task_type, r.source) == ("conversation", "default")


def test_laya_client_keeps_only_a_confident_yes(monkeypatch):
    from backend.integrations.laya import client

    # Les seuils de Laya (0,9) : l'incident « plugins Omarchy » à 0,83 a été
    # mesuré sur Laya. GLiNER, moteur par défaut depuis le 2026-10-02, a
    # son échelle et ses seuils (`test_boucle_reglages`).
    monkeypatch.setenv("HERMES_CLASSIFIEUR", "laya")

    class _R:
        status_code = 200
        def __init__(self, p): self._p = p
        def raise_for_status(self): pass
        def json(self): return {"probabilities": self._p}

    monkeypatch.setattr(client.httpx, "post",
                        lambda *a, **k: _R({"code_help": 0.95, "web": 0.83, "puzzle": 0.1, "compose": 0.0}))
    assert client.classer("x") == ("code_analysis", 0.95)
    monkeypatch.setattr(client.httpx, "post",
                        lambda *a, **k: _R({"code_help": 0.51, "web": 0.83, "puzzle": 0.0, "compose": 0.0}))
    assert client.classer("Quels plugins Omarchy sont installés ?") is None


def test_laya_client_down_is_none(monkeypatch):
    from backend.integrations.laya import client

    def _boom(*a, **k):
        raise client.httpx.ConnectError("refused")

    monkeypatch.setattr(client.httpx, "post", _boom)
    assert client.classer("x") is None


def test_laya_exigeant_sends_a_demanding_conversation_to_the_quality_model(monkeypatch):
    """2026-09-28 : « Ornith pour ce qui ne pousse pas la qualité ». La
    question `exigeant` (seuil 0,6, mesuré — voir client.py) ne départage
    que ce qui serait resté `conversation`."""
    from backend.integrations.laya import client

    class _R:
        def __init__(self, p): self._p = p
        def raise_for_status(self): pass
        def json(self): return {"probabilities": self._p}

    base = {"code_help": 0.1, "web": 0.1, "puzzle": 0.1, "compose": 0.1}
    monkeypatch.setattr(client.httpx, "post", lambda *a, **k: _R({**base, "exigeant": 0.89}))
    assert client.classer("Compare en détail Arch et NixOS") == ("conversation_exigeante", 0.89)
    # La plus haute des demandes simples mesurées (« Comment on dit merci en
    # japonais ? ») : 0,53, sous le seuil.
    monkeypatch.setattr(client.httpx, "post", lambda *a, **k: _R({**base, "exigeant": 0.53}))
    assert client.classer("Comment on dit merci en japonais ?") is None
    # Un type de tâche sûr passe avant le niveau de qualité.
    monkeypatch.setattr(client.httpx, "post",
                        lambda *a, **k: _R({**base, "code_help": 0.95, "exigeant": 0.97}))
    assert client.classer("x") == ("code_analysis", 0.95)


def test_demanding_conversation_is_a_real_routing_key_led_by_the_quality_role():
    with (RACINE / "config" / "models.yaml").open(encoding="utf-8") as f:
        config = yaml.safe_load(f)
    assert config["routing"]["conversation_exigeante"][0] == "standard_qualite"
    r = resolve_task_type("Explique-moi en détail le cache KV",
                          laya=lambda m: ("conversation_exigeante", 0.74))
    assert (r.task_type, r.source) == ("conversation_exigeante", "laya")


@pytest.mark.parametrize("message", [
    "Explique-moi comment fonctionne un cache KV",
    "Pourquoi le moteur fonctionne-t-il mieux à chaud ?",
])
def test_fonctionne_is_not_a_code_noun(message):
    """2026-09-28 : « fonction » sans fin de mot reconnaissait « fonctionne »,
    et une question d'explication partait en analyse de code (27B à 64k)."""
    assert resolve_task_type(message).task_type != "code_analysis"


def test_a_real_code_noun_still_fires():
    assert resolve_task_type("Explique ce que fait cette fonction").task_type == "code_analysis"
    assert resolve_task_type("Pourquoi ce script plante ?").task_type == "code_analysis"
