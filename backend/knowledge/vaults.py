"""Registre des vaults : un seul en écriture, les autres en lecture seule.

Deux genres, et la différence est portée par le type, pas par une
convention d'appelant :

- `hermes` : le vault que Hermes OS écrit (décision de l'opérateur du
  2026-10-16 : un vault **séparé**, `~/Documents/Hermes OS` par défaut) ;
- `personnel` : les vaults de l'opérateur, lus et jamais écrits. Seul
  `ecriture.py` écrit, et il n'accepte qu'un `Vault` dont `ecriture` est
  vrai.

`OBSIDIAN_VAULT_PATH` reste lu, comme vault personnel : c'était la seule
configuration de l'ancien import, et la retirer aurait cassé une
installation qui l'avait posée.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger(__name__)

VERSION_REGISTRE = 1
HERMES = "hermes"
PERSONNEL = "personnel"


class VaultRefuse(ValueError):
    """Un chemin qui ne peut pas devenir le vault demandé."""


@dataclass(frozen=True)
class Vault:
    id: str
    nom: str
    chemin: str
    genre: str
    actif: bool = True

    @property
    def ecriture(self) -> bool:
        return self.genre == HERMES

    @property
    def racine(self) -> Path:
        return Path(self.chemin)

    def vers_dict(self) -> dict:
        d = asdict(self)
        d["ecriture"] = self.ecriture
        d["existe"] = self.racine.is_dir()
        return d


def _id_pour(chemin: Path) -> str:
    return "v_" + hashlib.sha256(str(chemin).encode()).hexdigest()[:10]


def _norme(chemin: str | Path) -> Path:
    return Path(chemin).expanduser().resolve()


def _contient(a: Path, b: Path) -> bool:
    """`a` contient `b`, ou l'inverse : deux vaults imbriqués s'écriraient
    l'un dans l'autre."""
    try:
        b.relative_to(a)
        return True
    except ValueError:
        pass
    try:
        a.relative_to(b)
        return True
    except ValueError:
        return False


def chemin_hermes_par_defaut() -> Path:
    brut = os.environ.get("HERMES_KNOWLEDGE_VAULT")
    return _norme(brut) if brut else _norme(Path.home() / "Documents" / "Hermes OS")


def decouvrir_obsidian(config: Path | None = None) -> list[Path]:
    """Les vaults qu'Obsidian connaît, lus dans sa configuration, sans
    jamais l'écrire. Un fichier absent ou illisible donne une liste vide."""
    if config is None:
        base = Path(os.environ["APPDATA"]) if os.name == "nt" and os.environ.get("APPDATA") else Path.home() / ".config"
        config = base / "obsidian" / "obsidian.json"
    try:
        donnees = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    chemins = []
    for entree in (donnees.get("vaults") or {}).values():
        p = entree.get("path") if isinstance(entree, dict) else None
        if p and Path(p).is_dir():
            chemins.append(_norme(p))
    return sorted(set(chemins))


class RegistreVaults:
    def __init__(self, fichier: Path | None = None, *,
                 config_obsidian: Path | None = None) -> None:
        if fichier is None:
            from backend.core.etat import racine

            fichier = racine() / "config" / "knowledge_vaults.json"
        self.fichier = Path(fichier)
        self._config_obsidian = config_obsidian

    # -- lecture -----------------------------------------------------------
    def _lire(self) -> dict:
        try:
            donnees = json.loads(self.fichier.read_text(encoding="utf-8"))
            if isinstance(donnees, dict):
                return donnees
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            # Un registre illisible n'est pas « aucun vault » : on le dit,
            # et on retombe sur les défauts sans l'écraser.
            logger.warning("registre des vaults illisible : %s", self.fichier)
        return {}

    def hermes(self) -> Vault:
        brut = self._lire().get("hermes") or {}
        chemin = _norme(brut["chemin"]) if brut.get("chemin") else chemin_hermes_par_defaut()
        return Vault(id=_id_pour(chemin), nom=chemin.name or "Hermes OS",
                     chemin=str(chemin), genre=HERMES, actif=True)

    def personnels(self) -> list[Vault]:
        hermes = Path(self.hermes().chemin)
        vus: dict[str, Vault] = {}
        for e in self._lire().get("personnels") or []:
            try:
                p = _norme(e["chemin"])
            except (KeyError, TypeError):
                continue
            if _contient(p, hermes):
                continue
            vus[str(p)] = Vault(id=_id_pour(p), nom=p.name, chemin=str(p),
                                genre=PERSONNEL, actif=bool(e.get("actif", False)))
        env = os.environ.get("OBSIDIAN_VAULT_PATH")
        if env:
            p = _norme(env)
            if str(p) not in vus and not _contient(p, hermes):
                vus[str(p)] = Vault(id=_id_pour(p), nom=p.name, chemin=str(p),
                                    genre=PERSONNEL, actif=True)
        return sorted(vus.values(), key=lambda v: v.chemin)

    def tous(self) -> list[Vault]:
        return [self.hermes(), *self.personnels()]

    def par_id(self, vault_id: str) -> Vault | None:
        return next((v for v in self.tous() if v.id == vault_id), None)

    def decouverts(self) -> list[dict]:
        """Ce qu'Obsidian connaît et que le registre n'a pas encore."""
        connus = {v.chemin for v in self.tous()}
        return [{"chemin": str(p), "nom": p.name}
                for p in decouvrir_obsidian(self._config_obsidian) if str(p) not in connus]

    # -- écriture du registre ---------------------------------------------
    def _ecrire(self, donnees: dict) -> None:
        donnees["version"] = VERSION_REGISTRE
        ecrire_texte(self.fichier, json.dumps(donnees, ensure_ascii=False, indent=2))

    def definir_hermes(self, chemin: str) -> Vault:
        p = _norme(chemin)
        for v in self.personnels():
            if _contient(p, Path(v.chemin)):
                raise VaultRefuse(
                    f"{p} recouvre le vault personnel {v.chemin} : Hermes OS "
                    "n'écrit jamais dans un vault de l'opérateur.")
        donnees = self._lire()
        donnees["hermes"] = {"chemin": str(p)}
        self._ecrire(donnees)
        return self.hermes()

    def definir_personnel(self, chemin: str, actif: bool) -> Vault:
        p = _norme(chemin)
        if not p.is_dir():
            raise VaultRefuse(f"{p} n'est pas un dossier")
        if _contient(p, Path(self.hermes().chemin)):
            raise VaultRefuse(f"{p} recouvre le vault Hermes OS")
        donnees = self._lire()
        liste = [e for e in donnees.get("personnels") or []
                 if isinstance(e, dict) and e.get("chemin")
                 and str(_norme(e["chemin"])) != str(p)]
        liste.append({"chemin": str(p), "actif": bool(actif)})
        donnees["personnels"] = liste
        self._ecrire(donnees)
        return next(v for v in self.personnels() if v.chemin == str(p))
