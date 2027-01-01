"""Ce que Hermes change se retrouve et se défait ; ce que l'opérateur interdit ne se fait pas (2026-12-26)."""
import asyncio

import pytest
from fastapi import HTTPException

from backend import historique
from backend.quotidien import courses
from backend.jarvis import carnet as C
from backend.mcp_server import cockpit
from backend.security import choix_outils, ecritures_hors_projet


@pytest.fixture(autouse=True)
def isole(tmp_path, monkeypatch):
    def chemin(*morceaux):
        f = tmp_path.joinpath("etat", *morceaux)
        f.parent.mkdir(parents=True, exist_ok=True)
        return f
    monkeypatch.setattr("backend.core.etat.chemin", chemin)
    monkeypatch.setattr(ecritures_hors_projet, "lister", lambda session="", limite=50: [])


def _actions(monkeypatch, reponse, defaits):
    async def appeler(a, chemin, reste):
        return 200, reponse

    async def tracer(chemin, corps):
        if chemin.endswith("/avant"):
            return historique.preparer(corps)["id"]
        return historique.consigner(chemin.rsplit("/", 1)[1], corps)["id"]

    async def defaire(*args):
        defaits.append(args)
    monkeypatch.setattr(cockpit, "_appeler", appeler)
    monkeypatch.setattr(cockpit, "_tracer", tracer)
    monkeypatch.setattr(historique, "_defaire", defaire)


async def test_une_action_du_chat_se_defait_une_seule_fois(monkeypatch):
    defaits = []
    _actions(monkeypatch, {"id": "fact_9", "titre": "Trier"}, defaits)
    await cockpit.cockpit_do("factory.depuis_phrase", {"phrase": "Trier la liste"})
    ligne = historique.lister()[0]
    assert ligne["annulable"] and "Trier la liste" in ligne["quoi"]
    await historique.annuler(ligne["id"])
    assert defaits == [("POST", "/factory/travaux/fact_9/annuler", {})] and historique.lister()[0]["annulee"]
    with pytest.raises(HTTPException):
        await historique.annuler(ligne["id"])


async def test_une_action_sans_retour_le_dit_et_une_lecture_ne_laisse_rien(monkeypatch):
    _actions(monkeypatch, {"ok": True}, [])
    await cockpit.cockpit_do("factory.travaux")
    assert historique.lister() == []
    await cockpit.cockpit_do("studio.telegram", {"chemin": "a.mp4"})
    assert not historique.lister()[0]["annulable"] and historique.lister()[0]["raison"]


def test_un_identifiant_forge_ne_devient_pas_un_chemin():
    for mauvais in ("../security/choix", "a/b", "..", ""):
        with pytest.raises(ValueError):
            historique._sur(mauvais)


def test_chaque_inverse_vise_une_action_du_catalogue():
    assert set(historique.INVERSES) <= set(cockpit._PAR_NOM) and choix_outils.GRAVES <= set(cockpit._PAR_NOM)


async def test_le_carnet_se_remet_mais_pas_par_dessus_un_changement_plus_recent():
    c = C.Carnet()
    C.remplacer(c)
    try:
        courses.ajouter(["lait", "pain"])
        c.vider_liste()
        assert c.a_acheter() == []
        await historique.annuler(historique.lister()[0]["id"])
        assert {a["texte"].lower() for a in c.a_acheter()} == {"lait", "pain"}
        note = c.noter("appeler Paul")
        c.corriger(note["id"], "appeler Marie")
        ajout = next(x for x in historique.lister() if x["quoi"].endswith("ajouté") and "Paul" in x["quoi"])
        with pytest.raises(HTTPException, match="encore changé"):
            await historique.annuler(ajout["id"])
        avant = len(historique.lister())
        c.ajouter_rappel("fini", 1.0)
        c.echus(2.0)
        assert len(historique.lister()) == avant + 1, "un rappel qui sonne n'est pas un changement à annuler"
    finally:
        C.remplacer(None)


async def test_jamais_refuse_et_toujours_passe_sans_carte(monkeypatch):
    appels = []

    async def attendre(*a):
        appels.append(a)
        return None
    _actions(monkeypatch, {"id": "fact_1"}, [])
    monkeypatch.setattr(cockpit, "_attendre_l_accord", attendre)
    choix_outils.choisir("factory.creer", "jamais")
    r = await cockpit.cockpit_do("factory.creer", {"titre": "a", "demande": "b", "projet_id": "c"})
    assert r["fait"] is False and "interdit" in r["raison"]
    choix_outils.choisir("factory.annuler", "toujours")
    assert (await cockpit.cockpit_do("factory.annuler", {"travail": "fact_1"}))["fait"] and not appels
    assert cockpit.cle_d_accord("factory.annuler", {"travail": "fact_1"}) is None
    choix_outils.choisir("factory.pause", "demander")
    await cockpit.cockpit_do("factory.pause", {"travail": "fact_1"})
    assert len(appels) == 1 and cockpit.cle_d_accord("factory.pause", {"travail": "fact_1"})


def test_une_action_grave_ne_s_accorde_jamais_d_avance(tmp_path):
    with pytest.raises(ValueError):
        choix_outils.choisir("amelioration.installer", "toujours")
    choix_outils._fichier().write_text('{"actions": {"amelioration.installer": "toujours"}}', encoding="utf-8")
    assert choix_outils.pour("amelioration.installer", True) == "demander", "le fichier modifié à la main ne suffit pas"


def test_un_dossier_interdit_l_est_partout(tmp_path):
    prive = tmp_path / "prive"
    prive.mkdir()
    choix_outils.interdire(str(prive))
    assert "interdit" in ecritures_hors_projet.refus(prive / "a.txt", lecture=True)
    for commande in (f"cat {prive}/a.txt", "cat ../prive/a.txt", f"grep x --file={prive}/a"):
        assert choix_outils.commande_interdite(commande, str(tmp_path / "projet")), commande
    assert not choix_outils.commande_interdite("ls -la", str(tmp_path / "projet"))
    from backend.agents.aegis import AegisAgent
    from backend.security.aegis_engine import ActionRequest, Verdict

    decision = AegisAgent._resolve_decision(None, ActionRequest(action_type="file_read", description="lire", target_path=str(prive / "a.txt"),
                                                            requesting_agent="essai"))
    assert decision.verdict is Verdict.DENY
    with pytest.raises(ValueError):
        choix_outils.interdire("/")
    assert choix_outils.permettre(str(prive)) and not choix_outils.dossier_interdit(prive / "a.txt")
