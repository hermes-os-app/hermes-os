"""Les petits modèles spécialisés : à quoi chacun sert, d'où il vient, et comment il arrive.

    .venv/bin/python -m installer.petits_modeles essentiels voix     # licences affichées, puis téléchargement

Trois lots. `essentiels` tourne sur toute machine ; `voix` aussi ; `vision` demande une carte de 12 Go. Chaque fichier est figé par
sa révision et son empreinte : un dépôt qui change après coup ne change pas ce qui est installé. L'essai de chacun, dans le vrai
Hermes OS, est dans `backend/installation/essais.py`.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Optional

from .langue import tr
from .modeles import Fichier, TelechargementRefuse, destination, dossier_modeles, fichiers, telecharger

NOTER = Callable[[str], None]
AVANCER = Callable[[int, int], None]

_DECIDE = ("fastino/GLiNER2.5-Decide", "5a7adf72a23b4d311abae6ce050d7f0012bb3416", (
    ("config.json", 594, "e748e5b80575471c91b3f0dd00f513ba58242544fcb7e1236e0021e61abd7673"),
    ("encoder_config/config.json", 920, "bd32f1484ba5a199f7a63df44df3814b839fffcf6e64478323c4689868ef6015"),
    ("special_tokens_map.json", 2414, "84ea70143f533d7e99b393d87f20010887a9ac2cba955828ef313886e4e83f4f"),
    ("tokenizer_config.json", 3356, "323199a4e946039410899f3779f2aa3eaef1500213c512727ad0f623d4f21309"),
    ("tokenizer.json", 8333952, "3ad87d9ffe669147063e70850927dd2da90249e2acc5c8527f1eb65df467bcc8"),
    ("model.safetensors", 1945828140, "40a5a23ff860dc3dff426cecd1048cacdd29c648c96db209dad818e9686dc997"),
))
_POCKET_DEPOT = ("kyutai/pocket-tts-without-voice-cloning", "a7056f505a4a8ca72d8b5fb1440071d6f1a35739")
#: Un modèle et une voix par langue : celle de la machine est installée, pas les deux.
_POCKET = {
    "fr": (("languages/french/model.safetensors", 219029196, "56366cfed6c25bfcd3bf4c61e66e06efaf52e78a5d06e1dcade1c588495bc699"),
           ("languages/french/tokenizer.json", 246403, "6211acffe9cb95172f71f0051f18e26ea305b2b32ea00b331ee976551c70887f"),
           ("languages/french/embeddings/estelle.safetensors", 7571256,
            "d9efd55657f74ba9483caec23f9fd1d155e121b058feef86af3760d54ea8aa15")),
    "en": (("languages/english/model.safetensors", 219029196, "4c56cbd171c63e8a26ea61f5d48b8a0cd8f3c51f4652c0ab9a19bfcced8c931d"),
           ("languages/english/tokenizer.json", 245020, "f498428e1eafee50492f7be13dc9bfafcfc12e508cd0eb1b01c92ecd5d8c6687"),
           ("languages/english/embeddings/alba.safetensors", 6244152,
            "5850f417028fb2bf6de31e5e395e56ee7a21ac0e52ef31aebd4a6a2847d72e9c")),
}
WHISPER_OCTETS = 486_212_509


@dataclass(frozen=True)
class Petit:
    id: str
    nom: str
    sert_a: str
    lot: str
    licence: str
    lien: str
    #: Le nom au catalogue (`config/models.yaml`), ou vide : le modèle a son propre dossier.
    tag: str = ""
    #: Ce qu'il tient en marche, dit avant de l'installer.
    memoire: str = ""
    vram_min_gio: float = 0.0
    #: Le port tenu par `installer.a_la_demande`.
    port: int = 0


PETITS = (
    Petit("embedding", "Granite Embedding", "retrouver un souvenir ou un document par le sens", "essentiels", "Apache-2.0",
          "https://huggingface.co/ibm-granite/granite-embedding-311m-multilingual-r2", "granite-embedding-r2-311m", "1 Go de mémoire", port=8095),
    Petit("reranker", "Qwen3-Reranker 0.6B", "trier les passages trouvés, le plus utile d'abord", "essentiels", "Apache-2.0",
          "https://huggingface.co/Qwen/Qwen3-Reranker-0.6B", "qwen3-reranker-0.6b", "2,5 Go de carte, le temps de trier", 6.0),
    Petit("ocr", "LightOnOCR-2 1B", "lire le texte d'une photo ou d'un scan", "essentiels", "Apache-2.0",
          "https://huggingface.co/lightonai/LightOnOCR-2-1B", "lightonocr-2-1b", "2,3 Go de carte, le temps de lire", 6.0),
    Petit("resume", "LFM3 1.7B", "résumer et faire les petites tâches de fond", "essentiels", "LFM Open License 1.0 (gratuit sous 10 M$ de chiffre d'affaires)",
          "https://huggingface.co/LiquidAI/LFM3-1.7B/blob/main/LICENSE", "lfm3-1.7b-agents", "2,5 Go de mémoire", port=8096),
    Petit("decide", "GLiNER2.5-Decide", "choisir en une demi-seconde quel modèle répond à une demande", "essentiels", "Apache-2.0",
          "https://huggingface.co/fastino/GLiNER2.5-Decide", memoire="3 Go de mémoire, et 1,2 Go de disque pour ses outils", port=8099),
    Petit("ecoute", "Whisper small", "écrire ce que tu dis", "voix", "MIT", "https://huggingface.co/Systran/faster-whisper-small", memoire="1 Go de mémoire"),
    Petit("parole", "Pocket TTS", "lire les réponses à voix haute", "voix", "CC-BY-4.0 (Kyutai)",
          "https://huggingface.co/kyutai/pocket-tts-without-voice-cloning", memoire="1 Go de mémoire, et 1,1 Go de disque pour ses outils"),
    Petit("vision", "WeVisOne-VL 4B", "comprendre une image, un schéma, une capture", "vision", "Apache-2.0",
          "https://huggingface.co/tencent/WeVisOne-VL-4B", "wevisone-vl-4b", "10 Go de carte, le temps de regarder", 11.0),
)
LOTS = ("essentiels", "voix", "vision")


def dossier_decide(base: Path) -> Path:
    return Path(os.environ.get("DECIDE_MODEL_DIR") or base / "GLiNER2.5-Decide")


def python_decide() -> Path:
    from .etapes import dossier_donnees

    if os.environ.get("HERMES_DECIDE_PYTHON"):
        return Path(os.environ["HERMES_DECIDE_PYTHON"])
    return dossier_donnees() / "gliner-venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def langue_parlee() -> str:
    from .langue import langue

    return langue()


def python_parole() -> Path:
    from backend.voice.pocket_tts import python_worker

    return python_worker()


#: Ce qui a son propre Python : son interpréteur, sa liste de paquets, et ce qu'on en dit.
OUTILS: dict[str, tuple[Callable[[], Path], str, str]] = {
    "decide": (lambda: python_decide(), "decide-requirements.txt", "Decide (1,2 Go)"),
    "parole": (lambda: python_parole(), "pocket-requirements.txt", "la voix (1,1 Go)"),
}


def _bibliotheque() -> Path:
    from backend.voice.locale import dossier_des_modeles

    return dossier_des_modeles()


def _depot(petit: Petit, source: tuple, dossier: Path) -> list[tuple[Fichier, Path, str]]:
    depot, revision, liste = source
    return [(Fichier(local=nom, modele=petit.nom, roles=(), licence=petit.licence, lien=petit.lien, commercial="", octets=octets, sha256=sha),
             dossier, f"https://huggingface.co/{depot}/resolve/{revision}/{nom}") for nom, octets, sha in liste]


def a_recevoir(petit: Petit) -> list[tuple[Fichier, Path, str]]:
    """Chaque fichier, son dossier et son adresse. Vide pour Whisper : `faster_whisper` range le sien lui-même."""
    if petit.tag:
        du_tag = fichiers(SimpleNamespace(choix=[SimpleNamespace(modele=petit.tag, role=petit.id)]))  # type: ignore[arg-type]
        return [(replace(f, a_part=""), dossier_modeles(), f.url) for f in du_tag]
    if petit.id == "decide":
        return _depot(petit, _DECIDE, dossier_decide(_bibliotheque()))
    if petit.id == "parole":
        from backend.voice import pocket_tts

        # Une voix déjà servie d'ailleurs que la bibliothèque compte : c'est ce dossier-là que lit `pocket_tts`.
        poids = pocket_tts.dossier_poids() if pocket_tts.langues() else pocket_tts.dossier_bibliotheque()
        return _depot(petit, (*_POCKET_DEPOT, _POCKET[langue_parlee()]), poids / "synthese")
    return []


def octets(petit: Petit) -> int:
    return WHISPER_OCTETS if petit.id == "ecoute" else sum(f.octets for f, _, _ in a_recevoir(petit))


def manquants(petit: Petit) -> list[tuple[Fichier, Path, str]]:
    """Un fichier à son nom définitif est complet (`telecharger` écrit ailleurs jusqu'à l'empreinte) : une conversion équivalente que
    l'utilisateur avait déjà, à 32 octets près pour Granite, n'est pas remplacée."""
    return [(f, d, u) for f, d, u in a_recevoir(petit) if not destination(d, f).is_file()]


def _whisper_present() -> bool:
    from huggingface_hub import try_to_load_from_cache

    return isinstance(try_to_load_from_cache("Systran/faster-whisper-small", "model.bin"), str)


def present(petit: Petit) -> bool:
    if petit.id == "ecoute":
        return _whisper_present()
    return not manquants(petit) and (petit.id not in OUTILS or _outils_prets(petit))


def _outils_prets(petit: Petit) -> bool:
    python = OUTILS[petit.id][0]()
    # Sous Linux, celui de Decide est posé par packaging/omarchy/install-decide.sh, sans marque.
    if (python.parent.parent / "pret").is_file() or (petit.id == "decide" and os.name != "nt" and python.is_file()):
        return True
    # La voix posée à la main se disait absente et proposait 1,1 Go à retélécharger (2026-12-31). pip pose le paquet demandé en dernier.
    return petit.id == "parole" and any(python.parent.parent.glob("lib/python*/site-packages/pocket_tts-*.dist-info"))


def retirer(petit: Petit) -> None:
    """Efface ses fichiers, et eux seuls : le dossier peut porter d'autres modèles."""
    import shutil

    for f, dossier, _ in a_recevoir(petit):
        destination(dossier, f).unlink(missing_ok=True)
    if petit.id in OUTILS:
        shutil.rmtree(OUTILS[petit.id][0]().parent.parent, ignore_errors=True)


def outils(petit: Petit, noter: NOTER, *, lancer: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> None:
    """Son propre Python : PyTorch n'entre jamais dans celui de Hermes OS (CLAUDE.md, « Deux environnements Python »)."""
    chemin, liste, quoi = OUTILS[petit.id]
    python = chemin()
    venv, marque = python.parent.parent, python.parent.parent / "pret"
    if marque.is_file():
        return
    sans_fenetre = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    noter(f"Préparation des outils de {quoi}")
    for commande in ([sys.executable, "-m", "venv", "--clear", str(venv)],
                     [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "-q",
                      "--extra-index-url", "https://download.pytorch.org/whl/cpu",
                      "-r", str(Path(__file__).with_name(liste))]):
        r = lancer(commande, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, **sans_fenetre)
        if r.returncode:
            raise TelechargementRefuse(f"les outils de {petit.nom} ne se sont pas installés : {(r.stderr or r.stdout).strip()[-400:]}")
    marque.write_text("1", encoding="utf-8")


def installer(petit: Petit, noter: NOTER, avancer: AVANCER = lambda fait, total: None, *,
              recevoir: Callable[..., Path] = telecharger) -> None:
    if petit.id == "ecoute":
        if not _whisper_present():
            from faster_whisper import download_model

            noter("Téléchargement de Whisper small (0,5 Go)")
            download_model("small")
        return
    liste = a_recevoir(petit)
    if not liste or any(not u for _, _, u in liste):
        raise TelechargementRefuse(f"{petit.nom} : aucune source publique connue")
    total = sum(f.octets for f, _, _ in liste)
    reste = manquants(petit)
    fait = total - sum(f.octets for f, _, _ in reste)
    for f, dossier, url in reste:
        noter(f"Téléchargement de {petit.nom} : {f.local}")
        destination(dossier, f).parent.mkdir(parents=True, exist_ok=True)
        recevoir(f, dossier, url=url, avancer=lambda n, _t, base=fait: avancer(base + n, total))
        fait += f.octets
    if petit.id in OUTILS and not present(petit):
        outils(petit, noter)


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("lots", nargs="+", choices=LOTS)
    args = p.parse_args(argv)
    code = 0
    for petit in (q for q in PETITS if q.lot in args.lots):
        print(tr(f"{petit.nom}, {petit.sert_a}\n  licence : {petit.licence}, {petit.lien}"), flush=True)
        try:
            installer(petit, lambda m: print(tr("  " + m), flush=True))
        except (TelechargementRefuse, OSError, ValueError) as exc:
            print(tr(f"  échec : {exc}"), flush=True)
            code = 1
    return code


if __name__ == "__main__":
    raise SystemExit(main())
