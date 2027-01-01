"""Un message en « / » arrive à l'agent sous une forme qu'il reconnaît.

Incident : l'heure posée devant chaque question depuis le 2026-11-05 rendait `/compact` et les 81 compétences tapées
au clavier invisibles à l'agent, qui n'examine que le début du message."""
from __future__ import annotations


import pytest

from backend.conversation import commandes
from backend.tests.sources_decoupees import source_du_chat


@pytest.mark.parametrize("message", ["/compress", "/compress garde les décisions", "/model x", "  /help "])
def test_une_commande_de_l_agent_part_seule(message):
    d = commandes.preparer(message)
    assert d.nue and d.texte.startswith("/")


def test_une_commande_annoncee_par_la_session_est_reconnue():
    assert commandes.preparer("/nouvelle", natives=["nouvelle"]).nue


def test_une_competence_devient_une_demande_de_la_charger():
    d = commandes.preparer("/weekly-review-planning la semaine 52", competences=lambda: ["Weekly Review Planning"])
    assert not d.nue
    assert "`Weekly Review Planning`" in d.texte and d.texte.endswith("la semaine 52")


def test_web_demande_des_sources_lues_et_les_desaccords():
    d = commandes.preparer("/web quel est le prix d'une RX 9070 ?")
    assert "quel est le prix d'une RX 9070 ?" in d.texte
    assert "grounded-citations" in d.texte and "Désaccords" in d.texte and not d.nue


@pytest.mark.parametrize("message", ["Bonjour", "/home/alice/x.py plante", "/inconnue fais ceci", "a /web b"])
def test_le_reste_passe_inchange(message):
    """Un chemin absolu commence aussi par « / »."""
    assert commandes.preparer(message) == commandes.Demande(message)


def test_la_liste_des_competences_n_est_pas_lue_pour_un_message_ordinaire():
    def interdite():
        raise AssertionError("lecture du disque pour rien")
    commandes.preparer("Bonjour", competences=interdite)
    commandes.preparer("/compress", competences=interdite)


def test_le_chat_n_ajoute_rien_devant_une_commande_nue():
    """La garde lit le code du tour : ni heure, ni projet, ni souvenirs devant une commande de l'agent."""
    source = source_du_chat()
    assert "_commandes.preparer(" in source
    assert "if demande.nue:" in source


def test_recherche_demande_un_plan_valide_avant_de_chercher():
    d = commandes.preparer("/recherche l'hydrogène dans le transport")
    assert "l'hydrogène dans le transport" in d.texte and not d.nue
    # L'ordre est la fonction : le plan, l'accord, puis seulement les recherches.
    assert d.texte.index("clarify") < d.texte.index("pages ouvertes") < d.texte.index("Sources")
    assert "sans sujet" in commandes.preparer("/recherche").texte
