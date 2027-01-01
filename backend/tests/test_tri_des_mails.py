"""Trier, supprimer et préparer ses réponses depuis le chat et Jarvis (2026-12-30) : à la corbeille, jamais effacé, et rien d'utile dans un lot."""
from __future__ import annotations

import json
import re
import time

import pytest

from backend.jarvis import cerveau as module_cerveau, gestes
from backend.quotidien import courriels, courriels_gestes as cg, courriels_tri as tri
from backend.quotidien.connexions import ConnexionRefusee
from backend.tests.test_gestion_mails_agenda import Boite, _brancher, _mail, donnees  # noqa: F401 — `donnees` prépare chaque test

pytestmark = pytest.mark.asyncio
CORBEILLE = '"[Gmail]/Corbeille"'


class Messagerie(Boite):
    """Une boîte dont les mails changent vraiment de dossier."""

    def __init__(self, dossiers, refuse_apres=None):
        super().__init__()
        self.dossiers, self.ici, self.copyuid, self.refuse_apres, self.moves = dossiers, "INBOX", None, refuse_apres, 0

    def list(self):
        return "OK", [*super().list()[1], b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Corbeille"']

    def select(self, dossier, readonly=False):
        self.ici = dossier
        return super().select(dossier, readonly)

    def response(self, _code):
        dit, self.copyuid = self.copyuid, None
        return "COPYUID", [dit]

    def uid(self, commande, *args):
        self.appels.append((commande, *args))
        contenu = self.dossiers.setdefault(self.ici, {})
        if commande == "FETCH":
            return "OK", [(f"1 (UID {u} X".encode(), f"Message-ID: {contenu[u]}\r\n\r\n".encode()) for u in _numeros(args[0]) if u in contenu]
        if commande == "MOVE":
            self.moves += 1
            if self.refuse_apres is not None and self.moves > self.refuse_apres:
                raise OSError("coupé")
            la_bas, neufs = self.dossiers.setdefault(args[1], {}), []
            for u in _numeros(args[0]):
                neufs.append(str(900 + len(la_bas)))
                la_bas[neufs[-1]] = contenu.pop(u)
            self.copyuid = f"1 {args[0]} {','.join(neufs)}".encode()
            return "OK", [None]
        if commande == "SEARCH":
            mid = args[-1].strip('"')
            return "OK", [" ".join(u for u, m in contenu.items() if m == mid).encode()]
        return "OK", [b""]


def _numeros(texte):
    return re.findall(r"\d+", texte)


@pytest.fixture(autouse=True)
def propre(monkeypatch):
    tri.oublier()
    monkeypatch.setattr(cg, "_corbeille", {})
    monkeypatch.setattr(cg, "_brouillons", {})

    async def relire(*, neuf=False):
        return courriels._vue()

    monkeypatch.setattr(courriels, "lire", relire)
    yield
    tri.oublier()


def _releve(monkeypatch, messages, categories=None):
    monkeypatch.setattr(tri, "_relever", lambda jours: ([{"suivi": False, **m} for m in messages], categories or {}))


async def _tout_est_pub(_consigne, contenu, _schema):
    return json.dumps({"utile": [], "pub": list(range(1, contenu.count("\n") + 2)), "inutile": []})


async def test_un_lot_ne_contient_ni_personne_ni_mail_suivi_ni_expediteur_non_juge(monkeypatch):
    ana = _mail("1", "Ana Petit", "Devis", "")
    promo, suivi = (_mail(i, "Promo", "Soldes", "", collectif=True) for i in ("2", "3"))
    _releve(monkeypatch, [ana, promo, {**suivi, "suivi": True}])
    r = await tri.trier(30, repondre=_tout_est_pub)
    assert (r["utiles"]["nombre"], r["pubs"]["nombre"]) == (2, 1)

    async def en_panne(*_a):
        raise ConnexionRefusee("aucun modèle")

    tri.oublier()
    r = await tri.trier(30, repondre=en_panne)
    assert r["utiles"]["nombre"] == 3  # personne n'a jugé : dans le doute, utile


async def test_une_facture_rangee_en_promotion_par_gmail_reste_utile(monkeypatch):
    _releve(monkeypatch, [_mail("5", "EDF", "Votre facture", "", collectif=True)], {"promotions": {"5"}, "social": set(), "primary": set()})

    async def utile(*_a):
        return '{"utile": [1], "pub": [1], "inutile": []}'  # cité deux fois : utile l'emporte

    assert (await tri.trier(30, repondre=utile))["utiles"]["nombre"] == 1


async def test_supprimer_met_a_la_corbeille_et_se_defait(monkeypatch):
    b = _brancher(monkeypatch, Messagerie({"INBOX": {"1": "<1@x>", "2": "<2@x>"}}))
    r = await tri.supprimer(["2"])
    assert r["fait"] == 1 and list(b.dossiers[CORBEILLE].values()) == ["<2@x>"] and "2" not in courriels._lus
    assert (await cg.ranger([], "remettre"))["fait"] == 1
    assert sorted(b.dossiers["INBOX"].values()) == ["<1@x>", "<2@x>"] and not b.dossiers[CORBEILLE]
    assert not [a for a in b.appels if "Deleted" in str(a) or "EXPUNGE" in str(a) or a[0] == "STORE"]


async def test_un_numero_qui_a_change_de_mail_n_est_pas_supprime(monkeypatch):
    b = _brancher(monkeypatch, Messagerie({"INBOX": {"2": "<autre@x>"}}))
    r = await tri.supprimer(["2"])
    assert r["fait"] == 0 and r["laisses"] == 1 and b.moves == 0


async def test_une_coupure_en_route_rend_ce_qui_est_deja_parti(monkeypatch):
    monkeypatch.setattr(tri, "PAR_ENVOI", 1)
    messages = [_mail(str(i), "Promo", "Soldes", "", collectif=True) for i in range(1, 4)]
    _releve(monkeypatch, messages)
    await tri.trier(30, repondre=_tout_est_pub)
    b = _brancher(monkeypatch, Messagerie({"INBOX": {str(i): f"<{i}@x>" for i in range(1, 4)}}, refuse_apres=2))
    r = await tri.nettoyer("pubs")
    assert (r["fait"], r["laisses"]) == (2, 1)
    b.refuse_apres = None
    assert (await cg.ranger([], "remettre"))["fait"] == 2 and len(b.dossiers["INBOX"]) == 3


async def test_un_expediteur_ambigu_se_demande(monkeypatch):
    a, b = _mail("1", "Orange", "Facture", "", collectif=True), _mail("2", "Orange Bleue", "Séance", "", collectif=True)
    _releve(monkeypatch, [{**a, "adresse": "info@orange.fr"}, {**b, "adresse": "salle@orangebleue.fr"}])
    await tri.trier(30, repondre=_tout_est_pub)
    with pytest.raises(ConnexionRefusee, match="plusieurs expéditeurs"):
        await tri.nettoyer(expediteur="orange")
    boite = _brancher(monkeypatch, Messagerie({"INBOX": {"1": "<1@x>", "2": "<2@x>"}}))
    assert (await tri.nettoyer(expediteur="info@orange.fr"))["fait"] == 1 and list(boite.dossiers["INBOX"]) == ["2"]


async def test_un_lot_porte_sur_la_liste_vue(monkeypatch):
    """Un mail arrivé après le tri n'a été montré à personne : il ne part pas avec le lot."""
    _releve(monkeypatch, [_mail("1", "Promo", "Soldes", "", collectif=True)])
    await tri.trier(30, repondre=_tout_est_pub)
    _releve(monkeypatch, [_mail(i, "Promo", "Soldes", "", collectif=True) for i in ("1", "2")])
    b = _brancher(monkeypatch, Messagerie({"INBOX": {"1": "<1@x>", "2": "<2@x>"}}))
    assert (await tri.nettoyer("pubs"))["fait"] == 1 and list(b.dossiers["INBOX"]) == ["2"]


async def test_un_modele_en_ligne_ne_trie_ni_ne_supprime():
    cg.tour_en_ligne(True)
    for geste in (tri.trier(30), tri.supprimer(["1"]), tri.nettoyer("pubs"), cg.preparer_les_reponses()):
        with pytest.raises(ConnexionRefusee, match="modèle en ligne"):
            await geste
    cg.tour_en_ligne(False)


async def test_refaire_un_brouillon_remplace_le_precedent(monkeypatch):
    b = _brancher(monkeypatch, Messagerie({}))
    demandes = []

    async def poser(messages, schema=None):
        demandes.append(messages[0]["content"])
        return "Bonjour Ana, mardi me va."

    monkeypatch.setattr(courriels, "poser", poser)
    await cg.repondre("1", "mardi me va")
    ancien = str(b.depose[2]["Message-ID"])
    b.dossiers['"[Gmail]/Brouillons"'] = {"40": ancien}
    r = await cg.repondre("1", "plus court")
    assert "remplace" in r and "mardi me va." in demandes[1]
    assert not b.dossiers['"[Gmail]/Brouillons"'] and list(b.dossiers[CORBEILLE].values()) == [ancien]
    assert (await cg.preparer_les_reponses())["fait"] == 0  # Ana a déjà son brouillon


async def test_un_brouillon_demande_a_la_voix_passe_par_le_modele_de_jarvis(monkeypatch):
    """2026-12-30 : il réclamait le modèle du chat, 14,8 Gio, à côté de Jarvis."""
    from backend.runtime import llamacpp_server, question_locale

    class Jarvis:
        pret = True

        async def question(self, messages, schema=None):
            return " Oui. "

    monkeypatch.setattr(module_cerveau, "_instance", Jarvis())
    monkeypatch.setattr(llamacpp_server, "get_llamacpp_server_manager", lambda: type("G", (), {"current_profile": None})())
    monkeypatch.setattr(question_locale, "demander", lambda *a, **k: pytest.fail("aucun autre modèle ne doit se charger"))
    assert await courriels.poser([{"role": "user", "content": "?"}]) == "Oui."


async def test_jarvis_dit_ou_sont_partis_les_mails():
    dit = gestes.dit_fait("mails.nettoyer", json.dumps({"fait": 14, "reste": 3}))
    assert "14 mails à la corbeille" in dit and "remets-les" in dit and "Il en reste 3" in dit
    assert {"mails.trier", "mails.supprimer", "mails.nettoyer", "mails.preparer_reponses"} <= set(gestes.PERMISES)


async def test_les_dates_partent_en_anglais():
    assert re.fullmatch(r"\d\d-(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)-\d{4}", tri._depuis(30)) and time.time()


async def test_le_recu_d_une_boutique_ne_part_pas_avec_ses_publicites(monkeypatch):
    objets = ["Votre commande est expédiée", "Facture n° 12", "Livraison offerte ce week-end"]
    _releve(monkeypatch, [_mail(str(i), "Boutique", o, "", collectif=True) for i, o in enumerate(objets, 1)])
    r = await tri.trier(30, repondre=_tout_est_pub)
    assert (r["utiles"]["nombre"], r["pubs"]["nombre"]) == (2, 1)


async def test_une_recherche_pleine_dit_qu_il_peut_y_en_avoir_d_autres(monkeypatch):
    monkeypatch.setattr(cg, "_chercher", lambda mots: [_mail(f"t{i}", "Zalando", "Soldes", "", collectif=True) for i in range(cg.TROUVES_MAX)])
    assert "mails.nettoyer" in (await cg.lister("zalando"))["note"]


async def test_le_oui_porte_sur_des_mails_nommes():
    """Essai du 2026-12-30 : Jarvis annonçait « remettre, 41292, 41291 »."""
    connus = "mail : 41, Ana Petit, Devis, 2026-12-30 ; 42, Promo, Soldes, 2026-12-30"
    assert gestes.decrire("mails.supprimer", {"mails": ["42"]}, connus) == "Mettre à la corbeille le mail de Promo, Soldes"
    assert gestes.decrire("mails.supprimer", {"mails": ["41", "42"]}, connus).endswith("les mails de Ana Petit, Devis ; de Promo, Soldes")
    assert "41" not in gestes.decrire("mails.ranger", {"geste": "remettre", "mails": ["41"]}, connus)
    assert gestes.decrire("mails.nettoyer", {"lot": "pubs"}) == "Mettre à la corbeille toutes les publicités, sur 30 jours"
    assert "de retour" in gestes.dit_fait("mails.ranger", '{"fait": 1, "geste": "remettre"}')


async def test_supprimer_un_expediteur_est_un_lot_et_demande_l_accord():
    """Essai du 2026-12-30 : sept refus de suite pour `mails.supprimer` {"expediteur"}."""
    from backend.mcp_server import cockpit

    a, _, reste = cockpit._preparer("mails.supprimer", {"expediteur": "info@orange.fr"})
    assert a.nom == "mails.nettoyer" and a.risque == cockpit.ACCORD and reste == {"expediteur": "info@orange.fr"}
    assert cockpit.cle_d_accord("mails.supprimer", {"expediteur": "x@y.fr"}) == cockpit.cle_d_accord("mails.nettoyer", {"expediteur": "x@y.fr"})
    assert cockpit._preparer("mails.supprimer", {"mails": ["4"]})[0].risque == cockpit.ACTION


@pytest.mark.parametrize("lot, partis", [("tout", ["1", "2"]), ("pubs", ["1"])])
async def test_un_expediteur_avec_un_lot_ne_deborde_jamais_sur_les_autres(monkeypatch, lot, partis):
    """Essai du 2026-12-30 : refusé après l'accord. « Tout » avec un expéditeur ne doit surtout pas vider les trois lots."""
    ms = [_mail("1", "Promo", "Soldes", "", collectif=True), _mail("2", "Promo", "Facture n° 1", "", collectif=True), _mail("3", "Autre", "Soldes", "", collectif=True)]
    _releve(monkeypatch, ms)
    await tri.trier(30, repondre=_tout_est_pub)
    b = _brancher(monkeypatch, Messagerie({"INBOX": {m["id"]: m["message_id"] for m in ms}}))
    await tri.nettoyer(lot, "promo@exemple.test")
    assert sorted(b.dossiers[CORBEILLE].values()) == [f"<{i}@x>" for i in partis]


async def test_ne_jamais_ouvrir_un_expediteur_ne_jette_pas_sa_facture(monkeypatch):
    """L'écran confirme « 1 mail » sous « Expéditeurs que tu n'ouvres jamais » : sa facture partait avec (2026-12-30)."""
    ms = [_mail("1", "Promo", "Soldes", "", collectif=True), _mail("2", "Promo", "Facture n° 1", "", collectif=True), _mail("3", "Autre", "Soldes", "", collectif=True)]
    _releve(monkeypatch, [{**m, "lu": False} for m in ms])
    assert "Promo (1)" in (await tri.trier(30, repondre=_tout_est_pub))["jamais_ouverts"]
    b = _brancher(monkeypatch, Messagerie({"INBOX": {m["id"]: m["message_id"] for m in ms}}))
    assert (await tri.nettoyer("jamais_ouverts", "Promo", 30))["fait"] == 1
    assert sorted(b.dossiers["INBOX"].values()) == ["<2@x>", "<3@x>"]
