"""Un rôle qui n'écrit pas est-il muet, ou en train de générer ? Mesuré sur llama-server, jamais supposé.

Carnet (fact_964a5dc0666f, 2026-10-30) : t6 a généré 20 min d'une seule traite sans écrire un fichier ; le journal de
l'agent ne consigne un appel qu'à sa fin, donc rien ne distingue une longue génération d'un blocage. llama-server, lui, le
dit : `/slots` donne la tâche en cours et le nombre de jetons déjà décodés. Une sonde qui voit ce nombre avancer (ou une
nouvelle tâche) prouve que le modèle produit ; une sonde qui ne voit rien bouger sur un serveur inactif, non. La
surveillance accorde alors un délai de grâce borné avant de déclarer « sans progression », sans jamais dépasser le délai
du rôle.
"""
from __future__ import annotations

import json
import urllib.request
from typing import Optional

URL = "http://127.0.0.1:8090/slots"
#: Le délai sans écriture est prolongé tant que le modèle décode, jusqu'à ce multiple du délai normal.
GRACE_MAX = 2.0


def sonde(url: str = URL, *, delai: float = 3.0) -> Optional[tuple[int, int]]:
    """`(id_task, jetons décodés)` si une génération est en cours, `None` si le serveur est inactif ou injoignable."""
    try:
        with urllib.request.urlopen(url, timeout=delai) as r:
            slots = json.load(r)
    except Exception:  # noqa: BLE001 — pas de mesure vaut « inconnu » : la surveillance reste celle d'avant
        return None
    for s in slots if isinstance(slots, list) else []:
        if s.get("is_processing"):
            decodes = max((int(n.get("n_decoded", 0)) for n in s.get("next_token") or [] if isinstance(n, dict)), default=0)
            return int(s.get("id_task", 0)), decodes
    return None


def avance(avant: Optional[tuple[int, int]], apres: Optional[tuple[int, int]]) -> bool:
    """Le modèle a produit quelque chose entre deux sondes : nouvelle tâche, ou plus de jetons décodés."""
    if apres is None:
        return False
    return avant is None or apres[0] != avant[0] or apres[1] > avant[1]
