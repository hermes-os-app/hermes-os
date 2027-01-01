"""Quelle flotte pour quelle machine (roadmap commerciale, phase 1.3).

Les empreintes de `config/models.yaml` ont été mesurées sur **une** machine : RX 6800, ROCm, binaire recompilé. Ailleurs,
elles restent la meilleure indication disponible, pas une mesure. Ce module propose, pour chaque rôle, le modèle mesuré
qui tient dans le palier de la machine ; quand aucun ne tient, il écrit « à calibrer » et n'invente rien.

    python -m backend.runtime.paliers                # cette machine
    python -m backend.runtime.paliers --tous         # les quatre paliers, sur le papier
    python -m backend.runtime.paliers --json

## D'où viennent les candidats d'un rôle

Dans cet ordre, et rien d'autre :

1. le modèle que `roles:` lui donne ;
2. le **même fichier** à une fenêtre plus petite (`bonsai2.5-27b-jarvis` est `bonsai2.5-27b-mtp-196k` à 64k) ;
3. les rôles que `routing:` place **après** lui pour une même tâche : c'est la relève que le routeur emploie déjà.

La taille ne prédit rien (CLAUDE.md) : proposer un modèle voisin « parce qu'il est petit » serait un pari, pas un palier.

## Ce qui « tient »

95 % de la carte, moins l'occupation au repos, et 6 Gio de RAM laissés au PC pour
un modèle dont les experts vivent en RAM. L'admission, elle, va jusqu'à la carte pleine (2026-12-27) : ici on choisit pour une
machine jamais mesurée, et un modèle proposé puis refusé serait une promesse fausse.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass
from typing import Any, Iterator, Optional

from backend.runtime.resources.materiel import AMD, GIO, NVIDIA, Carte, Materiel, detecter

RETENU, A_CALIBRER = "retenu", "à calibrer"
MESUREE, ESTIMEE, PROCESSEUR = "mesurée", "estimée", "processeur"

#: Occupation de la carte sans modèle, cockpit ouvert : 0,29 à 0,30 Gio sur la machine de référence (2026-09-28).
REPOS_GIO = 0.30
PART_PROPOSEE = 0.95

#: La valeur par défaut de `Settings.reserve_ram_gio` (un test les tient égales), pas le réglage local : on choisit pour un PC
#: jamais mesuré.
RESERVE_RAM_GIO = 6.0


@dataclass(frozen=True)
class Palier:
    cle: str
    libelle: str
    #: Seuil d'entrée. Une carte « 12 Go » annonce 11,99 Gio, une « 16 Go » 15,98 : le seuil est sous la valeur vendue.
    seuil_gio: float
    vram_gio: float


CPU_SEUL = Palier("cpu", "CPU seul", 0.0, 0.0)
PALIERS = (CPU_SEUL, Palier("8", "8 Go", 7.0, 8.0), Palier("12", "12 Go", 11.0, 12.0), Palier("16", "16 Go", 15.0, 16.0),
           Palier("24", "24 Go", 23.0, 24.0), Palier("32", "32 Go", 31.0, 32.0), Palier("48", "48 Go", 47.0, 48.0),
           Palier("96", "96 Go et plus", 94.0, 96.0))


@dataclass(frozen=True)
class Choix:
    role: str
    statut: str
    modele: str = ""
    fenetre: int = 0
    vram_gio: float = 0.0
    empreinte: str = ""
    raison: str = ""
    #: Fichier à obtenir, relatif au dossier des GGUF. Vide quand le catalogue ne le nomme pas.
    fichier: str = ""
    #: `False` : mesuré, mais `available: false` au catalogue. Il faudra le télécharger et le rétablir.
    servable: bool = True


@dataclass(frozen=True)
class Flotte:
    palier: Palier
    vram_gio: float
    ram_gio: Optional[float]
    reference: bool
    choix: tuple[Choix, ...]

    @property
    def modeles(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(c.modele for c in self.choix if c.modele))

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "modeles": list(self.modeles)}


def palier_pour(vram_gio: float) -> Palier:
    return max((p for p in PALIERS if vram_gio >= p.seuil_gio), key=lambda p: p.seuil_gio)


def est_la_reference(materiel: Materiel) -> bool:
    """La RX 6800 sous Linux, au PCI près : `73bf` désigne aussi la 6800 XT et la 6900 XT, la révision `c3` non."""
    c = materiel.carte_de_service
    return bool(c and materiel.systeme == "Linux" and c.constructeur == AMD
                and (c.identifiant_pci, c.revision_pci) == ("73bf", "c3"))


#: Les moteurs que Strata publie, reçus tout faits (`packaging/windows/strata_qwen4.py`, lanceurs `.py`).
OFFICIEL = "officiel"
#: Ceux compilés ici, avec leurs propres fichiers (`packaging/omarchy/strata-*.sh`) : ils n'existent que sur la machine de référence.
MAISON = "maison"
#: Les Radeon que Strata sert (`docs/AMD_HIP.md`, 2026-12-31) : RX 6700 à 6900, 7600 à 7900, 9060 et 9070, R9700, Ryzen AI Max.
_AMD_STRATA = re.compile(r"Navi (?:2[12]|3[123]|4[48])|RX ?(?:6[789]\d0|7[6-9]00|90[67]0)|R9700|Strix Halo|Ryzen AI Max|Radeon 80[56]0S", re.I)


def strata_de(materiel: Materiel) -> frozenset[str]:
    carte = materiel.carte_de_service
    if carte is None or materiel.architecture.lower() not in ("x86_64", "amd64") or materiel.systeme not in ("Linux", "Windows"):
        return frozenset()
    servie = carte.constructeur == NVIDIA or (carte.constructeur == AMD and bool(_AMD_STRATA.search(carte.modele)))
    return frozenset(([OFFICIEL] if servie else []) + ([MAISON] if est_la_reference(materiel) else []))


def _releves(role: str, config: dict[str, Any]) -> Iterator[str]:
    """Le rôle, puis ceux que le routage essaie après lui."""
    vus = [role]
    for ordre in (config.get("routing") or {}).values():
        if role in ordre:
            vus += [r for r in ordre[ordre.index(role) + 1:] if r not in vus]
    return iter(vus)


def _candidats(role: str, config: dict[str, Any]) -> list[str]:
    roles, catalogue = config.get("roles") or {}, config.get("llamacpp") or {}
    tags: list[str] = []
    for r in _releves(role, config):
        tag = str((roles.get(r) or {}).get("model") or "")
        entree = catalogue.get(tag) or {}
        if tag:
            tags.append(tag)
        if entree.get("gguf"):
            # Même fichier, mais aussi mêmes yeux : la variante Jarvis de Bonsai n'a pas de projecteur, et passait pour
            # un modèle de vision sur une carte de 12 Go.
            memes = [t for t, e in catalogue.items() if t != tag and e.get("gguf") == entree["gguf"]
                     and (not entree.get("mmproj") or e.get("mmproj"))]
            tags += sorted(memes, key=lambda t: -int(catalogue[t].get("context") or 0))
    from backend.installation.principal import CANDIDATS, SPECIALISES

    # Rien du catalogue de la machine de référence ne tient : les modèles que l'installation sait recevoir passent en dernier.
    if role not in SPECIALISES:
        tags += [t for t in CANDIDATS if t in catalogue]
    return list(dict.fromkeys(tags))


def _empreinte(entree: dict[str, Any], reference: bool) -> str:
    """`mesurée` seulement sur la machine des mesures, et si le catalogue le dit. Le doute va vers « estimée »."""
    note = str(entree.get("note") or "").lower()
    return MESUREE if reference and note and "non mesur" not in note and "estim" not in note else ESTIMEE


def _refus(tag: str, entree: dict[str, Any], agentique: bool, place: float, ram: Optional[float],
           strata: frozenset[str]) -> str:
    from backend.model_intelligence.model_intelligence_models import ModelProfile

    besoin = float(entree.get("vram_gb") or 0)
    if not besoin or not entree.get("context"):
        return f"{tag} : empreinte inconnue"
    if agentique and int(entree["context"]) < ModelProfile.AGENTIC_MIN_CONTEXT:
        return f"{tag} : fenêtre de {entree['context']} jetons, l'agent en veut {ModelProfile.AGENTIC_MIN_CONTEXT}"
    if besoin > place:
        return f"{tag} : {besoin:.2f} Gio pour {max(place, 0):.2f} admissibles"
    if entree.get("lanceur") and (OFFICIEL if str(entree["lanceur"]).endswith(".py") else MAISON) not in strata:
        return f"{tag} : son moteur Strata n'est pas celui de cette machine"
    en_ram = float(entree.get("ram_gb") or 0) + float(entree.get("cache_gb") or 0)
    if en_ram and ram is not None and ram - en_ram < RESERVE_RAM_GIO:
        return f"{tag} : {en_ram:.1f} Gio en RAM, {RESERVE_RAM_GIO:.0f} à laisser au PC, {ram:.1f} au total"
    return ""


def proposer(materiel: Materiel, config: Optional[dict[str, Any]] = None) -> Flotte:
    """La flotte de cette machine, rôle par rôle."""
    from backend.diagnostic import NON_AGENTIQUES

    if config is None:
        from backend.core.config import load_models_config

        config = load_models_config() or {}
    carte = materiel.carte_de_service
    vram = materiel.vram_de_service / GIO
    ram = materiel.ram_totale / GIO if materiel.ram_totale else None
    palier = palier_pour(vram)
    reference = est_la_reference(materiel)
    strata = strata_de(materiel)
    # Sous le premier palier, la carte ne porte aucun modèle de travail : elle compte comme absente.
    place = 0.0 if palier is CPU_SEUL else materiel.place_gio(PART_PROPOSEE, REPOS_GIO)
    catalogue = config.get("llamacpp") or {}

    choix = []
    for role, spec in (config.get("roles") or {}).items():
        if spec.get("resident_service"):
            choix.append(Choix(role, RETENU, str(spec["model"]), int(spec.get("num_ctx") or 0), 0.0, PROCESSEUR,
                               "résident sur le processeur, sans carte"))
            continue
        refus, tient = [], []
        for tag in _candidats(role, config):
            entree = catalogue.get(tag) or {}
            if entree.get("available", True) is False and tag != spec.get("model"):
                # Retiré du catalogue, il ne reste que si le rôle le désigne encore : Spark, écarté pour ses réponses, se
                # retrouvait proposé pour la conversation sur une carte de 8 Go.
                refus.append(f"{tag} : retiré du catalogue servi")
                continue
            motif = _refus(tag, entree, role not in NON_AGENTIQUES, place, ram, strata)
            (refus.append(motif) if motif else tient.append((tag, entree)))
        # Un modèle que le catalogue sait servir passe avant un modèle mesuré puis retiré.
        tient.sort(key=lambda t: t[1].get("available", True) is False)
        if not tient:
            choix.append(Choix(role, A_CALIBRER, raison=refus[0] if refus else "aucun candidat au catalogue"))
            continue
        tag, entree = tient[0]
        servable = entree.get("available", True) is not False
        propre = tag == spec.get("model")
        raisons = [] if propre else [f"à la place de {spec.get('model')}"]
        if not servable:
            raisons.append("retiré du catalogue servi : à télécharger, puis à rétablir")
        choix.append(Choix(role, RETENU, tag, int(entree["context"]), float(entree["vram_gb"]),
                           _empreinte(entree, reference), " ; ".join(raisons), str(entree.get("gguf") or ""), servable))
    return Flotte(palier, round(vram, 2), round(ram, 1) if ram else None, reference, tuple(choix))


def sur_le_papier(palier: Palier, ram_gio: float = 32.0, constructeur: str = AMD) -> Materiel:
    """Une machine nominale du palier, pour comparer les paliers entre eux. Aucune empreinte n'y est « mesurée »."""
    cartes = () if palier is CPU_SEUL else (
        Carte(constructeur, f"carte {palier.libelle}", int(palier.vram_gio * GIO), None, "nominal"),)
    return Materiel("Linux", "x86_64", "nominal", 8, int(ram_gio * GIO), None, cartes)


def _afficher(f: Flotte) -> None:
    ram = f"{f.ram_gio:.0f} Gio de RAM" if f.ram_gio else "RAM inconnue"
    print(f"Palier {f.palier.libelle} — {f.vram_gio:.2f} Gio de VRAM, {ram}")
    largeur = max((len(c.role) for c in f.choix), default=0)
    for c in f.choix:
        detail = (f"{c.modele}  {c.fenetre} jetons, {c.vram_gio:.2f} Gio ({c.empreinte})" if c.modele else A_CALIBRER.upper())
        print(f"  {c.role:<{largeur}}  {detail}" + (f"  — {c.raison}" if c.raison else ""))
    if not f.reference:
        print("  Empreintes estimées : mesurées sur une RX 6800 sous ROCm, pas sur cette machine.")


def main(argv: Optional[list[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    flottes = [proposer(sur_le_papier(p)) for p in PALIERS] if "--tous" in argv else [proposer(detecter())]
    if "--json" in argv:
        print(json.dumps([f.to_dict() for f in flottes], ensure_ascii=False, indent=2))
    else:
        for f in flottes:
            _afficher(f)
            print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
