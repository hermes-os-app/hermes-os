"""IntentAnalyzer matched keywords as substrings (incident 2026-09-26).

"Quels plugins Omarchy sont installés sur ma machine ?" came back as a
*greeting* at 0.95: "hi" is inside "machine". The same flaw made "nombre"
a CANCEL ("no"), "invalide" an APPROVAL ("valide"), "docker" DOCUMENTATION
("doc") — and on the blocking /conversation/message path a CANCEL or
APPROVAL intent answers with a canned acknowledgement instead of the
question asked.
"""
from __future__ import annotations

import pytest

from backend.conversation.conversation_models import IntentType
from backend.conversation.intent_analyzer import IntentAnalyzer


@pytest.mark.parametrize("message,interdit", [
    ("Quels plugins Omarchy sont installés sur ma machine ?", IntentType.GREETING),
    ("Quel est le nombre de fichiers ?", IntentType.CANCEL),
    ("Ce paramètre est invalide", IntentType.APPROVAL),
    ("Lance le conteneur docker", IntentType.DOCUMENTATION),
    ("Un préfixe de chemin", IntentType.DEBUG),
    ("Donne-moi une note sur ce texte", IntentType.CANCEL),
    ("Pourquoi le ciel est bleu ?", IntentType.APPROVAL),
])
def test_un_mot_contenu_dans_un_autre_ne_decide_pas_l_intention(message, interdit):
    assert IntentAnalyzer().analyze(message).intent != interdit


@pytest.mark.parametrize("message,attendu", [
    ("Bonjour !", IntentType.GREETING),
    ("hi there", IntentType.GREETING),
    ("non, arrête", IntentType.CANCEL),
    ("oui, vas-y", IntentType.APPROVAL),
    ("Créer un script de sauvegarde", IntentType.COMMAND),
    ("Analyse ce module", IntentType.ANALYSIS),
    ("fix the login bug", IntentType.DEBUG),
    ("Optimisez cette requête", IntentType.OPTIMIZATION),
])
def test_les_vrais_mots_cles_et_leurs_flexions_restent_reconnus(message, attendu):
    assert IntentAnalyzer().analyze(message).intent == attendu


def test_le_domaine_ne_se_declenche_plus_sur_un_fragment():
    """"api" est dans "rapide", "app" dans "apprendre"."""
    assert IntentAnalyzer().analyze("Réponds rapidement, j'aimerais apprendre").domain == "general"
    assert IntentAnalyzer().analyze("Analyse ces données").domain == "data"
