"""Gérer la boîte et l'agenda depuis le chat et Jarvis (2026-12-27) : rien ne s'envoie, rien ne s'efface, tout se défait."""
from __future__ import annotations

import email
import email.policy
import json
from datetime import datetime, timedelta

import pytest

from backend.core import etat
from backend.jarvis import carnet as module_carnet
from backend.jarvis import comprendre, gestes
from backend.quotidien import agendas, connexions, courriels, courriels_gestes as cg, ics, rendez_vous
from backend.quotidien.connexions import ConnexionRefusee

DEMAIN = datetime.now().replace(hour=14, minute=0, second=0, microsecond=0) + timedelta(days=1)


class Boite:
    """Une messagerie qui note ce qu'on lui demande."""
    capabilities = ("IMAP4REV1", "MOVE", "X-GM-EXT-1")

    def __init__(self, identites=None):
        self.appels, self.literal, self.depose, self.identites = [], None, None, identites or {}

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\All \\HasNoChildren) "/" "[Gmail]/Tous les messages"',
                      b'(\\Drafts \\HasNoChildren) "/" "[Gmail]/Brouillons"']

    def select(self, dossier, readonly=False):
        self.appels.append(("select", dossier, readonly))
        return "OK", [b"1"]

    def uid(self, commande, *args):
        self.appels.append((commande, *args, self.literal))
        if commande == "FETCH":
            return "OK", [(f"1 (UID {u} BODY[HEADER.FIELDS (MESSAGE-ID)] {{9}}".encode(), f"Message-ID: {mid}\r\n\r\n".encode())
                          for u, mid in self.identites.items() if u in args[0].split(",")]
        return "OK", [b"7"]

    def append(self, dossier, drapeaux, quand, contenu):
        self.depose = (dossier, drapeaux, email.message_from_bytes(contenu, policy=email.policy.default))
        return "OK", []

    def logout(self):
        pass


@pytest.fixture(autouse=True)
def donnees(tmp_path, monkeypatch):
    monkeypatch.setattr(etat, "chemin", lambda *p: _chemin(tmp_path, *p))
    module_carnet.remplacer(None)
    monkeypatch.setattr(cg, "_en_ligne", 0)
    monkeypatch.setattr(cg, "_trouves", {})
    monkeypatch.setattr(cg, "_archives", [])
    monkeypatch.setattr(agendas, "_avant", [])
    monkeypatch.setattr(agendas, "_cache", (0.0, {}))
    monkeypatch.setattr(courriels, "_le", 9e12)
    monkeypatch.setattr(courriels, "_lus", {"1": _mail("1", "Ana Petit", "Devis", "Peux-tu venir mardi ?"),
                                            "2": _mail("2", "Promo", "Soldes", "-50 %", collectif=True, classe="info")})
    connexions.ecrire("courriels", {"serveur": "imap.exemple.test", "identifiant": "moi@exemple.test", "secret": "mdp"})
    yield
    module_carnet.remplacer(None)


def _chemin(racine, *p):
    f = racine.joinpath(*p)
    f.parent.mkdir(parents=True, exist_ok=True)
    return f


#: Une seule heure pour tous : relue à chaque mail, elle changeait de minute entre deux et rougissait un essai.
RECU = datetime.now().timestamp()


def _mail(ident, de, objet, corps, collectif=False, classe="repondre"):
    return {"id": ident, "de": de, "adresse": f"{de.split()[0].lower()}@exemple.test", "objet": objet, "le": RECU, "lu": False,
            "repondu": False, "collectif": collectif, "corps": corps, "classe": classe, "ics": "", "message_id": f"<{ident}@x>", "references": ""}


def _brancher(monkeypatch, boite):
    monkeypatch.setattr(courriels, "_ouvrir", lambda c: boite)
    return boite


@pytest.mark.asyncio
async def test_archiver_deplace_vers_les_archives_et_se_defait(monkeypatch):
    b = _brancher(monkeypatch, Boite({"2": "<2@x>"}))
    r = await cg.ranger(["infolettres"], "archiver")
    assert r["fait"] == 1 and ("MOVE", "2", '"[Gmail]/Tous les messages"', None) in b.appels
    assert "2" not in courriels._lus

    async def relire(*, neuf=False):
        return courriels._vue()

    monkeypatch.setattr(courriels, "lire", relire)
    assert (await cg.ranger([], "remettre"))["fait"] == 1
    assert ("MOVE", "7", "INBOX", None) in b.appels
    assert not [a for a in b.appels if "Deleted" in str(a) or "EXPUNGE" in str(a)]


@pytest.mark.asyncio
async def test_un_numero_qui_designe_un_autre_message_n_est_pas_touche(monkeypatch):
    b = _brancher(monkeypatch, Boite({"1": "<autre@x>"}))
    assert (await cg.ranger(["1"], "archiver"))["fait"] == 0
    assert not [a for a in b.appels if a[0] == "MOVE"]


@pytest.mark.asyncio
async def test_une_reponse_attend_dans_les_brouillons(monkeypatch):
    b = _brancher(monkeypatch, Boite())
    r = await cg.repondre("1", texte="D'accord pour mardi.")
    dossier, drapeaux, m = b.depose
    assert dossier == '"[Gmail]/Brouillons"' and drapeaux == "(\\Draft)" and "rien n'est envoyé" in r["depose"]
    assert m["To"] == "ana@exemple.test" and m["Subject"] == "Re: Devis" and m["In-Reply-To"] == "<1@x>"
    assert m["Message-ID"].endswith("@exemple.test>")


@pytest.mark.asyncio
async def test_un_nom_se_resout_ou_se_demande(monkeypatch):
    b = _brancher(monkeypatch, Boite())
    await cg.ecrire("Ana Petit", "Merci", "Merci !")
    assert b.depose[2]["To"] == "ana@exemple.test"
    with pytest.raises(ConnexionRefusee):
        await cg.ecrire("Robert", "Salut", "Salut")
    courriels._lus["3"] = {**_mail("3", "Ana Petit", "x", "y"), "adresse": "autre@exemple.test"}
    with pytest.raises(ConnexionRefusee, match="plusieurs"):
        await cg.ecrire("Ana Petit", "Merci", "Merci !")


@pytest.mark.asyncio
async def test_la_recherche_porte_sur_toute_la_boite_sans_rien_marquer(monkeypatch):
    b = _brancher(monkeypatch, Boite())
    monkeypatch.setattr(courriels, "lire_messages", lambda boite, uids: [_mail("7", "EDF", "Facture", "42 €")])
    r = await cg.lister("la facture d'EDF")
    assert b.appels[0] == ("select", '"[Gmail]/Tous les messages"', True) and b.literal == b"facture edf -in:drafts"
    assert r["messages"][0]["id"] == "t7" and "42 €" not in json.dumps(r["messages"], ensure_ascii=False)  # « 42 » seul échouait à 14 h 42
    vus = []

    async def repondre(consigne, contenu):
        vus.append(contenu)
        return "Elle est de 42 euros."

    assert (await cg.demander("Combien ?", "facture EDF", repondre=repondre))["reponse"] == "Elle est de 42 euros."
    assert "42 €" in vus[0]
    # Refusé seulement s'il n'est vraiment plus en réception, ce que la boîte dit elle-même (2026-12-30).
    monkeypatch.setattr(b, "uid", lambda *_: ("OK", [b""]))
    with pytest.raises(ConnexionRefusee, match="déjà rangé"):
        await cg.ranger(["t7"], "archiver")


@pytest.mark.asyncio
async def test_un_modele_en_ligne_ne_lit_pas_le_courrier():
    cg.tour_en_ligne(True)
    for appel in (cg.lister(), cg.demander("Quoi ?"), cg.ranger(["1"], "lu"), cg.repondre("1", "oui"), cg.ecrire("a@b.fr", "x", "y"), cg.rendez_vous("1")):
        with pytest.raises(ConnexionRefusee, match="en ligne"):
            await appel
    cg.tour_en_ligne(False)
    assert (await cg.lister())["messages"]


@pytest.mark.asyncio
@pytest.mark.parametrize("brut, trouve", [
    (json.dumps({"titre": "Visite", "debut": DEMAIN.isoformat()}), True), ('{"titre": "", "debut": ""}', False),
    ('{"titre": "Vieux", "debut": "2020-01-01T10:00"}', False), ("je ne sais pas", False)])
async def test_un_rendez_vous_lu_dans_un_mail_doit_tenir(brut, trouve):
    async def repondre(_c, _t, forme):
        assert set(forme["required"]) == {"titre", "debut"}
        return brut

    module_carnet.carnet().ajouter_evenement("Dentiste", DEMAIN.timestamp())
    r = await cg.rendez_vous("1", repondre=repondre)
    assert r["trouve"] is trouve
    if trouve:
        assert r["deja"] == ["Dentiste"] and len(module_carnet.carnet().d["agenda"]) == 1  # proposé, pas ajouté


def test_les_moments_libres_sautent_ce_qui_est_pris():
    jour = DEMAIN.replace(hour=0)
    module_carnet.carnet().ajouter_evenement("Dentiste", DEMAIN.timestamp())
    libres = rendez_vous.creneaux(jour.isoformat(), jour.date().isoformat(), 60)["libres"]
    assert [(x["du"][11:], x["au"][11:]) for x in libres] == [("08:00", "14:00"), ("15:00", "20:00")]


def _dav(corps):
    return f"""<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:response><d:href>/cal/abc.ics</d:href>
<d:propstat><d:prop><d:getetag>"e1"</d:getetag><c:calendar-data>{corps}</c:calendar-data></d:prop></d:propstat></d:response></d:multistatus>"""


def _agenda(monkeypatch, *plus, ecrire=True):
    texte = "\r\n".join(["BEGIN:VCALENDAR", "BEGIN:VEVENT", "UID:abc", "SUMMARY:Coiffeur", f"DTSTART;TZID=Europe/Paris:{DEMAIN:%Y%m%dT%H%M%S}",
                         f"DTEND;TZID=Europe/Paris:{DEMAIN + timedelta(minutes=30):%Y%m%dT%H%M%S}", "ATTENDEE:mailto:x@y.test", *plus,
                         "BEGIN:VALARM", "TRIGGER:-PT10M", "END:VALARM", "END:VEVENT", "END:VCALENDAR", ""])
    appels = []

    def demander(s, methode, url, corps="", entetes=None):
        appels.append((methode, url, corps, entetes or {}))

        class R:
            text, content = _dav(texte), _dav(texte).encode()
        return R()

    monkeypatch.setattr(agendas, "_demander", demander)
    agendas.ajouter("Moi", "caldav", "https://exemple.test/cal/", "moi", "mdp", ecrire)
    return appels


def test_un_rendez_vous_pris_ailleurs_se_deplace_et_revient(monkeypatch):
    appels = _agenda(monkeypatch)
    ident = next(e["id"] for e in rendez_vous.lire()["rendez_vous"] if e["titre"] == "Coiffeur")
    vise = DEMAIN + timedelta(hours=2)
    rendez_vous.deplacer(ident, vise.isoformat())
    methode, url, corps, entetes = next(a for a in appels if a[0] == "PUT")
    assert url == "https://exemple.test/cal/abc.ics" and entetes["If-Match"] == '"e1"'
    neuf = ics.lire(corps, DEMAIN.astimezone(), (DEMAIN + timedelta(days=1)).astimezone())[0]
    assert neuf["debut"] == vise.timestamp() and neuf["fin"] - neuf["debut"] == 1800
    assert "ATTENDEE:mailto:x@y.test" in corps and "TRIGGER:-PT10M" in corps
    appels.clear()
    assert rendez_vous.retablir()["retabli"] == "Coiffeur"
    assert "TZID=Europe/Paris" in next(a[2] for a in appels if a[0] == "PUT")


@pytest.mark.parametrize("plus, ecrire, raison", [(("RRULE:FREQ=WEEKLY",), True, "se répète"), ((), False, "lecture seule")])
def test_une_serie_ou_un_agenda_ferme_ne_bougent_pas(monkeypatch, plus, ecrire, raison):
    appels = _agenda(monkeypatch, *plus, ecrire=ecrire)
    ident = next(e["id"] for e in rendez_vous.lire()["rendez_vous"] if e["titre"] == "Coiffeur")
    with pytest.raises(ConnexionRefusee, match=raison):
        rendez_vous.annuler(ident)
    assert not [a for a in appels if a[0] in ("PUT", "DELETE")]


def test_l_ecriture_s_ouvre_sur_un_agenda_deja_relie(monkeypatch):
    _agenda(monkeypatch, ecrire=False)
    ident = agendas.vue()["agendas"][0]["id"]
    assert agendas.ouvrir_en_ecriture(ident, True)["agendas"][0]["ecrire"] is True
    assert connexions.lire("agendas")[ident]["secret"] == "mdp"


def test_annule_le_coiffeur_a_la_voix_l_annule_dans_l_agenda_relie(monkeypatch):
    appels = _agenda(monkeypatch)
    r = comprendre.executer([{"operation": "retirer", "genre": "evenement", "objet": "coiffeur", "quand": ""}], maintenant=datetime.now())
    assert [a for a in appels if a[0] == "DELETE"] and "annulé dans ton agenda" in r.phrases[0]


def test_ajouter_sur_un_moment_pris_le_dit():
    module_carnet.carnet().ajouter_evenement("Dentiste", DEMAIN.timestamp())
    r = comprendre.executer([{"operation": "ajouter", "genre": "evenement", "objet": "garage", "quand": "demain à 14 h"}], maintenant=datetime.now())
    assert "tu as déjà Dentiste" in r.phrases[0]


def test_un_brouillon_ne_se_dit_pas_envoye():
    dit = gestes.dit_fait("mails.repondre", '{"a": "ana@exemple.test"}')
    assert "brouillon" in dit and "toi-même" in dit
    assert not gestes.identifiants_connus({"mail": "99"}, "mail : 1, Ana, Devis")
    assert gestes.identifiants_connus({"mails": ["infolettres"]}, "mail : 1, Ana, Devis")


def test_la_periode_d_un_creneau_vient_de_la_phrase():
    lundi = datetime(2026, 12, 28, 9)
    p = gestes.dater("agenda.creneaux", {"du": "2027-01-05", "au": "2027-01-12", "minutes": "60"}, "Trouve-moi une heure jeudi", lundi)
    assert p["du"].startswith("2026-12-31") and p["minutes"] == "60"
    assert "du" not in gestes.dater("agenda.creneaux", {"du": "2027-01-05"}, "Trouve-moi un créneau", lundi)
    assert "quotidien.rendez_vous" not in json.dumps(gestes.SCHEMA)


@pytest.mark.parametrize("phrase", ["emails en attente de réponse", "emails non lus", "tous les mails", "Résume les mails récents"])
def test_l_etat_d_un_mail_n_est_pas_un_mot_a_chercher(phrase):
    """Incident du 2026-12-27 : le chat cherchait « attente » et « réponse » dans les mails, neuf appels de suite."""
    assert cg._mots(phrase) == []
    assert cg._mots("le mail du garage en attente de réponse") == ["garage"]


def test_un_creneau_se_dit_avec_son_jour():
    jour = datetime.now() + timedelta(days=10)
    dit = rendez_vous.creneaux(f"{jour:%Y-%m-%d}", f"{jour:%Y-%m-%d}", 60)["libres"][0]["dit"]
    assert dit.startswith(f"{rendez_vous.JOURS[jour.weekday()]} {jour.day}/{jour.month:02d}, de ")


@pytest.mark.parametrize("mot", ["jeudi", "samedi", "demain", "mercredi prochain"])
def test_un_jour_dit_se_calcule_par_regle(mot):
    """Incident du 2026-12-27 : pour « jeudi », le chat lisait le 28 et le 29 au lieu du 31."""
    v = rendez_vous.lire(mot)
    jour = datetime.fromisoformat(v["du"])
    assert (jour.hour, datetime.fromisoformat(v["au"]) - jour) == (0, timedelta(days=1))
    assert mot == "demain" or rendez_vous.JOURS[jour.weekday()] == mot.split()[0]
    assert v["periode"].startswith(rendez_vous.JOURS[jour.weekday()])


def test_un_moment_dit_garde_son_heure_et_un_jour_seul_est_refuse():
    m = datetime.fromisoformat(rendez_vous.moment("jeudi à 14 h"))
    assert (m.weekday(), m.hour, m.minute) == (3, 14, 0)
    assert rendez_vous.moment("2027-01-05T14:30") == "2027-01-05T14:30"
    with pytest.raises(ConnexionRefusee):
        rendez_vous.moment("jeudi")


def test_une_heure_passee_n_est_pas_un_moment_libre():
    for x in rendez_vous.creneaux("aujourd'hui")["libres"]:
        assert datetime.fromisoformat(x["du"]) >= datetime.now().replace(second=0, microsecond=0)


@pytest.mark.asyncio
async def test_la_liste_des_mails_dit_combien_attendent_et_qu_elle_est_complete(monkeypatch):
    """2026-12-28 : devant des « classe » sans explication, le modèle redemandait la même liste jusqu'à quatre fois."""
    mails = [_mail("1", "Ana Lima", "Devis", "secret"), _mail("2", "Bob Roy", "Photos", "secret", classe=courriels.LIRE),
             _mail("3", "Promo", "Soldes", "secret", classe=courriels.INFO)]
    monkeypatch.setattr(courriels, "_lus", {m["id"]: m for m in mails})

    async def relire(*, neuf=False):
        return {"erreur": "", "messages": [{"id": m["id"]} for m in mails]}

    monkeypatch.setattr(courriels, "lire", relire)
    r = await cg.lister()
    assert r["note"].startswith("1 attendent une réponse") and "« repondre »" in r["note"] and "complète" in r["note"]
    assert [m["id"] for m in r["messages"]] == ["1", "2"] and r["infolettres"] == 1
    assert "secret" not in str(r)
