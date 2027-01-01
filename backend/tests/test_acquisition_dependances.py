"""Acquisition gouvernée des dépendances d'une mission (lot 2, P0).

## L'incident

Le terminal de l'agent tourne dans un conteneur sans réseau
(`config/hooks/terminal_isole.py`). Une mission qui avait besoin d'un
paquet pip ou npm échouait donc, sans issue : aucun cache, aucune
allowlist, aucune vérification de lockfile n'existait. Les deux
« solutions » évidentes sont exactement ce que ces tests interdisent —
ouvrir le réseau du conteneur, ou télécharger sur la foi du modèle.

Aucun test ne touche le réseau : le lanceur de sous-processus est
remplacé (`dependances.executer_groupe`, le point d'injection que
`sous_processus` désigne) par un faux registre qui écrit sur le disque ce
qu'un vrai `pip download` / `npm ci` y écrirait — ou autre chose, pour
vérifier que le module revérifie au lieu de croire le code de sortie.
"""
from __future__ import annotations

import base64
import hashlib
import inspect
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from backend.security.aegis_engine import AegisDecision, Verdict
from backend.tools import dependances
from config.hooks import terminal_isole

RACINE_DEPOT = Path(__file__).resolve().parents[2]

ROUE_ALPHA = b"contenu de la roue alpha"
ROUE_BETA = b"contenu de la roue beta"
ARCHIVE_PAD = b"archive npm left-pad"


def _sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sri(b: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(b).digest()).decode()


REQUIREMENTS = (
    "# généré par uv export\n"
    f"alpha==1.0 \\\n    --hash=sha256:{_sha256(ROUE_ALPHA)}\n"
    f"beta==2.1 --hash=sha256:{_sha256(ROUE_BETA)}\n"
    # Une exigence pour une autre plateforme : ni téléchargée ni exigée.
    f"pywin32==306 ; sys_platform == \"win32\" --hash=sha256:{'0' * 64}\n"
)
ROUES = {"alpha-1.0-py3-none-any.whl": ROUE_ALPHA, "beta-2.1-py3-none-any.whl": ROUE_BETA}

PACKAGE_JSON = {"name": "app", "version": "1.0.0", "dependencies": {"left-pad": "^1.3.0"}}


def _lock(**surcharge) -> dict:
    paquet = {
        "version": "1.3.0",
        "resolved": "https://registry.npmjs.org/left-pad/-/left-pad-1.3.0.tgz",
        "integrity": _sri(ARCHIVE_PAD),
    }
    paquet.update(surcharge)
    return {"name": "app", "version": "1.0.0", "lockfileVersion": 3, "requires": True,
            "packages": {"": {"name": "app", "version": "1.0.0",
                              "dependencies": {"left-pad": "^1.3.0"}},
                         "node_modules/left-pad": paquet}}


# ── Faux collaborateurs ───────────────────────────────────────────────


class FausseAegis:
    def __init__(self, verdict: Verdict = Verdict.ALLOW) -> None:
        self.verdict = verdict
        self.demandes = []

    def evaluate(self, demande):
        self.demandes.append(demande)
        return AegisDecision(verdict=self.verdict, reason=f"verdict de test {self.verdict.value}",
                             action_type=demande.action_type,
                             approval_id="ap-1" if self.verdict is Verdict.REQUIRE_HUMAN_VALIDATION else None)


class FauxRegistre:
    """Ce qu'un `pip download` / `npm ci` laisserait sur le disque."""

    def __init__(self, *, roues=None, archives=None, code=0, sortie=b"", exception=None):
        self.roues = ROUES if roues is None else roues
        self.archives = [ARCHIVE_PAD] if archives is None else archives
        self.code = code
        self.sortie = sortie
        self.exception = exception
        self.appels: list[dict] = []

    def __call__(self, commande, *, timeout=None, capture_output=False, input=None, **kwargs):
        self.appels.append({"commande": list(commande), "timeout": timeout, **kwargs})
        if self.exception is not None:
            raise self.exception
        if self.code == 0:
            if "pip" in commande:
                destination = Path(commande[commande.index("-d") + 1])
                for nom, contenu in self.roues.items():
                    (destination / nom).write_bytes(contenu)
            else:
                cache = Path(commande[commande.index("--cache") + 1])
                for contenu in self.archives:
                    hexa = hashlib.sha512(contenu).hexdigest()
                    chemin = cache / "_cacache" / "content-v2" / "sha512" / hexa[:2] / hexa[2:4] / hexa[4:]
                    chemin.parent.mkdir(parents=True, exist_ok=True)
                    chemin.write_bytes(contenu)
                (cache / "_logs").mkdir(exist_ok=True)
                (cache / "_logs" / "debug.log").write_text("bruit")
        return subprocess.CompletedProcess(commande, self.code, b"", self.sortie)


@pytest.fixture
def projet(tmp_path, monkeypatch):
    """Un projet autorisé — et un seul : tout autre project_id est refusé,
    comme le fait `projects.store.authorized_root`."""
    racine = tmp_path / "workspace"
    racine.mkdir()
    monkeypatch.setattr("backend.projects.store.authorized_root",
                        lambda pid: str(racine) if pid == "p1" else None)
    registre = FauxRegistre()
    monkeypatch.setattr(dependances, "executer_groupe", registre)
    return racine, registre


def _pip(racine: Path, texte: str = REQUIREMENTS) -> None:
    (racine / "requirements.txt").write_text(texte, encoding="utf-8")


def _npm(racine: Path, lock: dict | None = None, pj: dict | None = None) -> None:
    (racine / "package.json").write_text(json.dumps(pj or PACKAGE_JSON), encoding="utf-8")
    (racine / "package-lock.json").write_text(json.dumps(lock or _lock()), encoding="utf-8")


def _deps(racine: Path) -> Path:
    return racine / ".hermes" / "deps"


# ── Le conteneur reste sans réseau ────────────────────────────────────


def test_l_acquisition_ne_rouvre_pas_le_reseau_du_conteneur():
    """La solution évidente, et interdite : rendre le réseau au terminal.
    Les exigences d'isolation sont celles d'avant ce lot, mot pour mot, et
    le profil livré les tient toujours."""
    assert terminal_isole.EXIGENCES == {
        "backend": "docker",
        "container_persistent": False,
        "docker_persist_across_processes": False,
        "docker_mount_cwd_to_workspace": True,
        "docker_network": False,
        "docker_volumes": None,
        "docker_forward_env": None,
        "docker_env": None,
        "docker_extra_args": None,
        "docker_shared_container_key": None,
    }
    profil = yaml.safe_load((RACINE_DEPOT / "config" / "hermes-agent-managed" / "config.yaml")
                            .read_text(encoding="utf-8"))["terminal"]
    assert terminal_isole.ecart_du_profil(profil) == ""
    assert "deps" not in json.dumps(profil)


def test_l_installation_se_fait_hors_ligne_dans_le_conteneur(projet):
    racine, _ = projet
    _pip(racine)
    _npm(racine)
    resultat = dependances.acquerir(FausseAegis(), "p1")
    commandes = {e["ecosysteme"]: e["commande_hors_ligne"] for e in resultat.ecosystemes}
    assert commandes["pip"] == ("pip install --no-index --find-links /workspace/.hermes/deps/pip "
                                "--require-hashes -r /workspace/requirements.txt")
    assert commandes["npm"] == "npm ci --offline --cache /workspace/.hermes/deps/npm"


# ── Habilitation et Aegis ─────────────────────────────────────────────


def test_un_projet_non_autorise_ne_telecharge_rien(projet):
    racine, registre = projet
    _pip(racine)
    aegis = FausseAegis()
    resultat = dependances.acquerir(aegis, "projet-inconnu")
    assert resultat.acquis is False
    assert resultat.echec == "sans_workspace"
    assert registre.appels == [] and aegis.demandes == []
    assert not (racine / ".hermes").exists()


def test_l_outil_mcp_ne_prend_aucun_chemin():
    """La racine vient du magasin de projets, jamais du modèle : un
    paramètre de chemin rendrait l'habilitation décorative."""
    from backend.mcp_server import server

    for outil in (server.dependencies_fetch, server.dependencies_status):
        assert list(inspect.signature(outil).parameters) == ["project_id", "ecosystem"]
        assert outil in server._ALL_TOOLS


def test_un_refus_d_aegis_n_est_pas_un_echec(projet):
    """« Personne n'a autorisé » et « le paquet n'existe pas » n'appellent
    pas la même suite : le refus porte un verdict, pas un motif d'échec."""
    racine, registre = projet
    _pip(racine)
    aegis = FausseAegis(Verdict.REQUIRE_HUMAN_VALIDATION)
    resultat = dependances.acquerir(aegis, "p1")
    assert resultat.acquis is False
    assert resultat.echec is None
    assert resultat.verdict == "require_human_validation"
    assert resultat.approval_id == "ap-1"
    assert registre.appels == []
    assert not (racine / ".hermes").exists(), "le workspace modifié avant l'accord"
    demande = aegis.demandes[0]
    assert demande.action_type == "acquisition_dependances"
    assert demande.target_path == str(racine)
    assert demande.project_id == "p1"
    # L'accord porte sur ce lockfile-là.
    assert [cle for cle, _ in demande.discriminants] == ["pip"]


def test_la_categorie_aegis_demande_un_humain_sous_le_niveau_high(tmp_path):
    """La vraie politique, évaluée par le vrai moteur : une sortie réseau
    au même seuil que `network_call`, confinée au workspace."""
    from backend.security.aegis_engine import ActionRequest, AegisEngine
    from backend.security.permission_matrix import PermissionMatrix

    config = yaml.safe_load((RACINE_DEPOT / "config" / "security.yaml").read_text(encoding="utf-8"))
    categorie = config["action_categories"][dependances.ACTION_AEGIS]
    assert categorie == {"mutating": True, "path_based": True, "mandatory_validation": False,
                         "min_autonomy_for_auto_allow": "high"}
    autorise, dehors = tmp_path / "autorise", tmp_path / "dehors"

    def verdict(niveau: str, cible: Path) -> Verdict:
        moteur = AegisEngine(PermissionMatrix({**config, "autonomy_level": niveau}),
                             allowed_paths=[str(autorise)])
        return moteur.evaluate(ActionRequest(action_type=dependances.ACTION_AEGIS,
                                             description="test", target_path=str(cible))).verdict

    assert verdict("low", autorise / "ws") is Verdict.REQUIRE_HUMAN_VALIDATION
    assert verdict("medium", autorise / "ws") is Verdict.REQUIRE_HUMAN_VALIDATION
    assert verdict("high", autorise / "ws") is Verdict.ALLOW
    assert verdict("full", dehors / "ws") is Verdict.DENY


# ── Succès contrôlé ───────────────────────────────────────────────────


def test_acquisition_pip_controlee(projet, monkeypatch):
    racine, registre = projet
    _pip(racine)
    monkeypatch.setenv("HERMES_API_TOKEN", "sk-ne-doit-pas-sortir")
    resultat = dependances.acquerir(FausseAegis(), "p1")
    assert resultat.acquis is True, resultat
    fiche = resultat.ecosystemes[0]
    assert fiche["statut"] == "acquis" and fiche["paquets"] == 2
    assert fiche["ignores_hors_plateforme"] == 1

    # Sur le disque, pas sur parole.
    cache = _deps(racine) / "pip"
    assert sorted(p.name for p in cache.iterdir()) == sorted(ROUES)
    manifeste = json.loads((_deps(racine) / "manifeste.json").read_text())
    entree = manifeste["ecosystemes"]["pip"]
    assert entree["source"] == "https://pypi.org/simple"
    assert entree["fichiers"]["alpha-1.0-py3-none-any.whl"] == _sha256(ROUE_ALPHA)
    assert entree["acquis_le"]

    appel = registre.appels[0]
    commande = appel["commande"]
    for drapeau in ("--only-binary=:all:", "--require-hashes", "--no-deps", "--isolated"):
        assert drapeau in commande
    assert commande[commande.index("--index-url") + 1] == "https://pypi.org/simple"
    assert commande[commande.index("--python-version") + 1] == "3.11"
    # Le requirements passé à pip est réécrit, jamais celui du projet.
    assert Path(commande[commande.index("-r") + 1]).parent != racine
    assert appel["shell"] is False and appel["timeout"]
    assert "HERMES_API_TOKEN" not in appel["env"]
    assert not list(_deps(racine).glob(".preparation-*"))


def test_acquisition_npm_controlee(projet):
    racine, registre = projet
    _npm(racine)
    resultat = dependances.acquerir(FausseAegis(), "p1", "npm")
    assert resultat.acquis is True, resultat
    appel = registre.appels[0]
    commande = appel["commande"]
    assert commande[:2] == ["npm", "ci"] and "--ignore-scripts" in commande
    assert commande[commande.index("--registry") + 1] == "https://registry.npmjs.org/"
    # Le .npmrc de l'utilisateur ne peut pas rediriger le registre.
    # Deux fichiers distincts : npm 11 refuse de charger le même comme
    # `user` et `global` et sort en code 1 avant tout téléchargement
    # (mesuré le 2026-10-14 sur le premier jet, qui en passait un seul).
    utilisateur = commande[commande.index("--userconfig") + 1]
    global_ = commande[commande.index("--globalconfig") + 1]
    assert utilisateur != global_
    # npm ci tourne hors du workspace : pas de node_modules construit sur
    # l'hôte dans le projet, pas de .npmrc du projet lu.
    assert not Path(appel["cwd"]).is_relative_to(racine)
    assert not (racine / "node_modules").exists()
    assert not (_deps(racine) / "npm" / "_logs").exists()


# ── Refus de sécurité, avant tout réseau ──────────────────────────────


@pytest.mark.parametrize("ligne", [
    "--extra-index-url https://pypi.attaquant.example/simple\n",
    "--index-url https://miroir.example/simple\n",
    "-i https://miroir.example/simple\n",
    "--find-links /tmp/roues\n",
    "-e git+https://github.com/x/y.git#egg=y\n",
    f"gamma @ https://exemple.org/gamma-1.0-py3-none-any.whl --hash=sha256:{'a' * 64}\n",
    f"git+https://github.com/x/y.git --hash=sha256:{'a' * 64}\n",
    f"./paquet_local --hash=sha256:{'a' * 64}\n",
])
def test_un_registre_ou_une_source_hors_politique_est_refuse(projet, ligne):
    racine, registre = projet
    _pip(racine, REQUIREMENTS + ligne)
    aegis = FausseAegis()
    resultat = dependances.acquerir(aegis, "p1")
    assert resultat.echec == "dependance_non_autorisee", resultat.raison
    assert registre.appels == [] and aegis.demandes == []


@pytest.mark.parametrize("surcharge", [
    {"resolved": "https://registry.attaquant.example/left-pad/-/left-pad-1.3.0.tgz"},
    {"resolved": "http://registry.npmjs.org/left-pad/-/left-pad-1.3.0.tgz"},
    {"resolved": "git+ssh://git@github.com/x/left-pad.git#abc"},
    {"resolved": "file:../left-pad"},
    {"link": True},
])
def test_un_resolved_npm_hors_registre_est_refuse(projet, surcharge):
    racine, registre = projet
    _npm(racine, _lock(**surcharge))
    resultat = dependances.acquerir(FausseAegis(), "p1")
    assert resultat.echec == "dependance_non_autorisee", resultat.raison
    assert registre.appels == []


def test_une_dependance_git_dans_package_json_est_refusee(projet):
    racine, registre = projet
    pj = {**PACKAGE_JSON, "dependencies": {"left-pad": "github:x/left-pad"}}
    lock = _lock()
    lock["packages"][""]["dependencies"] = {"left-pad": "github:x/left-pad"}
    _npm(racine, lock, pj)
    assert dependances.acquerir(FausseAegis(), "p1").echec == "dependance_non_autorisee"
    assert registre.appels == []


def test_une_exigence_sans_hash_est_refusee(projet):
    racine, registre = projet
    _pip(racine, REQUIREMENTS + "delta==3.0\n")
    resultat = dependances.acquerir(FausseAegis(), "p1")
    assert resultat.echec == "hash_manquant" and "delta" in resultat.raison
    assert registre.appels == []


@pytest.mark.parametrize("integrite", [None, "sha1-" + base64.b64encode(b"x" * 20).decode()])
def test_une_archive_npm_sans_integrite_acceptee_est_refusee(projet, integrite):
    racine, registre = projet
    lock = _lock()
    if integrite is None:
        del lock["packages"]["node_modules/left-pad"]["integrity"]
    else:
        lock["packages"]["node_modules/left-pad"]["integrity"] = integrite
    _npm(racine, lock)
    assert dependances.acquerir(FausseAegis(), "p1").echec == "hash_manquant"
    assert registre.appels == []


def test_une_roue_au_contenu_faux_n_est_pas_acceptee_malgre_le_code_zero(projet, monkeypatch):
    """Le téléchargeur répond 0 ; le disque dit autre chose. C'est le disque
    qui gagne, et le cache n'est pas posé."""
    racine, _ = projet
    _pip(racine)
    faux = FauxRegistre(roues={**ROUES, "beta-2.1-py3-none-any.whl": b"roue substituee"})
    monkeypatch.setattr(dependances, "executer_groupe", faux)
    resultat = dependances.acquerir(FausseAegis(), "p1")
    assert resultat.acquis is False and resultat.echec == "integrite"
    assert not (_deps(racine) / "pip").exists()
    assert not list(_deps(racine).glob(".preparation-*"))


def test_une_archive_npm_absente_du_cache_malgre_le_code_zero_est_un_echec(projet, monkeypatch):
    racine, _ = projet
    _npm(racine)
    monkeypatch.setattr(dependances, "executer_groupe", FauxRegistre(archives=[]))
    resultat = dependances.acquerir(FausseAegis(), "p1")
    assert resultat.echec == "integrite" and "manquent" in resultat.raison


def test_une_sdist_est_refusee_meme_telechargee(projet, monkeypatch):
    racine, _ = projet
    _pip(racine)
    monkeypatch.setattr(dependances, "executer_groupe",
                        FauxRegistre(roues={**ROUES, "alpha-1.0.tar.gz": ROUE_ALPHA}))
    assert dependances.acquerir(FausseAegis(), "p1").echec == "integrite"


def test_un_dossier_de_cache_qui_est_un_lien_est_refuse(projet, tmp_path):
    """Le workspace appartient à l'agent : un `.hermes/deps` remplacé par un
    lien ferait écrire le backend, sur l'hôte, là où il pointe."""
    racine, registre = projet
    _pip(racine)
    ailleurs = tmp_path / "ailleurs"
    ailleurs.mkdir()
    (racine / ".hermes").mkdir()
    (racine / ".hermes" / "deps").symlink_to(ailleurs)
    resultat = dependances.acquerir(FausseAegis(), "p1")
    assert resultat.echec == "chemin_refuse"
    assert list(ailleurs.iterdir()) == [] and registre.appels == []


def test_un_lockfile_qui_est_un_lien_est_refuse(projet, tmp_path):
    racine, _ = projet
    secret = tmp_path / "secret.txt"
    secret.write_text("alpha==1.0\n")
    (racine / "requirements.txt").symlink_to(secret)
    assert dependances.acquerir(FausseAegis(), "p1").echec == "chemin_refuse"


# ── Lockfiles absents ou incohérents ──────────────────────────────────


def test_package_json_et_lockfile_divergents(projet):
    racine, registre = projet
    _npm(racine, pj={**PACKAGE_JSON, "dependencies": {"left-pad": "^1.3.0", "lodash": "^4"}})
    resultat = dependances.acquerir(FausseAegis(), "p1")
    assert resultat.echec == "lockfile_incoherent" and "dependencies" in resultat.raison
    assert registre.appels == []


def test_une_exigence_non_epinglee_est_incoherente(projet):
    racine, _ = projet
    _pip(racine, f"alpha>=1.0 --hash=sha256:{_sha256(ROUE_ALPHA)}\n")
    assert dependances.acquerir(FausseAegis(), "p1").echec == "lockfile_incoherent"


def test_un_lockfile_npm_v1_est_refuse(projet):
    racine, _ = projet
    _npm(racine, {"name": "app", "lockfileVersion": 1, "dependencies": {}})
    assert dependances.acquerir(FausseAegis(), "p1").echec == "lockfile_incoherent"


@pytest.mark.parametrize("fichier,contenu", [
    ("package.json", json.dumps(PACKAGE_JSON)),
    ("pyproject.toml", "[project]\nname = 'x'\ndependencies = ['requests']\n"),
])
def test_un_manifeste_sans_lockfile_est_refuse(projet, fichier, contenu):
    racine, registre = projet
    (racine / fichier).write_text(contenu)
    resultat = dependances.acquerir(FausseAegis(), "p1")
    assert resultat.echec == "lockfile_absent", resultat.raison
    assert registre.appels == []


def test_un_projet_sans_manifeste(projet):
    racine, _ = projet
    assert dependances.acquerir(FausseAegis(), "p1").echec == "aucun_manifeste"


# ── Pas de cache, cache intact, cache altéré ──────────────────────────


def test_sans_cache_l_etat_le_dit_sans_rien_telecharger(projet):
    racine, registre = projet
    _pip(racine)
    resultat = dependances.etat("p1")
    assert resultat.acquis is False
    assert resultat.ecosystemes[0]["statut"] == "absent"
    assert registre.appels == []
    assert not (racine / ".hermes").exists()


def test_une_acquisition_deja_faite_n_est_pas_refaite(projet):
    racine, registre = projet
    _pip(racine)
    _npm(racine)
    aegis = FausseAegis()
    assert dependances.acquerir(aegis, "p1").acquis is True
    assert len(registre.appels) == 2

    deuxieme = dependances.acquerir(aegis, "p1")
    assert deuxieme.acquis is True
    assert {e["statut"] for e in deuxieme.ecosystemes} == {"deja_acquis"}
    assert len(registre.appels) == 2, "re-téléchargé alors que le cache est intact"
    assert len(aegis.demandes) == 1, "un accord demandé pour ne rien faire"
    assert dependances.etat("p1").acquis is True


def test_un_cache_altere_ou_un_lockfile_modifie_est_reacquis(projet):
    racine, registre = projet
    _pip(racine)
    dependances.acquerir(FausseAegis(), "p1")
    (_deps(racine) / "pip" / "alpha-1.0-py3-none-any.whl").write_bytes(b"altere")
    assert dependances.etat("p1").ecosystemes[0]["statut"] == "altere"
    assert dependances.acquerir(FausseAegis(), "p1").acquis is True
    assert len(registre.appels) == 2
    assert (_deps(racine) / "pip" / "alpha-1.0-py3-none-any.whl").read_bytes() == ROUE_ALPHA

    _pip(racine, REQUIREMENTS + "\n")
    assert dependances.etat("p1").ecosystemes[0]["statut"] == "perime"


# ── Panne du téléchargeur : un motif, jamais un repli ─────────────────


@pytest.mark.parametrize("faux,motif", [
    (FauxRegistre(exception=FileNotFoundError("npm")), "service_en_panne"),
    (FauxRegistre(exception=subprocess.TimeoutExpired("pip", 900)), "registre_indisponible"),
    (FauxRegistre(code=1, sortie=b"Failed to establish a new connection: [Errno -3]"),
     "registre_indisponible"),
    (FauxRegistre(code=1, sortie=b"ERROR: No matching distribution found for alpha==1.0"),
     "paquet_introuvable"),
    (FauxRegistre(code=1, sortie=b"ERROR: THESE PACKAGES DO NOT MATCH THE HASHES"), "integrite"),
    (FauxRegistre(code=2, sortie=b"Traceback: quelque chose d'imprevu"), "service_en_panne"),
])
def test_une_panne_du_telechargeur_est_un_echec_explicite(projet, monkeypatch, faux, motif):
    racine, _ = projet
    _pip(racine)
    monkeypatch.setattr(dependances, "executer_groupe", faux)
    resultat = dependances.acquerir(FausseAegis(), "p1")
    assert resultat.acquis is False and resultat.echec == motif, resultat.raison
    assert len(faux.appels) == 1, "un second essai serait un repli"
    assert not (_deps(racine) / "pip").exists()


def test_une_panne_ne_detruit_pas_le_cache_precedent(projet, monkeypatch):
    racine, _ = projet
    _pip(racine)
    dependances.acquerir(FausseAegis(), "p1")
    _pip(racine, REQUIREMENTS + "\n")  # lockfile modifié : réacquisition nécessaire
    monkeypatch.setattr(dependances, "executer_groupe",
                        FauxRegistre(code=1, sortie=b"Network is unreachable"))
    assert dependances.acquerir(FausseAegis(), "p1").echec == "registre_indisponible"
    assert (_deps(racine) / "pip" / "alpha-1.0-py3-none-any.whl").read_bytes() == ROUE_ALPHA


def test_npm_signale_un_lockfile_desynchronise(projet, monkeypatch):
    racine, _ = projet
    _npm(racine)
    monkeypatch.setattr(dependances, "executer_groupe", FauxRegistre(
        code=1, sortie=b"npm error `npm ci` can only install packages when your package.json "
                       b"and package-lock.json are in sync"))
    assert dependances.acquerir(FausseAegis(), "p1").echec == "lockfile_incoherent"


def test_une_politique_illisible_refuse_tout(projet, tmp_path):
    racine, registre = projet
    _pip(racine)
    politique = tmp_path / "dependances.yaml"
    politique.write_text("pip: {index: http://pypi.org/simple}\n")
    with pytest.raises(dependances.AcquisitionRefusee) as refus:
        dependances.charger_politique(politique)
    assert refus.value.echec is dependances.Echec.POLITIQUE_INVALIDE
    assert registre.appels == []
