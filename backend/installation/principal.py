"""Le modèle principal d'une machine : celui qui tient, reçu, puis donné aux rôles qui n'en ont pas.

`backend/runtime/paliers.py` propose rôle par rôle. Sur une carte NVIDIA sous Windows il laissait presque tout « à calibrer » : les
modèles de la machine de référence ont un moteur qui n'existe pas là. Dialogue et Atelier n'avaient donc aucun modèle après une
installation réussie (relevé le 2026-12-25). Ici, un seul modèle, le premier de `CANDIDATS` qui tient, prend tous les rôles de texte.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Callable, Optional

#: Du plus exigeant au plus petit : le premier qui tient est proposé. Les trois familles ont porté des missions d'agent
#: (docs/MODELES.md) ; les paquets de 24 Go et plus sont les mêmes modèles moins compressés, pas encore essayés ici.
CANDIDATS = ("nemochonk-95b-a7b-ultra-48go", "qwen4-35b-a3b-ultra-32go", "qwen4-35b-a3b-balanced-24go", "qwen4-35b-a3b-compact-8go",
             "bonsai2.5-27b-mtp-196k", "bonsai2.5-27b-jarvis", "bonsai2.5-27b-partage-64k")
QWEN4 = "qwen4-35b-a3b-compact-8go"
#: Reçus et servis par Strata, et ce que chacun fait recevoir (`strata_qwen4.PAQUETS`, un test compare les deux).
OCTETS_STRATA = {QWEN4: 28_000_000_000, "qwen4-35b-a3b-balanced-24go": 38_000_000_000, "qwen4-35b-a3b-ultra-32go": 41_000_000_000,
                 "nemochonk-95b-a7b-ultra-48go": 54_000_000_000}
#: Un modèle de texte n'y sert à rien : chacun a le sien (`installer/petits_modeles.py`).
SPECIALISES = frozenset({"embedding", "resume_fond", "reranker", "ocr", "vision", "perception"})
#: Répond dans Dialogue en attendant le principal, sur le processeur. Jamais un modèle de l'Atelier.
BASE = "lfm3-1.7b-base"
ROLES_DE_BASE = ("standard", "swift", "standard_qualite", "chat_long")
#: En dessous, une réponse de dix lignes se fait attendre plus de vingt secondes : la fenêtre plus courte est essayée.
DEBIT_MIN = 8.0
#: Le même fichier, une fenêtre plus petite : rien à retélécharger.
PLUS_LEGER = {"bonsai2.5-27b-mtp-196k": "bonsai2.5-27b-jarvis", "bonsai2.5-27b-jarvis": "bonsai2.5-27b-partage-64k"}


def choisir(materiel, config: Optional[dict] = None, *, sur_le_disque: frozenset[str] = frozenset()) -> tuple[str, str]:
    """`(tag, "")`, ou `("", raison)` quand aucun ne tient. Un modèle déjà reçu et qui tient passe devant un meilleur à recevoir."""
    from backend.core.config import load_models_config
    from backend.runtime.paliers import PART_PROPOSEE, REPOS_GIO, _refus, strata_de
    from backend.runtime.resources.materiel import GIO

    catalogue = (config or load_models_config() or {}).get("llamacpp") or {}
    carte = materiel.carte_de_service
    vram = materiel.vram_de_service / GIO
    ram = materiel.ram_totale / GIO if materiel.ram_totale else None
    place = materiel.place_gio(PART_PROPOSEE, REPOS_GIO)
    strata, retenus, refus = strata_de(materiel), [], []
    for tag in CANDIDATS:
        motif = _refus(tag, catalogue.get(tag) or {}, True, place, ram, strata)
        (refus if motif else retenus).append(motif or tag)
    if retenus:
        return next((t for t in retenus if t in sur_le_disque), retenus[0]), ""
    if not carte:
        return "", "aucune carte graphique utilisable : le modèle principal en demande une de 8 Go"
    return "", f"cette carte ({vram:.0f} Go) ou la mémoire du PC ne suffit pas : " + " ; ".join(refus)


def du_poste() -> tuple[str, str]:
    from backend.runtime.resources.materiel import detecter

    return choisir(detecter(), sur_le_disque=_recus())


def _recus() -> frozenset[str]:
    from backend.runtime.llamacpp_catalog import tags_sur_le_disque

    return frozenset(tags_sur_le_disque())


def fichiers(tag: str) -> list:
    from installer.modeles import fichiers as du_catalogue

    return du_catalogue(SimpleNamespace(choix=[SimpleNamespace(modele=tag, role="principal")]))  # type: ignore[arg-type]


def lien(tag: str) -> str:
    return next((f.lien for f in fichiers(tag)), "") if tag else ""


def licence(tag: str) -> str:
    return "Mistral 5 Ecosystem Open-Weight (attribution : 2026 - Mistral)" if tag.startswith("nemochonk") else "Apache-2.0"


#: Ceux qui ont servi sur une vraie machine. Les autres le disent avant que la personne ne reçoive des dizaines de Go.
ESSAYES = frozenset({QWEN4, "bonsai2.5-27b-mtp-196k", "bonsai2.5-27b-jarvis"})


def memoire(tag: str) -> str:
    from backend.core.config import load_models_config

    ram = float((((load_models_config() or {}).get("llamacpp") or {}).get(tag) or {}).get("ram_gb") or 0)
    prise = f"la carte graphique, et {ram:.0f} Go de mémoire" if ram else "la carte graphique"
    return prise if not tag or tag in ESSAYES else prise + ". Personne ne l'a encore essayé sur une carte comme la tienne"


def octets(tag: str) -> int:
    return OCTETS_STRATA[tag] if tag in OCTETS_STRATA else sum(f.octets for f in fichiers(tag))


def present(tag: str) -> bool:
    from backend.runtime.llamacpp_catalog import tags_sur_le_disque

    return bool(tag) and tag in tags_sur_le_disque()


def recevoir(tag: str, noter: Callable[[str], None], avancer: Callable[[int, int], None]) -> None:
    if tag in OCTETS_STRATA:
        import sys

        from backend.installation.commandes import executer
        from installer.systeme import RACINE

        from pathlib import Path

        from installer.emplacement import gros_fichiers

        dossier = str(gros_fichiers(Path.home() / ".local" / "share" / "hermes-os-strata"))
        executer([sys.executable, str(RACINE / "packaging" / "windows" / "strata_qwen4.py"), "preparer", "--modele", tag], noter,
                 dossier=dossier, total=OCTETS_STRATA[tag], avancer=avancer)
        return
    from installer.modeles import destination, dossier_modeles, telecharger

    liste, dossier = fichiers(tag), dossier_modeles()
    total, fait = sum(f.octets for f in liste), 0
    for f in liste:
        noter(f"Téléchargement de {f.modele}")
        destination(dossier, f).parent.mkdir(parents=True, exist_ok=True)
        telecharger(f, dossier, url=f.url, avancer=lambda n, _t, base=fait: avancer(base + n, total))
        fait += f.octets


def donner_les_roles(tag: str) -> list[str]:
    """Les rôles de texte dont le modèle n'est pas sur cette machine. Un choix fait à la main, présent sur le disque, reste."""
    from backend.core.config import load_models_config
    from backend.runtime.llamacpp_catalog import tags_sur_le_disque
    from backend.runtime.role_overrides import RoleIncompatibleError, assigner

    presents, donnes = set(tags_sur_le_disque()), []
    for role, spec in ((load_models_config() or {}).get("roles") or {}).items():
        # Qwen4 voit : `assigner` refuse de lui-même un modèle qui ne lit pas les images.
        if (role in SPECIALISES and role not in ("vision", "perception")) or spec.get("resident_service") or (spec.get("model") in presents and spec.get("model") != BASE):
            continue
        try:
            assigner(role, tag)
            donnes.append(role)
        except RoleIncompatibleError:
            continue
    return donnes


def donner_la_base() -> list[str]:
    """Le chat seulement, et seulement là où rien d'installé ne répond. `donner_les_roles` la remplace dès que le principal est là."""
    from backend.core.config import load_models_config
    from backend.runtime.llamacpp_catalog import tags_sur_le_disque
    from backend.runtime.role_overrides import RoleIncompatibleError, assigner

    presents, roles, donnes = set(tags_sur_le_disque()), (load_models_config() or {}).get("roles") or {}, []
    for role in ROLES_DE_BASE:
        if role not in roles or roles[role].get("model") in presents:
            continue
        try:
            assigner(role, BASE)
            donnes.append(role)
        except RoleIncompatibleError:
            continue
    return donnes


async def regler(tag: str, noter: Callable[[str], None], essayer: Callable) -> str:
    """L'essai court qui règle la machine : une vraie réponse chronométrée, et la fenêtre plus petite si elle est trop lente ou refusée.

    Les empreintes du catalogue viennent d'une autre carte. Ici, c'est celle de l'acheteur qui répond.
    """
    leger = PLUS_LEGER.get(tag, "")
    try:
        debit = await essayer(tag)
        if debit is None or debit >= DEBIT_MIN or not leger:
            return _phrase(debit)
        noter(f"{debit:.0f} jetons par seconde, c'est lent : essai avec une fenêtre plus petite")
    except Exception as exc:  # noqa: BLE001 — sans repli, l'erreur va à l'écran telle quelle
        if not leger:
            raise
        debit = 0.0
        noter(f"il ne démarre pas dans cette fenêtre ({str(exc)[:120]}) : essai avec une plus petite")
    second = await essayer(leger)
    if second is not None and second <= debit:
        return _phrase(debit)
    remplacer(tag, leger)
    return f"réglé pour cette carte avec une fenêtre plus petite ; {_phrase(second)}"


def _phrase(debit: Optional[float]) -> str:
    return "il a répondu juste à une question" + (f", à {debit:.0f} jetons par seconde" if debit else "")


def remplacer(tag: str, autre: str) -> list[str]:
    from backend.core.config import load_models_config
    from backend.runtime.role_overrides import assigner

    changes = [r for r, s in ((load_models_config() or {}).get("roles") or {}).items() if s.get("model") == tag and r not in SPECIALISES]
    for role in changes:
        assigner(role, autre)
    return changes
