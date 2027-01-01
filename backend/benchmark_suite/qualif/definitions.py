"""Charger et valider `benchmarks.yaml` et `roles.yaml`.

Un catalogue invalide est refusé au chargement, avec la raison : une
exigence qui nomme une métrique que son benchmark ne rend pas serait un
rôle impossible à qualifier, et personne ne le verrait avant la première
campagne perdue.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from backend.benchmark_suite.qualif.modele import ModeExecution, Niveau, TypeModele, empreinte

ICI = Path(__file__).parent
FICHIER_BENCHMARKS = ICI / "benchmarks.yaml"
FICHIER_ROLES = ICI / "roles.yaml"

STATUTS_LICENCE = ("approuvee", "conditions", "ambigue")
FAMILLES_BENCHMARK = ("principale", "specialisee", "hermes_os")
FAMILLES_ROLE = ("generaliste", "usine", "classification")
#: Ce qu'un benchmark peut exiger du modèle servi.
CAPACITES = ("generatif", "vision", "appels_outils", "classification")


class CatalogueInvalide(ValueError):
    """Le catalogue ne se charge pas — jamais à moitié."""


@dataclass(frozen=True)
class SousEnsemble:
    niveau: Niveau
    items: int
    selection: str
    #: True seulement quand le sous-ensemble **est** le protocole officiel
    #: complet (ou un jeu Hermes OS joué en entier).
    officiel: bool


@dataclass(frozen=True)
class SupportMode:
    supporte: bool
    raison: str = ""
    harnais: str = ""


@dataclass(frozen=True)
class Benchmark:
    id: str
    nom: str
    famille: str
    version: str
    source: dict[str, str]
    licence: dict[str, str]
    versions: dict[str, str]
    preparation: dict[str, Any]
    capacites: tuple[str, ...]
    modes: dict[ModeExecution, SupportMode]
    categories: tuple[str, ...]
    sous_ensembles: dict[Niveau, SousEnsemble]
    adaptateur: str
    metriques: tuple[str, ...]
    budget_item_s: float
    budget_total_s: float
    comparabilite: tuple[str, ...]
    niveaux: tuple[Niveau, ...] = ()
    note: str = ""

    @property
    def statut_licence(self) -> str:
        return self.licence.get("statut", "")

    def supporte(self, mode: ModeExecution) -> bool:
        s = self.modes.get(mode)
        return bool(s and s.supporte)

    def raison_mode(self, mode: ModeExecution) -> str:
        s = self.modes.get(mode)
        if s is None:
            return f"{self.nom} ne déclare pas le mode {mode.value}."
        return s.raison

    def modes_supportes(self) -> list[ModeExecution]:
        return [m for m, s in self.modes.items() if s.supporte]

    def sous_ensemble(self, niveau: Niveau) -> Optional[SousEnsemble]:
        return self.sous_ensembles.get(niveau)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "nom": self.nom, "famille": self.famille, "version": self.version,
            "source": self.source, "licence": self.licence, "versions": self.versions,
            "capacites": list(self.capacites),
            "modes": {m.value: {"supporte": s.supporte, "raison": s.raison, "harnais": s.harnais}
                      for m, s in self.modes.items()},
            "categories": list(self.categories),
            "sous_ensembles": {n.value: {"items": s.items, "selection": s.selection,
                                         "officiel": s.officiel}
                               for n, s in self.sous_ensembles.items()},
            "adaptateur": self.adaptateur, "metriques": list(self.metriques),
            "budget": {"par_item_s": self.budget_item_s, "total_s": self.budget_total_s},
            "comparabilite": list(self.comparabilite),
            "niveaux": [n.value for n in self.niveaux], "note": self.note,
        }


@dataclass(frozen=True)
class Exigence:
    preuve: str
    metrique: str
    #: None = n'importe quel mode supporté par le benchmark ; le verdict dit
    #: alors lequel a fourni la preuve.
    mode: Optional[ModeExecution]
    min: Optional[float]
    max: Optional[float]
    min_items: int
    niveau: Niveau
    optionnelle: bool
    justification: str
    sous_ensemble: str = ""

    @property
    def cle(self) -> str:
        mode = self.mode.value if self.mode else "*"
        suffixe = f"[{self.sous_ensemble}]" if self.sous_ensemble else ""
        return f"{self.preuve}{suffixe}.{self.metrique}@{mode}"

    def as_dict(self) -> dict[str, Any]:
        return {"cle": self.cle, "preuve": self.preuve, "metrique": self.metrique,
                "mode": self.mode.value if self.mode else None, "min": self.min,
                "max": self.max, "min_items": self.min_items, "niveau": self.niveau.value,
                "optionnelle": self.optionnelle, "justification": self.justification,
                "sous_ensemble": self.sous_ensemble}


@dataclass(frozen=True)
class RoleQualif:
    id: str
    nom: str
    famille: str
    description: str
    types_modele: tuple[TypeModele, ...]
    exigences: tuple[Exigence, ...]
    quick: tuple[str, ...]
    roles_config: tuple[str, ...] = ()
    historique: bool = False
    fiabilite: dict[str, float] = field(default_factory=dict)
    fraicheur_jours: int = 120

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "nom": self.nom, "famille": self.famille,
                "description": self.description,
                "types_modele": [t.value for t in self.types_modele],
                "exigences": [e.as_dict() for e in self.exigences],
                "quick": list(self.quick), "roles_config": list(self.roles_config),
                "historique": self.historique, "fiabilite": self.fiabilite,
                "fraicheur_jours": self.fraicheur_jours}


@dataclass(frozen=True)
class Catalogue:
    benchmarks: dict[str, Benchmark]
    roles: dict[str, RoleQualif]
    affectation_config: dict[str, tuple[str, ...]]
    provisoire: bool
    empreinte: str

    def benchmark(self, id_: str) -> Benchmark:
        if id_ not in self.benchmarks:
            raise KeyError(f"benchmark inconnu {id_!r} — connus : {sorted(self.benchmarks)}")
        return self.benchmarks[id_]

    def role(self, id_: str) -> RoleQualif:
        if id_ not in self.roles:
            raise KeyError(f"rôle inconnu {id_!r} — connus : {sorted(self.roles)}")
        return self.roles[id_]


def _niveau(v: Any, ou: str) -> Niveau:
    try:
        return Niveau(v)
    except ValueError as exc:
        raise CatalogueInvalide(f"{ou} : niveau inconnu {v!r}") from exc


def _mode(v: Any, ou: str) -> ModeExecution:
    try:
        return ModeExecution(v)
    except ValueError as exc:
        raise CatalogueInvalide(f"{ou} : mode inconnu {v!r}") from exc


def _benchmark(brut: dict[str, Any], adaptateurs: Optional[set[str]]) -> Benchmark:
    id_ = str(brut.get("id") or "")
    ou = f"benchmark {id_ or '?'}"
    for champ in ("id", "nom", "famille", "version", "licence", "modes", "adaptateur", "metriques"):
        if not brut.get(champ):
            raise CatalogueInvalide(f"{ou} : champ obligatoire absent {champ!r}")
    if brut["famille"] not in FAMILLES_BENCHMARK:
        raise CatalogueInvalide(f"{ou} : famille inconnue {brut['famille']!r}")
    licence = {k: str(v) for k, v in (brut.get("licence") or {}).items()}
    for champ in ("code", "donnees", "statut"):
        if not licence.get(champ):
            raise CatalogueInvalide(f"{ou} : licence.{champ} manquant — code et données "
                                    "se déclarent séparément")
    if licence["statut"] not in STATUTS_LICENCE:
        raise CatalogueInvalide(f"{ou} : statut de licence inconnu {licence['statut']!r}")
    capacites = tuple(brut.get("capacites") or ())
    inconnues = set(capacites) - set(CAPACITES)
    if inconnues:
        raise CatalogueInvalide(f"{ou} : capacités inconnues {sorted(inconnues)}")
    modes: dict[ModeExecution, SupportMode] = {}
    for nom, spec in (brut.get("modes") or {}).items():
        spec = spec or {}
        support = SupportMode(bool(spec.get("supporte")), str(spec.get("raison") or ""),
                              str(spec.get("harnais") or ""))
        if not support.supporte and not support.raison:
            raise CatalogueInvalide(f"{ou} : le mode {nom!r} est refusé sans raison")
        modes[_mode(nom, ou)] = support
    sous: dict[Niveau, SousEnsemble] = {}
    for nom, spec in (brut.get("sous_ensembles") or {}).items():
        n = _niveau(nom, ou)
        items = int((spec or {}).get("items") or 0)
        if items <= 0:
            raise CatalogueInvalide(f"{ou} : sous-ensemble {nom} sans items")
        sous[n] = SousEnsemble(n, items, str(spec.get("selection") or ""),
                               bool(spec.get("officiel")))
    adaptateur = str(brut["adaptateur"])
    disponible = adaptateur != "indisponible"
    if disponible and adaptateurs is not None and adaptateur not in adaptateurs:
        raise CatalogueInvalide(f"{ou} : adaptateur {adaptateur!r} non implémenté — "
                                "le catalogue ne déclare que ce qui existe")
    if disponible and not any(s.supporte for s in modes.values()):
        raise CatalogueInvalide(f"{ou} : aucun mode supporté mais un adaptateur déclaré")
    if disponible and not sous:
        raise CatalogueInvalide(f"{ou} : aucun sous-ensemble déclaré")
    budget = brut.get("budget") or {}
    return Benchmark(
        id=id_, nom=str(brut["nom"]), famille=str(brut["famille"]),
        version=str(brut["version"]), source=dict(brut.get("source") or {}),
        licence=licence, versions={k: str(v) for k, v in (brut.get("versions") or {}).items()},
        preparation=dict(brut.get("preparation") or {}), capacites=capacites, modes=modes,
        categories=tuple(brut.get("categories") or ()), sous_ensembles=sous,
        adaptateur=adaptateur, metriques=tuple(brut["metriques"]),
        budget_item_s=float(budget.get("par_item_s") or 0),
        budget_total_s=float(budget.get("total_s") or 0),
        comparabilite=tuple(brut.get("comparabilite") or ()),
        niveaux=tuple(_niveau(n, ou) for n in (brut.get("niveaux") or ())),
        note=str(brut.get("note") or ""),
    )


def _role(brut: dict[str, Any], benchmarks: dict[str, Benchmark],
          fiabilite_defaut: dict[str, float], fraicheur_defaut: int) -> RoleQualif:
    id_ = str(brut.get("id") or "")
    ou = f"rôle {id_ or '?'}"
    for champ in ("id", "nom", "famille", "types_modele", "exigences"):
        if not brut.get(champ):
            raise CatalogueInvalide(f"{ou} : champ obligatoire absent {champ!r}")
    if brut["famille"] not in FAMILLES_ROLE:
        raise CatalogueInvalide(f"{ou} : famille inconnue {brut['famille']!r}")
    try:
        types = tuple(TypeModele(t) for t in brut["types_modele"])
    except ValueError as exc:
        raise CatalogueInvalide(f"{ou} : type de modèle inconnu") from exc
    exigences = []
    for e in brut["exigences"]:
        preuve = str(e.get("preuve") or "")
        if preuve not in benchmarks:
            raise CatalogueInvalide(f"{ou} : preuve inconnue {preuve!r}")
        b = benchmarks[preuve]
        metrique = str(e.get("metrique") or "")
        if metrique not in b.metriques:
            raise CatalogueInvalide(f"{ou} : {preuve} ne rend pas la métrique {metrique!r}")
        mode = _mode(e["mode"], ou) if e.get("mode") else None
        if mode is not None and mode not in b.modes:
            raise CatalogueInvalide(f"{ou} : {preuve} ne déclare pas le mode {mode.value}")
        if (e.get("min") is None) == (e.get("max") is None):
            raise CatalogueInvalide(f"{ou} : exigence {preuve}.{metrique} — un seuil min "
                                    "OU max, exactement")
        if not e.get("justification"):
            raise CatalogueInvalide(f"{ou} : seuil {preuve}.{metrique} sans justification")
        sous = str(e.get("sous_ensemble") or "")
        if sous and sous not in b.categories:
            raise CatalogueInvalide(f"{ou} : sous-ensemble {sous!r} inconnu de {preuve}")
        exigences.append(Exigence(
            preuve=preuve, metrique=metrique, mode=mode,
            min=None if e.get("min") is None else float(e["min"]),
            max=None if e.get("max") is None else float(e["max"]),
            min_items=int(e.get("min_items") or 1),
            niveau=_niveau(e.get("niveau") or "role_qualification", ou),
            optionnelle=bool(e.get("optionnelle")),
            justification=str(e["justification"]), sous_ensemble=sous,
        ))
    if all(e.optionnelle for e in exigences):
        raise CatalogueInvalide(f"{ou} : aucune exigence obligatoire — le rôle serait "
                                "qualifié sans la moindre preuve")
    quick = tuple(brut.get("quick") or ())
    for q in quick:
        if q not in benchmarks:
            raise CatalogueInvalide(f"{ou} : benchmark de tri inconnu {q!r}")
    return RoleQualif(
        id=id_, nom=str(brut["nom"]), famille=str(brut["famille"]),
        description=str(brut.get("description") or ""), types_modele=types,
        exigences=tuple(exigences), quick=quick,
        roles_config=tuple(brut.get("roles_config") or ()),
        historique=bool(brut.get("historique")),
        fiabilite={**fiabilite_defaut, **(brut.get("fiabilite") or {})},
        fraicheur_jours=int(brut.get("fraicheur_jours") or fraicheur_defaut),
    )


def charger(fichier_benchmarks: Path = FICHIER_BENCHMARKS,
            fichier_roles: Path = FICHIER_ROLES,
            adaptateurs: Optional[set[str]] = None) -> Catalogue:
    """Charge et valide. ``adaptateurs`` : les noms réellement implémentés
    (par défaut, le registre d'adaptateurs) — une entrée qui en nomme un
    autre est refusée."""
    if adaptateurs is None:
        from backend.benchmark_suite.qualif.adaptateurs import ADAPTATEURS

        adaptateurs = set(ADAPTATEURS)
    texte_b = fichier_benchmarks.read_text(encoding="utf-8")
    texte_r = fichier_roles.read_text(encoding="utf-8")
    brut_b = yaml.safe_load(texte_b) or {}
    brut_r = yaml.safe_load(texte_r) or {}

    benchmarks: dict[str, Benchmark] = {}
    for entree in brut_b.get("benchmarks") or []:
        b = _benchmark(entree, adaptateurs)
        if b.id in benchmarks:
            raise CatalogueInvalide(f"benchmark en double {b.id!r}")
        benchmarks[b.id] = b

    roles: dict[str, RoleQualif] = {}
    fiab = {k: float(v) for k, v in (brut_r.get("fiabilite_defaut") or {}).items()}
    fraicheur = int(brut_r.get("fraicheur_jours_defaut") or 120)
    for entree in brut_r.get("roles") or []:
        r = _role(entree, benchmarks, fiab, fraicheur)
        if r.id in roles:
            raise CatalogueInvalide(f"rôle en double {r.id!r}")
        roles[r.id] = r

    affectation = {str(k): tuple(v or ()) for k, v in (brut_r.get("affectation_config") or {}).items()}
    for cfg, ids in affectation.items():
        for r in ids:
            if r not in roles:
                raise CatalogueInvalide(f"affectation_config.{cfg} : rôle inconnu {r!r}")

    return Catalogue(benchmarks=benchmarks, roles=roles, affectation_config=affectation,
                     provisoire=bool(brut_r.get("provisoire")),
                     empreinte=empreinte(texte_b, texte_r))


@functools.lru_cache(maxsize=1)
def catalogue() -> Catalogue:
    """Le catalogue du dépôt, chargé une fois par processus."""
    return charger()
