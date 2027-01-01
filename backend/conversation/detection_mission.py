"""Cette demande mérite-t-elle une mission plutôt qu'un tour de chat ?

## Pourquoi (2026-10-14)

La seule détection existante (`demandeLongue`, frontend) s'évaluait sur le
message **déjà envoyé** : la suggestion « une mission la suivrait mieux »
apparaissait sous une demande dont la génération avait commencé. Trop tard
pour servir — le chat avait déjà pris la demande en charge.

Ici la question se pose avant l'envoi, et la réponse est graduée :

- ``mission`` : signaux nets ; l'interface propose le choix avant de
  générer ;
- ``ambigu`` : la demande part au chat, et la suggestion reste discrète ;
- ``chat`` : rien ne s'affiche.

## Ce que ce module ne fait pas

Il ne route rien et ne lance aucune mission : il rend un avis, que
l'opérateur tranche. Il ne bloque jamais l'envoi : Decide indisponible,
lent ou en erreur, c'est l'heuristique seule qui répond, et elle le dit
(`source`).

Decide n'a pas de question « mission » : sa probabilité ``exigeant`` (demande
qui veut le meilleur modèle) n'est qu'un indice. Elle n'est consultée que
dans la zone ambiguë de l'heuristique, jamais pour contredire un signal net.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Optional

#: Au-dessus, une demande à plusieurs livrables ; en dessous, une question.
SEUIL_MISSION = 4
SEUIL_AMBIGU = 2

_ETAPES = re.compile(r"^\s*(\d+[.)]|[-*•])\s+", re.M)
_SEQUENCE = re.compile(r"\b(puis|ensuite|et enfin|étape par étape|dans un second temps|then|step by step)\b", re.I)
_REALISATION = re.compile(
    r"\b(cr[ée]e[rz]?|impl[ée]mente[rz]?|d[ée]veloppe[rz]?|construi[st]|refactor\w*|migre[rz]?|"
    r"mets? en place|mettre en place|automatise[rz]?|g[ée]n[èe]re[rz]? (un|une|le|la)|"
    r"[ée]cri[st] (un|une) (application|script|module|site|outil|programme|service|api)|"
    r"build|implement|create (a|an)|refactor)\b", re.I)
_PERIMETRE = re.compile(
    r"\b(plusieurs fichiers|tous les fichiers|toute l'application|de bout en bout|end[- ]to[- ]end|"
    r"avec (des |les )?tests|tests unitaires|projet complet|architecture|d[ée]ploie\w*|base de donn[ée]es)\b", re.I)
_QUESTION = re.compile(
    r"^\s*(qu'est-ce|qu'est ce|pourquoi|comment|quel(le)?s?|est-ce que|c'est quoi|what|why|how|which|is|are|can)\b", re.I)


def _signaux(texte: str) -> tuple[int, list[str]]:
    score, raisons = 0, []
    n = len(texte)
    if n > 600:
        score += 2
        raisons.append(f"demande longue ({n} caractères)")
        if n > 1500:
            score += 1
    etapes = len(_ETAPES.findall(texte))
    if etapes >= 3:
        score += 2
        raisons.append(f"{etapes} étapes listées")
    realisation = bool(_REALISATION.search(texte))
    if realisation:
        score += 1
        raisons.append("demande de réalisation")
    if _PERIMETRE.search(texte):
        score += 1
        raisons.append("périmètre large (fichiers, tests, déploiement…)")
    # Un « puis » dans une question longue est du style ; après un verbe de
    # réalisation, c'est un second livrable.
    if _SEQUENCE.search(texte) and (n > 200 or realisation):
        score += 1
        raisons.append("enchaînement d'étapes")
    if _QUESTION.search(texte) and texte.rstrip().endswith("?") and n < 300:
        score -= 2
        raisons.append("question courte")
    return score, raisons


def detecter(texte: str, *,
             probabilites: Optional[Callable[[str], Optional[dict[str, float]]]] = None,
             seuil_exigeant: Optional[float] = None) -> dict[str, Any]:
    """L'avis, sa confiance, ses raisons, et d'où il vient. Ne lève jamais."""
    texte = texte or ""
    if len(texte.strip()) < 40 or texte.lstrip().startswith("/"):
        return {"verdict": "chat", "confiance": 0.9, "raisons": ["demande brève ou commande"],
                "source": "heuristique", "score": 0}
    score, raisons = _signaux(texte)
    source = "heuristique"
    if SEUIL_AMBIGU <= score < SEUIL_MISSION:
        try:
            if probabilites is None or seuil_exigeant is None:
                from backend.integrations.laya import client as laya

                probabilites = probabilites or laya.probabilites
                seuil_exigeant = seuil_exigeant if seuil_exigeant is not None else laya.seuils()[1]
            probas = probabilites(texte)
        except Exception:  # noqa: BLE001 - le classifieur ne bloque jamais
            probas = None
        if probas is None:
            raisons.append("Decide indisponible : heuristique seule")
        else:
            source = "heuristique+decide"
            exigeant = probas.get("exigeant")
            if exigeant is not None and exigeant >= seuil_exigeant:
                score += 1
                raisons.append(f"Decide : demande exigeante ({exigeant:.2f})")
    if score >= SEUIL_MISSION:
        verdict, confiance = "mission", min(0.95, 0.55 + 0.08 * score)
    elif score >= SEUIL_AMBIGU:
        verdict, confiance = "ambigu", 0.5
    else:
        verdict, confiance = "chat", min(0.95, 0.7 + 0.05 * (SEUIL_AMBIGU - score))
    return {"verdict": verdict, "confiance": round(confiance, 2), "raisons": raisons,
            "source": source, "score": score}
