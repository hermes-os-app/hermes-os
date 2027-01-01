"""Audit des écrans et captures (audit E11, E12).

La Mémoire est restée en panne de la mi-novembre au 23 décembre sans une alerte : chaque route répondait 200."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest

from backend.core import etat
from backend.ecrans import audit as A, capture as C

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def ailleurs(tmp_path, monkeypatch):
    def chemin(*p):
        f = tmp_path.joinpath(*p)
        f.parent.mkdir(parents=True, exist_ok=True)
        return f

    monkeypatch.setattr(etat, "chemin", chemin)
    monkeypatch.setattr(A, "_travail", {"etat": "repos"})
    return tmp_path


def _ecran(**o):
    return {"charge_s": 1.0, "texte": 2000, "petits": 0, "deborde": 0, "alertes": [], "console": [], "refus": {}, "accessibilite": {}, **o}


def _passage(**ecrans):
    return {"le": 0.0, "ecrans": {k.replace("_", "@"): v for k, v in ecrans.items()}}


def test_les_ecrans_connus_sont_ceux_du_cockpit():
    source = (RACINE / "frontend/src/components/vues.tsx").read_text(encoding="utf-8")
    bloc = source.split("export const VUES = {", 1)[1].split("} satisfies", 1)[0]
    servis = set(re.findall(r"^\s+(\w+): \w+View|^\s+(\w+): MemoirePage", bloc, re.M))
    servis = {a or b for a, b in servis}
    assert set(C.ECRANS) <= servis and set(A.PRINCIPAUX) <= set(C.ECRANS)


@pytest.mark.parametrize("ecran, onglet, taille", [
    ("http://exemple.org", "", "moyen"), ("dashboard", "x&y=http://a", "moyen"), ("dashboard", "", "geante")])
def test_une_capture_n_ouvre_que_le_cockpit(ecran, onglet, taille):
    with pytest.raises(C.EcranInconnu):
        C.capturer(ecran, onglet, taille)


def test_un_ecran_devenu_vide_et_une_lecture_en_echec_se_disent():
    avant = _passage(neural_moyen=_ecran())
    apres = _passage(neural_moyen=_ecran(texte=90, refus={"500 /memory/graphe": 3}))
    assert [p["quoi"] for p in A.comparer(avant, apres)] == [
        "une lecture échoue : 500 /memory/graphe", "presque vide (90 caractères, 2000 avant)"]


def test_un_defaut_deja_connu_ne_previent_pas_une_seconde_fois():
    x = _passage(studio_moyen=_ecran(console=["TypeError"], refus={"404 /x": 1}, petits=40, deborde=12, accessibilite={"color-contrast": 4}))
    assert A.comparer(x, x) == []


def test_au_premier_passage_seul_un_ecran_qui_ne_s_ouvre_pas_est_un_defaut():
    pires = A.comparer(None, _passage(garde_moyen=_ecran(petits=80), studio_moyen={"erreur": "TimeoutError : 45 s", "console": [], "refus": {}}))
    assert [(p["ecran"], p["quoi"]) for p in pires] == [("studio", "ne s'ouvre pas (TimeoutError : 45 s)")]


def _faux_navigateur():
    yield object()


def test_un_passage_s_ecrit_et_se_compare_au_precedent(monkeypatch, ailleurs):
    monkeypatch.setattr(C, "navigateur", _faux_navigateur)
    monkeypatch.setattr(A, "mesurer_un", lambda nav, e, t: _ecran())
    assert A.passer()["pires"] == []
    (premier,) = A.passages()
    premier.rename(premier.with_name("2000-01-01-000000.json"))
    monkeypatch.setattr(A, "mesurer_un", lambda nav, e, t: _ecran(charge_s=9.0) if e == "studio" else _ecran())
    assert {p["ecran"] for p in A.passer()["pires"]} == {"studio"}
    assert len(A.passages()) == 2 and A.vue()["dernier"]["pires"]


def test_cockpit_arrete_aucune_reference_n_est_ecrite(monkeypatch):
    """Sinon le passage suivant, réussi, n'aurait plus rien à quoi se comparer."""
    monkeypatch.setattr(C, "navigateur", _faux_navigateur)
    monkeypatch.setattr(A, "mesurer_un", lambda nav, e, t: {"erreur": "refus", "console": [], "refus": {}})
    with pytest.raises(RuntimeError, match="ne répond pas"):
        A.passer()
    assert A.passages() == []


def test_un_passage_par_semaine_dans_la_nuit_du_dimanche(monkeypatch):
    dimanche_3h = time.mktime((2026, 12, 27, 3, 0, 0, 0, 0, -1))
    monkeypatch.setattr(A, "dernier", lambda: {"le": dimanche_3h - 7 * 86_400})
    assert A.du(dimanche_3h) and not A.du(dimanche_3h - 3 * 3600)
    monkeypatch.setattr(A, "dernier", lambda: {"le": dimanche_3h - 600})
    assert not A.du(dimanche_3h)
    monkeypatch.setattr(A, "dernier", lambda: {"le": dimanche_3h - 12 * 86_400})
    assert A.du(dimanche_3h + 2 * 86_400), "un PC éteint le dimanche rattrape dans la semaine"


def test_l_agent_a_l_outil_et_il_rend_un_chemin(monkeypatch, ailleurs):
    from backend.mcp_server import server

    vu = ailleurs / "studio-moyen.jpg"
    monkeypatch.setattr(C, "capturer", lambda e, o="", t="moyen": vu)
    assert server.get_tool_registry()["hermes_screen_capture"]("studio") == {"success": True, "path": str(vu)}

    def refuse(*a):
        raise C.EcranInconnu("écran inconnu : bureau")

    monkeypatch.setattr(C, "capturer", refuse)
    assert server.get_tool_registry()["hermes_screen_capture"]("bureau") == {"success": False, "error": "écran inconnu : bureau"}


def test_le_resume_lu_par_l_ecran_est_du_json(monkeypatch):
    monkeypatch.setattr(A, "dernier", lambda: {**_passage(garde_moyen=_ecran(alertes=["Lecture impossible"])), "pires": []})
    assert json.loads(json.dumps(A.vue()))["dernier"]["ecrans"][0]["defauts"] == ["Lecture impossible"]
