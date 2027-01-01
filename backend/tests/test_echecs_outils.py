"""Un défaut réparé restait invisible, un défaut mort passait pour vivant : compter les échecs d'outils, par modèle (2026-12-27)."""
import json
import sqlite3
import time

import pytest

from backend.services.echecs_outils import tableau


@pytest.fixture()
def base(tmp_path):
    f = tmp_path / "state.db"
    with sqlite3.connect(f) as c:
        c.execute("CREATE TABLE sessions (id TEXT, model TEXT)")
        c.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, tool_calls TEXT, tool_call_id TEXT, timestamp REAL)")
        c.execute("INSERT INTO sessions VALUES ('s', 'qwen4')")
    n = iter(range(1, 999))

    def ajouter(nom, args, resultat, *, il_y_a=60):
        i, quand = f"c{next(n)}", time.time() - il_y_a
        appel = json.dumps([{"id": i, "function": {"name": nom, "arguments": json.dumps(args)}}])
        with sqlite3.connect(f) as c:
            c.execute("INSERT INTO messages (session_id, role, tool_calls, timestamp) VALUES ('s','assistant',?,?)", (appel, quand))
            c.execute("INSERT INTO messages (session_id, role, content, tool_call_id, timestamp) VALUES ('s','tool',?,?,?)", (resultat, i, quand + 1))
    ajouter.fichier = f
    return ajouter


def _ligne(d, outil):
    return next((x for x in d["lignes"] if x["outil"] == outil), None)


def test_une_action_du_cockpit_porte_son_nom_pas_celui_de_l_enveloppe(base):
    base("tool_call", {"calls": [{"name": "mcp__hermes_ollama__cockpit_do", "arguments": {"action": "agenda.lire"}}]},
         '<untrusted_tool_result>{"result": "{\\n \\"fait\\": false,\\n \\"raison\\": \\"il manque du\\"}"}')
    ligne = _ligne(tableau(chemin=base.fichier), "agenda.lire")
    assert ligne["erreur"] == 1 and ligne["modele"] == "qwen4" and "il manque du" in ligne["raison"]


def test_un_appel_mal_ecrit_n_est_pas_une_erreur_de_l_outil(base):
    base("tool_call", {"calls": [{"arguments": {}}]}, '{"error": "tool_call calls[0] requires a \'name\'"}')
    d = tableau(chemin=base.fichier)
    assert (d["mal_ecrits"], d["rates"]) == (1, 1) and d["lignes"][0]["erreur"] == 0


@pytest.mark.parametrize("resultat", ['{"output": "ok", "exit_code": 0, "error": null}', '{"output": "", "exit_code": 1, "error": null}',
                                      "1|un journal qui parle d'error et de Traceback", '{"error": ""}'])
def test_ce_qui_n_est_pas_un_echec_n_en_est_pas_un(base, resultat):
    base("terminal", {"command": "grep x f"}, resultat)
    d = tableau(chemin=base.fichier)
    assert d["appels"] == 1 and d["rates"] == 0 and d["lignes"] == []


def test_un_refus_se_compte_a_part(base):
    base("write_file", {"path": "x"}, '{"error": "Refusé par Aegis"}')
    d = tableau(chemin=base.fichier)
    assert (d["rates"], d["refuses"]) == (0, 1)


def test_un_echec_ancien_ne_passe_pas_pour_vivant(base):
    base("read_file", {"path": "x"}, '{"error": "File not found: x"}', il_y_a=10 * 86400)
    assert tableau(7, chemin=base.fichier)["appels"] == 0
    assert tableau(30, chemin=base.fichier)["rates"] == 1


def test_sans_base_la_page_le_dit(tmp_path):
    assert tableau(chemin=tmp_path / "absent.db")["absent"] is True


def test_la_raison_se_lit_sans_connaitre_l_agent():
    from backend.services.echecs_outils import _raison

    assert _raison('{"output": "ligne 3\\nAttributeError: absent"}') == "AttributeError: absent"
    assert _raison("[Tool loop steer: repeated_successful_call_steer; count=48; Not run again: this is attempt 48]").startswith("le même appel refait 48 fois")
