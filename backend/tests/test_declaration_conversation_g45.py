"""G-45 : la conversation déclare ce qu'elle publie, et rien d'autre.

Incident (relevé le 2026-09-26, revérifié le 2026-09-30, clos le
2026-10-02) : le registre de services annonçait que la conversation
produisait `conversation.started` et `conversation.message`. Aucune ligne
ne les publiait, et l'EventHub les aurait jetés en silence puisqu'aucun
catalogue de `collect_known_topics` ne les nommait. Le rapport de
dépendances (`publishes`) décrivait donc un flux qui n'existait pas,
pendant que le seul flux réel, `chat.token`, n'y figurait pas.
"""

from backend.conversation.trace_du_tour import CHAT_EVENTS
from backend.core.bootstrap.event_wiring import collect_known_topics
from backend.core.bootstrap.service_registry import SPECS_BY_KEY


def test_la_conversation_declare_exactement_ce_quelle_publie():
    declares = set(SPECS_BY_KEY["conversation_manager"].produced_events)
    assert declares == set(CHAT_EVENTS.values())


def test_chaque_topic_declare_par_la_conversation_passe_la_liste_blanche():
    connus = collect_known_topics()
    jetes = [t for t in SPECS_BY_KEY["conversation_manager"].produced_events
             if t not in connus]
    assert not jetes, f"l'EventHub jetterait {jetes}"
