"""Incident du 2026-10-21 : deux conteneurs de terminal vivants depuis 12 h et
30 h (8 Go promis chacun) après la mort de leurs sessions. Un agent tué par
signal n'exécute pas son nettoyage ; seul Hermes OS pouvait le faire."""
from backend.runtime import terminaux_docker as td


def _c(nom, session, age_s):
    return {"id": nom, "nom": nom, "session": session, "image": "hermes-os/x:1",
            "age_s": age_s, "memoire_octets": 8 << 30}


def test_une_session_vivante_garde_son_conteneur():
    assert td.orphelins({"s1"}, [_c("a", "s1", 99999)], agent_vivant=False) == []


def test_une_session_morte_perd_son_conteneur_passe_la_grace():
    cibles = [_c("a", "s1", 10), _c("b", "s2", td.DELAI_DE_GRACE_S + 1)]
    assert [c["nom"] for c in td.orphelins(set(), cibles, agent_vivant=False)] == ["b"]


def test_un_agent_hors_session_protege_un_passage_en_cours():
    """Le briefing (`cron tick`) crée son conteneur sous un id que Hermes OS ne
    tient pas : le retirer en plein passage l'aurait tué."""
    jeune = _c("brief", "inconnu", 45 * 60)
    vieux = _c("oublie", "inconnu", td.PLAFOND_SANS_MAITRE_S + 1)
    assert td.orphelins(set(), [jeune, vieux], agent_vivant=True) == [vieux]


def test_un_horodatage_illisible_ne_fait_jamais_retirer():
    assert td._age_s("n'importe quoi") == 0.0


def test_ramasser_ne_rend_que_ce_qui_a_ete_verifie_retire(monkeypatch):
    cibles = [_c("a", "s2", 99999), _c("b", "s3", 99999)]
    monkeypatch.setattr(td, "lister", lambda: cibles)
    monkeypatch.setattr(td, "agent_hors_session_vivant", lambda: False)
    monkeypatch.setattr(td, "retirer", lambda ids: ["a"])  # « b » résiste
    assert [c["nom"] for c in td.ramasser(set())] == ["a"]


def test_les_sessions_vivantes_excluent_un_agent_mort():
    from backend.ral.adapters import hermes_agent_acp as acp

    class P: returncode = None
    class Mort: returncode = 0
    class S:
        def __init__(self, proc): self.proc = proc
    acp._SESSIONS_VIVANTES.clear()
    acp._SESSIONS_VIVANTES.update({"vit": S(P()), "mort": S(Mort())})
    try:
        assert acp.sessions_vivantes() == {"vit"}
    finally:
        acp._SESSIONS_VIVANTES.clear()


def test_octets_lit_les_unites_de_docker_stats():
    assert td._octets("1.5GiB") == int(1.5 * (1 << 30))
    assert td._octets("300MiB") == 300 << 20
    assert td._octets("12kB") == 12000
    assert td._octets("n'importe quoi") == 0


def test_etat_terminaux_donne_l_usage_reel_pas_le_plafond(monkeypatch):
    cibles = [_c("a", "s1", 100), _c("b", "s2", 100)]
    monkeypatch.setattr(td, "lister", lambda: cibles)
    monkeypatch.setattr(td, "demon_joignable", lambda: True)

    class R:
        returncode = 0
        stdout = ('{"ID":"a","MemUsage":"100MiB / 8GiB"}\n{"ID":"b","MemUsage":"2GiB / 8GiB"}\n')

    monkeypatch.setattr(td, "_docker", lambda *a: R())
    e = td.etat_terminaux({"s1"})
    assert e["memoire_utilisee_totale_octets"] == (100 << 20) + (2 << 30)
    assert [t["vivant"] for t in e["terminaux"]] == [True, False]
