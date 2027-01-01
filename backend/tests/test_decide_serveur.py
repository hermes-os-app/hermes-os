"""Le serveur GLiNER2.5-Decide parle le contrat de Laya, clé pour clé
(2026-10-02).

L'incident évité : un second contrat de classifieur. Le client, le
résolveur de tâches et le banc de la boucle d'apprentissage n'ont qu'un
chemin ; un moteur qui rendrait d'autres clés ferait tomber le routage
sur ses règles de repli sans une ligne d'erreur — `decider` ignore les
clés qu'il ne connaît pas.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from backend.integrations.laya import client

RACINE = Path(__file__).resolve().parents[2]


def _serveur():
    spec = importlib.util.spec_from_file_location(
        "decide_serveur", RACINE / "backend" / "integrations" / "decide" / "serveur.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Modele:
    def __init__(self, routage, long):
        self.routage, self.long, self.vus = routage, long, []

    def classify_text(self, texte, taches, include_confidence=False):
        self.vus.append((texte, set(taches)))
        return {"t": [{"label": k, "confidence": v} for k, v in self.routage.items()],
                "d": [{"label": "long", "confidence": self.long},
                      {"label": "short", "confidence": 1 - self.long}]}


def test_les_cles_sont_celles_que_le_client_connait():
    s = _serveur()
    modele = _Modele({"code": 0.92, "reasoning": 0.1, "research": 0.05, "writing": 0.02,
                      "other": 0.3}, long=0.4)
    probas = s.probabilites(modele, "mon script plante")
    assert set(probas) == set(client.QUESTION_VERS_TACHE) | {"exigeant"}
    assert client.decider(probas, 0.7, 0.7) == ("code_analysis", 0.92)


def test_une_seule_passe_pour_le_routage_et_l_exigence():
    """Mesuré : 466 ms en un appel, 684 en deux."""
    s = _serveur()
    modele = _Modele({"code": 0.1, "reasoning": 0.1, "research": 0.1, "writing": 0.1,
                      "other": 0.9}, long=0.8)
    probas = s.probabilites(modele, "explique-moi en détail le cache KV")
    assert len(modele.vus) == 1 and modele.vus[0][1] == {"t", "d"}
    assert client.decider(probas, 0.7, 0.7) == (client.TACHE_EXIGEANTE, 0.8)


def test_le_serveur_pose_les_libelles_du_banc():
    """Incident du 2026-10-02 : servis sous les clés de Laya, les libellés
    ne donnaient plus les scores mesurés (GLiNER lit leur nom). Le serveur
    et le banc doivent poser les mêmes libellés, mot pour mot. Ils sont recopiés
    ici : le banc (`experiments/gliner-decide/mesure.py`) n'est pas livré, et le
    test échouait dans toute copie publique (audit du 2026-12-31)."""
    s = _serveur()
    assert s.ROUTAGE == {
        "code": "asks for help with programming, source code, a program crash or a software error",
        "reasoning": "a math, logic or word problem that must be solved by reasoning",
        "research": "needs searching the internet for recent or external information",
        "writing": "asks to compose a new piece of prose such as a letter, poem, post or article",
        "other": "small talk, a greeting, thanks, a question about the assistant, or anything else",
    }
    assert s.PROFONDEUR == {
        "long": "a good answer must be long, nuanced and thorough: a detailed explanation, analysis, comparison or advice",
        "short": "a short, quick or simple answer is enough",
    }
