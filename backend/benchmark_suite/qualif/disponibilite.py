"""Un benchmark peut-il être joué, ici, sur ce modèle, dans ce mode ?

Trois réponses qui ne se confondent jamais :

- **non applicable** — le protocole ne s'applique pas à ce modèle ou à
  ce mode (pas d'image pour un modèle texte, pas de classification
  native pour un génératif). Ce n'est ni une réussite ni un échec, et
  jamais un 0.
- **bloqué** — il s'appliquerait, mais un prérequis manque : environnement
  non préparé, données absentes, licence ambiguë non acceptée, Docker,
  modèle hors du catalogue llama.cpp. La raison est rendue, telle quelle.
- **indisponible** — le catalogue lui-même déclare ne pas savoir le jouer
  (ReviewBench, UXBench).

Ne lance rien, ne télécharge rien : on interroge l'état.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from backend.benchmark_suite.qualif import local
from backend.benchmark_suite.qualif.definitions import Benchmark
from backend.benchmark_suite.qualif.modele import ModeExecution, ModeleCible, Niveau, TypeModele

DISPONIBLE = "disponible"
NON_APPLICABLE = "non_applicable"
BLOQUE = "bloque"
INDISPONIBLE = "indisponible"


@dataclass
class Disponibilite:
    statut: str
    raisons: list[str] = field(default_factory=list)
    #: Obligations à rappeler même quand tout est prêt (licence « conditions »).
    avertissements: list[str] = field(default_factory=list)

    @property
    def jouable(self) -> bool:
        return self.statut == DISPONIBLE

    def as_dict(self) -> dict[str, Any]:
        return {"statut": self.statut, "raisons": self.raisons,
                "avertissements": self.avertissements}


def applicabilite(bench: Benchmark, mode: ModeExecution, cible: ModeleCible,
                  niveau: Optional[Niveau] = None) -> Optional[str]:
    """La raison pour laquelle le protocole ne s'applique pas, ou None."""
    if not bench.supporte(mode):
        return bench.raison_mode(mode) or f"mode {mode.value} non déclaré"
    if niveau is not None and bench.niveaux and niveau not in bench.niveaux:
        return (f"{bench.nom} n'est joué qu'en "
                + ", ".join(n.value for n in bench.niveaux))
    if niveau is not None and bench.sous_ensemble(niveau) is None:
        return f"aucun sous-ensemble déclaré pour le niveau {niveau.value}"
    caps = set(bench.capacites)
    if mode == ModeExecution.CLASSIFIEUR_NATIF:
        if cible.type != TypeModele.CLASSIFIEUR:
            return "mode classifieur natif : le modèle n'est pas un classifieur"
    elif cible.type == TypeModele.CLASSIFIEUR:
        return "un classifieur natif ne génère pas de texte : seul le mode classifieur_natif s'applique"
    elif cible.type in (TypeModele.EMBEDDING, TypeModele.RERANKER):
        return f"modèle de type {cible.type.value} : aucun protocole génératif ne s'applique"
    if "vision" in caps and not cible.vision:
        return "épreuve visuelle : le modèle n'a pas de projecteur vision"
    return None


def evaluer(bench: Benchmark, mode: ModeExecution, cible: ModeleCible,
            niveau: Optional[Niveau] = None, *, harnais_pret: Optional[bool] = None,
            tags_llamacpp: Optional[set[str]] = None) -> Disponibilite:
    if bench.adaptateur == "indisponible":
        return Disponibilite(INDISPONIBLE, [bench.note or "aucun adaptateur jouable"])
    raison = applicabilite(bench, mode, cible, niveau)
    if raison:
        return Disponibilite(NON_APPLICABLE, [raison])
    raisons: list[str] = []
    avert: list[str] = []
    statut_licence = bench.statut_licence
    if statut_licence == "ambigue":
        acc = local.licence_acceptee(bench.id)
        if acc is None:
            raisons.append(f"licence ambiguë ({bench.licence.get('donnees')}) : bloqué tant que "
                           "l'opérateur ne l'a pas acceptée avec une raison écrite")
        else:
            avert.append(f"licence ambiguë acceptée le {acc.get('le')} : {acc.get('raison')}")
    elif statut_licence == "conditions":
        avert.append(f"conditions : {bench.licence.get('obligations') or bench.licence.get('tiers')}")
    if cible.generatif and mode in (ModeExecution.DIRECT_LLAMA_CPP, ModeExecution.HARNAIS_TIERS,
                                    ModeExecution.HERMES_AGENT):
        if tags_llamacpp is None:
            from backend.runtime.llamacpp_catalog import list_catalog_tags

            tags_llamacpp = set(list_catalog_tags())
        if cible.tag not in tags_llamacpp:
            raisons.append(f"{cible.tag!r} n'est pas au catalogue llama.cpp : aucune mesure "
                           "llama.cpp possible, et aucune autre ne sera présentée comme telle")
    if mode == ModeExecution.HERMES_AGENT and harnais_pret is False:
        raisons.append("harnais ACP de Hermes Agent indisponible")
    from backend.benchmark_suite.qualif.adaptateurs import ADAPTATEURS

    try:
        raisons += ADAPTATEURS[bench.adaptateur]().prerequis(bench, mode)
    except Exception as exc:  # noqa: BLE001 - un prérequis illisible bloque, il ne casse pas le plan
        raisons.append(f"prérequis illisibles : {type(exc).__name__}: {exc}")
    if bench.preparation.get("docker"):
        import shutil

        if shutil.which("docker") is None:
            raisons.append("Docker requis")
    return Disponibilite(BLOQUE if raisons else "disponible", raisons, avert)
