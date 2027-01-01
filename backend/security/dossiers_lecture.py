"""Les dossiers que l'assistant du chat peut lire, sans jamais y écrire (2026-12-23).

Le 21/12, l'opérateur a donné à l'agent le chemin de Hermes OS. Réponse : « Le projet n'existe physiquement pas sur
cette machine ». Son terminal est un conteneur qui ne monte que le projet lié, et rien ne le lui disait. Il ne
trouvait pas non plus le coffre Obsidian, la référence du profil de l'opérateur.

Ce que ce module décide :

* **au même chemin que sur la machine** : un chemin donné dans un message s'ouvre tel quel, sans traduction ;
* **en lecture seule** (`:ro`), donc sans effet sur le niveau d'autonomie d'Aegis, qui ne juge que les écritures ;
* **les clés restent invisibles** : `.env`, `*.pem`… sont recouverts par un fichier vide, les dossiers cachés
  (`.git`, `.obsidian`, qui gardent des jetons) par un dossier vide ;
* **jamais pour un modèle en ligne** : ces dossiers ne quittent pas la machine (`sessions_de_mission`).

Par défaut : le coffre et le code de Hermes OS (décision de l'opérateur, carte blanche du 23/12/2026). Le reste
s'ajoute d'un clic depuis le chat ou les Réglages, et se retire de même.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from backend.core import etat

_verrou = threading.Lock()
#: Au-delà, un dossier est trop vaste pour qu'on y masque les clés à coup sûr : on refuse plutôt que d'ouvrir à demi.
FICHIERS_MAX = 200_000
_IGNORES = {"node_modules", "__pycache__", "site-packages"}


class DossierRefuse(ValueError):
    """Ce dossier ne se partage pas ; le message dit pourquoi, dans les mots de l'écran."""


def _fichier() -> Path:
    return etat.chemin("config", "dossiers_lecture.json")


def _coffre() -> Path:
    return Path.home() / "Documents" / "Obsidian Vault"


def _code() -> Path:
    """Le code en service, pas la copie de travail d'où tournent les tests."""
    return Path(os.environ.get("HERMES_OS_CODE", "") or Path(__file__).resolve().parents[2])


def _defauts() -> list[dict[str, str]]:
    return [{"nom": nom, "chemin": str(c)} for nom, c in (("Coffre Obsidian", _coffre()), ("Code de Hermes OS", _code()))
            if c.is_dir()]


def lister() -> list[dict[str, Any]]:
    """Les dossiers ouverts, avec `present: false` pour un disque débranché."""
    try:
        lus = json.loads(_fichier().read_text(encoding="utf-8"))
        dossiers = [d for d in lus["dossiers"] if isinstance(d, dict) and d.get("chemin")]
    except (OSError, ValueError, KeyError, TypeError):
        dossiers = _defauts()
    return [{"nom": d.get("nom") or Path(d["chemin"]).name, "chemin": d["chemin"],
             "present": Path(d["chemin"]).is_dir(), "ecriture": bool(d.get("ecriture"))} for d in dossiers]


def _ecrire(dossiers: list[dict[str, Any]]) -> None:
    f = _fichier()
    f.parent.mkdir(parents=True, exist_ok=True)
    provisoire = f.with_suffix(".tmp")
    provisoire.write_text(json.dumps({"dossiers": [{"nom": d["nom"], "chemin": d["chemin"], "ecriture": bool(d.get("ecriture"))} for d in dossiers]},
                                     ensure_ascii=False, indent=2), encoding="utf-8")
    provisoire.replace(f)


def _interdits() -> list[Path]:
    """Ce qui ne se partage à aucun prix, et rien de ce qui le contient : le dossier personnel entier comprend les
    clés SSH, le trousseau, les profils des navigateurs et les jetons de Hermes OS."""
    chez = Path.home()
    return [chez / ".ssh", chez / ".gnupg", chez / ".config", chez / ".local", chez / ".hermes", chez / ".mozilla",
            chez / ".claude", chez / ".aws", chez / ".kube", chez / ".password-store", etat.racine(),
            *([chez / "AppData"] if os.name == "nt" else [])]  # profils des navigateurs, coffre de Windows, jetons


def verifier(chemin: str) -> Path:
    """Le dossier réel visé, ou `DossierRefuse` avec la raison."""
    brut = Path(os.path.expanduser(str(chemin or "").strip()))
    if not brut.is_absolute():
        raise DossierRefuse("donne le chemin complet, depuis la racine ou depuis ~")
    reel = brut.resolve()
    if reel.is_file():
        reel = reel.parent
    if not reel.is_dir():
        raise DossierRefuse(f"ce dossier n'existe pas : {reel}")
    if ":" in (str(reel)[2:] if os.name == "nt" else str(reel)):  # « C: » n'est pas un « : » de trop
        raise DossierRefuse("un chemin qui contient « : » ne peut pas être partagé")
    systeme = {Path(p) for p in ("/", "/home", "/etc", "/root", "/var", "/proc", "/sys", "/dev", "/run", "/boot")}
    if os.name == "nt":
        systeme |= {Path(os.environ[v]) for v in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData") if os.environ.get(v)}
    if reel in systeme or any(reel.is_relative_to(p) for p in systeme - {Path("/"), Path("/home")}):
        raise DossierRefuse("un dossier du système ne se partage pas")
    for interdit in _interdits():
        i = interdit.resolve()
        if reel == i or reel.is_relative_to(i) or i.is_relative_to(reel):
            raise DossierRefuse("ce dossier contient des clés ou des identifiants : choisis un sous-dossier")
    return reel


def ajouter(chemin: str, nom: str = "", *, ecriture: bool = False) -> list[dict[str, Any]]:
    """Ouvre un dossier. En écriture seulement si l'opérateur le dit : l'ouvrir en lecture n'ôte rien à un accord plus
    large, l'ouvrir en écriture élargit celui qui existe."""
    reel = verifier(chemin)
    if ecriture and (reel.is_relative_to(_code().resolve()) or _code().resolve().is_relative_to(reel)):
        raise DossierRefuse("le code de Hermes OS ne s'ouvre pas en écriture : demande une amélioration, elle passe par une copie testée")
    _a_masquer(reel)  # trop vaste : refusé maintenant, pas au prochain message
    with _verrou:
        dossiers = lister()
        couvrants = [d for d in dossiers if reel == Path(d["chemin"]) or reel.is_relative_to(d["chemin"])]
        exact = next((d for d in couvrants if Path(d["chemin"]) == reel), None)
        if exact is not None:
            if ecriture and not exact.get("ecriture"):
                exact["ecriture"] = True
                _ecrire(dossiers)
        elif not couvrants or (ecriture and not any(d.get("ecriture") for d in couvrants)):
            dossiers.append({"nom": nom.strip()[:60] or reel.name, "chemin": str(reel), "ecriture": ecriture})
            _ecrire(dossiers)
    return lister()


def retirer(chemin: str) -> list[dict[str, Any]]:
    with _verrou:
        _ecrire([d for d in lister() if d["chemin"] != chemin])
    return lister()


def le_plus_proche(cible: Path) -> Path:
    """Le dossier existant qui contiendrait `cible` : un fichier neuf peut viser un dossier à créer."""
    dossier = cible.parent
    while not dossier.is_dir() and dossier != dossier.parent:
        dossier = dossier.parent
    return dossier


def peut_lire(cible: Path) -> bool:
    """Ce fichier est-il dans un dossier que l'opérateur a ouvert ? Jamais dans un sous-dossier caché."""
    try:
        reel = cible.expanduser().resolve()
    except (OSError, RuntimeError):
        return False
    for d in lister():
        racine = Path(d["chemin"]).resolve()
        if d["present"] and reel.is_relative_to(racine) and not any(p.startswith(".") for p in reel.relative_to(racine).parts):
            return True
    return False


def peut_ecrire(cible: Path) -> bool:
    """Ce fichier est-il dans un dossier que l'opérateur a ouvert en écriture ? Jamais dans un sous-dossier caché."""
    reel = cible.resolve()
    for d in lister():
        racine = Path(d["chemin"])
        if d.get("ecriture") and reel.is_relative_to(racine):
            return not any(p.startswith(".") for p in reel.relative_to(racine).parts[:-1])
    return False


# ── Ce que le conteneur monte ────────────────────────────────────────────


def _a_masquer(racine: Path) -> tuple[list[Path], list[Path]]:
    """(dossiers cachés, fichiers de clés) sous `racine`."""
    from config.hooks.fichiers_sensibles import motif_sensible

    dossiers: list[Path] = []
    fichiers: list[Path] = []
    vus = 0
    for courant, sous, noms in os.walk(racine):
        ici = Path(courant)
        dossiers += [ici / s for s in sous if s.startswith(".")]
        sous[:] = [s for s in sous if not s.startswith(".") and s not in _IGNORES]
        vus += len(noms)
        if vus > FICHIERS_MAX:
            raise DossierRefuse("ce dossier est trop vaste : choisis un sous-dossier")
        fichiers += [ici / n for n in noms if motif_sensible(str(ici / n))]
    return dossiers, fichiers


def _vide() -> Path:
    d = etat.chemin("cache", "dossier-vide", "x").parent
    d.mkdir(parents=True, exist_ok=True)
    return d


def volumes() -> list[str]:
    """Les volumes Docker du terminal de l'agent. Un dossier illisible ou devenu interdit saute, les autres restent."""
    sortie: list[str] = []
    # Un sous-dossier ouvert en écriture se monte après le dossier en lecture qui le contient.
    for d in sorted(lister(), key=lambda x: len(Path(x["chemin"]).parts)):
        try:
            reel = verifier(d["chemin"])
            caches, cles = _a_masquer(reel)
        except (DossierRefuse, OSError):
            continue
        sortie.append(f"{reel}:{reel}:{'rw' if d.get('ecriture') else 'ro'}")
        sortie += [f"{_vide()}:{c}:ro" for c in caches if not c.is_symlink()]
        sortie += [f"/dev/null:{c}:ro" for c in cles if not c.is_symlink()]
    return sortie


def donnees_des_competences() -> Path:
    """Ce qu'une compétence garde d'une conversation à l'autre : fiches de révision, repères d'une veille, wiki d'un code. Elles
    l'écrivent sous `HERMES_HOME`, qui dans le conteneur est en lecture seule ou jeté avec lui (2026-12-27)."""
    from backend.core import etat

    d = etat.chemin("donnees-des-competences")
    d.mkdir(parents=True, exist_ok=True)
    return d


# ── Un chemin cité dans un message ───────────────────────────────────────

_CHEMIN = re.compile(r"""(?:"(?P<g>[~/][^"\n]+)"|'(?P<a>[~/][^'\n]+)'|`(?P<b>[~/][^`\n]+)`|(?<![\w:/.])(?P<n>(?:~|/[\w.-]+)/[^\s,;:!?()<>«»"'`]+))""")

if os.name == "nt":  # `C:\\Users\\…` ou `C:/Users/…`, avec ou sans guillemets
    _CHEMIN = re.compile(r"""(?:"(?P<g>(?:~|[A-Za-z]:)[\\/][^"\n]+)"|'(?P<a>(?:~|[A-Za-z]:)[\\/][^'\n]+)'|`(?P<b>(?:~|[A-Za-z]:)[\\/][^`\n]+)`|"""
                         r"""(?<![\w:/.])(?P<n>(?:~|[A-Za-z]:)[\\/][^\s,;:!?()<>«»"'`]+))""")


def a_proposer(message: str, racine_du_projet: str = "") -> list[dict[str, str]]:
    """Les dossiers cités dans `message` que l'agent ne voit pas encore. `refus` dit pourquoi l'un d'eux ne peut pas
    s'ouvrir : l'écran l'explique au lieu de laisser l'agent conclure que le dossier n'existe pas."""
    ouverts = [Path(d["chemin"]) for d in lister()] + ([Path(racine_du_projet).resolve()] if racine_du_projet else [])
    trouves: dict[str, dict[str, str]] = {}
    for m in _CHEMIN.finditer(message or ""):
        brut = next(v for v in m.groups() if v).rstrip(".")
        chemin = Path(os.path.expanduser(brut))
        try:
            if not chemin.exists():
                continue
            reel = chemin.resolve()
        except OSError:
            continue
        dossier = reel if reel.is_dir() else reel.parent
        if any(reel == o or reel.is_relative_to(o) for o in ouverts) or str(dossier) in trouves:
            continue
        try:
            verifier(str(dossier))
            trouves[str(dossier)] = {"chemin": str(dossier), "nom": dossier.name, "refus": ""}
        except DossierRefuse as e:
            trouves[str(dossier)] = {"chemin": str(dossier), "nom": dossier.name, "refus": str(e)}
    return list(trouves.values())


#: Sans cette phrase, il refusait de lui-même ce que l'opérateur venait de lui demander (premier essai réel, 2026-12-24).
_DEMANDER = " Quand l'opérateur te demande un tel fichier : `fichiers.lire` ou `fichiers.ecrire`, et la question lui est posée."


def annonce(dossiers: list[dict[str, Any]] | None = None) -> str:
    """Ce que l'agent doit savoir de ses accès, dans les consignes de session."""
    ouverts = [d for d in (lister() if dossiers is None else dossiers) if d["present"]]
    if ouverts and os.name == "nt":
        # Le conteneur ne les monte pas sous Windows : un chemin « C:\\… » n'y existe pas. `fichiers.lire` les lit, sans carte.
        liste = "".join(f"\n  - {d['nom']} : `{Path(d['chemin']).as_posix()}`" + (" (lecture et écriture)" if d.get("ecriture") else "") for d in ouverts)
        return (f"\n- Dossiers de la machine que l'opérateur t'a ouverts :{liste}\n- Pour les lire, sans rien demander : `mcp__hermes_ollama__cockpit_do` "
                "{\"action\": \"fichiers.lire\", \"params\": {\"chemin\": \"C:/…\"}} ; un dossier rend la liste de ce qu'il contient. `read_file` et ton terminal ne "
                "les voient pas.\n- Tout autre chemin : ne dis jamais « il n'existe pas »." + _DEMANDER)
    if not ouverts:
        return ("\n- Aucun autre dossier de la machine ne t'est ouvert. Si l'opérateur te parle d'un dossier que tu ne vois "
                "pas, " + (
                    # Un modèle en ligne : ses consignes ne l'invitent pas à réclamer les fichiers de la machine.
                    "réponds « je n'y ai pas accès », jamais « il n'existe pas »." if dossiers is not None
                    else "ne dis jamais « il n'existe pas »." + _DEMANDER))
    # En liste, avec l'appel qui marche (2026-12-27) : au banc, douze `git log` dans un terminal où `.git` est masqué, et le coffre
    # « introuvable » faute de guillemets autour de son espace.
    liste = "".join(f"\n  - {d['nom']} : `{d['chemin']}`" + (" (lecture et écriture)" if d.get("ecriture") else "") for d in ouverts)
    espace = next((d["chemin"] for d in ouverts if " " in d["chemin"]), "")
    return (f"\n- À lire aussi, à leur chemin habituel, avec `read_file`, `search_files` ou le terminal (à modifier seulement si c'est écrit) :{liste}"
            + (f"\n- Un chemin avec un espace se met entre guillemets dans le terminal : `ls \"{espace}\"`" if espace else "")
            + "\n- L'historique git de ces dossiers : `mcp__hermes_ollama__git_log` {\"repo_path\"}, `git_status` et `git_diff` de même. Pas la commande "
            "`git` : les dossiers cachés (`.git`) et les fichiers de clés y apparaissent vides, c'est voulu\n"
            f"- Ce qu'une compétence doit garder (fiches, veille, wiki) : lance son script avec `HERMES_HOME={donnees_des_competences()}` "
            "devant, sinon c'est perdu à la fin\n"
            "- Tout autre chemin : ton terminal ne le voit pas, ne dis jamais « il n'existe pas »." + _DEMANDER)
