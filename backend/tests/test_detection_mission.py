"""Détection d'une mission avant la génération (lot 3, 2026-10-14).

Incident empêché : la suggestion « une mission la suivrait mieux »
s'affichait sous une demande déjà partie au chat — trop tard pour servir.
Et le classifieur ne doit jamais bloquer l'envoi.
"""
from backend.conversation.detection_mission import detecter

MISSION = """Crée une application de suivi des dépenses :
1. un backend FastAPI avec une base de données SQLite
2. une interface React avec plusieurs fichiers de composants
3. des tests unitaires pour chaque route
4. puis déploie le tout derrière un service systemd.
Je veux que l'architecture soit propre et documentée de bout en bout."""


def _jamais(_t):  # Decide ne doit pas être consulté
    raise AssertionError("Decide consulté hors de la zone ambiguë")


def test_une_demande_multi_livrables_est_une_mission():
    d = detecter(MISSION, probabilites=_jamais, seuil_exigeant=0.6)
    assert d["verdict"] == "mission" and d["confiance"] >= 0.8
    assert d["source"] == "heuristique"
    assert any("étapes" in r for r in d["raisons"])


def test_une_question_courte_reste_au_chat():
    for texte in ("Pourquoi le ciel est-il bleu quand il fait beau dehors ?", "salut", "/compact"):
        assert detecter(texte, probabilites=_jamais, seuil_exigeant=0.6)["verdict"] == "chat", texte


def test_la_zone_ambigue_consulte_decide_et_reste_un_avis():
    texte = "Refactore le module de facturation pour séparer le calcul des taxes, puis ajoute une validation des montants."
    vus = []
    d = detecter(texte, probabilites=lambda t: vus.append(t) or {"exigeant": 0.1}, seuil_exigeant=0.6)
    assert vus and d["verdict"] == "ambigu" and d["source"] == "heuristique+decide"
    # Decide la juge exigeante : un indice qui pèse et se dit, jamais une
    # bascule à lui seul — il n'a pas de question « mission ».
    d2 = detecter(texte, probabilites=lambda t: {"exigeant": 0.9}, seuil_exigeant=0.6)
    assert d2["score"] == d["score"] + 1 and d2["verdict"] == "ambigu"
    assert any("Decide : demande exigeante" in r for r in d2["raisons"])


def test_decide_en_panne_ne_bloque_jamais():
    texte = "Refactore le module de facturation pour séparer le calcul des taxes, puis ajoute une validation des montants."

    def panne(_t):
        raise TimeoutError("Decide ne répond pas")

    d = detecter(texte, probabilites=panne, seuil_exigeant=0.6)
    assert d["verdict"] == "ambigu" and d["source"] == "heuristique"
    assert any("Decide indisponible" in r for r in d["raisons"])
    assert detecter(texte, probabilites=lambda t: None, seuil_exigeant=0.6)["verdict"] == "ambigu"
