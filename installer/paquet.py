"""Ce que le `.exe` lance une fois les fichiers posés : du dossier copié au cockpit ouvert, sans une question.

    outils\\python\\python.exe -m installer.paquet [--sans-ouvrir]

Il ne fait rien que `python -m installer` ne sache déjà faire ; il fournit ce que l'autre demande (Hermes Agent, le moteur)
et attend que le cockpit réponde. Une installation n'est annoncée réussie que sur cette réponse.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from .langue import tr
from . import cli, emplacement, etapes, fenetre, liaison_windows, windows
from .eveil import eveille
from .systeme import RACINE, EtapeEchouee, Execution
from .verifications import OK, agent
from .windows import ADRESSE, SANTE, attendre

#: L'agent avec lequel cette version de Hermes OS a été testée. Une version plus récente peut changer son protocole.
AGENT_VERSION = "v1.1.2"
AGENT_COMMIT = "d8778557d325ba4ad5c7da02ec9717c7e7b72e66"

#: Le script officiel prend un clone partiel, puis demande d'un coup tous les fichiers de la version. Au-delà de 1 Mo, git envoie cette
#: demande par morceaux et GitHub la coupe (HTTP 408, deux essais sur deux avec git 2.43 dans un Ubuntu 24.04 neuf, 2026-12-31). Envoyée
#: d'un bloc, elle passe en 11 s.
TAMPON_GIT = "52428800"
GIT_D_UN_BLOC = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.postBuffer", "GIT_CONFIG_VALUE_0": TAMPON_GIT}


def commande_agent(racine: Path, accueil: Path) -> list[str]:
    # Son défaut sous Windows est %LOCALAPPDATA%\\hermes ; Hermes OS le cherche dans ~/.hermes, comme sous Linux.
    maison = accueil / ".hermes"
    return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(racine / "outils" / "hermes-agent-install.ps1"),
            "-HermesHome", str(maison), "-InstallDir", str(maison / "hermes-agent"), "-Commit", AGENT_COMMIT,
            "-NonInteractive", "-NoGatewayService", "-SkipComputerUse"]


def installer_agent(ex: Execution, *, accueil: Optional[Path] = None) -> None:
    accueil = accueil or Path.home()
    marque = etapes.dossier_donnees() / "agent-installe.txt"
    # La désinstallation ne propose de retirer `.hermes` que si nous l'avons créé (`HermesOS.iss`).
    neuf = not (accueil / ".hermes").exists()
    if neuf and not ex.a_blanc:
        marque.parent.mkdir(parents=True, exist_ok=True)
        marque.with_name("agent-a-nous.txt").write_text(str(accueil / ".hermes"), encoding="utf-8")
    pose = marque.read_text(encoding="utf-8").strip() if marque.is_file() else ""
    # Sans marque, l'agent est celui de l'utilisateur : il le garde. Avec, c'est le nôtre, et il suit la version testée.
    if agent(ex, accueil=accueil).etat == OK and pose in ("", AGENT_COMMIT):
        ex.dire("  déjà installé : laissé tel quel")
        return
    ex.lancer(commande_agent(ex.racine, accueil), env={"HERMES_HOME": str(accueil / ".hermes"), **GIT_D_UN_BLOC},
              echec="Hermes Agent ne s'est pas installé, raison ci-dessus")
    constat = agent(ex, accueil=accueil)
    if constat.etat != OK and not ex.a_blanc:
        raise EtapeEchouee(f"Hermes Agent est installé mais introuvable : {constat.detail}")
    if not ex.a_blanc:
        marque.parent.mkdir(parents=True, exist_ok=True)  # première installation : le dossier de données n'existe pas encore
        marque.write_text(AGENT_COMMIT, encoding="utf-8")


def journaux() -> str:
    dossier = etapes.dossier_donnees() / "logs"
    return "\n".join(f"--- {f.name}\n" + "\n".join(f.read_text(encoding="utf-8", errors="replace").splitlines()[-25:])
                     for f in sorted(dossier.glob("service-*.log")))


def repere(etape: int) -> None:
    """Lu par la fenêtre d'installation (`HermesOS.iss`, `Suivre`)."""
    print(f"##ETAPE {etape}", flush=True)


def retenir_le_choix(lot: str) -> None:
    """Le backend prend la suite à son démarrage : le cockpit s'ouvre pendant que les modèles arrivent."""
    fichier = etapes.dossier_donnees() / "config" / "installation.json"
    try:
        d = json.loads(fichier.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(json.dumps({**d, "lot_demande": lot}, ensure_ascii=False), encoding="utf-8")


def installer(ex: Execution, *, ouvrir: bool = True, lot: str = "", modeles: str = "") -> int:
    if modeles:
        emplacement.retenir(Path(modeles), etapes.dossier_donnees())
        emplacement.charger(os.environ)
    os.environ["PATH"] = windows.chemin_avec_outils(dict(os.environ), ex.racine)
    roues = ex.racine / "roues"
    if roues.is_dir():
        # Les dépendances sont dans le paquet : ni réseau, ni compilateur, ni version différente de celle qui a été testée.
        os.environ |= {"PIP_NO_INDEX": "1", "PIP_FIND_LINKS": str(roues), "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
    repere(1)
    ex.dire("Étape 1 sur 4 : Python et ses dépendances")
    windows.arreter(ex)
    if lot:  # avant tout ce qui peut rater : « Réparer » ne redemande pas la formule
        retenir_le_choix(lot)
    etapes.environnement_python(ex)
    # Seulement pour nous : l'installeur de l'agent, lui, a besoin d'Internet.
    for cle in ("PIP_NO_INDEX", "PIP_FIND_LINKS"):
        os.environ.pop(cle, None)
    repere(2)
    ex.dire("\nÉtape 2 sur 4 : Hermes Agent (téléchargement, plusieurs minutes)")
    installer_agent(ex)
    liaison_windows.relier(ex)
    repere(3)
    ex.dire("\nÉtape 3 sur 4 : moteur des modèles pour cette carte graphique")
    if ex.lancer([ex.python, "-m", "installer.moteurs_windows"]):
        ex.dire("  Pas de moteur : le cockpit marchera, pas les modèles locaux. Réessayer : menu Démarrer, Hermes OS, Réparer.")
    repere(4)
    ex.dire("\nÉtape 4 sur 4 : services, réglages et contrôle")
    code = cli.main(["installer", "--oui", "--demarrage"])
    if code:
        return code
    windows.demarrer(ex)
    repere(5)
    ex.dire("\nDémarrage du cockpit, jusqu'à quelques minutes la première fois…")
    # Les deux : le cockpit répondait vingt secondes avant son serveur, et s'ouvrait sur des erreurs (2026-12-25).
    if not (attendre(SANTE) and attendre()):
        ex.dire(journaux())
        raise EtapeEchouee(f"le cockpit n'a pas répondu sur {ADRESSE}")
    ex.dire(f"\nHermes OS répond : {ADRESSE}")
    if ouvrir:
        fenetre.ouvrir()
        fenetre.icone(ex.racine)
    return 0


JOURNAUX_GARDES = 3


def ranger_le_journal(journal: Path) -> None:
    """`installation.log` devient `installation.1.log`, et ainsi de suite : « Réparer » effaçait la raison de la panne."""
    for n in range(JOURNAUX_GARDES, 0, -1):
        ancien = journal.with_name(f"{journal.stem}.{n - 1}{journal.suffix}") if n > 1 else journal
        if ancien.is_file():
            os.replace(ancien, journal.with_name(f"{journal.stem}.{n}{journal.suffix}"))


def suivre(commande: list[str], journal: Path) -> int:
    """Relance l'installation en enfant et recopie sa sortie, et celle de tout ce qu'elle lance, à l'écran **et** dans le
    journal. Le 2026-12-23, `Tee-Object` faisait ce travail : PowerShell a pris la sortie d'un autre PowerShell pour du XML
    et a arrêté l'installation à la première étape.

    Pas de clavier pour l'enfant : une question s'écrit sans retour à la ligne, donc `readline` ne la montrerait pas. Le même
    jour, l'installation a attendu 58 minutes la réponse à « Choisir maintenant les modèles à télécharger ? », invisible."""
    ranger_le_journal(journal)
    with journal.open("w", encoding="utf-8") as f, subprocess.Popen(
            commande, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**os.environ, "HERMES_PAQUET_SUIVI": "1"}) as p:
        assert p.stdout
        for ligne in iter(p.stdout.readline, b""):
            texte = ligne.decode("utf-8", errors="replace").rstrip("\r\n")
            print(texte, flush=True)
            print(texte, file=f, flush=True)
    return p.returncode


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="installer.paquet", description=__doc__.splitlines()[0])
    p.add_argument("--sans-ouvrir", action="store_true")
    p.add_argument("--lot", choices=("base", "essentiel", "complet", "studio"), default="", help="ce que Hermes OS téléchargera une fois ouvert")
    p.add_argument("--modeles", default="", help=f"dossier des modèles, sur un autre disque ; il finit par {emplacement.NOM}")
    p.add_argument("--langue", choices=("fr", "en"), help="celle de la fenêtre d'installation")
    args = p.parse_args(argv)
    if args.langue:
        os.environ["HERMES_LANGUE"] = args.langue  # la fenêtre et son journal parlent la même langue, choisie par l'utilisateur
    for flux in (sys.stdout, sys.stderr):
        flux.reconfigure(encoding="utf-8", errors="replace")
    if not os.environ.get("HERMES_PAQUET_SUIVI"):
        return suivre([sys.executable, "-X", "utf8", "-u", "-m", "installer.paquet", *(sys.argv[1:] if argv is None else argv)],
                      RACINE / "installation.log")
    try:
        with eveille():
            return installer(Execution(oui=True, racine=RACINE), ouvrir=not args.sans_ouvrir, lot=args.lot, modeles=args.modeles)
    except EtapeEchouee as erreur:
        print(tr(f"\nInstallation arrêtée : {erreur}"), file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
