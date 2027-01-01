"""TaskTypeResolver — what kind of work a chat message asks for
(2026-09-26, mega-prompt §1-2: "message → classifier → TaskTypeResolver →
RoutingAuthority").

Why it exists: the Assistant's classifier recognised a handful of verbs and
sent everything else to `conversation`, i.e. to the `standard` role. On a
labelled set of 45 FR/EN requests (summaries, code reviews, reasoning,
verification, web research, plans, extraction, translation…) it got 40 %
right, and 27 of the 45 fell to `conversation` — the measured reason the
operator saw Ornith answer "whatever the request".

Order, first match wins:

1. explicit signals — an attached image is `vision`, whatever the text;
2. explicit wording — word-level FR/EN rules for requests that name their
   own operation ("résume", "traduis", "extrais", "cherche sur internet",
   "vérifie que", "écris une fonction"…). High precision by design: a rule
   only fires on wording that leaves no doubt;
3. Laya (System 1, backend/integrations/laya/) for everything the rules
   don't claim — it answers only when its confidence clears the measured
   threshold its client applies (SEUIL_OUI), otherwise returns nothing;
4. `conversation` — the honest default, never a guess dressed as a
   decision.

Every value returned is a real key of `config/models.yaml`'s `routing:`
table (test_task_type_resolver.py checks it), never a vocabulary of its
own: a task type the router does not know raises UnknownTaskTypeError.
Aegis stays the only security authority — nothing here is a guardrail.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class TaskTypeResolution:
    task_type: str
    #: "explicit" (attachment), "rules", "laya", "default"
    source: str
    confidence: Optional[float]
    explanation: str


def _rx(*alternatives: str) -> re.Pattern[str]:
    # (?<!\w) / (?!\w) rather than \b so accented letters count as word
    # characters on both sides.
    return re.compile(r"(?<!\w)(?:" + "|".join(alternatives) + r")", re.IGNORECASE)


# Fin de mot exigée (2026-09-28) : sans elle, « fonction » reconnaissait
# « fonctionne », et « Explique-moi comment fonctionne un cache KV » partait
# en analyse de code (27B à 64k) au lieu de la conversation.
_CODE_NOUN = (r"(?:code|fonctions?|functions?|scripts?|classes?|class|modules?|programmes?|"
              r"programs?|endpoints?|api|regex|requête sql|sql|test|tests|diff|pull request|"
              r"commits?|traceback|stack ?trace|exceptions?|segfault|bugs?|keyerror|typeerror|"
              r"assertionerror|command not found|compil\w*|python|javascript|typescript|"
              r"rust|bash|c\+\+|java|go)(?!\w)")

#: (task_type, pattern, what the pattern recognised) — first match wins, so
#: the more specific operations come before the generic ones.
_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("research", _rx(r"cherche (?:sur|dans) (?:internet|le web|google)", r"recherche (?:sur|en ligne|les)",
                     r"search (?:the web|online|for)", r"look up", r"trouve des sources",
                     r"sources récentes", r"actualités?", r"latest news", r"dernières nouveautés"),
     "demande de recherche en ligne"),
    ("summary_short", _rx(r"résum\w*", r"summar\w*", r"tl;?dr", r"synthèse", r"points? clés",
                          r"key points", r"en bref"),
     "demande de résumé"),
    ("rephrase", _rx(r"reformul\w*", r"rephrase", r"reword", r"rewrite", r"réécri\w*", r"tradui\w*",
                     r"translate", r"paraphras\w*", r"rends ce texte", r"plus (?:formel|poli|concis)"),
     "demande de reformulation ou de traduction"),
    ("extraction", _rx(r"extrai\w*", r"extract", r"pull out", r"récupère (?:les|tous|toutes)",
                       r"liste (?:tous|toutes) les"),
     "demande d'extraction de données"),
    ("planning", _rx(r"planifi\w*", r"plan d'action", r"plan de (?:révision|travail|projet)",
                     r"(?:step[- ]by[- ]step|detailed) plan", r"étapes pour", r"découpe .{0,40}étapes",
                     r"organise .{0,40}tâches", r"roadmap", r"calendrier"),
     "demande de planification"),
    ("verification", _rx(r"vérifie", r"vérifier", r"double[- ]check", r"fact[- ]check",
                         r"est-ce (?:que )?(?:c'est |cette \w+ est )?(?:vrai|exact|correct)",
                         r"is (?:this|it) (?:statement )?(?:true|accurate|correct)",
                         r"contrôle si", r"donne-t-elle le bon", r"check (?:if|whether|that)"),
     "demande de vérification"),
    # Code: an operation verb *and* a code noun — "écris" alone is writing.
    ("code_analysis", re.compile(
        r"(?:(?<!\w)(?:explique|analyse|relis|review|debug|déboggue|pourquoi|why|explain|"
        r"what (?:is wrong|does)|que se passe|aide-moi)\w*.*(?<!\w)(?:" + _CODE_NOUN + r"))|"
        r"(?:(?<!\w)(?:" + _CODE_NOUN + r").*(?<!\w)(?:échoue|fails?|plante|crash\w*|erreur|error|"
        r"cloche|bug|renvoie|lève|raises?))", re.IGNORECASE),
     "demande d'analyse de code"),
    ("code_generation", re.compile(
        r"(?<!\w)(?:écris|écrire|crée|créer|génère|implémente|code|coder|fais-moi|write|create|"
        r"implement|generate|build)\w*.*(?<!\w)(?:" + _CODE_NOUN + r")", re.IGNORECASE),
     "demande de code"),
    ("writing", _rx(r"rédige\w*", r"compose\w*", r"écris(?:-moi)? (?:une?|la|le|mon) (?:poème|chanson|"
                    r"lettre|mail|email|e-mail|article|texte|histoire|discours|post)",
                    r"write (?:a|an|me a) (?:poem|song|letter|email|blog|story|article|speech|post)"),
     "demande de rédaction"),
    ("reasoning", _rx(r"réfléchis", r"étape par étape", r"step by step", r"prouve", r"prove",
                      r"démontre", r"probabilit\w*", r"énigme", r"puzzle", r"logique"),
     "problème à raisonner"),
]


def classify_by_rules(message: str) -> Optional[tuple[str, str]]:
    for task_type, pattern, why in _RULES:
        if pattern.search(message):
            return task_type, why
    return None


LayaClassifier = Callable[[str], Optional[tuple[str, float]]]


def resolve_task_type(
    message: str, *, has_image: bool = False, laya: Optional[LayaClassifier] = None,
) -> TaskTypeResolution:
    if has_image:
        return TaskTypeResolution("vision", "explicit", None, "image jointe")
    ruled = classify_by_rules(message)
    if ruled is not None:
        return TaskTypeResolution(ruled[0], "rules", None, ruled[1])
    if laya is not None:
        try:
            guess = laya(message)
        except Exception:
            guess = None  # Laya is an accelerator, never a dependency
        if guess is not None:
            task_type, confidence = guess
            return TaskTypeResolution(task_type, "laya", confidence,
                                      f"Laya : {task_type} ({confidence:.0%})")
    return TaskTypeResolution("conversation", "default", None, "aucun signal — conversation")
