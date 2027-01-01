"""Faire passer une épreuve à un modèle déjà chargé, dans un temps borné."""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any

from backend.benchmark_suite.echelle.epreuve import Epreuve, Verdict

#: Plafond de réponse, réflexion comprise. 4 096 coupait la réflexion avant la réponse (2026-10-14).
PLAFOND = 16384
#: Aux niveaux 4 et plus, 16 384 coupait Bonsai cinq fois sur sept échecs : deux bons modèles bavards y auraient échoué pareil (2026-12-25).
#: Le niveau 3 aussi, le soir même : Bonsai y réussissait le code en 13 445 jetons, était coupé deux fois à 16 384, et la montée s'arrêtait là.
PLAFOND_HAUT = 32768
NIVEAU_HAUT = 3
#: Au-delà, l'épreuve est ratée : dans son rôle, un modèle qui réfléchit huit minutes sur une question courte ne sert pas.
DELAI_S = 480.0
DELAI_OUTILS_S = 900.0
#: Dès le niveau 3, le délai laisse écrire tout le plafond à 27 jetons/s. À 960 s, Gyro (28 à 32 jetons/s, 25 000 jetons par réponse)
#: ratait trois codes de suite sans avoir fini : le banc mesurait sa vitesse, qu'il note déjà à part (2026-12-26).
DELAI_HAUT_S = 1500.0
DELAI_OUTILS_HAUT_S = 1800.0


def delai(outils: bool, niveau: int) -> float:
    if niveau >= NIVEAU_HAUT:
        return DELAI_OUTILS_HAUT_S if outils else DELAI_HAUT_S
    return DELAI_OUTILS_S if outils else DELAI_S


def plafond(e: Epreuve) -> int:
    return PLAFOND_HAUT if e.niveau >= NIVEAU_HAUT else PLAFOND


@dataclass
class Passage:
    verdict: Verdict
    fin: str
    texte: str
    jetons: int
    vitesse: float | None
    tours: int
    duree_s: float


async def _dialogue(ex: Any, e: Epreuve, etat: dict[str, Any]) -> str:
    """La boucle d'outils du banc, sur des outils simulés. Rend la fin : "finie", "coupee" ou "tours"."""
    from backend.benchmark_suite.tool_loop import rejouables

    messages = list(e.messages)
    for _ in range(e.tours_max):
        # Le plafond de l'épreuve borne la réponse ; la fenêtre borne le tout.
        r = await ex.completer(messages, max_tokens=plafond(e), tools=e.outils)
        if not r.finish_reason and not r.mesures.get("output_tokens"):
            # Serveur arrêté en pleine réponse : le flux se ferme sans erreur, ni fin annoncée. Compté comme une faute de LFM3 (2026-12-25).
            raise ConnectionError("réponse interrompue : ni fin annoncée, ni jeton compté")
        etat["tours"] += 1
        etat["texte"] = r.texte or ""
        etat["jetons"] += int(r.mesures.get("output_tokens") or 0)
        v = r.mesures.get("generation_tokens_per_s")
        if v:
            etat["vitesses"].append(float(v))
        if r.finish_reason == "length":
            return "coupee"
        if not r.tool_calls or e.monde is None:
            return "finie"
        appels = rejouables(r.tool_calls)
        messages.append({"role": "assistant", "content": r.texte or "", "tool_calls": appels})
        for a in appels:
            try:
                arguments = json.loads(a["function"]["arguments"] or "{}")
            except ValueError:
                arguments = None
            retour = (e.monde.executer(a["function"]["name"], arguments) if isinstance(arguments, dict)
                      else {"erreur": "arguments illisibles : un objet JSON est attendu"})
            messages.append({"role": "tool", "name": a["function"]["name"], "tool_call_id": a["id"],
                             "content": json.dumps(retour, ensure_ascii=False)})
    return "tours"


async def jouer(ex: Any, e: Epreuve, delai_s: float | None = None) -> Passage:
    """Ne lève que pour une panne du banc ou du serveur : une mauvaise réponse, coupée ou trop lente est un verdict."""
    etat: dict[str, Any] = {"tours": 0, "texte": "", "jetons": 0, "vitesses": []}
    debut = time.monotonic()
    try:
        fin = await asyncio.wait_for(_dialogue(ex, e, etat), delai_s or delai(bool(e.outils), e.niveau))
    except asyncio.TimeoutError:
        fin = "trop_long"
    duree = time.monotonic() - debut
    if fin == "finie":
        verdict = await asyncio.to_thread(e.juger, etat["texte"], e.monde)
    else:
        verdict = Verdict(False, {"coupee": f"réponse coupée à {plafond(e)} jetons", "trop_long": f"pas fini en {duree:.0f} s",
                                  "tours": f"toujours en train d'appeler des outils après {e.tours_max} tours"}[fin])
    v = sorted(etat["vitesses"])
    return Passage(verdict, fin, etat["texte"], etat["jetons"], round(v[len(v) // 2], 1) if v else None, etat["tours"], round(duree, 1))
