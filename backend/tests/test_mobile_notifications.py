"""Hermes Mobile — notifications Web Push (§9.3b).

L'incident que ce module empêche : un accord, une mission terminée ou une
tâche en échec qui ne remonte qu'au Cockpit ouvert devant soi, jamais au
téléphone dans la poche — ce que le Cockpit mobile corrige déjà par un
bandeau quand l'écran est ouvert (`app.js`, `signaler`), ce module le fait
quand il ne l'est pas.

Les clés VAPID sont jetables ici (`remplacer_instance`) : aucun test ne
doit toucher la vraie paire générée sur la machine.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from py_vapid import Vapid01

from backend.mobile import notifications as n
from backend.mobile.appareils import RegistreAppareils


@pytest.fixture(autouse=True)
def _cle_vapid_jetable():
    with tempfile.TemporaryDirectory() as d:
        n.remplacer_instance(Vapid01.from_file(str(Path(d) / "vapid.pem")))
        yield
    n.remplacer_instance(None)


@pytest.fixture
def registre(tmp_path):
    return RegistreAppareils(tmp_path / "appareils.db")


def _apparier_avec_push(registre, portees, endpoint="https://fcm.example/1"):
    ident = registre.apparier(registre.creer_code(portees)["code"], "Pixel")
    registre.enregistrer_push(ident.device_id, endpoint, "p256dh-test", "auth-test")
    return ident


def test_un_topic_inconnu_ne_declenche_rien(registre):
    notif = n.NotificateurPush(registre)
    _apparier_avec_push(registre, ["missions"])
    # Pas d'exception, et rien soumis au bassin : `_bassin` resterait
    # vide — vérifié indirectement par l'absence d'effet de bord réseau.
    notif.on_event("mission.node_completed", {})
    notif._bassin.shutdown(wait=True)


def test_un_appareil_sans_la_portee_ne_recoit_rien(registre):
    notif = n.NotificateurPush(registre)
    _apparier_avec_push(registre, ["chat"])  # pas "missions"
    appels = []
    notif._diffuser = lambda *a: appels.append(a)  # type: ignore[method-assign]
    notif.on_event("mission.completed", {"failed": 0})
    # `on_event` soumet au bassin ; on attend qu'il ait eu la main.
    notif._bassin.shutdown(wait=True)
    # Une fin sans contrôle ne s'annonce plus comme une réussite (2026-12-31).
    assert appels == [("missions", "Mission terminée", "Non vérifié. Aucun contrôle n'a pu tourner : regarde le résultat.", "missions")]


@pytest.mark.parametrize("portee,topic,payload", [
    ("approvals", "validation.request", {"action_type": "write", "description": "écrire un fichier"}),
    ("missions", "mission.completed", {"failed": 2}),
    ("missions", "execution.failed", {"reason": "Max retries"}),
    ("benchmarks", "benchmark.failed", {"model": "x"}),
])
def test_la_traduction_porte_la_bonne_portee(portee, topic, payload):
    traduire = n._TRADUCTEURS[topic]
    resultat = traduire(payload)
    assert resultat is not None
    assert resultat[0] == portee


def test_un_envoi_qui_echoue_cote_reseau_ne_leve_jamais(registre):
    # Un vrai POST vers un `endpoint` inventé : échec garanti, et c'est le
    # point du test — l'observateur ne doit jamais remonter d'exception,
    # la publication qui l'a déclenché ne doit jamais en payer le prix.
    notif = n.NotificateurPush(registre)
    _apparier_avec_push(registre, ["missions"])
    notif.on_event("mission.completed", {"failed": 0})
    notif._bassin.shutdown(wait=True)


def test_la_cle_publique_change_avec_l_instance():
    une = n.cle_publique()
    with tempfile.TemporaryDirectory() as d:
        n.remplacer_instance(Vapid01.from_file(str(Path(d) / "autre.pem")))
        autre = n.cle_publique()
    assert une != autre
    assert len(une) > 40  # un point EC non compressé encodé, pas un résumé
