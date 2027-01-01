"""Les commandes du téléphone vers le Contrôleur Jarvis : une proposition d'abord, le vrai nom du projet avant toute action."""
from __future__ import annotations

import asyncio

from backend.mobile import commandes
from backend.mobile.commandes import _projets_proches

PROJETS = [{"id": "p1", "name": "aube dossier test", "root_path": "/w/aube"},
           {"id": "p2", "name": "hermes os dossier test", "root_path": "/w/hermes"}]


def _appel(projets=PROJETS):
    async def appel(methode, chemin, corps):
        if chemin.endswith("/projects"):
            return 200, {"projects": projets}
        p = next(x for x in projets if chemin.endswith(x["id"]))
        return 200, p
    return appel


def _proposer(arguments, portees=("missions",)):
    pilote = commandes.Pilote()
    return pilote, asyncio.run(pilote.proposer(_appel(), "a1", portees,
                                               commandes.Interpretation("jarvis.tache", arguments)))


def test_un_nom_dicte_deforme_retrouve_son_projet_et_le_dit():
    """Mesuré : « Hope dossier test », « MSOS dossier test »."""
    assert _projets_proches("hope dossier test", PROJETS) == [PROJETS[0]]
    assert _projets_proches("msos", PROJETS, "analise mon projet msos dossier test")[0]["id"] == "p2"
    assert _projets_proches("zzz", PROJETS, "bonjour le monde") == []


def test_une_analyse_ouvre_une_proposition_qui_nomme_le_vrai_projet(monkeypatch):
    monkeypatch.setattr(commandes.Pilote, "_projet_vise",
                        lambda self, appel, pid: _coro(next(p for p in PROJETS if p["id"] == pid)))
    _, r = _proposer({"recette": "analyse_projet", "objectif": "trouver les défauts", "projet": "Hope dossier test"})
    assert r.proposition is not None
    assert "aube dossier test" in r.message
    assert r.proposition["arguments"]["chemin"] == "/w/aube"


async def _coro(valeur):
    return valeur


def test_un_projet_introuvable_ne_propose_rien_et_liste_les_projets_connus():
    _, r = _proposer({"recette": "analyse_projet", "objectif": "o", "projet": "zzz", "phrase": "bonjour le monde"})
    assert r.proposition is None and "aube dossier test" in r.message


def test_une_recherche_n_exige_pas_de_projet():
    _, r = _proposer({"recette": "recherche", "objectif": "o", "phrase": "cherche ceci sur le web"})
    assert r.proposition is not None and r.proposition["arguments"]["chemin"] == ""


def test_sans_la_portee_missions_rien_n_est_propose():
    _, r = _proposer({"recette": "recherche", "objectif": "o"}, portees=("chat",))
    assert r.proposition is None and not r.ok


def test_une_recette_inconnue_est_refusee_avant_la_proposition():
    _, r = _proposer({"recette": "effacer_tout", "objectif": "o"})
    assert r.proposition is None
