"""La ligne de commande. Chaque sous-commande est une suite d'étapes de `etapes.py`, dans l'ordre où elles servent."""
from __future__ import annotations

import argparse
import sys
from typing import Callable, Optional

from backend.runtime import moteur as moteurs

from . import etapes, verifications
from .langue import langue, tr
from .systeme import RACINE, EtapeEchouee, Execution

COMMANDES = {
    "verifier": "dire ce que la machine a et ce qui lui manque, sans rien changer",
    "installer": "tout préparer, de .venv aux services de session",
    "reparer": "refaire l'environnement, les dépendances, le cockpit et les services, sans toucher aux réglages",
    "modeles": "proposer les modèles mesurés pour cette machine",
    "mettre-a-jour": "avancer jusqu'à la dernière version publiée",
    "desinstaller": "retirer les services ; les données restent, sauf demande",
}


#: Les mêmes commandes en anglais. Les deux marchent partout ; l'aide met en premier celle de la langue de la machine.
EN_ANGLAIS = {"verifier": "check", "installer": "install", "reparer": "repair", "modeles": "models", "mettre-a-jour": "update",
              "desinstaller": "uninstall"}


def _parseur() -> argparse.ArgumentParser:
    fr = langue() == "fr"

    def noms(*deux: str) -> tuple[str, ...]:
        return deux if fr else deux[::-1]

    p = argparse.ArgumentParser(prog="python -m installer", description=tr("Installe et entretient Hermes OS."))
    sous = p.add_subparsers(dest="commande", required=True, metavar=tr("commande"))
    ps = {}
    for nom, aide in COMMANDES.items():
        premier, second = noms(nom, EN_ANGLAIS[nom])
        ps[nom] = sous.add_parser(premier, aliases=[second], help=tr(aide), description=tr(aide))
        ps[nom].set_defaults(action=nom)
    for nom in ("installer", "reparer", "modeles", "mettre-a-jour", "desinstaller"):
        ps[nom].add_argument(*noms("--a-blanc", "--dry-run"), dest="a_blanc", action="store_true", help=tr("montrer ce qui serait fait, ne rien faire"))
    for nom in ("installer", "reparer", "mettre-a-jour", "desinstaller"):
        ps[nom].add_argument(*noms("--oui", "--yes"), dest="oui", action="store_true",
                             help=tr("ne pas demander confirmation (jamais pour un modèle ni des données)"))
    for nom in ("installer", "reparer"):
        choix = ps[nom].add_mutually_exclusive_group()
        choix.add_argument(*noms("--demarrage", "--autostart"), dest="demarrage", action="store_true", default=None,
                           help=tr("lancer Hermes OS avec la session (défaut)"))
        choix.add_argument(*noms("--sans-demarrage", "--no-autostart"), dest="demarrage", action="store_false",
                           help=tr("ne pas le lancer avec la session"))
    ps["installer"].add_argument("--preset", default="", help=tr("préréglage de services (Linux, packaging/omarchy/presets.conf)"))
    ps["verifier"].add_argument("--json", action="store_true", help=tr("sortie pour un script"))
    ps["modeles"].add_argument(*noms("--telecharger", "--download"), dest="telecharger", action="store_true",
                               help=tr("proposer chaque fichier manquant, un par un"))
    ps["desinstaller"].add_argument(*noms("--supprimer-donnees", "--delete-data"), dest="supprimer_donnees", action="store_true",
                                    help=tr("supprimer aussi les données et les modèles, après confirmation"))
    return p


def _titre(ex: Execution, texte: str) -> None:
    ex.dire(f"\n→ {tr(texte)}")


def _verifier(ex: Execution, args: argparse.Namespace) -> int:
    points, _ = verifications.tout(ex, _binaire_regle(ex))
    if getattr(args, "json", False):
        ex.dire(verifications.en_json(points))
    else:
        verifications.afficher(ex, points)
    return 1 if any(p.etat == verifications.MANQUE for p in points) else 0


def _binaire_regle(ex: Execution) -> str:
    return etapes.cles_presentes(ex.racine / ".env").get("LLAMACPP_BINARY", "")


def _installer(ex: Execution, args: argparse.Namespace, *, refaire: bool = False) -> int:
    _titre(ex, "la machine")
    points, materiel = verifications.tout(ex, _binaire_regle(ex))
    verifications.afficher(ex, points)
    manques = [p.nom for p in points if p.etat == verifications.MANQUE]
    if manques:
        # Ce programme ne lance rien avec `sudo` : `install.sh` le fait avant lui, en montrant la liste et en demandant l'accord.
        raise EtapeEchouee(f"à installer d'abord : {', '.join(manques)}. Puis relancer la même commande." if ex.windows else
                           f"à installer d'abord : {', '.join(manques)}. « ./install.sh » s'en charge.")
    if not refaire and not ex.a_blanc and ex.interactif():
        # Le zip s'ouvre dans « Téléchargements », que l'on vide un jour : tout Hermes OS y vit (Ubuntu neuf, 2027-01-01).
        ex.dire(f"Il restera dans ce dossier, ne l'efface pas et ne le déplace pas ensuite : {RACINE}")
    if not refaire and not ex.a_blanc and not ex.demander("Installer Hermes OS ici ?", defaut=True):
        if not ex.interactif() and not ex.oui:
            raise EtapeEchouee("pas de terminal pour répondre : ajouter --oui")
        ex.dire("Rien n'a été fait.")
        return 0

    _titre(ex, "environnement Python")
    etapes.environnement_python(ex, refaire=refaire)
    _titre(ex, "cockpit")
    etapes.frontend(ex, refaire=refaire)
    if not refaire:
        etapes.accueil_a_montrer(ex)  # avant les services : ils créent la base
    _titre(ex, "services et lanceurs")
    etapes.integration(ex, preset=getattr(args, "preset", ""), demarrage=args.demarrage)
    if not refaire:
        # Après l'intégration : `install.sh` crée le fichier des lanceurs, que cette étape complète.
        _titre(ex, "réglages")
        etapes.configuration(ex, moteurs.choisir(materiel, _binaire_regle(ex))[0])
        _titre(ex, "modèles")
        # Plus de liste ni de question ici : la page d'accueil choisit pour ce PC, en clair. La liste reste par `python -m installer modeles`.
        ex.dire("Ils se choisissent dans Hermes OS, sur sa page d'accueil : il propose ceux qui vont à ce PC.")
    if not refaire and args.demarrage is not False:
        etapes.demarrer_les_services(ex)
    _titre(ex, "diagnostic")
    reste = etapes.diagnostic(ex, bref=not refaire)
    agent = next((p for p in points if p.nom == "Hermes Agent" and p.etat != verifications.OK), None)
    ex.dire()
    if ex.a_blanc:
        ex.dire("À blanc : rien n'a été changé.")
    elif agent:
        ex.dire("Installé. Hermes OS est dans le menu des applications : sa page d'accueil propose la suite, Hermes Agent compris." if not ex.windows else
                "Installé. Ouvre Hermes OS : sa page d'accueil propose la suite, Hermes Agent compris.")
    elif reste:
        ex.dire("Installé. Le diagnostic ci-dessus dit ce qui manque encore, avec quoi faire.")
    else:
        ex.dire("Prêt. Hermes OS est dans le menu des applications." if not ex.windows else "Prêt : http://127.0.0.1:3000 à la prochaine session.")
    return 0


def _reparer(ex: Execution, args: argparse.Namespace) -> int:
    return _installer(ex, args, refaire=True)


def _modeles(ex: Execution, args: argparse.Namespace) -> int:
    if not ex.python.exists():
        raise EtapeEchouee("Hermes OS n'est pas installé ici : python -m installer installer")
    return ex.lancer([ex.python, "-m", "installer.modeles", *(["--telecharger"] if args.telecharger else [])])


def _mettre_a_jour(ex: Execution, args: argparse.Namespace) -> int:
    if (ex.racine / "paquet.json").exists():
        raise EtapeEchouee("installé par le .exe : ouvrir Hermes OS, Système, Mises à jour")
    if not (ex.racine / ".git").exists():
        raise EtapeEchouee("cette copie n'est pas un dépôt git : télécharger la nouvelle version, puis python -m installer reparer")
    _titre(ex, "ce qui changerait")
    # `maj_git.py` sait avancer, valider et revenir en arrière : il est à blanc par défaut.
    ex.lancer([ex.python, "scripts/maj_git.py"], echec="mise à jour impossible en l'état, raison ci-dessus")
    ref = etapes.version_a_installer(ex)
    if not ref:
        return 0
    if ex.a_blanc or not ex.demander("Appliquer cette mise à jour ?"):
        ex.dire("Rien n'a été changé.")
        return 0
    _titre(ex, "mise à jour")
    if etapes.backend_par_systemd(ex):
        # Celui-ci juge le backend redémarré ; `maj_git` importerait `backend.main` à côté du backend vivant, ce qui
        # marque ses campagnes interrompues (incident du 2026-10-15). Il synchronise les dépendances et relance le
        # cockpit, qui se reconstruit seul : refaire `npm ci` ici effacerait node_modules sous un cockpit en marche.
        ex.lancer([ex.python, "-m", "backend.maj.travailleur_hermes_os", "--ref", ref],
                  echec="mise à jour annulée, l'ancienne version est remise en place")
    else:
        if ex.windows:
            from .windows import arreter

            arreter(ex)
        ex.lancer([ex.python, "scripts/maj_git.py", "--ref", ref, "--appliquer"], echec="mise à jour annulée, l'ancienne version est remise en place")
        etapes.frontend(ex)
    _titre(ex, "services et lanceurs")
    etapes.integration(ex)
    if ex.windows:
        from .windows import demarrer

        demarrer(ex)
    _titre(ex, "diagnostic")
    etapes.diagnostic(ex)
    return 0


def _desinstaller(ex: Execution, args: argparse.Namespace) -> int:
    donnees = etapes.dossier_donnees()
    if args.supprimer_donnees:
        etapes.verifier_suppression(donnees, ex.racine)
    if not ex.a_blanc and not ex.demander("Retirer les services et lanceurs de Hermes OS ?"):
        ex.dire("Rien n'a été fait.")
        return 0
    _titre(ex, "services et lanceurs")
    if ex.windows:
        from .windows import retirer

        retirer(ex)
    else:
        ex.lancer(["bash", ex.racine / "packaging" / "omarchy" / "uninstall.sh"], echec="désinstallation incomplète")
    if not args.supprimer_donnees:
        ex.dire(f"\nVos données et vos modèles sont conservés dans {donnees}. Pour les supprimer aussi : --supprimer-donnees")
        return 0
    chemins = etapes.a_supprimer(ex, donnees)
    _titre(ex, "suppression définitive")
    for c in chemins:
        ex.dire(f"  {c}")
    # Un mot à écrire, pas une touche : `--oui` ne le remplace pas, et il n'y a pas de retour.
    if not ex.a_blanc and (not ex.interactif() or ex.lire_reponse(tr("Écrire « supprimer » pour confirmer : ")).strip() not in ("supprimer", "delete")):
        ex.dire("Données conservées.")
        return 0
    etapes.supprimer(ex, chemins)
    return 0


_ACTIONS: dict[str, Callable[[Execution, argparse.Namespace], int]] = {
    "verifier": _verifier, "installer": _installer, "reparer": _reparer, "modeles": _modeles,
    "mettre-a-jour": _mettre_a_jour, "desinstaller": _desinstaller,
}


def main(argv: Optional[list[str]] = None, *, ex: Optional[Execution] = None) -> int:
    for flux in (sys.stdout, sys.stderr):
        # La console Windows parle encore cp1252 : « → » y lèverait UnicodeEncodeError au milieu d'une installation.
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(encoding="utf-8", errors="replace")
    args = _parseur().parse_args(argv)
    ex = ex or Execution()
    ex.a_blanc, ex.oui = getattr(args, "a_blanc", False), getattr(args, "oui", False)
    try:
        return _ACTIONS[args.action](ex, args)
    except EtapeEchouee as erreur:
        print(tr(f"\nArrêté : {erreur}"), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(tr("\nInterrompu. Relancer la même commande reprend où elle en était."), file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
