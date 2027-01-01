"""Le format d'édition se choisit par modèle, d'après ses échecs mesurés (proposition 10 du 2026-11-11).

Mesuré le 2026-11-12 dans `state.db` : `patch` rate sa cible 64 % du temps sur gpt-oss-20b, 51 % sur ornith-9b, 10 % sur le
27B. Les refus de la gouvernance (« approval denied », « Refusé par Hermes OS ») ne sont pas des échecs du modèle : comptés,
ils faisaient passer `write_file` du 27B de 3 à 13 %.
"""
from __future__ import annotations

import sqlite3

import pytest

from backend.factory import autoreglage, conduite, edition, socle, telemetrie


@pytest.fixture
def base(tmp_path, monkeypatch):
    f = tmp_path / "state.db"
    b = sqlite3.connect(f)
    b.executescript("create table sessions (id text, source text, model text, started_at real);"
                    "create table messages (session_id text, role text, tool_name text, content text);")
    b.execute("insert into sessions values ('s', 'acp', 'local/petit', 1)")

    def ajouter(outil: str, contenu: str, n: int) -> None:
        b.executemany("insert into messages values ('s', 'tool', ?, ?)", [(outil, contenu)] * n)
        b.commit()

    monkeypatch.setattr(socle, "_state_db", lambda: f)
    reglage = tmp_path / "factory_conduite.yaml"
    reglage.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(conduite, "FICHIER", reglage)
    monkeypatch.setattr(autoreglage, "fichier_applique", lambda: tmp_path / "appliquee.yaml")
    monkeypatch.setattr(autoreglage, "_fichier_decisions", lambda: tmp_path / "decisions.json")
    conduite._reinitialiser_pour_tests()
    yield ajouter
    conduite._reinitialiser_pour_tests()


def test_seuls_les_echecs_de_format_comptent(base):
    base("patch", '{"error": "Edit approval denied: could not prepare diff (Could not find old_string)"}', 15)
    base("patch", '{"success": true}', 10)
    base("patch", '{"error": "Refusé par Hermes OS : ton rôle est en lecture seule"}', 40)
    base("write_file", '{"error": "Edit approval denied by ACP client; file was not modified."}', 30)
    (m,) = edition.mesurer().values()
    assert m["patch"] == {"tentatives": 25, "echecs": 15}
    assert "write_file" not in m
    assert edition.recommandation(m) == "write_file"
    assert edition.recommandation({"patch": {"tentatives": 25, "echecs": 2}}) is None


def test_le_format_impose_passe_dans_la_consigne_du_role_qui_ecrit_seulement_apres_accord(base):
    base("patch", '{"error": "Found 3 matches for old_string"}', 20)
    base("patch", '{"success": true}', 5)
    assert edition.consigne("petit") == ""
    c = conduite.pour("FACTORY_BUILDER", "petit")
    for _ in range(autoreglage.APPELS_MIN):
        telemetrie.noter("travail:fact_e:FACTORY_BUILDER", "petit", {"sortie": 900, "generation_tok_s": 20.0},
                         queue='"finish_reason":"stop"', plafonds=(c.raisonnement, c.sortie_totale))
    (p,) = [x for x in autoreglage.propositions() if x["chemin"][-1] == "edition"]
    assert (p["chemin"], p["propose"]) == (["modeles", "petit", "edition"], "write_file")
    assert edition.consigne("petit") == ""
    autoreglage.appliquer(p["id"])
    assert "write_file" in edition.consigne("petit") and "jamais par patch" in edition.consigne("petit")
    assert not [x for x in autoreglage.propositions() if x["chemin"][-1] == "edition"]
