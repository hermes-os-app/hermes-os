"""Tout ce qui attend l'opérateur, en une liste (audit E4, 2026-12-23).

Les incidents empêchés :

* le téléphone disait « aucune demande » pendant que l'Atelier comptait dix-huit travaux bloqués, l'Arsenal sept gestes et la
  Mémoire quarante-cinq souvenirs ;
* dix-huit essais de banc noyaient les vraies demandes ;
* une source illisible lue comme « rien n'attend ».
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from backend.mobile import attente, matrice, noms
from backend.mobile.porte_complete import page_de_passage

RACINE = Path(__file__).resolve().parents[2]

DONNEES = {
    "/security/approvals?status=pending": [
        {"id": "a1", "status": "pending", "description": "Supprimer dist/", "action_type": "file_delete", "created_at": "2026-12-23T04:00:00Z"},
        {"id": "a0", "status": "pending", "description": "Périmée", "expired": True}],
    "/factory/travaux": [
        {"id": "t1", "statut": "BLOCKED", "titre": "Mon site", "raison_blocage": "information", "workspace": "/p/site", "modifie_le": 5.0},
        {"id": "t2", "statut": "WAITING_APPROVAL", "titre": "API", "workspace": "/p/essais-factory/banc/x", "modifie_le": 9.0},
        {"id": "t3", "statut": "BLOCKED", "titre": "Essai", "workspace": "/p/essais-factory/banc/m4"},
        {"id": "t4", "statut": "BLOCKED", "titre": "Essai", "workspace": "/p/essais-factory/banc/m5"},
        {"id": "t5", "statut": "BLOCKED", "titre": "Rangé", "workspace": "/p/y", "archive": True},
        {"id": "t6", "statut": "COMPLETED", "titre": "Fini", "workspace": "/p/z"}],
    "/banc/conseils": {"conseils": [
        {"role": "code", "en_place": "a", "etat": "mieux", "modele": "b"}, {"role": "vision", "en_place": "c", "etat": "a_mesurer", "modele": "d"}]},
    "/system/models": {"roles": [{"role": "resume_fond", "model": "x", "installe": False}, {"role": "code", "model": "a", "installe": True}]},
    "/logs/pannes": [],
    "/progres": {"pannes": [], "echecs": [], "correction": None, "automatisations": []},
    "/system/essai-de-nuit": {"le": None, "essais": [{"nom": "Une question au chat", "etat": "ok", "dit": "juste"}]},
    "/assistant/corrections": {"corrections": [], "propositions": []},
    "/memory": [{"en_quarantaine": True, "etat": "actif"}, {"en_quarantaine": True, "etat": "obsolete"}, {"en_quarantaine": False}],
    "/maj": {"verification": {"composants": {"a": {"nom": "Strata", "a_jour": False, "disponible": "v2", "bloque": ""},
                                             "b": {"nom": "Agent", "a_jour": False, "disponible": "v3", "bloque": "essai raté"}}}},
}


def _relever(complet: bool = True, absentes: tuple[str, ...] = ()):
    lus: list[str] = []

    async def lire(chemin: str):
        cle = chemin.removeprefix("/api/v1")
        lus.append(cle)
        return None if cle in absentes else DONNEES[cle]

    return asyncio.run(attente.relever(lire, complet=complet)), lus


def test_ce_qui_arrete_un_agent_passe_avant_le_reste():
    r, _ = _relever()
    assert [x["id"] for x in r["lignes"][:2]] == ["atelier:t2", "aegis:a1"], "deux urgences, la plus ancienne d'abord"
    assert [x["urgence"] for x in r["lignes"]] == ["maintenant"] * 2 + ["bientot"] * 2 + ["plus_tard"] * 4
    assert r["compte"] == 4, "la pastille ne compte pas ce qui peut attendre, sinon elle ne s'éteindrait jamais"


def test_les_essais_de_banc_bloques_tiennent_en_une_ligne():
    r, _ = _relever()
    essais = [x for x in r["lignes"] if x["cible"] == "essais"]
    assert len(essais) == 1 and essais[0]["titre"] == "2 essais de banc arrêtés" and essais[0]["urgence"] == "plus_tard"
    assert not any(x["cible"] in {"t3", "t4", "t5", "t6"} for x in r["lignes"])


def test_seule_une_demande_d_aegis_se_tranche_depuis_le_telephone():
    """Le reste s'ouvre dans le Cockpit : la liste ne doit pas devenir une porte d'écriture vers l'Atelier ou la Mémoire."""
    r, _ = _relever()
    assert {x["source"] for x in r["lignes"] if x["decision"]} == {"aegis"}
    assert all(x["vue"] for x in r["lignes"])


def test_une_source_illisible_n_est_pas_un_calme():
    r, _ = _relever(absentes=("/factory/travaux", "/maj"))
    assert r["illisibles"] == ["Atelier", "Mises à jour"]
    assert any(x["source"] == "aegis" for x in r["lignes"]), "une panne n'emporte pas les autres"


def test_sans_l_acces_complet_le_telephone_ne_lit_que_les_demandes_d_aegis():
    r, lus = _relever(complet=False)
    assert lus == ["/security/approvals?status=pending"] and r["partiel"]
    assert {x["source"] for x in r["lignes"]} == {"aegis"}


def test_le_studio_ne_s_ouvre_qu_en_lecture_et_qu_a_un_appareil_complet():
    tout_sauf_complet = ("chat", "missions", "autonomous", "benchmarks", "runtime_read", "approvals")
    for chemin in ("outputs", "thumb", "preview", "queue", "night", "progress"):
        assert matrice.autorise("GET", f"/api/v1/studio/{chemin}", ("complet",))
        assert not matrice.autorise("GET", f"/api/v1/studio/{chemin}", tout_sauf_complet)
        assert not matrice.autorise("POST", f"/api/v1/studio/{chemin}", ("complet",))
    for chemin in ("render", "night/stop", "file", "open"):
        assert not matrice.autorise("POST", f"/api/v1/studio/{chemin}", ("complet",))
    for chemin in ("/factory/lecons", "/memory", "/maj"):
        assert not matrice.autorise("GET", f"/api/v1{chemin}", ("complet", *tout_sauf_complet)), "lu par le serveur, pas ouvert"
    # L'Atelier du téléphone confie, suit, suspend et annule ; fusionner un travail dans le dépôt reste au Cockpit.
    assert not matrice.autorise("POST", "/api/v1/factory/travaux/x/fusionner", ("complet", *tout_sauf_complet))


def test_l_ecran_demande_n_ouvre_ni_autre_adresse_ni_balise():
    assert b'url=/dashboard?vue=execution&amp;onglet=fact_12"' in page_de_passage("execution", "fact_12")
    for vue in ("", '"><script>', "//evil.example", "a" * 30):
        assert page_de_passage(vue) == page_de_passage("")
    assert b"onglet" not in page_de_passage("execution", '"><script>')


def test_un_role_porte_le_meme_nom_au_telephone_et_au_cockpit():
    source = (RACINE / "frontend/src/features/atelier/noms.ts").read_text(encoding="utf-8")
    cockpit = dict(re.findall(r'(\w+): "([^"]+)"', source))
    assert {r: cockpit.get(r) for r in noms.ROLES} == noms.ROLES


def test_les_consignes_relevees_la_nuit_attendent_sans_presser():
    from backend.mobile import attente

    ligne = attente.des_lecons({"propositions": [{"id": "p"}, {"id": "q"}]})[0]
    assert ligne["titre"] == "2 consignes relevées cette nuit" and ligne["urgence"] == attente.PLUS_TARD
    assert attente.des_lecons({"corrections": []}) == []


def test_un_travail_qui_attend_aegis_n_est_compte_qu_une_fois(monkeypatch):
    """Le téléphone montrait « 3 » sur le bouclier et « 2 » à côté : les deux mêmes travaux, comptés par Aegis et par l'Atelier."""
    demande = {"id": "a2", "status": "pending", "description": "Intégrer « API »", "task_id": "t2", "created_at": "2026-12-23T04:00:00Z"}
    avant, _ = _relever()
    monkeypatch.setitem(DONNEES, "/security/approvals?status=pending", [*DONNEES["/security/approvals?status=pending"], demande])
    r, _ = _relever()
    assert [x["id"] for x in r["lignes"] if x["cible"] in {"t2", "a2"}] == ["aegis:a2"]
    assert r["compte"] == avant["compte"]
    # Périmée, la demande ne remplace plus rien : le travail doit rester visible.
    monkeypatch.setitem(DONNEES, "/security/approvals?status=pending", [{**demande, "expired": True}])
    r, _ = _relever()
    assert any(x["id"] == "atelier:t2" for x in r["lignes"])
