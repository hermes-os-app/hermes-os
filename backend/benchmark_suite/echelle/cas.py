"""Les vrais échecs de l'opérateur, devenus des épreuves : une question, ce que la réponse doit contenir, ce qu'elle ne doit pas dire.

Ils se comptent à part et n'entrent pas dans la note : ils n'ont pas de niveau, et une dizaine de cas choisis parce qu'un modèle les a
ratés pencheraient contre lui. Ajoutés un par un par l'opérateur, jamais ramassés tout seuls ; ils restent dans la base locale.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from backend.benchmark_suite.echelle.epreuve import Epreuve, Verdict, version


def _plat(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower().replace("’", "'"))
    return re.sub(r"\s+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip()


class EpreuveDeCas(Epreuve):
    @property
    def id(self) -> str:
        return f"cas:{self.detail['cas']}:v{version('cas')}"


def epreuve(cas: dict[str, Any]) -> Epreuve:
    def juger(texte: str, _monde: Any) -> Verdict:
        t = _plat(texte)
        manque = [a for a in cas["attendus"] if _plat(a) not in t]
        trop = [i for i in cas["interdits"] if _plat(i) in t]
        dit = ([f"ne dit pas : {', '.join(manque)}"] if manque else []) + ([f"dit : {', '.join(trop)}"] if trop else [])
        return Verdict(not dit, " ; ".join(dit))

    return EpreuveDeCas("cas", 0, 0, [{"role": "user", "content": cas["question"]}], juger, detail={"cas": cas["id"]})
