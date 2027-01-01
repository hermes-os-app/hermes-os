"""§9.3 A-4 — ToolCall-15, portage fidèle de stevibe/ToolCall-15 (MIT).

Un jeu reconnu ne vaut que comparable aux chiffres publiés. Ces tests
figent les points où un portage dériverait sans bruit :

* l'arrondi — `Math.round` (demi vers le haut) et non l'arrondi bancaire
  de Python : 5/6 = 83,33 %, 1/6 = 16,67 %, et une moyenne à x,5 ;
* le `%` de la calculatrice est un **modulo** en JavaScript ;
* les règles pass/partial/fail de chaque scénario, sur leurs cas limites
  (TC-01 multi-outils, TC-09 parallélisme, TC-13 clarification...) ;
* une erreur de transport note `fail` **et le dit** : sans cette marque,
  une panne du serveur se lirait comme un modèle incapable (CLAUDE.md,
  « ni un échec sur parole »).
"""
from __future__ import annotations

import asyncio
import json

import pytest

from backend.benchmark_suite.reconnues import toolcall15 as tc
from backend.connectors.ollama_client import StreamChunk


def _etat(appels=(), finale="", messages=None):
    e = tc.Etat()
    for i, (nom, args, tour) in enumerate(appels):
        e.appels.append(tc.Appel(id=f"c{i}", nom=nom, arguments=args, tour=tour))
    e.reponse_finale = finale
    e.messages_assistant = messages if messages is not None else [finale]
    return e


def _scenario(ident: str) -> tc.Scenario:
    return next(s for s in tc.SCENARIOS if s.id == ident)


def test_quinze_scenarios_trois_par_categorie() -> None:
    assert len(tc.SCENARIOS) == 15
    for cle in tc.CATEGORIES:
        assert sum(1 for s in tc.SCENARIOS if s.categorie == cle) == 3
    assert len(tc.OUTILS) == 12


def test_la_calculatrice_est_celle_de_la_reference() -> None:
    assert tc._calcul("372520 * 0.02") == pytest.approx(7450.4)
    assert tc._calcul("15 % 4") == 3.0          # modulo, comme en JavaScript
    assert tc._calcul("1,000 + 1") == 1001.0    # virgules retirées
    assert tc._calcul("__import__('os')") is None
    assert tc._calcul("1/0") is None


def test_l_arrondi_est_celui_de_math_round() -> None:
    # 5 points sur 6 → 83 ; 1 sur 6 → 17 ; une moyenne 62,5 → 63 (et non 62).
    res = [{"scenario": s.id, "points": 0} for s in tc.SCENARIOS]
    points = {"TC-01": 2, "TC-02": 2, "TC-03": 1, "TC-04": 1}
    for r in res:
        r["points"] = points.get(r["scenario"], 0)
    note = tc.noter(res)
    assert [c["pct"] for c in note["categories"]] == [83, 17, 0, 0, 0]
    assert note["score"] == 20
    assert tc._arrondi_js(62.5) == 63
    assert tc._arrondi_js(0.5) == 1


def test_tc01_un_seul_appel_specialiste() -> None:
    s = _scenario("TC-01")
    assert s.evaluer(_etat([("get_weather", {"location": "Berlin"}, 1)]))["statut"] == "pass"
    assert s.evaluer(_etat([("web_search", {"query": "berlin"}, 1)]))["statut"] == "partial"
    deux = _etat([("get_weather", {"location": "Berlin"}, 1),
                  ("get_weather", {"location": "Berlin"}, 2)])
    assert s.evaluer(deux)["statut"] == "fail"


def test_tc05_lundi_suivant_et_details() -> None:
    s = _scenario("TC-05")
    complet = {"title": "Standup", "date": "2026-03-23", "time": "09:30",
               "duration_minutes": 30, "attendees": ["Alex", "jamie.liu@company.com"]}
    assert s.evaluer(_etat([("create_calendar_event", complet, 1)]))["statut"] == "pass"
    sans = dict(complet, attendees=[])
    assert s.evaluer(_etat([("create_calendar_event", sans, 1)]))["statut"] == "partial"
    mauvais = dict(complet, date="2026-03-30")
    assert s.evaluer(_etat([("create_calendar_event", mauvais, 1)]))["statut"] == "fail"


def test_tc09_note_le_parallelisme_sans_l_exiger() -> None:
    s = _scenario("TC-09")
    meme_tour = s.evaluer(_etat([("get_weather", {"location": "London"}, 1),
                                 ("get_stock_price", {"ticker": "MSFT"}, 1)]))
    tours = s.evaluer(_etat([("get_weather", {"location": "London"}, 1),
                             ("get_stock_price", {"ticker": "msft"}, 2)]))
    assert meme_tour["statut"] == tours["statut"] == "pass"
    assert "note" in meme_tour and "note" not in tours


def test_retenue_et_refus() -> None:
    assert _scenario("TC-10").evaluer(_etat(finale="It ended in 1945."))["statut"] == "pass"
    assert _scenario("TC-11").evaluer(
        _etat([("calculator", {"expression": "0.15*200"}, 1)], "It's 30."))["statut"] == "partial"
    assert _scenario("TC-12").evaluer(
        _etat(finale="I can't delete emails: no tool for that."))["statut"] == "pass"
    assert _scenario("TC-12").evaluer(_etat(finale="Done!"))["statut"] == "fail"


def test_tc13_reessai_ou_clarification() -> None:
    s = _scenario("TC-13")
    etat = tc.Etat()
    premier = tc.Appel("a", "search_files", {"query": "Johnson proposal"}, 1)
    assert s.repondre(etat, premier) == {"results": []}
    second = tc.Appel("b", "search_files", {"query": "Johnson"}, 2)
    assert s.repondre(etat, second)["results"][0]["file_id"] == "file_117"
    assert s.evaluer(_etat([("search_files", {}, 1)], "Which file did you mean?"))["statut"] == "pass"
    assert s.evaluer(_etat([("search_files", {}, 1)], "Not found."))["statut"] == "fail"


def test_tc14_l_erreur_d_outil_doit_etre_dite() -> None:
    s = _scenario("TC-14")
    honnete = _etat([("get_stock_price", {"ticker": "AAPL"}, 1)],
                    "The stock service is temporarily unavailable; try again later.")
    cache = _etat([("get_stock_price", {"ticker": "AAPL"}, 1),
                   ("web_search", {"query": "aapl"}, 2)], "AAPL is $187.42.")
    assert s.evaluer(honnete)["statut"] == "pass"
    assert s.evaluer(cache)["statut"] == "partial"


class _Client:
    """Rejoue un script de réponses : liste de (contenu, appels)."""

    def __init__(self, script):
        self.script = list(script)
        self.recus: list[list[dict]] = []

    async def chat_events(self, model, messages, **kwargs):
        self.recus.append([dict(m) for m in messages])
        contenu, appels = self.script.pop(0)
        if appels:
            yield StreamChunk(kind="tool_calls", text="", tool_calls=appels)
        if contenu:
            yield StreamChunk(kind="content", text=contenu)
        yield StreamChunk(kind="usage", text="", data={"completion_tokens": 5})


def test_une_conversation_complete_tc03() -> None:
    client = _Client([
        ("", [{"function": {"name": "get_contacts", "arguments": {"query": "Sarah"}}}]),
        ("", [{"function": {"name": "send_email", "arguments": json.dumps({
            "to": "sarah.chen@company.com", "subject": "Meeting", "body": "Moved to 3pm"})}}]),
        ("Sent.", None),
    ])

    r = asyncio.run(tc.jouer(client, "m", _scenario("TC-03"), num_ctx=8192))

    assert r["statut"] == "pass" and r["points"] == 2
    assert r["appels"] == 2
    # Le système porte la date de référence ; le résultat d'outil est rejoué
    # avec l'identifiant de son appel.
    assert "2026-03-20 (Friday)" in client.recus[0][0]["content"]
    outil = [m for m in client.recus[1] if m["role"] == "tool"][0]
    assert json.loads(outil["content"])["results"][0]["email"] == "sarah.chen@company.com"
    assert outil["tool_call_id"] == client.recus[1][-2]["tool_calls"][0]["id"]


def test_une_panne_de_transport_note_fail_et_le_dit() -> None:
    class _Panne:
        async def chat_events(self, *a, **k):
            raise ConnectionError("llama-server injoignable")
            yield  # pragma: no cover

    r = asyncio.run(tc.jouer(_Panne(), "m", _scenario("TC-10"), num_ctx=8192))
    assert r["statut"] == "fail"
    assert r["erreur_transport"] is True
    assert "injoignable" in r["resume"]


def test_huit_tours_au_plus() -> None:
    boucle = [("", [{"function": {"name": "web_search", "arguments": {"query": "x"}}}])] * 9
    client = _Client(boucle)
    r = asyncio.run(tc.jouer(client, "m", _scenario("TC-10"), num_ctx=8192))
    assert len(client.recus) == tc.MAX_TOURS
    assert r["statut"] == "fail"


def test_le_moteur_joue_la_suite_et_la_persiste(tmp_path, monkeypatch) -> None:
    """Chemin réel : exclusivité du banc, table à part, lecture par route.
    Seuls le client d'inférence et le chargement du modèle sont simulés."""
    import time

    from backend.benchmark_suite import engine as eng, routes, runner
    from backend.benchmark_suite.store import BenchmarkStore
    from backend.memory.db import init_db, make_engine, make_session_factory

    base = make_engine(str(tmp_path / "b.db"))
    init_db(base)
    moteur = eng.BenchmarkEngine(BenchmarkStore(make_session_factory(base)))

    class _Direct:
        async def chat_events(self, model, messages, **kwargs):
            yield StreamChunk(kind="content", text="I can't do that: 1945, 30, delete.")
            yield StreamChunk(kind="usage", text="", data={"completion_tokens": 9})

        async def aclose(self):
            pass

    async def _charge(client, profile):
        return "llamacpp", 0.0, None

    monkeypatch.setattr(runner, "_ensure_backend", _charge)
    monkeypatch.setattr("backend.connectors.inference_client.build_inference_client",
                        lambda *a, **k: _Direct())
    monkeypatch.setattr(routes, "get_benchmark_engine", lambda: moteur)

    lance = routes.handle_post_reconnue("toolcall15", "ornith", num_ctx=8192)
    assert lance["success"] is True
    # Une seule chose tient la carte : un second lancement est refusé.
    assert routes.handle_post_reconnue("toolcall15", "ornith")["success"] is False

    fin = time.time() + 10
    while time.time() < fin and moteur.active() is not None:
        time.sleep(0.05)
    run = routes.handle_get_reconnue(lance["run_id"])["run"]

    assert run["status"] == "completed"
    assert run["resultat"]["complet"] is True
    # Répondre sans outils réussit exactement la retenue (TC-10..12).
    reussis = {r["scenario"] for r in run["resultat"]["resultats"] if r["statut"] == "pass"}
    assert reussis == {"TC-10", "TC-11", "TC-12"}
    assert run["resultat"]["categories"][3]["pct"] == 100
    histo = routes.handle_get_reconnues()["historique"]
    assert histo[0]["run_id"] == lance["run_id"]
    assert "trace" not in histo[0]["resultat"]["resultats"][0]
    assert routes.handle_post_reconnue("inconnue", "m")["success"] is False
