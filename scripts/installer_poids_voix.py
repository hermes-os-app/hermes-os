"""Installer les poids d'un moteur vocal depuis un dossier déjà téléchargé (reprise `curl -C -`).

Pourquoi : les poids de Qwen3-TTS pèsent ~9 Gio et le réseau de cette machine tombe parfois à quelques centaines
de Ko/s. Un téléchargement reprenable hors de l'installateur évite de tout reprendre à zéro sur une coupure ;
cet outil passe ensuite par le **même** installateur que le Voice Center (`backend/voice/installation.py`) : mêmes
contrôles (sha256 contre le manifeste, disque, activation atomique), même `installation.json`.

    .venv/bin/python scripts/installer_poids_voix.py qwen3_tts ~/AI/Models/telechargements/qwen3-tts

Le dossier contient un sous-dossier par jeu de poids du manifeste (`voice_design/`, `base/`). Les fichiers sont liés
en dur quand c'est possible (même volume : pas de seconde copie de 9 Gio), copiés sinon.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.voice import installation  # noqa: E402


def depuis(dossier: Path):
    def _par_jeu(jeu_id: str):
        def _t(depot, revision, cible: Path, annulation):
            source = dossier / jeu_id
            if not source.is_dir():
                raise installation.InstallationRefusee(f"{source} absent")
            for f in sorted(source.rglob("*")):
                if f.is_file() and not f.name.endswith(".part") and not f.is_symlink():
                    dest = cible / f.relative_to(source)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.link(f, dest)
                    except OSError:
                        shutil.copy2(f, dest)
        return _t

    return _par_jeu


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    moteur, dossier = sys.argv[1], Path(sys.argv[2]).expanduser()
    par_jeu = depuis(dossier)
    m = installation._moteur(moteur)
    jeux = [j["id"] for j in m.get("poids", [])]
    ordre = iter(jeux)

    def telecharger(depot, revision, cible, annulation):
        return par_jeu(next(ordre))(depot, revision, cible, annulation)

    etat = installation.installer(moteur, accepter_non_epingle=not installation.epingle(m),
                                  telecharger=telecharger)
    print(f"{moteur} : {etat['statut']} ({len(etat['empreintes'])} fichiers)")
    return 0 if etat["statut"] == "installe" else 1


if __name__ == "__main__":
    raise SystemExit(main())
