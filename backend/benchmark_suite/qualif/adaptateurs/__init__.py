"""Registre des adaptateurs : `nom` du catalogue → classe.

Le moteur instancie un adaptateur **par exécution** : ceux qui obtiennent
leurs items du pilote officiel les gardent sur l'instance, et deux
exécutions ne doivent rien partager.
"""
from __future__ import annotations

from backend.benchmark_suite.qualif.adaptateurs.agentdojo import AdaptateurAgentDojo
from backend.benchmark_suite.qualif.adaptateurs.base import Adaptateur
from backend.benchmark_suite.qualif.adaptateurs.bfcl import AdaptateurBfcl
from backend.benchmark_suite.qualif.adaptateurs.cas_hermes import AdaptateurCasHermes
from backend.benchmark_suite.qualif.adaptateurs.classification import (
    AdaptateurClassificationFr, AdaptateurFastDecisions)
from backend.benchmark_suite.qualif.adaptateurs.ifbench import AdaptateurIfbench
from backend.benchmark_suite.qualif.adaptateurs.livebench import AdaptateurLiveBench
from backend.benchmark_suite.qualif.adaptateurs.livecodebench import AdaptateurLiveCodeBench
from backend.benchmark_suite.qualif.adaptateurs.llama_perf import AdaptateurLlamaPerf
from backend.benchmark_suite.qualif.adaptateurs.mmmu_pro import AdaptateurMmmuPro
from backend.benchmark_suite.qualif.adaptateurs.rappel_paliers import AdaptateurRappelPaliers
from backend.benchmark_suite.qualif.adaptateurs.ruler import AdaptateurRuler
from backend.benchmark_suite.qualif.adaptateurs.swebench import AdaptateurSwebench
from backend.benchmark_suite.qualif.adaptateurs.toolperf import AdaptateurToolperf

ADAPTATEURS: dict[str, type[Adaptateur]] = {c.nom: c for c in (
    AdaptateurAgentDojo, AdaptateurBfcl, AdaptateurCasHermes, AdaptateurClassificationFr,
    AdaptateurFastDecisions, AdaptateurIfbench, AdaptateurLiveBench, AdaptateurLiveCodeBench,
    AdaptateurLlamaPerf, AdaptateurMmmuPro, AdaptateurRappelPaliers, AdaptateurRuler,
    AdaptateurSwebench,
    AdaptateurToolperf,
)}


def adaptateur(nom: str) -> Adaptateur:
    return ADAPTATEURS[nom]()
