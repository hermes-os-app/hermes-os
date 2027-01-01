"""Lancer un pilote dans l'environnement d'un benchmark.

Les scorers officiels vivent dans leur propre virtualenv : ils ne sont
jamais importés dans le processus du backend. Un pilote est un petit
script (`qualif/pilotes/`) que l'interpréteur du benchmark exécute ; il
lit un JSON, écrit un JSON, et ne reçoit que l'environnement minimal —
aucun jeton d'API, aucune variable de Hermes OS.
"""
from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from typing import Any, Optional

from backend.benchmark_suite.qualif.adaptateurs.base import AdaptateurIndisponible

PILOTES = Path(__file__).resolve().parent.parent / "pilotes"


async def executer_pilote(python: Path, pilote: str, entree: dict[str, Any], *,
                          delai: float, cwd: Optional[Path] = None,
                          env: Optional[dict[str, str]] = None,
                          bac_a_sable: bool = False,
                          lecture: tuple[Path, ...] = ()) -> dict[str, Any]:
    """Exécute `pilotes/<pilote>` sous `python`. `bac_a_sable=True` :
    sous bwrap, sans réseau — pour tout pilote qui exécute du code produit
    par un modèle."""
    from backend.security.sous_processus import environnement_minimal

    if not Path(python).is_file():
        raise AdaptateurIndisponible(f"interpréteur absent : {python}")
    with tempfile.TemporaryDirectory(prefix="qualif_pilote_") as tmp:
        f_in, f_out = Path(tmp) / "entree.json", Path(tmp) / "sortie.json"
        f_in.write_text(json.dumps(entree, ensure_ascii=False), encoding="utf-8")
        cmd = [str(python), str(PILOTES / pilote), str(f_in), str(f_out)]
        environnement = environnement_minimal(env or {})
        if bac_a_sable:
            from backend.benchmark_suite.qualif.bac_a_sable import commande_bwrap

            cmd = commande_bwrap(cmd, ecriture=[Path(tmp)], lecture=[PILOTES, Path(python).parent.parent,
                                                                     *lecture] + ([cwd] if cwd else []),
                                 cwd=cwd)
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=str(cwd) if cwd else None, env=environnement,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            _, err = await asyncio.wait_for(proc.communicate(), delai)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise AdaptateurIndisponible(f"pilote {pilote} : délai de {delai:.0f} s dépassé")
        if proc.returncode != 0 or not f_out.is_file():
            raise AdaptateurIndisponible(
                f"pilote {pilote} en échec ({proc.returncode}) : "
                + (err or b"").decode(errors="replace")[-800:])
        return json.loads(f_out.read_text(encoding="utf-8"))
