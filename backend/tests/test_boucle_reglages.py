"""Boucle diagnostic → banc → approbation → application (§9.3 Lot D, item 21).

Le moteur d'évolution de HOS-058 affichait « +20 % appliqué » pour des
changements qui n'avaient pas eu lieu. Ces tests tiennent ce qui ferait
mentir celle-ci : une proposition qui passerait sans banc, un banc qui
laisserait reculer le contrôle, un réglage posé sans Aegis, un réglage
posé que rien ne lit.
"""
from __future__ import annotations

import pytest

from backend.integrations.laya import client
from backend.learning import boucle, jeux, reglages

ACTUELS = {"laya.seuil_oui": 0.9, "laya.seuil_exigeant": 0.6}


@pytest.fixture(autouse=True)
def _moteur_laya(monkeypatch):
    """Ces tests décrivent la boucle sur le moteur Laya, avec ses seuils
    livrés (0,9/0,6). Depuis le 2026-10-02 le moteur par défaut est
    GLiNER2.5-Decide : on l'épingle, plutôt que de dépendre du défaut. Le
    passage d'un moteur à l'autre a ses propres tests, en fin de fichier."""
    monkeypatch.setenv("HERMES_CLASSIFIEUR", "laya")


def _probas(exigeant_des_positifs: float = 0.55) -> dict[str, dict]:
    """Des probabilités synthétiques : rien pour les quatre questions,
    `exigeant` à `exigeant_des_positifs` sur les demandes exigeantes, 0,1
    ailleurs. À 0,55, le seuil livré (0,6) les manque toutes."""
    exigeantes = {m for m, e in jeux.EXIGEANT_REGLAGE + jeux.EXIGEANT_CONTROLE if e == 1}
    return {m: {"code_help": 0.0, "puzzle": 0.0, "web": 0.0, "compose": 0.0,
                "exigeant": exigeant_des_positifs if m in exigeantes else 0.1}
            for m in boucle._messages()}


# ── Décision et seuils ──────────────────────────────────────────────────

def test_la_decision_de_laya_est_celle_de_production_a_seuils_donnes():
    p = {"code_help": 0.95, "web": 0.83, "puzzle": 0.1, "compose": 0.0, "exigeant": 0.97}
    assert client.decider(p, 0.9, 0.6) == ("code_analysis", 0.95)
    assert client.decider(p, 0.96, 0.6) == (client.TACHE_EXIGEANTE, 0.97)
    assert client.decider(p, 0.96, 0.98) is None


def test_un_seuil_appris_est_lu_par_le_client_et_se_retablit():
    assert client.seuils() == (client.SEUIL_OUI, client.SEUIL_EXIGEANT)
    reglages.get_reglages().poser("laya.seuil_exigeant", 0.55, proposition="p1")
    assert client.seuils() == (client.SEUIL_OUI, 0.55)
    reglages.get_reglages().retirer("laya.seuil_exigeant")
    assert client.seuils()[1] == client.SEUIL_EXIGEANT


def test_un_fichier_d_etat_abime_ne_coupe_ni_laya_ni_le_routage():
    reglages.get_reglages().poser("laya.seuil_oui", 7, proposition="p")      # hors bornes
    reglages.get_reglages().poser("routage.writing", ["inconnu"], proposition="p")
    assert client.seuils()[0] == client.SEUIL_OUI
    assert reglages.routage("writing", ["a"], {"a"}, {"writing": ["a"]}) == ["a"]


@pytest.mark.parametrize("cle, valeur", [
    ("laya.seuil_oui", 0.3), ("laya.seuil_oui", "x"), ("autre.chose", 1),
    ("routage.writing", ["standard", "standard"]), ("routage.inexistant", ["standard"]),
    ("routage.writing", ["role_absent"]),
])
def test_une_valeur_hors_catalogue_est_refusee(cle, valeur):
    with pytest.raises(reglages.ReglageInvalide):
        reglages.valider(cle, valeur, routing={"writing": ["standard"]}, roles={"standard", "swift"})


def test_le_routeur_lit_l_ordre_appris_et_le_perd_au_retablissement():
    from backend.core.router import ModelRouter

    routeur = ModelRouter({
        "roles": {"a": {"model": "ma", "tier": "fast", "num_ctx": 8192},
                  "b": {"model": "mb", "tier": "fast", "num_ctx": 8192}},
        "routing": {"writing": ["a", "b"]}})
    assert routeur.select_model("writing").role == "a"
    reglages.get_reglages().poser("routage.writing", ["b", "a"], proposition="p")
    assert routeur.select_model("writing").role == "b"
    reglages.get_reglages().retirer("routage.writing")
    assert routeur.select_model("writing").role == "a"


# ── Banc des seuils ─────────────────────────────────────────────────────

def test_le_banc_trouve_le_seuil_qui_decide_mieux_et_le_controle_le_confirme():
    probas = _probas(0.55)
    assert boucle.chercher("laya.seuil_exigeant", probas, ACTUELS) == pytest.approx(0.55)
    porte = boucle.porte_seuil(probas, ACTUELS, "laya.seuil_exigeant", 0.55)
    assert porte["acceptee"], porte["raison"]
    assert porte["apres"]["exigeant_controle"]["vrais_positifs"] > porte["avant"]["exigeant_controle"]["vrais_positifs"]


def test_le_banc_refuse_un_seuil_qui_fait_reculer_le_controle():
    """Un seuil qui aide le réglage mais ajoute une fausse alarme au
    contrôle ne passe pas — c'est tout l'objet du jeu tenu à l'écart."""
    probas = _probas(0.55)
    simple = next(m for m, e in jeux.EXIGEANT_CONTROLE if e == 0)
    probas[simple]["exigeant"] = 0.57
    porte = boucle.porte_seuil(probas, ACTUELS, "laya.seuil_exigeant", 0.55)
    assert not porte["acceptee"]
    assert "exigeant_controle" in porte["raison"] and "fausse" in porte["raison"]


def test_rien_a_changer_quand_le_seuil_actuel_decide_deja_au_mieux():
    """Égalité : la valeur en place reste. Mesuré sur Laya le 2026-10-01 :
    aucun des deux seuils livrés n'avait mieux sur la grille."""
    assert boucle.chercher("laya.seuil_exigeant", _probas(0.7), ACTUELS) is None


def test_une_erreur_que_le_seuil_ne_controle_pas_ne_le_rend_pas_irreglable():
    """Premier passage réel : « Write a short blog post about Linux »
    échappe aux règles et part en conversation exigeante — erreur que
    `seuil_oui` ne corrige pas. Exiger zéro erreur bloquait toute recherche."""
    probas = _probas(0.55)
    probas["Write a short blog post about Linux"]["exigeant"] = 0.74
    assert boucle.chercher("laya.seuil_exigeant", probas, ACTUELS) == pytest.approx(0.55)


# ── Routage par les avis ────────────────────────────────────────────────

CONFIG = {"roles": {"standard_qualite": {"model": "q27"}, "standard": {"model": "ornith"},
                    "swift": {"model": "lfm"}},
          "routing": {"writing": ["standard_qualite", "standard"], "rephrase": ["swift", "standard"]}}


def _groupes(n, utiles, modele="q27", tache="writing"):
    return [{"modele": modele, "moteur": "llamacpp", "type_tache": tache, "avis": n, "utiles": utiles}]


def test_trop_peu_d_avis_ne_fait_pas_de_proposition():
    assert boucle.diagnostiquer_routage(_groupes(boucle.AVIS_MIN - 1, 0), CONFIG) == []


def test_assez_de_pouces_bas_proposent_le_candidat_suivant():
    plans = boucle.diagnostiquer_routage(_groupes(10, 4), CONFIG)
    assert [p["proposee"] for p in plans] == [["standard", "standard_qualite"]]
    assert plans[0]["_candidat"] == "ornith"


def _comparaison(statut, comparable=True, qualite=0.0):
    return lambda c, t, r: {"candidate": {"status": statut}, "incumbent": {"status": "qualified"},
                            "comparable": comparable, "deltas": {"quality_pct": qualite,
                                                                 "reliability_pct": 0.0}}


def test_sans_preuve_du_candidat_la_proposition_reste_a_mesurer():
    porte = boucle.porte_routage("writing", "ornith", "q27", _comparaison("not_measured"))
    assert not porte["acceptee"] and porte["a_mesurer"]
    assert "Benchmark Suite" in porte["raison"] and porte["role_de_banc"] == "standard"


def test_un_candidat_qui_recule_sur_la_qualite_est_refuse():
    porte = boucle.porte_routage("code_generation", "m2", "m1", _comparaison("qualified", qualite=-5.0))
    assert not porte["acceptee"] and "quality_pct" in porte["raison"]
    assert porte["role_de_banc"] == "code"


# ── La boucle entière : banc, Aegis, application, chemin réel ──────────

class _Aegis:
    def __init__(self, verdict):
        self.verdict, self.actions = verdict, []

    def evaluate(self, action):
        from types import SimpleNamespace

        self.actions.append(action)
        return SimpleNamespace(verdict=self.verdict, reason="r")


@pytest.fixture
def isole(tmp_path, monkeypatch):
    monkeypatch.setattr(boucle, "_fichier", lambda: tmp_path / "propositions.json")


def test_rien_n_est_applique_sans_aegis_puis_le_chemin_reel_le_lit(isole, monkeypatch):
    from backend.security.aegis_engine import Verdict

    probas = _probas(0.55)
    r = boucle.diagnostiquer(probas=probas, groupes=[], config=CONFIG)
    prop = next(p for p in r["propositions"] if p["cible"] == "laya.seuil_exigeant")
    assert prop["statut"] == boucle.PROPOSEE and "probabilites" not in prop["mesures"]

    aegis = _Aegis(Verdict.REQUIRE_HUMAN_VALIDATION)
    monkeypatch.setattr(boucle, "_aegis", lambda: aegis)
    assert boucle.appliquer(prop["id"])["statut"] == boucle.APPROBATION_REQUISE
    assert client.seuils()[1] == client.SEUIL_EXIGEANT           # rien n'a changé
    assert dict(aegis.actions[0].discriminants)["valeur"] == "0.55"

    aegis.verdict = Verdict.ALLOW
    monkeypatch.setattr(boucle, "probabilites_mesurees", lambda: probas)
    sortie = boucle.appliquer(prop["id"])
    assert sortie["statut"] == boucle.APPLIQUEE
    assert sortie["verification"]["conforme"] is True
    assert client.seuils()[1] == pytest.approx(0.55)

    assert boucle.retablir(prop["id"])["statut"] == boucle.RETABLIE
    assert client.seuils()[1] == client.SEUIL_EXIGEANT


def test_une_proposition_refusee_par_le_banc_ne_s_applique_pas(isole, monkeypatch):
    probas = _probas(0.55)
    simple = next(m for m, e in jeux.EXIGEANT_CONTROLE if e == 0)
    probas[simple]["exigeant"] = 0.57
    r = boucle.diagnostiquer(probas=probas, groupes=[], config=CONFIG)
    prop = next(p for p in r["propositions"] if p["cible"] == "laya.seuil_exigeant")
    assert prop["statut"] == boucle.REFUSEE
    monkeypatch.setattr(boucle, "_aegis", lambda: pytest.fail("Aegis ne doit pas être sollicité"))
    with pytest.raises(boucle.PropositionRefusee):
        boucle.appliquer(prop["id"])


def test_laya_absente_n_invente_aucune_proposition(isole, monkeypatch):
    def _absente():
        raise boucle.LayaIndisponible("Laya ne répond pas")

    monkeypatch.setattr(boucle, "probabilites_mesurees", _absente)
    r = boucle.diagnostiquer(groupes=[], config=CONFIG)
    assert r["propositions"] == [] and "Laya" in r["examen"]["laya"]


def test_les_routes(client_api, isole, monkeypatch):
    monkeypatch.setattr(boucle, "probabilites_mesurees", lambda: _probas(0.7))
    monkeypatch.setattr("backend.conversation.avis.agreger", lambda s: [])
    r = client_api.post("/api/v1/system/reglages-appris/diagnostic")
    assert r.status_code == 200 and r.json()["propositions"] == []
    assert "rien à changer" in r.json()["examen"]["laya.seuil_exigeant"]
    etat = client_api.get("/api/v1/system/reglages-appris").json()
    assert etat["livres"] == {"laya.seuil_oui": client.SEUIL_OUI,
                              "laya.seuil_exigeant": client.SEUIL_EXIGEANT}
    assert client_api.post("/api/v1/system/reglages-appris/inconnue/appliquer").status_code == 409


@pytest.fixture
def client_api(client):
    return client


# ── Deux moteurs, deux échelles (2026-10-02) ────────────────────────────


def test_un_seuil_appris_sur_laya_ne_s_applique_pas_a_decide(monkeypatch):
    """Incident évité : GLiNER2.5-Decide remplace Laya avec une autre échelle
    de scores (0,7 contre 0,9). Un 0,95 appris sur Laya appliqué à GLiNER
    lui ferait tout manquer, sans un mot."""
    reglages.get_reglages().poser("laya.seuil_oui", 0.95, proposition="p-laya")
    try:
        assert client.seuils()[0] == pytest.approx(0.95)
        monkeypatch.setenv("HERMES_CLASSIFIEUR", "decide")
        assert client.seuils() == (0.7, 0.7)
        assert client.cles() == ("decide.seuil_oui", "decide.seuil_exigeant")
    finally:
        reglages.get_reglages().retirer("laya.seuil_oui")


def test_un_moteur_inconnu_ne_coupe_pas_le_routage(monkeypatch):
    monkeypatch.setenv("HERMES_CLASSIFIEUR", "turbo")
    assert client.moteur() == "decide" and client.url_de_base().endswith(":8099")


def test_le_banc_regle_les_seuils_du_moteur_en_service(isole, monkeypatch):
    """Les probabilités mesurées viennent du moteur en service : la
    proposition doit viser ses clés, jamais celles de l'autre."""
    monkeypatch.setenv("HERMES_CLASSIFIEUR", "decide")
    r = boucle.diagnostiquer(probas=_probas(0.65), groupes=[], config=CONFIG)
    cibles = {p["cible"] for p in r["propositions"]} | set(r["examen"])
    assert not any(c.startswith("laya.seuil") for c in cibles)
    assert "decide.seuil_exigeant" in cibles
    assert boucle.etat()["moteur"] == "decide"
