"""Des noms clairs pour les écrans que le serveur compose (téléphone, « Vérifier Hermes OS »).

Mêmes mots que `frontend/src/features/atelier/noms.ts` : un rôle nommé de deux façons selon l'écran se cherche deux fois
(`test_mobile_attente.py` compare les deux listes).
"""
from __future__ import annotations

ROLES = {
    "swift": "Réponse éclair", "standard": "Conversation", "standard_qualite": "Rédaction soignée",
    "chat_long": "Longue conversation", "code": "Code", "code_agentic": "Code en autonomie", "reasoning": "Raisonnement",
    "reasoning_escalation": "Raisonnement approfondi", "advanced_analysis": "Analyse avancée",
    "double_check": "Double vérification", "orchestrator": "Organisation des missions", "security": "Sécurité",
    "vision": "Vision", "perception": "Repérage dans l'image", "ocr": "Lecture de documents",
    "embedding": "Recherche par le sens", "reranker": "Tri des résultats", "resume_fond": "Résumé en arrière-plan",
}

#: Pourquoi un travail de l'Atelier est bloqué, en une phrase. Le détail reste dans l'Atelier.
BLOCAGES = {
    "service_indisponible": "Un modèle n'a pas répondu à temps.",
    "increment_en_echec": "La construction échoue toujours à la même étape.",
    "verdict_invalide": "Une revue n'a pas rendu d'avis lisible.",
    "reprises_epuisees": "Les corrections autorisées sont épuisées.",
    "stagnation": "Les corrections ne font plus avancer le travail.",
    "sans_progression": "Plus rien n'avançait, Hermes l'a arrêté.",
    "information": "Il manque une information que toi seul as.",
    "ecriture_interdite": "Une revue a modifié des fichiers alors qu'elle n'en a pas le droit.",
    "ressource": "La mémoire libre ne suffisait pas.",
}


#: Les états que Hermes Agent, les missions et les travaux de la Factory publient en anglais, dits comme au Cockpit.
ETATS = {
    "running": "en cours", "executing": "en cours", "planning": "en préparation", "analyzing": "en préparation",
    "validating": "en vérification", "learning": "en conclusion", "received": "reçu", "paused": "en pause",
    "ready": "prêt à démarrer", "validated": "prêt à démarrer", "created": "prêt à démarrer", "completed": "terminé",
    "failed": "en échec", "cancelled": "annulé", "blocked": "bloqué",
    # Les états d'un travail de la Factory (`factory/etats.py`).
    "triaged": "trié", "specified": "spécifié", "planned": "planifié", "building": "en construction",
    "verifying": "en vérification", "reviewing": "en revue", "needs_repair": "en réparation",
    "auditing": "en audit", "waiting_approval": "accord attendu",
}


def etat(statut: object) -> str:
    return ETATS.get(str(statut or "").lower(), str(statut or "état inconnu").replace("_", " "))


def role(identifiant: str) -> str:
    return ROLES.get(identifiant, identifiant.replace("_", " ").capitalize() or "Aucun rôle")


def pluriel(n: int, un: str, plusieurs: str = "") -> str:
    """« 1 souvenir », « 45 souvenirs » : la même règle que `pluriel` du Cockpit."""
    return f"{n} {(plusieurs or un + 's') if n >= 2 else un}"
