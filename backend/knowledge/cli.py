"""Backfill et export en ligne de commande, sans le backend.

N'importe jamais `backend.main` : cet import marque « interrompue » toute
campagne de qualification vivante en base réelle. Les sources sont lues
en `mode=ro`.

    .venv/bin/python -m backend.knowledge.cli backfill --simulation
    .venv/bin/python -m backend.knowledge.cli backfill \\
        --vault /tmp/demo-vault --journal /tmp/demo/knowledge.db \\
        --hermes-db /tmp/demo/hermes.db --hermes-os-db /tmp/demo/hermes_os.db
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="backend.knowledge.cli")
    p.add_argument("commande", choices=("backfill", "export", "etat"))
    p.add_argument("--simulation", action="store_true",
                   help="compter ce qui serait écrit, sans rien écrire")
    p.add_argument("--familles", default="", help="liste séparée par des virgules")
    p.add_argument("--vault", help="vault Hermes OS (sinon le registre)")
    p.add_argument("--registre", help="fichier du registre des vaults")
    p.add_argument("--journal", help="base du journal d'export")
    p.add_argument("--hermes-db")
    p.add_argument("--hermes-os-db")
    a = p.parse_args(argv)

    from backend.knowledge.collecteurs import Sources
    from backend.knowledge.journal import JournalExport
    from backend.knowledge.service import KnowledgeService
    from backend.knowledge.vaults import RegistreVaults

    if a.hermes_db or a.hermes_os_db:
        if not (a.hermes_db and a.hermes_os_db):
            p.error("--hermes-db et --hermes-os-db vont ensemble")
        sources = Sources(Path(a.hermes_db), Path(a.hermes_os_db))
    else:
        sources = Sources.par_defaut()
    registre = RegistreVaults(Path(a.registre)) if a.registre else RegistreVaults()
    if a.vault:
        if not a.registre:
            p.error("--vault exige --registre : le registre réel n'est pas modifié en ligne de commande")
        registre.definir_hermes(a.vault)
    journal = JournalExport(Path(a.journal)) if a.journal else JournalExport()
    service = KnowledgeService(registre=registre, journal=journal, sources=sources)
    if a.commande == "etat":
        print(json.dumps(service.etat(), ensure_ascii=False, indent=2, default=str))
        return 0
    familles = [f for f in a.familles.split(",") if f] or None
    bilan = service.passe(genre=a.commande, simulation=a.simulation, familles=familles,
                          depuis_zero=a.commande == "backfill")
    print(json.dumps(bilan, ensure_ascii=False, indent=2, default=str))
    return 0 if bilan.get("statut") == "termine" else 1


if __name__ == "__main__":
    sys.exit(main())
