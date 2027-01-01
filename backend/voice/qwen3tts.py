"""Piloter le worker Qwen3-TTS : un processus par création, sous bail.

## Pourquoi un bail

Le GPU est partagé avec llama-server, qui porte les missions. Une création de
voix qui chargerait ses poids sans le dire pourrait chasser ou étouffer le
modèle d'une mission en cours. `execution_lease` est la seule porte : si le
bail est refusé, la création est **refusée** (503 côté route) — pas servie
quand même. Le bail est libéré dans tous les cas, `finally`.

## Ce qui n'est pas prouvé

Ce module prouve le protocole (requête, réponse, erreur, délai, bail
libéré) contre un faux worker. Il ne prouve pas que Qwen3-TTS fonctionne : il
faut l'environnement torch ROCm et les poids, qui n'existent pas encore.
`statut()` le dit : `dependance_manquante` tant que l'interpréteur ou les
poids manquent.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from backend.core import etat
from backend.security.sous_processus import GROUPE_PROPRE, environnement_minimal, executer_groupe
from backend.voice import installation

MOTEUR = "qwen3_tts"
SCRIPT = Path(__file__).with_name("_qwen3tts_worker.py")
#: Empreinte GPU déclarée à l'admission, tant qu'aucune mesure n'existe : le
#: 1,7 B en bf16 pèse ~3,4 Gio de poids ; 6 Gio couvrent activations et
#: marge. À remplacer par la mesure de `vram_physique` après la campagne.
VRAM_DECLAREE_OCTETS = 6 * 1024**3
DELAI_S = 600.0


class GenerationRefusee(RuntimeError):
    """Refus avant tout calcul (moteur absent, bail refusé) — pas un échec du modèle."""


class GenerationEchouee(RuntimeError):
    pass


def python_worker() -> Path:
    # Chemin absolu de l'interpréteur du venv dédié — jamais `sys.executable`,
    # dont `.venv` n'a aucune des dépendances du moteur.
    return etat.resoudre_racine() / "venvs" / "qwen3-tts" / "bin" / "python"


def dossier_poids(jeu: str) -> Path:
    return installation.dossier_moteur(MOTEUR) / "poids" / jeu


def statut() -> tuple[str, str]:
    manque = []
    if not python_worker().is_file():
        manque.append("environnement Python (torch ROCm) non préparé")
    if installation.lire_etat(MOTEUR)["statut"] != "installe":
        manque.append("poids non installés")
    if manque:
        return "dependance_manquante", " ; ".join(manque)
    return "non_verifie", "installé, jamais synthétisé sur cette machine"


def generer(operation: str, *, jeu: str, texte: str, sortie: Path, interpreteur: Path | None = None,
            ordonnanceur: Any = None, **champs: Any) -> dict[str, Any]:
    if operation not in ("conception", "clonage"):
        raise GenerationRefusee(f"opération inconnue : {operation}")
    python = interpreteur or python_worker()
    poids = dossier_poids(jeu)
    if not python.is_file() or not poids.is_dir():
        raise GenerationRefusee("Qwen3-TTS n'est pas prêt : " + statut()[1])
    if ordonnanceur is None:
        from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler
        ordonnanceur = get_execution_scheduler()
    else:
        from backend.runtime.execution_lease import BailRefuse
    try:
        bail = ordonnanceur.accorder(source="voix", model="qwen3-tts", task_type="creation_voix",
                                     resource_bytes=VRAM_DECLAREE_OCTETS, raison="création de voix",
                                     decideur="voice_center")
    except BailRefuse as e:
        raise GenerationRefusee(f"GPU non disponible pour la création de voix : {e}") from e
    try:
        # `-I` : sans lui le dossier du script entre dans sys.path et `backend/voice/locale.py` masque le module
        # `locale` de la bibliothèque standard (« No module named backend », premier essai réel, 2026-10-28).
        requete = {"operation": operation, "poids": str(poids), "texte": texte,
                   "sortie": str(sortie), **champs}
        with tempfile.TemporaryDirectory(prefix="qwen3tts-") as cwd:
            r = executer_groupe([str(python), "-I", str(SCRIPT)], timeout=DELAI_S, capture_output=True,
                                text=True, input=json.dumps(requete), cwd=cwd,
                                env=environnement_minimal())
        lignes = [l for l in (r.stdout or "").splitlines() if l.strip().startswith("{")]
        if not lignes:
            raise GenerationEchouee(f"le worker n'a rien répondu (code {r.returncode}) : "
                                    f"{(r.stderr or '').strip()[-400:]}")
        reponse = json.loads(lignes[-1])
        if not reponse.get("ok"):
            raise GenerationEchouee(str(reponse.get("erreur", "échec sans message")))
        if not Path(sortie).is_file() or Path(sortie).stat().st_size == 0:
            # Un « ok » sans fichier est un faux succès : on ne le répète pas.
            raise GenerationEchouee("le worker annonce un succès mais aucun audio n'existe")
        return reponse
    finally:
        ordonnanceur.liberer(bail)
