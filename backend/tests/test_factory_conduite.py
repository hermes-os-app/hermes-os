"""La conduite des rôles de la Factory : budgets par classe de rôle, délais selon le débit du modèle (2026-11-11).

Incidents que ces tests empêchent de revenir, tous lus dans `~/.hermes/state.db` sur le banc du 2026-11-07 :

- m9, SPEC_WRITER : 575 s pour 60 s d'écriture. Deux réflexions arrêtées à 6 000 jetons, où la spécification était déjà
  rédigée ; trois `tool_search` vers des outils différés recommandés par la consigne, sur un workspace vide.
- m9, SECURITY_REVIEW : 841 s pour un verdict de 2 007 caractères.
- m5 : trois revues perdues (2 400, 1 203 et 1 203 s) sous un plafond fixe de 40 min, le travail entier consommé.
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from backend.factory import conduite, consignes, execution
from backend.factory.orchestrateur import projet_neuf
from backend.factory.roles import registre
from backend.runtime import relais_agent


@pytest.fixture(autouse=True)
def _propre():
    conduite._reinitialiser_pour_tests()  # noqa: SLF001
    relais_agent.reset_pour_tests()
    yield
    conduite._reinitialiser_pour_tests()  # noqa: SLF001
    relais_agent.reset_pour_tests()


@pytest.fixture
def reglage(tmp_path, monkeypatch):
    """Un fichier de conduite de test : les valeurs de l'opérateur ne décident pas du résultat de la suite."""
    def _ecrire(texte: str) -> None:
        f = tmp_path / "factory_conduite.yaml"
        f.write_text(texte, encoding="utf-8")
        monkeypatch.setattr(conduite, "FICHIER", f)
        conduite._reinitialiser_pour_tests()  # noqa: SLF001
    _ecrire("{}")
    return _ecrire


# ── Classes ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_chaque_role_du_registre_a_une_classe():
    attendues = {"SPEC_WRITER": "cadrage", "MISSION_PLANNING": "cadrage", "TEST_DESIGNER": "tests",
                 "FACTORY_BUILDER": "construction", "TARGETED_REPAIR": "construction"}
    for rid, role in registre().roles.items():
        classe = conduite.classe_du_role(rid)
        assert classe == attendues.get(rid, "jugement"), rid
        if role.revue:
            assert classe == "jugement", rid
        if role.ecrit:
            assert classe == "construction", rid


def test_m9_un_role_qui_rend_une_page_reflechit_moins_qu_un_constructeur(reglage):
    spec, revue, tests, constructeur = (conduite.pour(r) for r in
                                        ("SPEC_WRITER", "SECURITY_REVIEW", "TEST_DESIGNER", "FACTORY_BUILDER"))
    assert spec.raisonnement < tests.raisonnement < constructeur.raisonnement
    assert revue.raisonnement < tests.raisonnement
    # Le constructeur garde ce qui tenait un site écrit d'un seul `write_file` (m5 du 2026-11-07).
    assert (constructeur.raisonnement, constructeur.sortie_totale) == (
        relais_agent.RAISONNEMENT_MAX_FACTORY, relais_agent.SORTIE_MAX_FACTORY)
    # Un verdict tient en 2 000 caractères, une spécification en 6 000 : la sortie d'un juge est la plus courte.
    assert revue.sortie < spec.sortie < constructeur.sortie


def test_le_fichier_corrige_une_classe_puis_un_modele(reglage):
    reglage("classes:\n  jugement: {raisonnement: 1200}\n"
            "modeles:\n  bavard: {jugement: {raisonnement: 800}, debit_tok_s: 12}\n")
    assert conduite.pour("CODE_REVIEW").raisonnement == 1200
    assert conduite.pour("CODE_REVIEW", "bavard").raisonnement == 800
    assert conduite.pour("CODE_REVIEW", "inconnu").raisonnement == 1200
    assert conduite.pour("SPEC_WRITER", "bavard").raisonnement == conduite.pour("SPEC_WRITER").raisonnement


def test_une_valeur_hors_bornes_ou_illisible_ne_passe_pas(reglage):
    reglage("classes:\n  jugement: {raisonnement: 90000, sortie: 5}\n  cadrage: {raisonnement: beaucoup}\n")
    c = conduite.pour("CODE_REVIEW")
    assert c.raisonnement == conduite.RAISONNEMENT_MAX and c.sortie == 1_000
    assert conduite.pour("SPEC_WRITER").raisonnement == 1_500
    reglage("- ceci n'est pas une table\n")
    assert conduite.pour("CODE_REVIEW").raisonnement == 4_000


# ── Quel rôle parle ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_le_cadrage_partage_une_session_et_chaque_role_y_garde_sa_conduite(reglage):
    conduite.annoncer("fact_x:CADRAGE", "SPEC_WRITER")
    assert conduite.pour_session("travail:fact_x:CADRAGE").classe == "cadrage"
    conduite.annoncer("fact_x:CADRAGE", "TEST_DESIGNER")
    assert conduite.pour_session("travail:fact_x:CADRAGE").classe == "tests"


def test_la_session_d_une_tache_et_d_un_second_essai_retrouvent_leur_role(reglage):
    conduite.annoncer("fact_x:FACTORY_BUILDER", "TARGETED_REPAIR")
    conduite.annoncer("fact_x:TEST_DESIGNER:essai-2", "TEST_DESIGNER")
    assert conduite.role_de_la_session("travail:fact_x:FACTORY_BUILDER:t3-1") == "TARGETED_REPAIR"
    assert conduite.role_de_la_session("travail:fact_x:TEST_DESIGNER:essai-2") == "TEST_DESIGNER"
    # Un autre travail ne lit pas l'annonce de celui-ci.
    assert conduite.role_de_la_session("travail:fact_xy:FACTORY_BUILDER") == "FACTORY_BUILDER"


def test_apres_un_redemarrage_la_portee_nomme_encore_le_role(reglage):
    assert conduite.pour_session("travail:fact_x:SECURITY_REVIEW").classe == "jugement"
    assert conduite.pour_session("travail:fact_x:FACTORY_BUILDER:t2").classe == "construction"
    assert conduite.pour_session("travail:fact_x:CADRAGE").classe == "cadrage"
    assert conduite.pour_session("conversation:c") is None


# ── Le relais applique la conduite ───────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def amont(monkeypatch):
    recues: list[dict] = []

    def _gerer(requete: httpx.Request) -> httpx.Response:
        recues.append(json.loads(requete.content or b"{}"))
        return httpx.Response(200, stream=httpx.ByteStream(b"data: {}\n\ndata: [DONE]\n\n"),
                              headers={"content-type": "text/event-stream"})

    vrai = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda *a, **kw: vrai(*a, **{**kw, "transport": httpx.MockTransport(_gerer)}))
    return recues


def _relayer(cle: str, corps: dict) -> None:
    jeton = relais_agent.point_d_acces(cle).split(relais_agent.PREFIXE)[1].split("/")[0]

    async def _tout():
        reponse = await relais_agent.relayer(jeton, "v1/chat/completions", "POST",
                                             {"content-type": "application/json"}, json.dumps(corps).encode(), "127.0.0.1")
        if hasattr(reponse, "body_iterator"):
            async for _ in reponse.body_iterator:
                pass
    asyncio.run(_tout())


def _requete(**plus) -> dict:
    return {"model": "ornith", "stream": True, "messages": [{"role": "user", "content": "salut"}], **plus}


def test_m9_le_relais_borne_chaque_appel_d_apres_le_role_qui_parle(amont, reglage):
    conduite.annoncer("fact_x:CADRAGE", "SPEC_WRITER")
    with relais_agent.pendant_le_tour("travail:fact_x:CADRAGE", "bail", {"think": True}):
        _relayer("travail:fact_x:CADRAGE", _requete(max_tokens=65536))
        conduite.annoncer("fact_x:CADRAGE", "TEST_DESIGNER")
        _relayer("travail:fact_x:CADRAGE", _requete(max_tokens=65536))
    with relais_agent.pendant_le_tour("travail:fact_x:SECURITY_REVIEW", "bail", {"think": True}):
        _relayer("travail:fact_x:SECURITY_REVIEW", _requete())
    spec, tests, revue = (conduite.pour(r) for r in ("SPEC_WRITER", "TEST_DESIGNER", "SECURITY_REVIEW"))
    assert [c["reasoning_budget_tokens"] for c in amont] == [spec.raisonnement, tests.raisonnement, revue.raisonnement]
    assert [c["max_tokens"] for c in amont] == [spec.sortie_totale, tests.sortie_totale, revue.sortie_totale]
    assert amont[0]["reasoning_budget_tokens"] < relais_agent.RAISONNEMENT_MAX_FACTORY


def test_le_relais_applique_la_correction_du_modele_servi(amont, reglage):
    reglage("modeles:\n  ornith: {jugement: {raisonnement: 900}}\n")
    with relais_agent.pendant_le_tour("travail:fact_x:CODE_REVIEW", "bail", {"think": True}):
        _relayer("travail:fact_x:CODE_REVIEW", _requete())
    assert amont[0]["reasoning_budget_tokens"] == 900


def test_une_conduite_illisible_garde_les_plafonds_d_origine(amont, monkeypatch):
    def _casse(cle, modele=""):
        raise RuntimeError("réglage cassé")
    monkeypatch.setattr(conduite, "pour_session", _casse)
    with relais_agent.pendant_le_tour("travail:fact_x:CODE_REVIEW", "bail", {"think": True}):
        _relayer("travail:fact_x:CODE_REVIEW", _requete())
    assert amont[0]["reasoning_budget_tokens"] == relais_agent.RAISONNEMENT_MAX_FACTORY
    assert amont[0]["max_tokens"] == relais_agent.SORTIE_MAX_FACTORY


# ── Débit et délais ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_le_debit_est_la_mediane_mesuree_sinon_le_declare_sinon_le_defaut(reglage):
    reglage("modeles:\n  lent: {debit_tok_s: 9.5}\n")
    assert conduite.debit("lent") == (9.5, "declare")
    assert conduite.debit("inconnu") == (conduite.DEBIT_PAR_DEFAUT, "defaut")
    for tok_s in (30.0, 41.0, 39.0, 44.0):
        conduite.noter_debit("lent", 900, tok_s)
    assert conduite.debit("lent")[1] == "declare", "quatre appels ne font pas une mesure"
    conduite.noter_debit("lent", 900, 40.0)
    assert conduite.debit("lent") == (40.0, "mesure")


def test_un_appel_de_quelques_jetons_ne_mesure_pas_le_modele(reglage):
    for _ in range(10):
        conduite.noter_debit("m", 40, 3.0)  # un appel d'outil : il mesure le démarrage du décodage
        conduite.noter_debit("m", 900, 0.0)
        conduite.noter_debit("", 900, 30.0)
    assert conduite.debit("m")[1] == "defaut"


def test_le_relais_note_le_debit_que_llama_server_a_mesure(reglage):
    flux = (b'data: {"choices":[],"usage":{"prompt_tokens":15000,"completion_tokens":1200},'
            b'"timings":{"predicted_ms":30000.0,"predicted_per_second":40.0,"prompt_ms":900.0}}\n\n')
    for _ in range(conduite.ECHANTILLONS_MIN):
        relais_agent._compter("travail:fact_x:CODE_REVIEW", flux, "", 31.0, "tiel")  # noqa: SLF001
        relais_agent._compter("conversation:c", flux, "", 31.0, "chat-seul")  # noqa: SLF001
        relais_agent._compter("travail:fact_x:CODE_REVIEW", flux, "compaction", 31.0, "resume")  # noqa: SLF001
    assert conduite.debit("tiel") == (40.0, "mesure")
    assert conduite.debit("chat-seul")[1] == "defaut", "le chat ne règle pas les délais de la Factory"
    assert conduite.debit("resume")[1] == "defaut", "une compaction n'est pas le travail du rôle"


def test_m5_une_revue_perdue_n_attend_plus_quarante_minutes_sur_un_modele_rapide(reglage):
    reglage("modeles:\n  rapide: {debit_tok_s: 38}\n  lent: {debit_tok_s: 9.5}\n")
    rapide = conduite.delai("CODE_REVIEW", "rapide", plafond_s=2400)
    lent = conduite.delai("CODE_REVIEW", "lent", plafond_s=2400)
    # Une revue saine sur ce modèle rend en 5 à 9 min (banc du 2026-11-07) : le délai la couvre et coupe avant 15 min.
    assert 560 <= rapide <= 900
    # À 9,5 tok/s le même travail prend quatre fois plus longtemps : le plafond de l'opérateur reste la limite.
    assert rapide < lent <= 2400
    assert conduite.delai("CODE_REVIEW", "lent", plafond_s=600) == 600


def test_le_plancher_ne_depasse_jamais_le_plafond(reglage):
    assert conduite.delai("CODE_REVIEW", "x", plafond_s=0.05) == 0.05


def test_le_constructeur_garde_ses_delais_et_un_juge_suit_son_modele(reglage, monkeypatch):
    reglage("modeles:\n  rapide: {debit_tok_s: 38}\n")
    r = registre()
    constructeur, revue, spec = r.role("FACTORY_BUILDER"), r.role("CODE_REVIEW"), r.role("SPEC_WRITER")
    assert execution.delai_du_role(SimpleNamespace(role=constructeur, par_tache=True, modele="rapide")) \
        == execution.DELAI_INCREMENT_S
    assert execution.delai_du_role(SimpleNamespace(role=constructeur, par_tache=False, modele="rapide")) \
        == execution.DELAI_ROLE_S
    assert execution.delai_du_role(SimpleNamespace(role=revue, par_tache=False, modele="rapide")) \
        == int(conduite.delai("CODE_REVIEW", "rapide", execution.DELAI_REVUE_S)) < execution.DELAI_REVUE_S
    assert execution.delai_du_role(SimpleNamespace(role=spec, par_tache=False, modele="rapide")) < execution.DELAI_ROLE_S
    # Un délai imposé par l'appelant passe avant tout.
    assert execution.delai_du_role(SimpleNamespace(role=revue, par_tache=False, modele="rapide", delai_s=77)) == 77


# ── Projet neuf ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_un_projet_neuf_se_constate_sur_le_disque(tmp_path):
    assert projet_neuf(str(tmp_path))
    for bruit in (".git", ".hermes/atelier", "__pycache__"):
        (tmp_path / bruit).mkdir(parents=True)
        (tmp_path / bruit / "x").write_text("x")
    assert projet_neuf(str(tmp_path)), "ce que l'agent et les outils sèment n'est pas un projet"
    (tmp_path / "src").mkdir()
    assert projet_neuf(str(tmp_path)), "un dossier vide ne se lit pas"
    (tmp_path / "src" / "a.py").write_text("x = 1\n")
    assert not projet_neuf(str(tmp_path))
    assert not projet_neuf(str(tmp_path / "absent"))


def test_m9_sur_un_projet_neuf_le_cadrage_ne_recoit_aucune_invitation_a_chercher():
    for rid in ("SPEC_WRITER", "MISSION_PLANNING", "TEST_DESIGNER"):
        neuf = consignes.consigne(rid, neuf=True)
        assert consignes.PROJET_NEUF in neuf, rid
        assert "tool_describe" not in neuf and "Skills de ta bibliothèque" not in neuf, rid
        assert consignes.CONSIGNES[rid] in neuf, rid
    # Dans un dépôt existant, le spécifieur garde ses outils de lecture.
    assert "tool_describe" in consignes.consigne("SPEC_WRITER")
    # Un constructeur n'est jamais « sans outil », projet neuf ou non.
    assert consignes.PROJET_NEUF not in consignes.consigne("FACTORY_BUILDER", neuf=True)


def test_un_site_neuf_garde_son_exigence_visuelle_dans_la_specification():
    neuf = consignes.consigne("SPEC_WRITER", visuel=True, neuf=True)
    assert "se juge à l'œil" in neuf and consignes.PROJET_NEUF in neuf


def test_seuls_les_roles_qui_rendent_une_page_sont_prevenus_de_la_reflexion_bornee():
    for rid in ("SPEC_WRITER", "MISSION_PLANNING", "CODE_REVIEW", "SECURITY_REVIEW", "EVIDENCE_AUDIT"):
        assert consignes.REFLEXION_BORNEE in consignes.consigne(rid), rid
    for rid in ("FACTORY_BUILDER", "TARGETED_REPAIR", "TEST_DESIGNER"):
        assert consignes.REFLEXION_BORNEE not in consignes.consigne(rid), rid


# ── Tests d'acceptation : seul le nom du fichier fait contrat ────────────────────────────────────────────────────────


_CONFTEST = ("FICHIER: tests/conftest.py\n```python\nimport pytest\n\n\n@pytest.fixture\ndef client():\n    return 1\n```\n"
             "FICHIER: tests/test_t1_auth.py\n```python\ndef test_login(client):\n    assert client == 1\n```\n"
             "DEPENDANCES: httpx\n")


def test_m4_des_fixtures_partagees_et_un_dossier_dans_le_nom_ne_rejettent_plus_les_tests():
    """2026-11-07 : quatre réponses de TEST_DESIGNER sur huit rejetées pour `tests/conftest.py`, 487 à 2 115 s chacune,
    et m4 construite sans tests d'acceptation (juge caché 0/23 à 9/23 sur trois runs)."""
    from backend.factory import acceptation

    lu = acceptation.lire(_CONFTEST)
    assert sorted(lu["fichiers"]) == ["conftest.py", "test_t1_auth.py"] and lu["dependances"] == ["httpx"]
    # Les fixtures sont posées et protégées, jamais jouées comme un test.
    assert acceptation.du_plan(lu["fichiers"], ["t1"], ["t1"]) == ["test_t1_auth.py"]


def test_un_nom_qui_n_est_ni_un_test_ni_des_fixtures_reste_refuse():
    from backend.factory import acceptation

    for nom in ("app/main.py", "<name>", "helpers.py", "tests/utils.py"):
        with pytest.raises(acceptation.TestsIllisibles, match="hors contrat"):
            acceptation.lire(f"FICHIER: {nom}\n```python\nx = 1\n```\n")


def test_des_fixtures_seules_ne_valent_pas_des_tests():
    from backend.factory import acceptation

    with pytest.raises(acceptation.TestsIllisibles, match="aucun fichier de tests"):
        acceptation.lire("FICHIER: conftest.py\n```python\nx = 1\n```\n")


def test_m4_un_aucun_test_ecrit_dans_un_bloc_ne_casse_pas_les_autres_fichiers():
    """2026-11-07, fact_de37268aa0e5 : `AUCUN_TEST: …` rendu comme contenu de `test_t1_1.py` → « invalid syntax », 868 s."""
    from backend.factory import acceptation

    lu = acceptation.lire("FICHIER: test_t1_1.py\n```python\nAUCUN_TEST: t1-1 ne livre que les manifestes\n```\n"
                          "FICHIER: test_t1.py\n```python\ndef test_a():\n    assert True\n```\nDEPENDANCES: aucune\n")
    assert list(lu["fichiers"]) == ["test_t1.py"]


def test_une_sonde_sans_modele_charge_rend_503_et_non_une_trace(monkeypatch):
    """Incident du 2026-12-23 : l'agent sonde `/v1/models` à l'ouverture d'une session ; llama-server éteint, le relais
    levait `ConnectError` et le journal prenait douze traces par ouverture du chat."""
    async def refuser(self, *a, **k):
        raise httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(httpx.AsyncClient, "request", refuser)
    jeton = relais_agent.point_d_acces("essai:sonde").split(relais_agent.PREFIXE)[1].split("/")[0]
    reponse = asyncio.run(relais_agent.relayer(jeton, "v1/models", "GET", {}, b"", "127.0.0.1"))
    assert reponse.status_code == 503
