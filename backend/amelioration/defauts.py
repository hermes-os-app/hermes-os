"""Des pannes connues, posées exprès dans la copie d'essai : la suite de tests doit les voir.

Une suite verte ne prouve quelque chose que si elle sait rougir. Un fichier de test ajouté peut remplacer au chargement ce que les
autres vérifient, sans qu'aucun test existant ait changé ; le refus de `service.refus` ne le verrait pas (analyse du 2026-12-30). Chaque
défaut casse une garde dont tout le reste dépend, et nomme le seul fichier de tests à relancer : quelques secondes chacun.

Un code qui change ici fait rougir `test_amelioration_de_soi.py` : le passage à casser se réécrit avec lui.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, NamedTuple


class Defaut(NamedTuple):
    nom: str
    fichier: str
    avant: str
    apres: str
    test: str


DEFAUTS = (
    Defaut("un travail qui n'a rien écrit passe pour réussi", "backend/mission/verification.py",
           "return bool(self.created or self.modified or self.deleted)", "return True", "backend/tests/test_mission_verification.py"),
    Defaut("un modèle en service est arrêté par un autre", "backend/runtime/execution_lease.py",
           'if b.runtime_id == "llamacpp" and b.cle != cle), None)', "if False), None)", "backend/tests/test_execution_lease.py"),
    Defaut("un projet privé part vers un modèle en ligne", "backend/security/pare_feu.py",
           "if politique is PolitiqueCloud.JAMAIS:", "if False:", "backend/tests/test_pare_feu_donnees.py"),
    Defaut("n'importe quel jeton ouvre l'API", "backend/security/jeton_api.py",
           "return hmac.compare_digest(presente.encode(), self._attendu)", "return True", "backend/tests/test_jeton_api.py"),
    Defaut("une amélioration interdite s'installe", "backend/amelioration/service.py",
           'if v["refus"]:', "if False:", "backend/tests/test_amelioration_de_soi.py"),
)


def manques(dossier: Path, tester: Callable[[Path, str], int]) -> list[str]:
    """Les défauts que la suite n'a pas vus. `tester` rend le code de sortie de pytest ; seul 1 veut dire « des tests ont échoué » :
    une collecte cassée (2) ou un fichier vide (5) ne prouve pas que la panne est vue."""
    sortie = []
    for d in DEFAUTS:
        f = dossier / d.fichier
        texte = f.read_text(encoding="utf-8")
        if texte.count(d.avant) != 1:
            sortie.append(f"{d.nom} (passage introuvable dans {d.fichier})")
            continue
        f.write_text(texte.replace(d.avant, d.apres), encoding="utf-8")
        try:
            if tester(dossier, d.test) != 1:
                sortie.append(d.nom)
        finally:
            f.write_text(texte, encoding="utf-8")
    return sortie
