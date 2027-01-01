#!/usr/bin/env python
"""Garde-fou fail-closed pour les appels d'outils Hermes Agent.

Ce hook n'est jamais présenté comme une sandbox. Dans le profil ACP Hermes OS,
il sert de seconde frontière obligatoire : `terminal`, `process` et
`execute_code` sont bloqués avant leur handler, car l'ACP upstream peut
ignorer `agent.disabled_toolsets`. Le reste du temps, le hook conserve son
rôle de garde de chemins et de documents protégés.
"""
from __future__ import annotations

import io
import json
import ntpath
import os
import re
import sys

VARIABLE = "HERMES_OS_WORKSPACE"
# Dossier managé, pas un fichier `HERMES_CONFIG` : l'agent installé ne lit
# jamais `HERMES_CONFIG` pour choisir sa configuration
# (`hermes_cli.config.get_config_path()` vaut inconditionnellement
# `$HERMES_HOME/config.yaml`) — seul `HERMES_MANAGED_DIR` est fusionné par
# la surcouche managée. Voir `backend/ral/adapters/lanceur_agent.py`.
ACP_CONFIG_DIR_NAME = "hermes-agent-managed"
OUTILS_SURVEILLES = {"terminal", "execute_code", "run_command", "bash", "shell", "process"}
OUTILS_ECRIVANT = {
    "write_file", "patch", "edit_file", "create_file", "str_replace", "apply_patch",
}
#: Les arguments d'un outil d'écriture qui portent le **texte** écrit, pas
#: une destination. Un `patch` garde son corps examiné : il nomme ses
#: fichiers à l'intérieur.
CONTENU_ECRIT = {"content", "new_string", "old_string", "text", "new_text", "old_text"}
# `process_manage` est le vrai tool_name pour le controle de processus de
# fond (`process` n'existe pas comme tel dans l'agent installe) ; garde
# les deux pour ne pas dependre d'une seule graphie.
ACP_EXECUTION = {"terminal", "process", "process_manage", "execute_code"}

_ABSOLUS = re.compile(
    r"(?:[A-Za-z]:[\\/][^\s\"'|;&>]*)"
    r"|(?:\\\\[^\s\"'|;&>]+)"
    r"|(?:/(?:cygdrive/|mnt/)?[A-Za-z]/[^\s\"'|;&>]*)"
)
_CHANGEMENTS_REPERTOIRE = re.compile(
    r"(?:^|[;&|]\s*)(?:cd|pushd|Set-Location|sl)\s+([^;&|]+)", re.IGNORECASE,
)
_ECRITURES = re.compile(
    r"(?:>>?|\btee\b|\bsed\s+-i\b|\bmv\b|\bcp\b|\bSet-Content\b|\bOut-File\b|\bAdd-Content\b)",
    re.IGNORECASE,
)


def _en_windows(chemin: str) -> str:
    """Normalise une graphie de chemin Windows/Git Bash avant comparaison."""
    chemin = chemin.replace("\\ ", " ")
    m = re.match(r"^/(?:(?:cygdrive|mnt)/)?([A-Za-z])(/.*)?$", chemin)
    if not m:
        return chemin
    return f"{m.group(1).upper()}:{(m.group(2) or '').replace('/', os.sep)}"


def _dedans(chemin: str, racine: str) -> bool:
    try:
        vise = ntpath.normcase(ntpath.abspath(_en_windows(chemin)))
        base = ntpath.normcase(ntpath.abspath(_en_windows(racine)))
    except (OSError, ValueError):
        return False
    return vise == base or vise.startswith(base + ntpath.sep)


def _formes_workspace(racine: str) -> set[str]:
    """Les graphies Windows/Git Bash équivalentes du workspace confié."""
    formes = {
        racine,
        racine.replace("\\", "/"),
        racine.replace("/", "\\"),
    }
    if len(racine) > 2 and racine[1] == ":":
        reste = racine[2:].replace("\\", "/")
        formes.add(f"{racine[0].upper()}:{reste}")
        formes.add(f"{racine[0].lower()}:{reste}")
        formes.add(f"/{racine[0].lower()}{reste}")
    for base in list(formes):
        if " " not in base:
            continue
        formes.add(base.replace(" ", "\\"))
        formes.add(base.replace(" ", "/"))
        formes.add(base.replace(" ", "\\ "))
    return formes


def _sans_le_workspace(texte: str, racine: str) -> str:
    reste = texte or ""
    if not racine:
        return reste
    for base in sorted(_formes_workspace(racine), key=len, reverse=True):
        reste = re.compile(re.escape(base), re.IGNORECASE).sub(" ", reste)
    return reste


def chemins_suspects(texte: str, racine: str) -> list[str]:
    epure = _sans_le_workspace(texte, racine)
    return [c for c in _ABSOLUS.findall(epure) if not _dedans(c, racine)]


def _arguments(charge: dict):
    for cle in ("tool_input", "args"):
        valeur = charge.get(cle)
        if isinstance(valeur, dict):
            return valeur
    return None


def _repertoires_dans_arguments(args: dict) -> list[str]:
    resultats: list[str] = []
    for cle in ("cwd", "working_directory", "workdir", "directory"):
        valeur = args.get(cle)
        if isinstance(valeur, str) and valeur.strip():
            resultats.append(valeur.strip())
    return resultats


def _changements_repertoire(texte: str) -> list[str]:
    return [m.group(1).strip().strip("'\"") for m in _CHANGEMENTS_REPERTOIRE.finditer(texte or "") if m.group(1).strip()]


def _cwd_hors_workspace(args: dict, racine: str) -> str:
    for valeur in _repertoires_dans_arguments(args):
        if os.path.isabs(valeur) or ntpath.isabs(_en_windows(valeur)):
            if not _dedans(valeur, racine):
                return valeur
        else:
            try:
                candidat = ntpath.normpath(ntpath.join(racine, valeur))
            except (OSError, ValueError):
                return valeur
            if not _dedans(candidat, racine):
                return valeur
    return ""


def _cwd_dans_commande(texte: str, racine: str) -> str:
    for cible in _changements_repertoire(texte):
        if os.path.isabs(cible) or ntpath.isabs(_en_windows(cible)):
            if not _dedans(cible, racine):
                return cible
        else:
            try:
                candidat = ntpath.normpath(ntpath.join(racine, cible))
            except (OSError, ValueError):
                return cible
            if not _dedans(candidat, racine):
                return cible
    return ""


def _documents_d_entree(racine: str) -> list[str]:
    try:
        lignes = io.open(os.path.join(racine, ".hermes", "proteges.txt"), encoding="utf-8").read().splitlines()
    except OSError:
        return []
    return [ligne.strip() for ligne in lignes if ligne.strip() and not ligne.strip().startswith("#")]


def ecrase_un_document_d_entree(texte: str, racine: str) -> str:
    if not _ECRITURES.search(texte):
        return ""
    jetons = texte.replace("'", " ").replace('"', " ").split()
    if not jetons:
        return ""
    cible = ntpath.basename(jetons[-1].replace("/", os.sep))
    for document in _documents_d_entree(racine):
        if cible and cible == ntpath.basename(document.replace("/", os.sep)):
            return document
    return ""


def _perimetre(racine: str) -> dict[str, str]:
    """Fichiers d'autres tâches de la mission, posés pour la durée d'un tour
    par `RealTaskExecutor._poser_perimetre` : chemin relatif → titre."""
    try:
        lignes = io.open(os.path.join(racine, ".hermes", "perimetre.txt"), encoding="utf-8").read().splitlines()
    except OSError:
        return {}
    autres: dict[str, str] = {}
    for ligne in lignes:
        if not ligne.strip() or ligne.startswith("#"):
            continue
        chemin, _, titre = ligne.partition("\t")
        autres[os.path.normpath(chemin.strip())] = titre.strip()
    return autres


def reecrit_le_fichier_d_une_autre_tache(outil: str, args: dict, racine: str) -> str:
    """Le message de refus si `write_file` réécrit en entier un fichier
    existant qu'une autre tâche de la mission a déclaré, sinon ``""``.

    Mission Pong du 2026-10-08 : la tâche PongGame a réécrit de mémoire
    `MainActivity.kt` et `PongView.kt`, rendus à leur version d'origine,
    alors que le manifeste les attribuait à d'autres tâches. Seule la
    réécriture complète d'un fichier existant est refusée : créer un
    fichier absent, ou le modifier de façon ciblée (`patch`), reste permis
    — refuser davantage fabriquerait de faux échecs (HOS-122)."""
    if outil != "write_file" or not racine:
        return ""
    autres = _perimetre(racine)
    if not autres:
        return ""
    for cle in _CLES_CHEMIN:
        valeur = args.get(cle)
        if not isinstance(valeur, str) or not valeur.strip():
            continue
        chemin = valeur.strip()
        absolu = chemin if os.path.isabs(chemin) else os.path.join(racine, chemin)
        try:
            relatif = os.path.normpath(os.path.relpath(absolu, racine))
        except ValueError:
            continue
        if relatif in autres and os.path.isfile(absolu):
            return (
                f"Refusé par Hermes OS : {relatif} appartient à la tâche « {autres[relatif]} » "
                "de cette mission, et le réécrire en entier effacerait son travail. "
                "Si une correction y est indispensable, relis-le puis fais une "
                "modification ciblée (patch) ; sinon, signale-le dans ta réponse."
            )
    return ""


def _terminal_isole(outil: str) -> bool:
    """Même règle que `acp_tool_guard` : `config/hooks/terminal_isole.py`."""
    try:
        from config.hooks.terminal_isole import OUTILS_ROUVERTS, ecart_de_l_environnement
    except ImportError:  # pragma: no cover - dépôt tronqué : fermé
        return False
    return outil in OUTILS_ROUVERTS and ecart_de_l_environnement(os.environ) == ""


def _est_profil_acp() -> bool:
    # `profil-acp-<empreinte>` depuis le 2026-10-28 (`lanceur_agent.profil_avec_pythonpath`). Le nom d'origine seul était
    # reconnu : la traduction de `/workspace` ci-dessous ne s'appliquait plus à aucune session réelle, et une écriture
    # par le chemin de la machine se perdait en « Edit approval denied » au lieu du bon chemin (relevé le 2026-12-24).
    nom = os.path.basename(os.environ.get("HERMES_MANAGED_DIR", "").rstrip("/")).casefold()
    return nom == ACP_CONFIG_DIR_NAME.casefold() or nom.startswith("profil-acp-")


def _chemin_du_conteneur_sur_la_machine(args: dict, racine: str) -> dict | None:
    """Au terminal local, `/workspace/…` n'existe pas : le dire avec le vrai chemin. Onze écritures d'une même session
    y ont été refusées le 2026-12-21, sans un mot que l'agent puisse suivre."""
    try:
        from config.hooks.terminal_isole import MODE_LOCAL_AEGIS, MONTAGE, mode_du_terminal, vers_hote
    except ImportError:  # pragma: no cover - dépôt tronqué
        return None
    if mode_du_terminal(os.environ) != MODE_LOCAL_AEGIS or os.path.isdir(MONTAGE):
        return None
    for cle in _CLES_CHEMIN:
        ecrit = args.get(cle)
        voulu = vers_hote(ecrit, racine) if isinstance(ecrit, str) else ecrit
        if voulu != ecrit:
            return {"action": "block", "message": (
                f"Tu travailles directement sur la machine : {MONTAGE} n'y existe pas. Recommence avec {voulu}.")}
    return None


# §9.3 Lot C, item 15. Le `read_file` natif de l'agent n'était gardé par
# aucun hook : sa propre liste (`agent/file_safety.py`) ne refuse que `.env`
# et ses magasins d'identifiants. Mesuré le 2026-09-30 avec son
# interpréteur : `~/.ssh/id_ed25519`, `~/.netrc`, `~/.pgpass`, un `.pem`,
# `~/.aws/credentials`, `~/.kube/config` et le jeton d'API de Hermes OS
# étaient lisibles. Refus, pas demande : ce hook n'a aucun canal vers
# l'opérateur, et une lecture de clé n'est jamais le travail d'une mission.
OUTILS_FICHIER = {"read_file", "search_files"} | OUTILS_ECRIVANT
_CLES_CHEMIN = ("path", "file_path", "filepath", "target", "directory")


def fichier_sensible(outil: str, args: dict, racine: str) -> str:
    """Le chemin sensible visé par un outil fichier, ou ``""``."""
    try:
        from config.hooks.fichiers_sensibles import motif_sensible
    except ImportError:  # pragma: no cover - dépôt tronqué
        return ""
    for cle in _CLES_CHEMIN:
        valeur = args.get(cle)
        if not isinstance(valeur, str) or not valeur.strip():
            continue
        chemin = os.path.expanduser(valeur.strip())
        if not os.path.isabs(chemin) and racine:
            chemin = os.path.join(racine, chemin)
        # Une recherche vise un dossier : `~/.ssh` doit compter comme ce
        # qu'il contient.
        sonde = os.path.join(chemin, "x") if outil == "search_files" else chemin
        if motif_sensible(sonde) or motif_sensible(chemin):
            return valeur
    return ""


def _fichiers_dans_le_conteneur() -> bool:
    """Sous terminal isolé, les outils de fichiers de l'agent passent par le
    même conteneur que son terminal (`tools/file_tools.py`, `_get_file_ops`)."""
    try:
        from config.hooks.terminal_isole import ecart_de_l_environnement
    except ImportError:  # pragma: no cover - dépôt tronqué
        return False
    return _est_profil_acp() and ecart_de_l_environnement(os.environ) == ""


def _depuis_le_conteneur(charge: dict, racine: str) -> tuple[dict, tuple[str, str] | None]:
    """La charge aux chemins traduits vers l'hôte, et le chemin hôte visé
    directement s'il y en a un (perdu dans le conteneur, voir
    `terminal_isole.vers_hote`)."""
    from config.hooks.terminal_isole import chemin_hote_perdu, vers_hote

    args = _arguments(charge)
    if not isinstance(args, dict):
        return charge, None
    traduits = dict(args)
    for cle in _CLES_CHEMIN:
        valeur = args.get(cle)
        if isinstance(valeur, str) and valeur.strip():
            perdu = chemin_hote_perdu(valeur, racine)
            if perdu:
                return charge, (valeur, perdu)
            traduits[cle] = vers_hote(valeur, racine)
    cle_args = "tool_input" if isinstance(charge.get("tool_input"), dict) else "args"
    return {**charge, cle_args: traduits}, None


#: Posée par Hermes OS sur le processus agent d'un rôle de la Factory : la liste,
#: séparée par des virgules, des outils que ce rôle n'a pas à employer. Lue ici,
#: dans l'environnement du processus que l'outil emploiera.
VARIABLE_OUTILS_REFUSES = "HERMES_OS_OUTILS_REFUSES"
_SANS_INTERLOCUTEUR = {"clarify", "send_message"}


#: Ce qu'un terminal en lecture seule peut toucher : le temporaire du conteneur.
_SORTIES_PERMISES = ("/tmp/", "/dev/", "/var/tmp/")
_VERBES_D_ECRITURE = {"tee", "touch", "mkdir", "cp", "mv", "rm", "rmdir", "ln", "install", "truncate",
                      "dd", "chmod", "chown", "patch", "unlink", "rsync"}
_REDIRECTION = re.compile(r"(?<![0-9&<>=-])>>?(?![=&])\s*(\S+)")
#: Le corps d'un here-document : du texte donné au programme, pas du shell.
_CORPS_HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?\n\s*\3[ \t]*(?=\n|$)", re.S)
_CHAINE = re.compile(r"'[^'\n]*'|\"(?:[^\"\\\n]|\\.)*\"")


def _hors_programmes(commande: str) -> str:
    """`commande` sans ce que le shell ne lit pas comme une redirection : corps des here-documents, et `<`/`>` entre
    guillemets. m5 du 2026-11-07 : `python3 - <<EOF ... ratio >= 4.5 ...` et `node -e "... => ..."` étaient pris pour
    des écritures ; privé de ses calculs de contraste, le relecteur les refaisait de tête, 4 min par tour."""
    sans_corps = _CORPS_HEREDOC.sub(lambda m: m.group(1), commande)
    return _CHAINE.sub(lambda m: m.group(0).replace(">", " ").replace("<", " "), sans_corps)
_ECRITURE_EN_LIGNE = re.compile(
    r"open\([^)]*['\"][wax]\+?['\"]|write_text|write_bytes|\.write\(|writeFile|appendFile|shutil\.(copy|move|rmtree)"
    r"|os\.(remove|rename|makedirs|unlink|mkdir)|sed\s+(-[a-z]*i|--in-place)|perl\s+(-[a-z]*i)")


def ecriture_par_le_terminal(commande: str) -> str:
    """Le fragment de `commande` qui écrit hors du temporaire, ou `""`.

    Une heuristique, jamais une frontière : un rôle en lecture seule qui se voit
    refuser `write_file` s'en va écrire au terminal (`cat > index.html <<EOF`) —
    constaté au septième essai du site, 2026-10-21, lfm2.5-24b en planification.
    La garde d'après coup (`ecriture_interdite`) reste le filet ; ceci évite
    d'y arriver en disant à l'agent quoi faire à la place."""
    texte = commande or ""
    for cible in _REDIRECTION.findall(_hors_programmes(texte)):
        cible = cible.strip("'\"")
        if not cible.startswith(_SORTIES_PERMISES):
            return f"> {cible}"
    for segment in re.split(r"[;&|\n]+", texte):
        mots = segment.split()
        while mots and ("=" in mots[0] or mots[0] in ("sudo", "env", "time", "nohup")):
            mots = mots[1:]
        if not mots:
            continue
        verbe = mots[0].rsplit("/", 1)[-1]
        if verbe in _VERBES_D_ECRITURE:
            cibles = [m.strip("'\"") for m in mots[1:] if not m.startswith("-")]
            if verbe in ("cp", "ln", "install", "rsync"):
                cibles = cibles[-1:]   # seule la destination est écrite ; la source est lue
            if not cibles or not all(c.startswith(_SORTIES_PERMISES) for c in cibles):
                return segment.strip()[:80]
    m = _ECRITURE_EN_LIGNE.search(texte)
    if m and not any(t in texte for t in _SORTIES_PERMISES):
        return m.group(0)[:80]
    return ""


def refus_du_role(outil: str, args: dict | None = None) -> dict | None:
    """Un rôle exécute son rôle : il n'écrit pas s'il est en lecture seule, ne
    pose pas de question que personne ne lira, ne délègue pas son travail.
    Test du site, 2026-10-21 : lfm2.5-24b, en spécification puis en planification,
    a écrit `index.html` avec `write_file` au lieu de répondre ; la garde
    d'après coup bloquait tout le travail. Refuser à l'appel rend la main à
    l'agent, qui peut se reprendre — et la demande de l'opérateur n'a pas à
    le dire."""
    refuses = {x for x in os.environ.get(VARIABLE_OUTILS_REFUSES, "").split(",") if x}
    if outil in ("terminal", "execute_code") and "write_file" in refuses and isinstance(args, dict):
        ecrit = ecriture_par_le_terminal(str(args.get("command") or args.get("code") or ""))
        if ecrit:
            return {"action": "block", "message": (
                f"Refusé par Hermes OS : ton rôle est en lecture seule dans cette étape ({ecrit}). "
                "Le terminal sert à lire et à vérifier, pas à créer ni modifier des fichiers : "
                "rends ta réponse — plan, spécification ou verdict — directement en texte.")}
        return None
    if outil not in refuses:
        return None
    if outil in OUTILS_ECRIVANT or outil.startswith("mcp__") or outil == "skill_manage":
        message = ("ton rôle est en lecture seule dans cette étape. Ne crée ni ne modifie aucun "
                   "fichier ; lis ce dont tu as besoin et rends ta réponse — plan, spécification "
                   "ou verdict — directement en texte.")
    elif outil in _SANS_INTERLOCUTEUR:
        message = ("personne ne répondra dans cette étape. Ne pose pas de question : note ce qui "
                   "manque dans tes hypothèses et rends ton livrable.")
    else:
        message = "exécute ton rôle toi-même, sans déléguer à un autre agent."
    return {"action": "block", "message": f"Refusé par Hermes OS : {message}"}


def verdict(charge: dict, racine: str) -> dict | None:
    outil = str(charge.get("tool_name") or "")
    refus_de_role = refus_du_role(outil, _arguments(charge))
    if refus_de_role:
        return refus_de_role
    if outil in OUTILS_FICHIER and racine and _fichiers_dans_le_conteneur():
        charge, perdu = _depuis_le_conteneur(charge, racine)
        if perdu:
            ecrit, voulu = perdu
            return {
                "action": "block",
                "message": (
                    f"Refusé par Hermes OS : tes outils de fichiers travaillent dans "
                    f"un conteneur où le workspace est monté sur /workspace ; {ecrit} "
                    f"n'y existe pas et ce que tu y écrirais serait perdu. "
                    f"Utilise {voulu} (ou un chemin relatif)."
                ),
            }
    if outil in OUTILS_FICHIER:
        args_fichier = _arguments(charge)
        if isinstance(args_fichier, dict):
            perdu_ici = _chemin_du_conteneur_sur_la_machine(args_fichier, racine) if racine else None
            if perdu_ici:
                return perdu_ici
            vise = fichier_sensible(outil, args_fichier, racine)
            if vise:
                return {
                    "action": "block",
                    "message": (
                        f"Refusé par Hermes OS : {vise} porte un secret (clé, "
                        "certificat, identifiants). Une mission n'en a pas besoin ; "
                        "demande à l'opérateur si c'est vraiment nécessaire."
                    ),
                }
    if outil == "write_file":
        args_ecriture = _arguments(charge)
        if isinstance(args_ecriture, dict):
            refus = reecrit_le_fichier_d_une_autre_tache(outil, args_ecriture, racine)
            if refus:
                return {"action": "block", "message": refus}
            # Après les refus de périmètre : un fichier qui ne devait pas être écrit n'a pas à être corrigé d'abord.
            try:
                from config.hooks import syntaxe_a_l_ecriture

                faute = syntaxe_a_l_ecriture.refus(args_ecriture)
            except Exception:  # noqa: BLE001 - un contrôle de confort ne ferme jamais l'écriture (le crochet est fail_closed)
                faute = ""
            if faute:
                return {"action": "block", "message": faute}
    if _est_profil_acp() and outil in ACP_EXECUTION and _terminal_isole(outil):
        # Dans le conteneur, le workspace est `/workspace` et rien d'autre
        # n'existe : les contrôles de chemin hôte ci-dessous refuseraient
        # tout. Reste un garde-fou utile — le document qui définit le
        # travail, monté en écriture, ne s'écrase pas plus par le terminal.
        args = _arguments(charge) or {}
        for valeur in args.values():
            if isinstance(valeur, str):
                document = ecrase_un_document_d_entree(valeur, racine) if racine else ""
                if document:
                    return {"action": "block", "message": f"Refusé par Hermes OS : {document} définit le travail à faire. Lis-le ; écris tes livrables ailleurs."}
        return None
    if _est_profil_acp() and outil in ACP_EXECUTION:
        return {
            "action": "block",
            "message": (
                "Refusé par Hermes OS : l'exécution locale Hermes Agent est "
                "désactivée dans le profil ACP. Utilise une capacité Hermes OS "
                "gouvernée ou un backend d'exécution réellement isolé."
            ),
        }
    if not racine or (outil not in OUTILS_SURVEILLES and outil not in OUTILS_ECRIVANT):
        return None

    args = _arguments(charge)
    if not isinstance(args, dict):
        return None
    cwd_out = _cwd_hors_workspace(args, racine)
    if cwd_out:
        return {"action": "block", "message": f"Refusé par Hermes OS : le répertoire de travail demandé ({cwd_out}) est hors du workspace confié ({racine})."}

    if outil in OUTILS_ECRIVANT:
        for valeur in args.values():
            if not isinstance(valeur, str):
                continue
            vise = ntpath.basename(_en_windows(valeur).replace("/", os.sep))
            for document in _documents_d_entree(racine):
                if vise and vise == ntpath.basename(document.replace("/", os.sep)):
                    return {"action": "block", "message": f"Refusé par Hermes OS : {document} définit le travail à faire. Lis-le ; écris tes livrables ailleurs."}

    suspects: list[str] = []
    for cle, valeur in args.items():
        if not isinstance(valeur, str):
            continue
        if outil in OUTILS_ECRIVANT and cle in CONTENU_ECRIT:
            # Ce qui sera écrit n'est pas un chemin visé. Run 7 du
            # 2026-10-07 : « ouvrir via file:// » dans un document Markdown
            # a été lu comme le lecteur `e://`, et l'écriture refusée.
            continue
        suspects.extend(chemins_suspects(valeur, racine))
        ecrase = ecrase_un_document_d_entree(valeur, racine)
        if ecrase:
            return {"action": "block", "message": f"Refusé par Hermes OS : {ecrase} définit le travail à faire. Lis-le ; écris tes livrables ailleurs."}
        if outil in OUTILS_SURVEILLES:
            changement = _cwd_dans_commande(valeur, racine)
            if changement:
                return {"action": "block", "message": f"Refusé par Hermes OS : cette commande change le répertoire vers {changement}, hors du workspace confié ({racine})."}

    if not suspects:
        return None
    return {"action": "block", "message": f"Refusé par Hermes OS : cette commande vise {', '.join(sorted(set(suspects))[:3])}, hors du workspace confié ({racine}). Travaille dans le workspace avec des chemins relatifs."}


JOURNAL = "garde_workspace.log"


def _noter(ligne: str) -> None:
    try:
        from datetime import datetime, timezone
        base = os.environ.get("HERMES_DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
        horodatage = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
        with io.open(os.path.join(base, JOURNAL), "a", encoding="utf-8") as sortie:
            sortie.write(f"{horodatage} {ligne}" + chr(10))
    except Exception:
        pass


def main() -> int:
    try:
        charge = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, OSError):
        return 0
    charge = charge if isinstance(charge, dict) else {}
    racine = os.environ.get(VARIABLE, "")
    reponse = verdict(charge, racine)
    if reponse is not None:
        _noter(json.dumps(reponse, ensure_ascii=False))
        print(json.dumps(reponse, ensure_ascii=False))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())