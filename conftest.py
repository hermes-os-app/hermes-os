"""Un test de la boucle courte ne parle a aucun service reel (HOS-112).

`ARCHITECTURE.md` l'affirme depuis le debut — « *Tests without network: every
module is testable with in-memory stubs. No real backend required* » —
mais rien ne le verifiait, et plusieurs tests s'en etaient affranchis sans
que personne le voie : ils n'echouaient pas, ils **pedaient**. Deux
executions de la suite se sont figees 92 et 15 minutes en attendant une
inference qui n'est jamais revenue.

Un principe que rien ne fait respecter finit par decrire le passe. Celui-ci
est desormais tenu par le code.

Ce qui reste autorise : les sockets de boucle locale vers des ports
ephemeres, dont asyncio a besoin pour son tuyau interne sous Windows. Les
tests hermetiques de ce depot passent par `httpx.ASGITransport` ou
`TestClient`, qui n'ouvrent aucune socket vers l'exterieur — la garde ne
leur coute donc rien.

Amende le 2026-12-23 (audit F10) : le marqueur `lent` n'exempte plus de rien.
Il exemptait de tout, et `pytest -m lent` a charge le vrai Gyro sur la carte
sans reservation, en poussant 7 Gio des autres programmes dans le zram. `lent`
dit maintenant une duree ; un vrai modele se demande par la fixture
`carte_tenue`, que seul `python -m backend.essais_lents` peut satisfaire.

## Pourquoi la garde est posee une seule fois, et non par test

Une premiere version utilisait un `monkeypatch` dans une fixture autouse,
donc retabli au demontage de chaque test. C'etait un trou : **un fil
fuite par un test survit a ce retablissement**. Un test de mission laisse
derriere lui un `ThreadPoolExecutor` qui continue d'executer des noeuds ;
libere de la garde, ce fil atteint Ollama et bloque un test tout autre,
des centaines de tests plus loin.

Le symptome etait deroutant : la pile videe au depassement montrait
`task_executor` et le pipeline de missions pendant que le test courant
etait `test_search_by_importance`, une recherche en memoire. Les deux ne
se recoupaient pas — parce que la pile n'etait pas celle du test courant,
mais celle du fil fuite.

La garde est donc installee une fois pour la session et n'est jamais
retiree ; seule la fixture `carte_tenue` l'entrouvre, vers les modeles.
"""
from __future__ import annotations


import os

# §9.3 Lot E, item 25 : le ticker des routines démarre avec l'application et
# lance le vrai Hermes Agent sur le vrai `~/.hermes`. Aucune application de
# test ne doit le faire.
os.environ["HERMES_ROUTINES_TICKER"] = "0"
# §9.3b : la porte mobile lie un vrai port (8020) au démarrage de
# l'application. Chaque TestClient la relancerait — et entrerait en
# collision avec le backend qui tourne sur la machine.
os.environ["HERMES_MOBILE_PORT"] = "0"
# La porte complète (8021) : le vrai backend la tient déjà, et chaque test qui démarre l'application tentait de la
# reprendre (377 erreurs « address already in use », 2026-10-30).
os.environ["HERMES_MOBILE_OS_PORT"] = "0"
# Le briefing part sur le téléphone de l'opérateur si ~/.config/hermes-os/
# telegram.json existe : un test qui prépare un briefing enverrait un vrai
# message. Un chemin qui n'existe pas désarme l'envoi.
os.environ["HERMES_TELEGRAM_CONFIG"] = "/nonexistent/hermes-os-tests/telegram.json"
# Knowledge (2026-10-16) : le service d'export écrit dans le vault Hermes
# OS de l'opérateur, `~/Documents/Hermes OS` par défaut. Aucune application
# de test ne doit y écrire, ni lancer sa boucle d'export, ni injecter de
# contexte compilé dans les prompts qu'elle assemble (les tests de
# `knowledge` le réactivent eux-mêmes).
import shutil as _shutil
import tempfile as _tempfile_knowledge


_jetables: list[str] = []


def _dossier_jetable(prefixe: str) -> str:
    """Un dossier temporaire effacé à la fin du processus. `/tmp` est en mémoire vive sur Omarchy : 491 passages de la
    suite y tenaient 852 Mio de bases de test le 2026-12-25."""
    dossier = _tempfile_knowledge.mkdtemp(prefix=prefixe)
    _jetables.append(dossier)
    return dossier


def pytest_unconfigure() -> None:
    """Ici et pas dans `atexit` : après une grosse part de la suite, la sortie de l'interpréteur n'y arrivait pas."""
    for dossier in _jetables:
        _shutil.rmtree(dossier, ignore_errors=True)


os.environ["HERMES_KNOWLEDGE_VAULT"] = _dossier_jetable("hermes_vault_")
os.environ["HERMES_KNOWLEDGE_EXPORT_S"] = "0"
os.environ["HERMES_KNOWLEDGE_CONTEXTE"] = "0"

# Coffre Obsidian de l'opérateur (2026-11-11) : `backend/factory/apprentissage.py` y trace chaque réparation, et la
# suite en joue des dizaines. La note « Factory — apprentissages » du vrai coffre a reçu 231 lignes de travaux de
# test (`f2.py`, `test_x`) entre le 31 octobre et le 11 novembre, une rafale à chaque passage de la suite.
os.environ["HERMES_OBSIDIAN_VAULT"] = _dossier_jetable("hermes_obsidian_")

import errno
import functools
import os
import socket
import subprocess
import tempfile
import ntpath

import pytest

#: Ollama et Alexandrie — les deux services que ce depot appelle pour de
#: vrai. Nommer les ports plutot que bloquer toute la boucle locale laisse
#: passer le tuyau interne d'asyncio, qui utilise lui aussi 127.0.0.1.
PORTS_SERVICE = {11434, 8200}

BOUCLE_LOCALE = {"127.0.0.1", "::1", "localhost", ""}

#: Les moteurs de la machine : llama-server (8090), Jarvis (8091, 8092), embedding, resume et Decide derriere leur
#: socket (8095, 8096, 8099 : s'y connecter suffit a charger le modele), Laya, second modele des bancs, ComfyUI.
PORTS_MODELE = {8090, 8091, 8092, 8095, 8096, 8097, 8098, 8099, 8188}

#: Vrai pendant qu'un test tient la carte (`carte_tenue`). Une liste plutot
#: qu'un booleen global pour rester lisible depuis les fermetures ci-dessous.
_carte = [False]


class AppelReseauInterdit(RuntimeError):
    """Ce test ouvre une vraie connexion : il n'est donc pas hermetique.

    Le doubler, ou lui faire demander `carte_tenue` s'il doit vraiment
    atteindre un modele. Ne pas retirer la garde — c'est elle qui a rendu
    visible un defaut reste invisible pendant des semaines.
    """


class ModeleHorsReservation(AppelReseauInterdit, ConnectionRefusedError):
    """Ce test allait charger un vrai modele sans tenir la carte.

    Aussi un refus de connexion : le code teste y voit un moteur eteint, donc la meme chose que sur une machine sans modele.
    """


def _verifier(adresse: object) -> None:
    if not isinstance(adresse, tuple) or len(adresse) < 2:
        return
    hote, port = adresse[0], adresse[1]
    if hote not in BOUCLE_LOCALE:
        raise AppelReseauInterdit(
            f"appel sortant vers {hote}:{port} depuis un test. Poser une doublure.")
    if _carte[0]:
        return
    if port in PORTS_SERVICE:
        raise AppelReseauInterdit(
            f"appel a un service reel ({hote}:{port}) depuis un test. "
            "Poser une doublure, ou demander la fixture `carte_tenue`."
        )
    if port in PORTS_MODELE:
        raise ModeleHorsReservation(
            f"appel au moteur du port {port} hors reservation. "
            "Poser une doublure, ou demander la fixture `carte_tenue`.")


_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex


def _connect_garde(self, adresse):
    _verifier(adresse)
    return _connect(self, adresse)


def _connect_ex_garde(self, adresse):
    try:
        _verifier(adresse)
    except ModeleHorsReservation:
        return errno.ECONNREFUSED
    return _connect_ex(self, adresse)


socket.socket.connect = _connect_garde
socket.socket.connect_ex = _connect_ex_garde


# ── Aucun modele hors reservation (audit F10, 2026-12-23) ──────────────
#
# La garde reseau ne voit pas un moteur que le test **lance** : le planificateur
# d'une mission de test interrogeait le vrai modele, donc demarrait son moteur.
# Le lancement passe toujours par `Popen`, `asyncio` compris : c'est donc la que
# la garde se pose, pour toute la session, comme celle du reseau.
#
# L'agent n'y est pas : il n'a pas de modele a lui, et `_aucun_agent_reel` garde ses lanceurs.
_MOTEURS = {"llama-server", "llama-cli", "llama-bench", "ollama", "hermes-os-comfyui", "hermes-os-embedding",
            "hermes-os-decide", "hermes-os-resume", "hermes-os-laya"}
#: Ce qui en lance un autre : le moteur est alors plus loin dans la ligne. Ailleurs, un nom de moteur n'est qu'un
#: argument (`pidof llama-server`).
_ENVELOPPES = {"bash", "sh", "env", "nice", "ionice", "timeout", "setsid", "taskset", "systemd-run", "bwrap"}
_DEMARRAGES = {"start", "restart", "try-restart", "reload-or-restart"}


def _charge_un_modele(commande: object) -> bool:
    mots = commande.split() if isinstance(commande, str) else [os.fsdecode(m) for m in commande]
    # Un script du dossier temporaire est la doublure d'un test (`strata-inkling.sh` fige), jamais un moteur.
    noms = [os.path.basename(m) for m in mots if not m.startswith(tempfile.gettempdir() + os.sep)]
    if not noms or {"--version", "--help"} & set(noms) or noms[:2] in (["bash", "-n"], ["sh", "-n"]):
        return False
    if "systemctl" in noms:
        return bool(_DEMARRAGES & set(noms)) and any(n.startswith("hermes") for n in noms)
    if noms[0] not in _ENVELOPPES and not noms[0].startswith("python"):
        noms = noms[:1]
    return any(n in _MOTEURS or (n.startswith(("strata-", "inkling-")) and n.endswith(".sh")) for n in noms)


_popen = subprocess.Popen.__init__


@functools.wraps(_popen)
def _popen_garde(self, args, *reste, **options):
    if not _carte[0] and _charge_un_modele([args] if isinstance(args, os.PathLike) else args):
        # Ce que `Popen.__del__` lit : sans lui, le refus finit sur un avertissement sans rapport.
        self._child_created = False
        raise ModeleHorsReservation(
            f"lancement d'un moteur hors reservation : {args!r}. Poser une doublure, ou demander la fixture `carte_tenue`.")
    return _popen(self, args, *reste, **options)


subprocess.Popen.__init__ = _popen_garde


@pytest.fixture(scope="class")
def carte_tenue():
    """La carte, reservee pour de vrai : le seul chemin d'un test vers un vrai modele.

    Le bail est propre a chaque processus : un test ne peut pas tenir celui du backend. C'est donc
    `python -m backend.essais_lents` qui interroge le backend, le Studio, les sessions et la memoire de la carte, puis
    pose la reservation commune ; sans elle, ou si la carte est prise, le test est saute et dit pourquoi. Dans le test,
    le vrai ordonnanceur admet l'inference sur la memoire mesuree.
    """
    import asyncio

    from backend import essais_lents
    from backend.core.config import get_settings
    from backend.runtime import execution_lease, llamacpp_server
    from backend.runtime.resources.gpu_monitor import GPUMonitor
    from backend.runtime.resources.resource_manager import ResourceManager

    raison = essais_lents.refus_pour_un_test()
    if raison:
        pytest.skip(raison)
    with socket.socket() as sonde:
        sonde.bind(("127.0.0.1", 0))
        port = sonde.getsockname()[1]
    with pytest.MonkeyPatch.context() as mp:
        # `LlamaServerManager` tue le processus qui tient son port : sur le port ordinaire, ce serait le Jarvis de la machine.
        mp.setenv("LLAMACPP_PORT", str(port))
        mp.setattr(llamacpp_server, "_manager", None)
        get_settings.cache_clear()
        execution_lease._configurer_ordonnanceur_reel(ResourceManager(gpu_monitor=GPUMonitor()))
        _carte[0] = True
        try:
            yield
        finally:
            # Un arret qui echoue ne doit pas laisser la garde ouverte pour les tests suivants.
            try:
                asyncio.run(llamacpp_server.get_llamacpp_server_manager().stop())
            finally:
                _carte[0] = False
                execution_lease.reset_execution_scheduler_for_tests()
    get_settings.cache_clear()


# ── Aucun test ne lance la vraie sonde ni le vrai `omp` (2026-09-30) ──
#
# La garde réseau ci-dessus ne nomme que les ports d'Ollama et d'Alexandrie :
# un `npx` joint le registre npm sans qu'elle le voie. Quand le point
# d'injection des deux lanceurs est passé de `subprocess.run` à
# `executer_groupe` (§9.3 Lot C, item 12), trois tests qui remplaçaient
# encore l'ancien ont laissé passer le vrai `npx --yes
# @oh-my-pi/pi-coding-agent --version` : paquet téléchargé et exécuté pendant
# la suite. Le lancement réel est désormais interdit par défaut ; un test le
# remplace par sa doublure (qui l'emporte, étant posée après).
_LANCEURS_D_AGENT = (
    "backend.tools.connectors.oh_my_pi.ohmypi_client",
    "backend.model_intelligence.agentic_probe",
    "backend.skills.banc_impact",
)


@pytest.fixture(autouse=True)
def _aucun_agent_reel(monkeypatch):
    import importlib

    def _interdit(commande, *args, **kwargs):
        raise AssertionError(
            f"lancement réel depuis un test : {commande!r}. Remplacer "
            "`executer_groupe` dans le module appelant.")

    for nom in _LANCEURS_D_AGENT:
        monkeypatch.setattr(importlib.import_module(nom), "executer_groupe", _interdit)
    yield


# ── Le reglage d'exploitation ne decide pas du verdict des tests (HOS-124) ──
#
# Mesure du 2026-08-16 : passer le niveau d'autonomie a `high` — un acte
# d'exploitation legitime, prevu par `backend/security/autonomy.py` — a fait
# echouer **onze tests** repartis sur cinq fichiers. Leurs noms disent
# pourtant ce qu'ils verifient : `test_shipped_policy_requires_validation_
# at_default_autonomy`, `test_propose_write_requires_validation_at_low_
# autonomy`. Ils portent sur la **politique livree**, pas sur ce qu'un
# operateur a choisi ce matin sur cette machine.
#
# Le trou etait donc reel et anterieur : la suite lisait
# `data/autonomy_override.json`, un fichier absent du depot et que rien ne
# garantit. Le meme depot, clone sur deux machines, ne rendait pas le meme
# verdict.
#
# ## Pourquoi a l'import, et non dans une fixture
#
# Une premiere version posait une fixture `scope="session"`. Elle a ramene
# les echecs de onze a six — et les six restants passaient isolement.
# `permission_matrix.py` lit la derogation dans son `__init__` : un objet
# construit pendant la collecte, avant la premiere fixture, fige le niveau
# pour toute la session. Meme raisonnement que la garde reseau ci-dessus :
# ce qui doit valoir pour tout le processus se pose a l'import.
#
# Le fichier de l'operateur n'est ni lu ni efface : un test qui detruirait
# un reglage de production serait pire que le probleme.
# On deplace `HERMES_DATA_DIR`, on ne remplace pas `_chemin()`. Une premiere
# version substituait la fonction par un lambda rendant un chemin fixe : elle
# rendait bien `lire_derogation() is None`, et **cassait la fixture
# d'isolation de `test_autonomy_control.py`**, qui isole justement en posant
# `HERMES_DATA_DIR` sur un `tmp_path`. Ignoree, cette fixture ne separait plus
# rien : un test qui ecrivait `high` le laissait au suivant. Corriger un
# defaut d'isolation en supprimant l'isolation existante — le correctif etait
# le defaut.
#
# Le fichier de l'operateur n'est ni lu ni efface : un test qui detruirait un
# reglage de production serait pire que le probleme.
os.environ["HERMES_DATA_DIR"] = _dossier_jetable("hermes_donnees_")

# Même raisonnement pour la clé de signature des Skills (§9.3 Lot C, item
# 14) : elle vit hors de la racine d'état, dans `~/.config/hermes-os`. Un
# test qui signe créerait sinon la vraie clé de l'opérateur — et une clé
# née d'un test certifierait ensuite ses compétences.
os.environ["HERMES_SKILLS_KEY_FILE"] = os.path.join(
    _dossier_jetable("hermes_cle_skills_"), "skills_ed25519")


# ── Et une verification que cette isolation tient (HOS-252) ────────────
#
# La ligne ci-dessus isole depuis HOS-215, et rien ne le **verifiait**.
# L'ecart s'est vu au pire endroit : la passe 18 a conclu que la suite
# lente ecrivait dans la vraie base de l'utilisateur, sur la foi de deux
# missions bien reelles trouvees dans `AppData/Local/HermesOS`. Elles
# venaient de sondes autonomes, qui ne chargent aucun `conftest` — la
# suite, elle, etait isolee depuis le debut. Un diagnostic faux, et une
# passe entiere batie dessus.
#
# Cette garde rend l'erreur impossible dans les deux sens : si la suite
# pointait vraiment vers l'etat de l'utilisateur, elle s'arreterait avant
# le premier test au lieu d'ecrire ; et si quelqu'un l'affirme sans que ce
# soit vrai, la garde le contredit.
#
# Elle ne supprime rien et ne touche a aucun reglage : elle compare deux
# chemins et refuse de continuer.

def _racine_canonique_pour_comparaison(chemin) -> tuple[str, bool]:
    """Retourne une forme comparable sur Windows comme sur Linux.

    Le test exerce volontairement des graphies Windows sur le runner Linux
    (`C:\\Users` vs `c:/users`). `Path.resolve()` ne peut pas canonicaliser
    un lecteur Windows sur Linux : il transforme alors le chemin en simple
    chemin relatif. On utilise donc `ntpath` dès qu'un lecteur est présent,
    et une forme case-insensitive commune pour les chemins Posix.
    """
    texte = str(chemin).replace("\\", "/").rstrip("/") or "/"
    drive = ntpath.splitdrive(texte)[0]
    if drive:
        normalise = ntpath.normcase(ntpath.normpath(texte.replace("/", "\\")))
        return normalise, True
    try:
        normalise = os.path.realpath(os.path.expanduser(texte))
    except OSError:
        normalise = os.path.normpath(os.path.expanduser(texte))
    return normalise.casefold(), False


def racines_confondues(racine_test, racine_reelle) -> bool:
    """La racine de test est-elle celle de l'utilisateur, ou dedans ?

    La comparaison est insensible a la casse et aux separateurs afin de
    conserver la sémantique Windows même lorsque la suite tourne sur Linux.
    """
    essai, essai_windows = _racine_canonique_pour_comparaison(racine_test)
    vraie, vraie_windows = _racine_canonique_pour_comparaison(racine_reelle)
    if essai_windows or vraie_windows:
        essai = ntpath.normcase(essai.replace("/", "\\"))
        vraie = ntpath.normcase(vraie.replace("/", "\\"))
        try:
            return ntpath.commonpath([essai, vraie]) == vraie
        except ValueError:
            return False
    return essai == vraie or vraie in essai.split(os.sep)[:-1] or essai.startswith(vraie + os.sep)


def _verifier_l_isolation() -> None:
    from backend.core.etat import _racine_systeme

    essai = os.environ["HERMES_DATA_DIR"]
    vraie = _racine_systeme()
    if racines_confondues(essai, vraie):
        raise RuntimeError(
            "la suite de tests utiliserait l'etat reel de l'utilisateur.\n"
            f"  racine de test  : {essai}\n"
            f"  racine reelle   : {vraie}\n"
            "  raison          : les deux chemins canonicalises coincident, "
            "ou la seconde contient la premiere.\n"
            "Aucun test n'est execute : une suite qui ecrit dans la base, la "
            "memoire et les instantanes de l'utilisateur les corrompt sans "
            "que rien ne le dise.")


_verifier_l_isolation()


# Le harnais (HOS-138) tient une session Hermes Agent ouverte pour toute la
# duree d'une mission. C'est le mode normal en production, et c'est
# exactement ce qu'un test unitaire ne doit pas declencher : la garde reseau
# ci-dessus autorise la boucle locale, si bien qu'un backend qui tourne sur
# le poste suffisait a faire lancer un vrai agent par
# `test_hermes_agent_is_the_brain.py` — qui bloquait alors jusqu'au timeout
# de pytest. Le test mesurait l'etat de la machine, pas le code.
#
# Un test qui veut vraiment exercer le harnais passe `harnais_actif=True` a
# l'executeur : le parametre est explicite, la variable ne fixe qu'un defaut.
os.environ["HERMES_HARNAIS"] = "0"


# ── L'ordonnanceur de baux est un singleton de processus (§9.1) ────────
#
# Un test qui démarre l'application le configurerait avec le
# `ResourceManager` du conteneur, branché sur la vraie carte : le moindre
# bail — un tour de chat simulé — réserverait alors **contre la VRAM de la
# machine**, et le verdict dépendrait de ce que la carte porte ce jour-là.
# Chaque test repart d'un ordonnanceur neuf, et le démarrage ne le branche
# pas sur la carte ; un test qui veut ce branchement appelle
# `_configurer_ordonnanceur_reel`.
@pytest.fixture(autouse=True)
def _ordonnanceur_de_baux_neuf(monkeypatch):
    from backend.runtime import execution_lease

    execution_lease.reset_execution_scheduler_for_tests()
    monkeypatch.setattr(execution_lease, "configurer_ordonnanceur",
                        lambda *_a, **_k: execution_lease.get_execution_scheduler())
    yield
    execution_lease.reset_execution_scheduler_for_tests()


@pytest.fixture(autouse=True)
def _wattmetre_sans_capteur(monkeypatch):
    """Le vrai capteur `power1_average` existe sur la machine de dev : sans
    ceci, chaque appel mesuré d'un test attendrait la traîne de 0,5 s du
    wattmètre (§9.3 A-1) et lirait la carte réelle. Les tests d'énergie
    passent leur propre capteur, un fichier sous `tmp_path`."""
    from backend.benchmark_suite import energie

    monkeypatch.setattr(energie, "capteur_puissance", lambda **_k: None)
    yield


# ── Le jeton d'API est exigé, y compris dans la suite (§9.3 Lot C, item 11) ──
#
# Un jeton fixe plutôt que le fichier de l'opérateur : la suite ne lit ni
# ne crée `~/.config/hermes-os/api_token`. Et plutôt que désactiver le garde
# pour les tests — aucun interrupteur « off » n'existe, voir
# `backend/security/jeton_api.py` —, chaque `TestClient` le présente par
# défaut : toute requête de la suite traverse donc le vrai garde. Un test
# qui veut éprouver le refus retire l'en-tête de son client.
JETON_API_TESTS = "jeton-de-la-suite-de-tests"
os.environ["HERMES_API_TOKEN"] = JETON_API_TESTS

from starlette.testclient import TestClient as _TestClient  # noqa: E402

#: Les tests lisent les phrases françaises : sur un PC en anglais, l'installeur les traduirait.
os.environ["HERMES_LANGUE"] = "fr"

_init_testclient = _TestClient.__init__


def _init_avec_jeton(self, *args, headers=None, **kwargs):
    entetes = {"X-Hermes-Token": JETON_API_TESTS, **(headers or {})}
    _init_testclient(self, *args, headers=entetes, **kwargs)


_TestClient.__init__ = _init_avec_jeton


@pytest.fixture(autouse=True)
def _limiteur_openrouter_neuf():
    """Le limiteur OpenRouter est unique au processus (§9.3 Lot C item 16),
    comme le quota qu'il protège est unique à la clé. La suite construit des
    dizaines de clients sur la même clé de test en quelques secondes : sans
    ceci, le vingt-et-unième appel simulé serait refusé selon l'ordre
    d'exécution, pas selon ce que le test vérifie."""
    from backend.security import rate_limiter

    rate_limiter.reinitialiser_pour_les_tests()
    yield
    rate_limiter.reinitialiser_pour_les_tests()


@pytest.fixture(autouse=True)
def _executions_sans_heritage():
    """Les objectifs archivés sont durables : sans ce nettoyage, la liste
    d'un test relisait les objectifs du précédent. Les singletons du journal
    et de l'archive sont aussi oubliés, pour qu'ils se rouvrent sur la base
    du test suivant plutôt que de garder celle d'un `SQLITE_PATH` déjà
    supprimé."""
    from backend.mission import pilote
    from backend.runs import archives_objectifs
    from backend.runs import contexte_execution, journal_execution

    yield
    # Seulement s'il a été ouvert : le créer pour le vider écrirait une
    # base sous la racine d'état d'un test qui n'en voulait pas.
    if archives_objectifs._instance is not None:  # noqa: SLF001
        try:
            archives_objectifs._instance._db.execute("DELETE FROM objectifs")  # noqa: SLF001
        except Exception:  # noqa: BLE001 - base absente ou illisible
            pass
    archives_objectifs.remplacer(None)
    journal_execution.remplacer(None)
    pilote.oublier_tout()
    contexte_execution.oublier_tout()


@pytest.fixture(autouse=True)
def _reflexion_par_modele_jetable(tmp_path_factory):
    """Le réglage durable de réflexion par modèle (2026-10-01) vit sous la
    racine d'état réelle. Sans ce magasin jetable, un modèle coupé depuis
    l'interface de la machine changerait le `thinking` attendu par les
    tests de routage — une suite verte ici, rouge ailleurs."""
    from backend.runtime import reflexion_par_modele as rpm

    rpm.utiliser_pour_tests(rpm.ReflexionParModele(
        tmp_path_factory.mktemp("reflexion") / "reflexion_par_modele.json"))
    yield
    rpm.utiliser_pour_tests(None)


@pytest.fixture(autouse=True)
def _overrides_de_modeles_jetables(tmp_path_factory):
    """Les overrides de l'onglet Personnalisation (rôle↔modèle, KV,
    contexte, arguments) s'appliquent depuis le 2026-10-14 à tout usage
    réel — `load_models_config()` pose les rôles, `resolve_profile` le
    contexte. Un override laissé par un test, ou posé depuis l'interface de
    la machine, changerait donc le routage et le profil servi de tous les
    tests suivants."""
    from backend.runtime import llamacpp_overrides, role_overrides

    dossier = tmp_path_factory.mktemp("overrides")
    role_overrides.utiliser_pour_tests(
        role_overrides.RoleOverrideStore(dossier / "role_overrides.json"))
    llamacpp_overrides._store = llamacpp_overrides.LlamaCppOverrideStore(
        dossier / "llamacpp_overrides.json")
    yield
    role_overrides.utiliser_pour_tests(None)
    llamacpp_overrides.reset_override_store_for_tests()


@pytest.fixture(autouse=True)
def _reglages_appris_jetables(tmp_path_factory):
    """Les réglages appris (§9.3 Lot D, item 21) vivent sous la racine
    d'état réelle et sont relus à chaque décision de routage et à chaque
    classement de Laya. Un seuil approuvé sur la machine changerait sinon
    le verdict des tests de routage — même raison que ci-dessus."""
    from backend.learning import reglages

    reglages.utiliser_pour_tests(reglages.ReglagesAppris(
        tmp_path_factory.mktemp("reglages") / "reglages_appris.json"))
    yield
    reglages.utiliser_pour_tests(None)
