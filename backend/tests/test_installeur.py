"""`python -m installer` : dire ce qui manque, ne rien écraser, ne rien prendre sans accord.

Windows est **simulé** : ces tests jugent les commandes produites, aucune n'a tourné sur une machine Windows.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import re
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.runtime import moteur as moteurs
from backend.runtime.paliers import PALIERS, proposer, sur_le_papier
from backend.runtime.resources.materiel import AMD, GIO, NVIDIA, Carte, Materiel
from installer import cli, etapes, modeles, verifications, windows
from installer.systeme import EtapeEchouee, Execution, commande_pour, gestionnaire, python_du_venv

RACINE = Path(__file__).resolve().parents[2]


class Faux:
    """Note les commandes au lieu de les lancer, et pose les dossiers que `venv` et `npm ci` auraient créés."""

    def __init__(self, codes: dict[str, int] | None = None) -> None:
        self.commandes: list[list[str]] = []
        self.codes = codes or {}

    def __call__(self, mots, cwd=None, **_):
        self.commandes.append([str(m) for m in mots])
        if "venv" in mots or "ci" in mots:
            (Path(cwd) / (".venv" if "venv" in mots else "frontend/node_modules")).mkdir(exist_ok=True)
        return SimpleNamespace(returncode=next((c for motif, c in self.codes.items() if motif in " ".join(map(str, mots))), 0))

    @property
    def texte(self) -> str:
        return "\n".join(" ".join(c) for c in self.commandes)


@pytest.fixture
def maison(tmp_path, monkeypatch):
    accueil = tmp_path / "maison"
    accueil.mkdir()
    monkeypatch.setenv("HOME", str(accueil))
    for cle in ("HERMES_DATA_DIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "LOCALAPPDATA"):
        monkeypatch.delenv(cle, raising=False)
    return accueil


def _depot(tmp_path: Path) -> Path:
    racine = tmp_path / "depot"
    (racine / "frontend").mkdir(parents=True)
    (racine / "requirements.txt").write_text("fastapi\n")
    (racine / "frontend" / "package-lock.json").write_text("{}")
    return racine


def _ex(tmp_path: Path, faux: Faux, **options) -> Execution:
    options.setdefault("systeme", "Linux")
    return Execution(racine=_depot(tmp_path), lancer_processus=faux, interactif=lambda: options.pop("terminal", False), **options)


# ── Avant `.venv` ──────────────────────────────────────────────────────────

def test_l_installeur_demarre_sans_aucune_dependance():
    """Il crée `.venv` : s'il en avait besoin pour démarrer, un clone neuf ne s'installerait jamais."""
    r = subprocess.run([sys.executable, "-I", "-S", "-c",
                        f"import sys; sys.path.insert(0, {str(RACINE)!r}); import installer.cli, installer.windows; "
                        "print(sorted(m for m in ('yaml','pydantic','fastapi','psutil') if m in sys.modules))"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[]"


# ── Dire ce qui manque ─────────────────────────────────────────────────────

@pytest.mark.parametrize("present, attendu", [
    ("pacman", "sudo pacman -S --needed nodejs"), ("apt-get", "sudo apt install nodejs"),
    ("dnf", "sudo dnf install nodejs"), ("winget", "winget install --exact --id OpenJS.NodeJS.LTS"),
    ("", "installer depuis https://nodejs.org/")])
def test_la_commande_exacte_selon_le_gestionnaire_de_paquets(present, attendu):
    gestion = gestionnaire(lambda nom: "/x" if nom == present else None)
    assert commande_pour("node", gestion) == attendu


def _points(ex, outils: dict[str, str], *, python=(3, 12, 1), a_venv=True):
    executer = lambda cmd, **_: SimpleNamespace(returncode=0, stdout=outils.get(Path(cmd[0]).name, ""), stderr="")
    return {p.nom: p for p in verifications.prerequis(ex, trouver=lambda n: f"/usr/bin/{n}" if n in outils or n == "apt-get" else None,
                                                     executer=executer, version_python=python, a_venv=a_venv)}


def test_les_prerequis_presents_et_absents(tmp_path):
    points = _points(_ex(tmp_path, Faux()), {"node": "v22.1.0", "npm": "", "git": ""})
    assert {p.etat for p in points.values()} == {"ok"}

    points = _points(Execution(systeme="Linux"), {"node": "v12.22.9"}, python=(3, 10, 4), a_venv=False)
    # Ubuntu 22.04 livre Node 12 : `next build` y échoue sur une erreur de syntaxe, loin de sa cause.
    assert points["Node.js"].etat == "manque" and "12.22.9" in points["Node.js"].detail
    assert points["Python"].etat == "manque"
    assert points["Python venv"].commande == "sudo apt install python3-venv"
    assert points["git"].commande == "sudo apt install git"


def test_sans_systemd_l_installation_s_arrete_avant_de_commencer(tmp_path):
    assert verifications.services(Execution(systeme="Linux"), systemd=tmp_path / "absent").etat == "manque"
    assert verifications.services(Execution(systeme="Darwin")).etat == "manque"
    assert verifications.services(Execution(systeme="Windows")).etat == "ok"


def _machine(*cartes: Carte) -> Materiel:
    return Materiel(systeme="Linux", architecture="x86_64", processeur="cpu", fils=16, ram_totale=32 * GIO,
                    ram_disponible=20 * GIO, cartes=cartes, memoire_unifiee=False, pris_en_charge=True, remarques=())


def test_un_moteur_qui_ignore_la_carte_est_signale():
    """Un llama-server sans CUDA répond quand même, dix fois plus lentement, sans un mot."""
    carte = Carte(NVIDIA, "GeForce RTX 4070", 12 * GIO, 0, "nvidia-smi")
    cpu = moteurs.Moteur("/usr/bin/llama-server", moteurs.CPU, "none", True, "", "1")
    ex = Execution(systeme="Linux")
    points = verifications.materiel_et_moteur(ex, _machine(carte), choisir=lambda *_: (cpu, []))
    assert points[1].etat == "alerte" and "GGML_CUDA=ON" in points[1].commande
    points = verifications.materiel_et_moteur(ex, _machine(), choisir=lambda *_: (cpu, []))
    assert points[1].etat == "ok"


def test_le_llama_server_de_la_distribution_est_signale_a_l_installation():
    """4,9 jetons/s au lieu de 23,5 sur un KV mixte, sans erreur (2026-09-28) : `bootstrap.sh` le disait, l'installeur aussi."""
    systeme = moteurs.Moteur("/usr/bin/llama-server", moteurs.HIP, "ROCm0", True, "", "1", "incomplet")
    points = verifications.materiel_et_moteur(Execution(systeme="Linux"), _machine(Carte(AMD, "RX 6800", 16 * GIO, 0, "sysfs")),
                                              choisir=lambda *_: (systeme, []))
    assert points[1].etat == "alerte" and points[1].commande.endswith("build-llama-fa.sh")


def test_ce_que_hermes_os_posera_lui_meme_n_est_pas_une_alerte(maison, capsys):
    """Ubuntu neuf, 2027-01-01 : le moteur et l'agent sortaient en ALERTE, avec des lignes à compiler, juste avant « Installer Hermes OS ici ? ».
    Hermes OS les pose après, d'un clic. La commande officielle reste dans la sortie `--json`."""
    ex = Execution(systeme="Linux")
    agent = verifications.agent(ex)
    moteur = verifications.materiel_et_moteur(ex, _machine(), choisir=lambda *_: (None, []))[1]
    assert agent.etat == moteur.etat == "plus_tard" and agent.commande == verifications.INSTALLER_AGENT
    verifications.afficher(ex, [agent, moteur])
    sortie = capsys.readouterr().out
    assert "ALERTE" not in sortie and "git clone" not in sortie and "curl" not in sortie


def test_entree_accepte_l_installation_et_rien_d_autre(monkeypatch):
    """Après « Les installer maintenant ? [O/n] », la question suivante valait non : Entrée annulait tout (2027-01-01)."""
    monkeypatch.setenv("HERMES_LANGUE", "fr")
    posees = []
    ex = Execution(systeme="Linux", interactif=lambda: True, lire_reponse=lambda q: posees.append(q) or "")
    assert ex.demander("Installer Hermes OS ici ?", defaut=True) and not ex.demander("Appliquer cette mise à jour ?")
    assert posees[0].endswith("[O/n] ") and posees[1].endswith("[o/N] ")
    ex.lire_reponse = lambda _: "n"
    assert not ex.demander("Installer Hermes OS ici ?", defaut=True)


# ── Ne rien écraser ────────────────────────────────────────────────────────

def test_un_reglage_existant_n_est_jamais_reecrit(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# à moi\nllamacpp_binary=/mon/binaire\nexport TELEGRAM='x'")   # sans saut de ligne final
    ajoutees = etapes.completer(Execution(), env, {"LLAMACPP_BINARY": "/autre", "LLAMACPP_DEVICE": "CUDA0"})
    assert ajoutees == ["LLAMACPP_DEVICE"]
    lignes = env.read_text().splitlines()
    assert lignes[:3] == ["# à moi", "llamacpp_binary=/mon/binaire", "export TELEGRAM='x'"]
    assert lignes[3:] == [etapes.ENTETE, "LLAMACPP_DEVICE=CUDA0"]
    # Une seconde passe ne change plus rien.
    avant = env.read_bytes()
    assert etapes.completer(Execution(), env, {"LLAMACPP_BINARY": "/autre", "LLAMACPP_DEVICE": "Vulkan0"}) == []
    assert env.read_bytes() == avant


def test_le_fichier_de_reglages_nait_prive(tmp_path):
    etapes.completer(Execution(), tmp_path / ".env", {"A": "1"})
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600


def test_le_dossier_de_modeles_deja_peuple_est_garde(maison):
    """Proposer un dossier neuf chez l'opérateur aurait fait disparaître tous ses modèles du catalogue."""
    assert etapes.dossier_modeles_propose() == maison / ".local/share/hermes-os/modeles"
    (maison / "AI/Models/GGUF").mkdir(parents=True)
    assert etapes.dossier_modeles_propose() == maison / "AI/Models/GGUF"


def test_les_lanceurs_shell_recoivent_le_dossier_et_la_carte(tmp_path, maison):
    """L'embedding lit `~/.config/hermes-os/environment`, pas `.env` : il cherchait le dossier du développeur."""
    environnement = maison / ".config/hermes-os/environment"
    environnement.parent.mkdir(parents=True)
    environnement.write_text("HERMES_OS_ROOT=/x\n")
    ex = _ex(tmp_path, Faux())
    etapes.configuration(ex, moteurs.Moteur("/opt/llama-server", moteurs.CUDA, "CUDA0", True, "", "1"))
    cles = etapes.cles_presentes(environnement)
    assert cles["HERMES_LLAMACPP_DEVICE"] == "CUDA0"
    assert cles["HERMES_LLAMACPP_GGUF_DIR"] == etapes.cles_presentes(ex.racine / ".env")["LLAMACPP_GGUF_DIR"]


def test_les_donnees_sont_celles_du_service_pas_du_terminal(maison, tmp_path):
    fichier = maison / ".config/hermes-os/environment"
    fichier.parent.mkdir(parents=True)
    fichier.write_text(f"HERMES_DATA_DIR={tmp_path}/ailleurs/hermes-os\n")
    assert etapes.dossier_donnees() == tmp_path / "ailleurs/hermes-os"


# ── Les étapes ─────────────────────────────────────────────────────────────

def test_un_venv_partage_par_un_lien_est_laisse_tranquille(tmp_path):
    faux = Faux()
    ex = _ex(tmp_path, faux)
    (tmp_path / "autre").mkdir()
    (ex.racine / ".venv").symlink_to(tmp_path / "autre")
    etapes.environnement_python(ex, refaire=True)
    assert faux.commandes == []


def test_npm_ci_ne_repasse_pas_quand_le_verrou_n_a_pas_change(tmp_path):
    """`npm ci` efface node_modules d'abord : le relancer pour rien coupe un cockpit en marche."""
    faux = Faux()
    ex = _ex(tmp_path, faux)
    etapes.frontend(ex)
    assert " ci " in faux.texte
    faux.commandes.clear()
    etapes.frontend(ex)
    assert " ci " not in faux.texte and "--construire" in faux.texte
    (ex.racine / "frontend" / "package-lock.json").write_text('{"change": 1}')
    etapes.frontend(ex)
    assert " ci " in faux.texte


def test_une_etape_en_echec_arrete_la_suite(tmp_path):
    with pytest.raises(EtapeEchouee, match="dépendances du frontend"):
        etapes.frontend(_ex(tmp_path, Faux({" ci ": 1})))


@pytest.mark.parametrize("casse", [False, True])
def test_le_lanceur_construit_une_fois_et_dit_quand_il_echoue(tmp_path, casse):
    """Le vrai script, avec un `npm` de paille. Le 2026-12-23, une installation neuve s'arrêtait sur une règle ESLint, que
    le poste de l'opérateur n'exécutait plus ; et un build posé sans empreinte se refaisait au premier démarrage."""
    racine, outils, trace = _depot(tmp_path), tmp_path / "bin", tmp_path / "trace"
    (racine / "frontend" / "package.json").write_text("{}")
    outils.mkdir()
    npm = outils / "npm"
    npm.write_text(f'#!/bin/sh\necho "$@" >> {trace}\n' + ("exit 1\n" if casse else
                   f"mkdir -p {racine}/frontend/.next && touch {racine}/frontend/.next/BUILD_ID\n"))
    npm.chmod(0o755)
    env = {"PATH": f"{outils}:/usr/bin:/bin", "HOME": str(tmp_path), "HERMES_OS_ROOT": str(racine)}
    lancer = lambda: subprocess.run(["bash", str(RACINE / "packaging/omarchy/hermes-os-frontend"), "--construire"],
                                    env=env, capture_output=True, text=True, timeout=30)
    assert lancer().returncode == (1 if casse else 0)
    assert trace.read_text().splitlines() == [f"--prefix {racine}/frontend run build -- --no-lint"]
    if not casse:
        (racine / "frontend" / "next-env.d.ts").touch()     # posé par `next build` : il ne périme pas le build
        assert lancer().returncode == 0 and len(trace.read_text().splitlines()) == 1
        (racine / "frontend" / "page.tsx").touch()
        assert lancer().returncode == 0 and len(trace.read_text().splitlines()) == 2


def test_l_empreinte_du_cockpit_sans_depot_git(tmp_path):
    """Livré en archive, il n'y a pas de dépôt : l'empreinte ne doit ni échouer ni ignorer un fichier changé."""
    racine = _depot(tmp_path)
    avant = etapes.empreinte_frontend(racine)
    (racine / "frontend" / "next-env.d.ts").touch()
    assert etapes.empreinte_frontend(racine) == avant
    (racine / "frontend" / "page.tsx").touch()
    assert etapes.empreinte_frontend(racine) != avant


@pytest.mark.parametrize("demarrage, attendu", [(None, []), (True, ["--demarrage"]), (False, ["--sans-demarrage"])])
def test_l_integration_passe_par_install_sh_avec_le_choix(tmp_path, demarrage, attendu):
    faux = Faux()
    etapes.integration(_ex(tmp_path, faux), demarrage=demarrage)
    assert faux.commandes[0][1].endswith("packaging/omarchy/install.sh") and faux.commandes[0][2:] == attendu


# ── La ligne de commande ───────────────────────────────────────────────────

@pytest.fixture
def machine_prete(monkeypatch, maison):
    ok = [verifications.Point("Python", "ok", "3.12")]
    monkeypatch.setattr(verifications, "tout", lambda ex, configure="": (list(ok), _machine()))
    monkeypatch.setattr(moteurs, "choisir", lambda *a, **k: (None, []))
    return ok


def test_a_blanc_ne_lance_et_n_ecrit_rien(tmp_path, machine_prete, maison):
    faux = Faux()
    ex = _ex(tmp_path, faux)
    avant = sorted(tmp_path.rglob("*"))
    assert cli.main(["installer", "--a-blanc"], ex=ex) == 0
    assert faux.commandes == [] and sorted(tmp_path.rglob("*")) == avant


def test_un_manque_arrete_avant_toute_ecriture(tmp_path, machine_prete, capsys):
    machine_prete.append(verifications.Point("git", "manque", "introuvable", "sudo pacman -S --needed git"))
    faux = Faux()
    assert cli.main(["installer", "--oui"], ex=_ex(tmp_path, faux)) == 1
    sortie = capsys.readouterr()
    assert faux.commandes == [] and "sudo pacman -S --needed git" in sortie.out and "git" in sortie.err


def test_oui_n_accepte_jamais_un_modele(tmp_path, machine_prete):
    """`--oui` sert aux scripts. Des dizaines de Gio et une licence ne s'acceptent pas par une option générale. Le terminal ne liste plus les modèles :
    la page d'accueil les propose, en clair (2027-01-01)."""
    faux = Faux()
    assert cli.main(["installer", "--oui"], ex=_ex(tmp_path, faux)) == 0
    assert "installer.modeles" not in faux.texte and "backend.diagnostic --bref" in faux.texte
    assert "sudo" not in faux.texte


def test_reparer_garde_les_reglages_et_ne_propose_pas_de_modele(tmp_path, machine_prete):
    faux = Faux()
    ex = _ex(tmp_path, faux)
    assert cli.main(["reparer", "--oui"], ex=ex) == 0
    assert not (ex.racine / ".env").exists() and "installer.modeles" not in faux.texte
    assert " ci " in faux.texte and "install.sh" in faux.texte and "backend.diagnostic" in faux.texte


def test_la_mise_a_jour_sous_systemd_juge_le_backend_servi(tmp_path, machine_prete, maison, monkeypatch):
    """`maj_git --appliquer` importe backend.main : à côté d'un backend vivant, ses campagnes sont marquées interrompues."""
    monkeypatch.setattr(etapes, "version_a_installer", lambda ex: "version-2026.12.30.1")
    faux = Faux()
    ex = _ex(tmp_path, faux)
    (ex.racine / ".git").mkdir()
    unite = maison / ".config/systemd/user/hermes-os-backend.service"
    unite.parent.mkdir(parents=True)
    unite.touch()
    assert cli.main(["mettre-a-jour", "--oui"], ex=ex) == 0
    assert "travailleur_hermes_os --ref version-2026.12.30.1" in faux.texte and "--appliquer" not in faux.texte
    # Le travailleur a déjà relancé le cockpit : un second `npm ci` effacerait node_modules sous lui.
    assert " ci " not in faux.texte


def test_deja_a_jour_ne_redemarre_rien(tmp_path, machine_prete, monkeypatch):
    monkeypatch.setattr(etapes, "version_a_installer", lambda ex: "")
    faux = Faux()
    ex = _ex(tmp_path, faux)
    (ex.racine / ".git").mkdir()
    assert cli.main(["mettre-a-jour", "--oui"], ex=ex) == 0
    assert len(faux.commandes) == 1


# ── Désinstaller ───────────────────────────────────────────────────────────

def _donnees(maison: Path) -> Path:
    donnees = maison / ".local/share/hermes-os"
    (donnees / "db").mkdir(parents=True)
    return donnees


def test_desinstaller_garde_les_donnees(tmp_path, maison, capsys):
    donnees, faux = _donnees(maison), Faux()
    assert cli.main(["desinstaller", "--oui"], ex=_ex(tmp_path, faux)) == 0
    assert "uninstall.sh" in faux.texte and donnees.is_dir() and str(donnees) in capsys.readouterr().out


def test_supprimer_les_donnees_demande_le_mot_meme_avec_oui(tmp_path, maison):
    donnees = _donnees(maison)
    commande = ["desinstaller", "--supprimer-donnees", "--oui"]
    ex = _ex(tmp_path, Faux())
    assert cli.main(commande, ex=ex) == 0 and donnees.is_dir()      # pas de terminal : rien
    ex.interactif, ex.lire_reponse = (lambda: True), (lambda _: "oui")
    assert cli.main(commande, ex=ex) == 0 and donnees.is_dir()      # mauvais mot : rien
    ex.lire_reponse = lambda _: "supprimer"
    assert cli.main(commande, ex=ex) == 0 and not donnees.exists()
    assert ex.racine.is_dir()


@pytest.mark.parametrize("ou", ["", "..", "Documents"])
def test_un_dossier_de_donnees_mal_regle_ne_vide_pas_la_maison(maison, ou, tmp_path):
    (maison / "Documents").mkdir()
    with pytest.raises(EtapeEchouee):
        etapes.verifier_suppression(maison / ou, tmp_path / "depot")


# ── Les modèles ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("palier", PALIERS, ids=lambda p: p.cle)
def test_chaque_modele_propose_montre_sa_licence_et_son_fichier(palier):
    flotte = proposer(sur_le_papier(palier))
    fichiers = modeles.fichiers(flotte)
    assert {t for f in fichiers for t in f.roles} == {c.role for c in flotte.choix if c.modele}
    assert all(f.licence != "non trouvée" and f.lien.startswith("https://") for f in fichiers)
    assert all(f.octets > 0 for f in fichiers if f.url)


def test_les_fichiers_des_services_sont_ceux_des_lanceurs():
    lanceurs = "".join((RACINE / "packaging/omarchy" / n).read_text() for n in ("hermes-os-embedding", "hermes-os-resume"))
    assert all(f in lanceurs for f in modeles.FICHIERS_DES_SERVICES.values())


CONTENU = bytes(range(256)) * 400


@pytest.fixture
def depot_http():
    """Un vrai serveur local : la reprise se juge sur le protocole, pas sur un double qui lui ressemble."""
    vus: list[str | None] = []
    etat = {"range": True, "contenu": CONTENU}

    class Reponse(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            debut = self.headers.get("Range")
            vus.append(debut)
            corps = etat["contenu"]
            if debut and etat["range"]:
                corps = corps[int(re.search(r"\d+", debut)[0]):]
                self.send_response(206)
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *_):
            pass

    serveur = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Reponse)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{serveur.server_port}/m", vus=vus, etat=etat)
    serveur.shutdown()
    serveur.server_close()


def _fichier(**champs) -> modeles.Fichier:
    base = dict(local="sous/m.gguf", modele="M", roles=("r",), licence="MIT", lien="https://x", commercial="oui", depot="d/m",
                distant="m.gguf", octets=len(CONTENU), sha256=hashlib.sha256(CONTENU).hexdigest())
    return modeles.Fichier(**{**base, **champs})


def test_un_modele_est_recu_verifie_puis_nomme(tmp_path, depot_http):
    recu = modeles.telecharger(_fichier(), tmp_path, url=depot_http.url)
    assert recu.read_bytes() == CONTENU and [p.name for p in recu.parent.iterdir()] == ["m.gguf"]


@pytest.mark.parametrize("range_servi", [True, False])
def test_un_telechargement_coupe_reprend_sans_corrompre(tmp_path, depot_http, range_servi):
    depot_http.etat["range"] = range_servi
    (tmp_path / "sous").mkdir()
    (tmp_path / "sous/m.gguf.partiel").write_bytes(CONTENU[:1000])
    assert modeles.telecharger(_fichier(), tmp_path, url=depot_http.url).read_bytes() == CONTENU
    assert depot_http.vus == ["bytes=1000-"]


def test_un_fichier_different_ne_prend_jamais_le_nom_du_modele(tmp_path, depot_http):
    depot_http.etat["contenu"] = CONTENU[:-1] + b"!"
    with pytest.raises(modeles.TelechargementRefuse, match="empreinte"):
        modeles.telecharger(_fichier(), tmp_path, url=depot_http.url)
    depot_http.etat["contenu"] = CONTENU[:-9]
    with pytest.raises(modeles.TelechargementRefuse, match="attendus"):
        modeles.telecharger(_fichier(), tmp_path, url=depot_http.url, dormir=lambda s: None)  # il reprend seul avant de renoncer
    assert not (tmp_path / "sous/m.gguf").exists()


def test_un_nom_de_catalogue_ne_sort_pas_du_dossier(tmp_path):
    with pytest.raises(ValueError):
        modeles.destination(tmp_path / "modeles", _fichier(local="../../.bashrc"))


def test_chaque_fichier_se_demande_separement(tmp_path, capsys):
    flotte = proposer(sur_le_papier(PALIERS[1]))
    recus: list[str] = []
    recevoir = lambda f, dossier, avancer: recus.append(f.local)
    questions: list[str] = []

    def accepter(q: str) -> bool:
        questions.append(q)
        return len(questions) == 1

    assert modeles.main(["--telecharger"], flotte=flotte, dossier=tmp_path, accepter=accepter, recevoir=recevoir) == 0
    assert len(questions) == len([f for f in modeles.fichiers(flotte) if f.url]) > 1 and len(recus) == 1
    assert all("licence" in q and "Gio" in q for q in questions)
    recus.clear()
    assert modeles.main([], flotte=flotte, dossier=tmp_path, accepter=lambda q: True, recevoir=recevoir) == 0
    assert recus == [] and "Rien n'est téléchargé" in capsys.readouterr().out


# ── Windows, simulé ────────────────────────────────────────────────────────

def _script(commande: list[str]) -> str:
    return base64.b64decode(commande[-1]).decode("utf-16-le")


def test_windows_passe_par_des_taches_de_l_utilisateur(tmp_path, maison):
    faux = Faux()
    ex = _ex(tmp_path, faux, systeme="Windows")
    etapes.integration(ex)
    script = _script(faux.commandes[0])
    assert script.count("Register-ScheduledTask") == len(windows.SERVICES) and "-AtLogOn -User $moi" in script and "-RunLevel Limited" in script
    # Le défaut de Windows arrête une tâche au bout de 72 heures.
    assert "-ExecutionTimeLimit ([TimeSpan]::Zero)" in script and "Disable-ScheduledTask" not in script
    assert "Scripts" in script and "install.sh" not in script


def test_windows_retient_un_demarrage_refuse(tmp_path, maison):
    faux = Faux()
    ex = _ex(tmp_path, faux, systeme="Windows")
    etapes.integration(ex, demarrage=False)
    etapes.integration(ex)          # une mise à jour, sans option
    assert all(_script(c).count("Disable-ScheduledTask") == len(windows.SERVICES) for c in faux.commandes)
    etapes.integration(ex, demarrage=True)
    assert "Disable-ScheduledTask" not in _script(faux.commandes[-1])


def test_un_chemin_windows_avec_apostrophe_reste_dans_sa_chaine():
    assert "'C:\\Users\\L''Hermite\\Hermes'" in windows.script_enregistrer(Path("C:\\Users\\L'Hermite\\Hermes"))


def test_l_interpreteur_du_venv_selon_le_systeme():
    assert python_du_venv(Path("/d"), "Linux") == Path("/d/.venv/bin/python")
    assert python_du_venv(Path("/d"), "Windows") == Path("/d/.venv/Scripts/python.exe")


def test_les_services_windows_restent_sur_la_boucle_locale():
    backend = windows.commande_service("backend", Path("/d"), {})
    frontend = windows.commande_service("frontend", Path("/d"), {})
    assert backend[backend.index("--host") + 1] == frontend[frontend.index("--hostname") + 1] == "127.0.0.1"
    with pytest.raises(ValueError):
        windows.commande_service("autre", Path("/d"), {})


def test_l_amorce_powershell_ne_fait_que_trouver_python_et_passer_la_main():
    brut = (RACINE / "packaging/windows/installer.ps1").read_bytes()
    assert brut.startswith(b"\xef\xbb\xbf")     # sans BOM, PowerShell 5.1 lit l'UTF-8 en cp1252
    texte = brut.decode("utf-8-sig")
    assert "-m installer" in texte and "Invoke-WebRequest" not in texte and "-Verb RunAs" not in texte


def test_verifier_en_json_se_lit(tmp_path, machine_prete, capsys):
    assert cli.main(["verifier", "--json"], ex=_ex(tmp_path, Faux())) == 0
    assert json.loads(capsys.readouterr().out)[0]["nom"] == "Python"
