"""Désabonnement, règles par expéditeur, relances, pièces jointes et mails du briefing (2026-12-30)."""
from __future__ import annotations

import email
import email.message
import email.policy
import json
import time
from email.utils import formatdate

import pytest

from backend.jarvis import gestes
from backend.quotidien import courriels, courriels_gestes as cg, courriels_suivi as suivi, courriels_tri as tri, papiers
from backend.quotidien.connexions import ConnexionRefusee
from backend.services import briefing
from backend.tests.test_gestion_mails_agenda import _mail, donnees  # noqa: F401 — `donnees` prépare chaque test

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def propre(monkeypatch):
    tri.oublier()
    suivi._attentes.clear()
    monkeypatch.setattr(cg, "_brouillons", {})
    yield
    tri.oublier()
    suivi._attentes.clear()


def _entetes(**x):
    m = email.message.EmailMessage()
    for k, v in {"From": "Promo <promo@boutique.test>", "List-Unsubscribe": "<mailto:x@boutique.test>, <https://boutique.test/u?j=1>",
                 "List-Unsubscribe-Post": "List-Unsubscribe=One-Click", "Authentication-Results": "mx.exemple.test; dkim=pass; dmarc=pass", **x}.items():
        if v:
            m[k] = v
    return m


# ── Désabonnement ──


async def test_le_desabonnement_passe_par_le_lien_signe_et_se_retient(monkeypatch):
    monkeypatch.setattr(suivi, "_entetes_de", lambda a: _entetes())
    vus = []
    r = await suivi.desabonner("promo@boutique.test", poster=lambda u: vus.append(u) or 202)
    assert vus == ["https://boutique.test/u?j=1"] and r["service"] == "boutique.test"
    assert suivi.regles()["desabonnements"][0]["expediteur"] == "promo@boutique.test"


@pytest.mark.parametrize("change, dit", [
    ({"List-Unsubscribe-Post": ""}, "un clic"), ({"List-Unsubscribe": "<http://boutique.test/u>"}, "un clic"),
    ({"Authentication-Results": "mx; dkim=fail"}, "signé"), ({"Authentication-Results": "mx; dkim=pass; dmarc=fail"}, "signé"),
    ({"From": "Autre <autre@boutique.test>"}, "ne vient pas")])
async def test_sans_lien_officiel_signe_rien_ne_part(monkeypatch, change, dit):
    monkeypatch.setattr(suivi, "_entetes_de", lambda a: _entetes(**change))
    with pytest.raises(ConnexionRefusee, match=dit):
        await suivi.desabonner("promo@boutique.test", poster=lambda u: pytest.fail("rien ne devait partir"))
    assert not suivi.regles()["desabonnements"]


async def test_seule_la_premiere_verification_compte():
    """La messagerie écrit la sienne en tête ; l'expéditeur peut en avoir glissé une autre dans son mail."""
    m = _entetes(**{"Authentication-Results": "mx; dkim=none"})
    m["Authentication-Results"] = "faux; dkim=pass"
    with pytest.raises(ConnexionRefusee, match="signé"):
        suivi._lien(m, "promo@boutique.test")


@pytest.mark.parametrize("ip", ["127.0.0.1", "192.168.1.1", "100.100.1.1", "169.254.169.254", "::1"])
async def test_un_lien_vers_la_maison_n_est_pas_un_desabonnement(monkeypatch, ip):
    monkeypatch.setattr(suivi.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 443)), (0, 0, 0, "", (ip, 443))])
    with pytest.raises(ConnexionRefusee, match="publique"):
        suivi._adresse_publique("https://boutique.test/u")


async def test_un_service_qui_refuse_n_est_pas_un_desabonnement(monkeypatch):
    """Une redirection mène à une page qui demande de confirmer : personne n'a confirmé."""
    monkeypatch.setattr(suivi, "_entetes_de", lambda a: _entetes())
    with pytest.raises(ConnexionRefusee, match="302"):
        await suivi.desabonner("promo@boutique.test", poster=lambda u: 302)
    assert not suivi.regles()["desabonnements"]


# ── Règles ──


def _recu(ident, adresse, objet="Soldes", **x):
    m = {**_mail(ident, "Promo", objet, "", collectif=True, classe="info"), "adresse": adresse, "le": time.time(), **x}
    courriels._lus[ident] = m
    return m


async def test_une_regle_jette_ce_qui_arrive_et_rien_d_autre(monkeypatch):
    jetes = []
    monkeypatch.setattr(tri, "_jeter", lambda ms: (jetes.extend(m["id"] for m in ms) or ms, []))
    await suivi.ajouter_regle("promo@boutique.test", "jeter")
    _recu("10", "Promo@boutique.test")
    _recu("11", "promo@boutique.test", "Votre facture de mars")
    _recu("12", "promo@boutique.test", suivi=True)
    # Le chat dit « les mails déjà reçus ne bougent pas » : cinq minutes avant la règle, c'est déjà reçu (essai du 2026-12-30).
    _recu("13", "promo@boutique.test", le=time.time() - 300)
    _recu("14", "ami@boutique.test")
    assert await suivi.appliquer(list(courriels._lus.values())) == 1 and jetes == ["10"]
    assert "10" not in courriels._lus and suivi.regles()["regles"][0]["deja"] == 1


async def test_un_mail_ressorti_de_la_corbeille_n_y_retourne_pas(monkeypatch):
    jetes = []
    monkeypatch.setattr(tri, "_jeter", lambda ms: (jetes.extend(m["id"] for m in ms) or ms, []))
    await suivi.ajouter_regle("promo@boutique.test", "jeter")
    m = _recu("10", "promo@boutique.test")
    await suivi.appliquer([m])
    await suivi.appliquer([_recu("77", "promo@boutique.test", message_id=m["message_id"])])
    assert jetes == ["10"]


async def test_une_regle_ne_vise_jamais_toute_une_messagerie_publique():
    with pytest.raises(ConnexionRefusee, match="partagé"):
        await suivi.ajouter_regle("@gmail.com", "jeter")
    with pytest.raises(ConnexionRefusee, match="geste inconnu"):
        await suivi.ajouter_regle("promo@boutique.test", "effacer")


async def test_une_seule_regle_par_expediteur_et_elle_se_retire():
    await suivi.ajouter_regle("@boutique.test", "archiver")
    await suivi.ajouter_regle("@boutique.test", "jeter")
    r = suivi.regles()["regles"]
    assert len(r) == 1 and r[0]["geste"] == "jeter" and suivi._vise(r[0], "a@boutique.test") and not suivi._vise(r[0], "a@fausse-boutique.test")
    suivi.retirer_regle(r[0]["id"])
    assert not suivi.a_des_regles()


async def test_un_nom_partage_par_deux_adresses_se_demande(monkeypatch):
    monkeypatch.setattr(tri, "_tri", {i: {**_mail(i, "Promo", "x", ""), "adresse": a, "sorte": "pubs"} for i, a in (("1", "a@x.test"), ("2", "b@y.test"))})
    with pytest.raises(ConnexionRefusee, match="plusieurs expéditeurs"):
        await suivi.ajouter_regle("Promo", "jeter")


# ── Relances ──


def _message(de, a, objet, corps="", age_j=6.0, **x):
    m = email.message.EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = de, a, objet, formatdate(time.time() - age_j * 86400)
    for k, v in x.items():
        m[k.replace("_", "-")] = v
    m.set_content(corps)
    return m


class Envoyes:
    capabilities = ("IMAP4REV1", "MOVE")

    def __init__(self, envoyes, recus):
        self.contenu, self.ici, self.depose = {"envoyes": envoyes, "tout": recus}, "", None

    def list(self):
        return "OK", [b'(\\Sent) "/" envoyes', b'(\\All) "/" tout', b'(\\Drafts) "/" brouillons']

    def select(self, dossier, readonly=False):
        self.ici = dossier
        return "OK", [b"1"]

    def uid(self, commande, *args):
        ms = self.contenu.get(self.ici, [])
        if commande == "SEARCH":
            return "OK", [" ".join(str(i) for i in range(1, len(ms) + 1)).encode()]
        return "OK", [(f"1 (UID {i} X".encode(), ms[int(i) - 1].as_bytes()) for i in args[0].split(",")] if ms else [None]

    def append(self, dossier, drapeaux, quand, contenu):
        self.depose = email.message_from_bytes(contenu, policy=email.policy.default)
        return "OK", []

    def logout(self):
        pass


MOI = "moi@exemple.test"


def _boite(monkeypatch):
    b = Envoyes([_message(MOI, "Ana Petit <ana@x.test>", "Devis", "Peux-tu m'envoyer le devis ?", Message_ID="<e1@x>"),
                 _message(MOI, "Luc <luc@x.test>", "Samedi", "Tu viens ?", Message_ID="<e2@x>"),
                 _message(MOI, "Zoé <zoe@x.test>", "Clés", "Tu les as ?", Message_ID="<e3@x>"),
                 _message(MOI, "Service <no-reply@x.test>", "Question", "?", Message_ID="<e4@x>"),
                 _message(MOI, "Max <max@x.test>", "Hier", "?", age_j=1, Message_ID="<e5@x>"),
                 _message(MOI, "Merci <merci@x.test>", "Merci", "Merci beaucoup", age_j=7, Message_ID="<e6@x>")],
                [_message("Luc <autre@x.test>", MOI, "Re: Samedi", age_j=5, In_Reply_To="<e2@x>"), _message("Zoé <zoe@x.test>", MOI, "Coucou", age_j=2)])
    monkeypatch.setattr(courriels, "_ouvrir", lambda c: b)
    return b


async def test_seul_ce_qui_attend_encore_remonte(monkeypatch):
    _boite(monkeypatch)

    async def juge(consigne, texte, schema):
        assert "Ana" in texte and "Luc" not in texte and "Zoé" not in texte and "Max" not in texte and "Service" not in texte
        return json.dumps({"attend": [1]})

    r = await suivi.relances(repondre=juge)
    assert [m["adresse"] for m in r["messages"]] == ["ana@x.test"] and "devis ?" not in json.dumps(r)


async def test_la_relance_est_un_brouillon_dans_le_meme_fil(monkeypatch):
    b = _boite(monkeypatch)

    async def tous(*_):
        return json.dumps({"attend": [1, 2]})

    await suivi.relances(repondre=tous)
    r = await suivi.relancer("Ana", "As-tu pu regarder ?")
    assert r["a"] == "ana@x.test" and b.depose["In-Reply-To"] == "<e1@x>" and b.depose["Subject"] == "Re: Devis"
    with pytest.raises(ConnexionRefusee, match="aucun message"):
        await suivi.relancer("Luc", "?")


# ── Pièces jointes ──


async def test_les_factures_vont_dans_papiers_une_seule_fois(monkeypatch):
    lus = {"1": ("Votre facture", [("facture.pdf", b"%PDF-facture")]), "2": ("Photos de classe", [("affiche.pdf", b"%PDF-affiche")])}
    monkeypatch.setattr(suivi, "_avec_pdf", lambda j: ["1", "2"])
    monkeypatch.setattr(suivi, "_pdf_de", lambda b, u: lus[u])
    monkeypatch.setattr(courriels, "_ouvrir", lambda c: Envoyes([], []))

    async def texte(_suffixe, contenu):
        return "EDF\nTotal TTC 42,10 €" if b"facture" in contenu else "Fête de l'école"

    monkeypatch.setattr(papiers, "_texte_de", texte)
    r = await suivi.ranger_les_pieces()
    assert r["fait"] == 1 and r["ecartes"] == ["affiche.pdf"]
    r = await suivi.ranger_les_pieces()
    assert r["fait"] == 0 and r["deja_ranges"] == 1 and len(papiers.lister()) == 1 and "empreinte" not in papiers.lister()[0]


async def test_une_facture_trouvee_par_la_recherche_se_range_seule(monkeypatch):
    """Refusée, elle poussait le modèle à ranger toutes les factures récentes (essai du 2026-12-30)."""
    monkeypatch.setattr(cg, "_trouves", {"t7": {**_mail("t7", "EDF", "Facture", ""), "dossier": "tout"}})
    b = Envoyes([], [])
    monkeypatch.setattr(courriels, "_ouvrir", lambda c: b)
    monkeypatch.setattr(suivi, "_avec_pdf", lambda j: pytest.fail("seul le mail désigné"))
    monkeypatch.setattr(suivi, "_pdf_de", lambda boite, u: ("Facture", [("f.pdf", b"%PDF-7")]) if (boite.ici, u) == ("tout", "7") else ("", []))

    async def texte(*_):
        return "Total TTC 5,00 €"

    monkeypatch.setattr(papiers, "_texte_de", texte)
    assert (await suivi.ranger_les_pieces(["t7"]))["fait"] == 1


async def test_un_mail_trouve_se_retrouve_en_reception(monkeypatch):
    class B(Envoyes):
        def uid(self, commande, *args):
            return "OK", [b"41" if "<ici@x>" in args[-1] else b""]

    monkeypatch.setattr(courriels, "_ouvrir", lambda c: B([], []))
    m = _mail("t7", "EDF", "Facture", "")
    assert cg._en_reception([{**m, "message_id": "<ici@x>"}])[0]["id"] == "41"
    with pytest.raises(ConnexionRefusee, match="déjà rangé"):
        cg._en_reception([{**m, "message_id": "<ailleurs@x>"}])


async def test_un_faux_pdf_ne_se_range_pas():
    m = _message("a@x.test", MOI, "Facture")
    m.add_attachment(b"MZ programme", maintype="application", subtype="pdf", filename="facture.pdf")
    m.add_attachment(b"%PDF-1.7 vrai", maintype="application", subtype="octet-stream", filename="../../vraie.pdf")

    class B:
        def uid(self, _c, _u, quoi):
            return "OK", [b"1 (UID 1 RFC822.SIZE 900)"] if "SIZE" in quoi else [(b"1 (UID 1", m.as_bytes())]

    assert [c for _, c in suivi._pdf_de(B(), "1")[1]] == [b"%PDF-1.7 vrai"]


# ── Briefing, chat et Jarvis ──


async def test_le_briefing_dit_des_noms_et_des_nombres_jamais_un_objet(monkeypatch):
    courriels._lus["1"].update(classe=courriels.REPONDRE)

    async def relire(*, neuf=False):
        return courriels._vue()

    async def trier(jours, juger):
        assert not juger
        tri._tri.update({"2": {**courriels._lus["2"], "sorte": tri.PUBS}, "3": {**_mail("3", "EDF", "Contrat 123", ""), "lu": False, "sorte": tri.UTILE}})

    monkeypatch.setattr(courriels, "lire", relire)
    monkeypatch.setattr(tri, "_trier", trier)
    dit = await suivi.matin()
    assert "1 mail attend ta réponse, de Ana Petit." in dit and "de EDF" in dit and "1 publicité" in dit
    assert "Devis" not in dit and "Contrat" not in dit


async def test_l_avis_du_bon_modele_survit_au_redemarrage(monkeypatch):
    """Le petit modèle du processeur jugeait utiles six expéditeurs sur huit : le briefing se sert des avis déjà rendus (2026-12-30)."""
    async def juge(*_):
        return json.dumps({"utile": [], "pub": [1], "inutile": []})

    await tri._juger({"promo@boutique.test": [_mail("2", "Promo", "Soldes", "")]}, juge)
    monkeypatch.setattr(tri, "_juges", {})
    monkeypatch.setattr(tri, "_juges_lus", False)
    assert tri._les_juges() == {tri._cle("promo@boutique.test"): tri.PUBS}
    tri.oublier()
    assert not tri._les_juges()


async def test_un_envoi_en_nombre_non_juge_n_est_pas_dit_utile(monkeypatch):
    async def relire(*, neuf=False):
        return courriels._vue()

    async def trier(jours, juger):
        tri._tri["9"] = {**_mail("9", "Inconnu", "x", "", collectif=True), "lu": False, "sorte": tri.UTILE}

    monkeypatch.setattr(courriels, "lire", relire)
    monkeypatch.setattr(tri, "_trier", trier)
    assert "Inconnu" not in await suivi.matin()


async def test_une_boite_en_panne_ne_prive_pas_du_briefing(monkeypatch):
    async def panne():
        raise OSError("coupé")

    monkeypatch.setattr(suivi, "matin", panne)
    assert await briefing._mails_du_matin() == ""


async def test_jarvis_dit_ce_qu_il_va_faire_et_attend_un_clic():
    assert gestes.decrire("mails.desabonner", {"expediteur": "Zalando"}, "") == "Te désabonner de Zalando"
    assert gestes.decrire("mails.regler", {"expediteur": "Zalando", "geste": "jeter"}, "") == "Toujours mettre à la corbeille les mails de Zalando"
    assert gestes.attend_un_clic("mails.desabonner", {"expediteur": "Zalando"}) and gestes.attend_un_clic("mails.regler", {"expediteur": "Z", "geste": "jeter"})


async def test_un_modele_en_ligne_ne_declenche_rien(monkeypatch):
    monkeypatch.setattr(cg, "_en_ligne", 1)
    for appel in (suivi.desabonner("a@b.test"), suivi.ajouter_regle("a@b.test", "jeter"), suivi.relances(), suivi.relancer("Ana"), suivi.ranger_les_pieces()):
        with pytest.raises(ConnexionRefusee, match="en ligne"):
            await appel
