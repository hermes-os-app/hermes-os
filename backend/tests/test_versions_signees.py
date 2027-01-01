"""Hermes OS se met à jour chez les autres depuis le PC de l'auteur (demandé le 2026-12-28).

Ce qui est en jeu : une copie installée exécute ce qu'elle reçoit. Ces essais tiennent les verrous (signature, bouton réservé à
l'auteur, serveur muet) et le paquet léger de bout en bout, sans réseau extérieur ni tâche Windows."""
from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import threading
import urllib.error
import urllib.request
import zipfile
from types import SimpleNamespace

import pytest

from backend.maj import centre, composants as c, controles, exe, publication, serveur_versions, versions_signees as vs
from installer import etapes, maj_windows as mw


@pytest.fixture
def auteur(tmp_path, monkeypatch):
    """Un PC d'auteur jetable : sa clé, son dépôt d'un commit, son adresse."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    from backend.core import etat

    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    etat.racine.cache_clear()
    cle = Ed25519PrivateKey.generate()
    d = publication.dossier()
    (d / "cle_privee.pem").write_bytes(cle.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    (d / "secret").write_text("s" * 43)
    publique = tmp_path / "publique.txt"
    publique.write_text(base64.b64encode(publication._moitie_publique(cle)).decode())
    monkeypatch.setattr(vs, "CLE_PUBLIQUE", publique)
    depot = tmp_path / "depot"
    depot.mkdir()
    for nom, texte in {"backend/neuf.py": "v = 2\n", "frontend/page.tsx": "neuf", "installer/paquet.py": "", "requirements.txt": "a==2\n"}.items():
        (depot / nom).parent.mkdir(exist_ok=True)
        (depot / nom).write_text(texte)
    git = ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(depot)]
    for a in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "un"]):
        subprocess.run([*git, *a], check=True)
    monkeypatch.setattr(publication, "INSTALLATION", depot)
    vrai, publier = _paquet_reel()
    monkeypatch.setattr(vrai, "recevoir", lambda adresse, sha: b"agent")
    monkeypatch.setattr(publication, "_outils_paquet", lambda: (vrai, publier))
    monkeypatch.setattr(publication, "composants_essayes", lambda: {})
    monkeypatch.setattr(publication, "composants_livres", lambda: {})
    monkeypatch.setattr(publication, "adresse", lambda: "https://pc/versions/" + "s" * 43)
    yield SimpleNamespace(cle=cle, depot=depot, git=git, tmp=tmp_path)
    etat.racine.cache_clear()


def _paquet_reel():
    import sys

    from installer.systeme import RACINE

    chemin = str(RACINE / "packaging" / "windows")
    if chemin not in sys.path:
        sys.path.insert(0, chemin)
    import assembler
    import publier

    return assembler, publier


def _interface(cible):
    n = cible / "frontend" / ".next"
    n.mkdir()
    (n / "BUILD_ID").write_text("neuf")
    (n / "hermes-empreinte").write_text(etapes.empreinte_frontend(cible))
    (cible / "frontend" / "node_modules").mkdir()
    (cible / "frontend" / "node_modules" / "gros.js").write_text("ne part pas")


def _tout_vert(commit, version, noter, *, deja_verts=False, precedente=None):
    """Les vrais contrôles durent des minutes ; leur branchement se vérifie plus bas."""


def _publier(auteur):
    return publication.fabriquer(lambda m: None, construire=_interface, atelier=auteur.tmp / "atelier", controler=_tout_vert)


@pytest.fixture
def serveur():
    s = serveur_versions.Serveur(publication.versions(), "s" * 43)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()
    s.server_close()


# ── La signature ─────────────────────────────────────────────────────────

FICHE = {"version": "2027.1.1.10", "sha256": "a" * 64, "taille": 5}


def test_une_version_signee_par_un_autre_n_est_ni_proposee_ni_telechargee(auteur, tmp_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    texte = json.dumps(FICHE)
    fausse = {"fiche": texte, "signature": base64.b64encode(Ed25519PrivateKey.generate().sign(texte.encode())).decode()}
    app = _app(tmp_path)
    e = exe.verifier(lire=lambda a: fausse, racine=app)
    assert e.a_jour is None and not e.disponible and "pas signée" in e.erreur


@pytest.mark.parametrize("abime", [lambda x: {**x, "fiche": x["fiche"].replace("2027", "2028")}, lambda x: {"fiche": x["fiche"]},
                                   lambda x: {**x, "signature": "é"}, lambda x: [], lambda x: None, lambda x: {**x, "fiche": 3}])
def test_une_fiche_retouchee_est_refusee(auteur, abime):
    with pytest.raises(vs.SignatureInvalide):
        vs.ouvrir(abime(publication.signer(FICHE)), vs.cle_publique())


def test_la_cle_livree_est_une_cle_et_la_privee_n_est_pas_dans_le_depot():
    from installer.systeme import RACINE

    assert len(vs.cle_publique(RACINE / "config" / "publication_cle_publique.txt")) == 32
    suivis = subprocess.run(["git", "grep", "-lE", "BEGIN (OPENSSH |ED25519 )?PRIVATE KEY", "--", "config", "backend/maj"], cwd=RACINE,
                            capture_output=True, text=True).stdout
    assert not suivis.strip()


# ── Le bouton n'existe que chez l'auteur ─────────────────────────────────

def test_publier_n_existe_pas_sans_la_cle_de_l_auteur(auteur):
    from fastapi import HTTPException

    from backend.maj import routes

    assert publication.est_l_auteur() and c.chez_l_auteur()
    # Une clé fabriquée par quelqu'un d'autre : bien une clé, pas la bonne.
    autre = auteur.tmp / "autre.txt"
    autre.write_text(base64.b64encode(b"x" * 32).decode())
    vs.CLE_PUBLIQUE = autre
    assert not publication.est_l_auteur() and not c.chez_l_auteur()
    with pytest.raises(HTTPException) as refus:
        routes._publication()
    assert refus.value.status_code == 404


def test_le_code_de_publication_ne_part_pas_dans_le_paquet():
    assembler, _ = _paquet_reel()
    partent = assembler.liste()
    assert "backend/maj/versions_signees.py" in partent and "config/publication_cle_publique.txt" in partent
    assert not {"backend/maj/publication.py", "backend/maj/serveur_versions.py", "backend/maj/controles.py"} & set(partent)


# ── Le serveur, joignable d'Internet ─────────────────────────────────────

def test_le_serveur_ne_rend_que_les_versions_et_seulement_avec_le_secret(auteur, serveur):
    (publication.versions() / "derniere.json").write_text("{}")
    (publication.versions() / "note.txt").write_text("privé")
    s = "s" * 43
    assert urllib.request.urlopen(f"{serveur}/{s}/derniere.json").read() == b"{}"
    for chemin in ("/", "/derniere.json", f"/{'t' * 43}/derniere.json", f"/{s}/note.txt", f"/{s}/", f"/{s}/../config/publication/cle_privee.pem",
                   f"/{s}/..%2fconfig%2fpublication%2fcle_privee.pem", f"/{s}/2027.1.1.1.zip"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(serveur + chemin)
        assert e.value.code == 404 and e.value.read() == b"", chemin


def test_le_serveur_s_arrete_quand_personne_ne_demande(auteur, monkeypatch):
    s = serveur_versions.Serveur(publication.versions(), "s" * 43)
    assert not s.au_repos()
    s._vue -= serveur_versions.REPOS_S + 1
    with s:
        assert not s.au_repos(), "un téléchargement lent n'est pas du repos"
    s._vue -= serveur_versions.REPOS_S + 1
    assert s.au_repos()
    s.server_close()


# ── De la publication à l'installation ───────────────────────────────────

def _app(tmp_path, version="2026.12.27.1", source="https://pc/versions/secret"):
    app = tmp_path / "app"
    for nom, texte in {"backend/ancien.py": "v = 1\n", "frontend/page.tsx": "ancien", "frontend/retiree.tsx": "x",
                       "frontend/node_modules/lib.js": "garde", "installer/paquet.py": "", "roues/a-1.whl": "x", "requirements.txt": "a==1\n",
                       "config/a-moi.yaml": "garde", ".env": "garde", ".venv/python": "garde", "outils/python/python.exe": "garde"}.items():
        (app / nom).parent.mkdir(parents=True, exist_ok=True)
        (app / nom).write_text(texte)
    (app / "paquet.json").write_text(json.dumps({"version": version, "source": source}))
    return app


def test_une_version_publiee_arrive_et_s_installe(auteur, serveur, tmp_path, monkeypatch):
    source = f"{serveur}/{'s' * 43}"
    monkeypatch.setattr(publication, "adresse", lambda: source)
    fiche = _publier(auteur)
    app = _app(tmp_path, source=source)
    vu = exe.verifier(racine=app)
    assert vu.a_jour is False and vu.disponible == fiche["version"] and vu.details
    recu = exe.telecharger(vs.derniere(source, lire=exe._json), tmp_path / vs.NOM_PAQUET, lambda m: None)

    donnees, travail = tmp_path / "donnees", tmp_path / "travail"
    (donnees / "db").mkdir(parents=True), travail.mkdir()
    ordre = {"op": "o", "app": str(app), "donnees": str(donnees), "exe": str(recu), "sha256": fiche["sha256"], "version": fiche["version"],
             "travail": str(travail), "suivi": str(travail / "suivi.json")}
    faits = []
    g = mw.Gestes(arreter=lambda: None, demarrer=lambda: None, installer=lambda e: pytest.fail("ce n'est pas un .exe"),
                  reparer=lambda a: faits.append(a) or 0, repond=lambda: True)
    assert mw.appliquer(ordre, mw.Suivi(travail / "suivi.json", "o"), g)
    assert faits == [app], "la mise en route de la nouvelle version doit tourner"
    assert (app / "backend/neuf.py").exists() and not (app / "backend/ancien.py").exists() and not (app / "frontend/retiree.tsx").exists()
    for garde in ("frontend/node_modules/lib.js", "config/a-moi.yaml", ".env", ".venv/python", "outils/python/python.exe"):
        assert (app / garde).read_text() == "garde", garde
    assert not (app / "roues").exists(), "les anciennes bibliothèques empêcheraient de recevoir les nouvelles"
    assert not (app / "frontend/node_modules/gros.js").exists()
    assert (app / "frontend/.next/hermes-empreinte").read_text() == etapes.empreinte_frontend(app), "le cockpit serait reconstruit chez l'utilisateur"
    assert exe.verifier(racine=app).a_jour is True


def test_une_version_muette_rend_l_ancienne(auteur, tmp_path):
    fiche = _publier(auteur)
    app, travail = _app(tmp_path), tmp_path / "travail"
    travail.mkdir()
    ordre = {"op": "o", "app": str(app), "donnees": str(tmp_path / "vide"), "exe": str(publication.versions() / f"{fiche['version']}.zip"),
             "sha256": fiche["sha256"], "version": fiche["version"], "travail": str(travail), "suivi": str(travail / "suivi.json")}
    reponses = iter([False, True])
    suivi = mw.Suivi(travail / "suivi.json", "o")
    assert not mw.appliquer(ordre, suivi, mw.Gestes(arreter=lambda: None, demarrer=lambda: None, reparer=lambda a: 0, repond=lambda: next(reponses)))
    assert (app / "backend/ancien.py").exists() and not (app / "backend/neuf.py").exists() and (app / "roues/a-1.whl").exists()
    assert mw.version_posee(app) == "2026.12.27.1" and "a été remise" in suivi.message


def test_une_version_qui_ne_demarre_pas_le_dit_avec_des_mots(auteur, tmp_path):
    """Vu sur Windows le 2026-12-28 : « l'installeur a rendu 1 », alors qu'aucun installeur n'avait tourné."""
    fiche = _publier(auteur)
    app, travail = _app(tmp_path), tmp_path / "travail"
    travail.mkdir()
    ordre = {"op": "o", "app": str(app), "donnees": str(tmp_path / "vide"), "exe": str(publication.versions() / f"{fiche['version']}.zip"),
             "sha256": fiche["sha256"], "version": fiche["version"], "travail": str(travail), "suivi": str(travail / "suivi.json")}
    suivi = mw.Suivi(travail / "suivi.json", "o")
    assert not mw.appliquer(ordre, suivi, mw.Gestes(arreter=lambda: None, demarrer=lambda: None, reparer=lambda a: 1, repond=lambda: True))
    assert suivi.message.startswith("la nouvelle version n'a pas démarré") and mw.version_posee(app) == "2026.12.27.1"


@pytest.mark.parametrize("nom", ["../dehors.py", "/etc/x", "C:/x", "a\\..\\b", "frontend/node_modules/x.js"])
def test_un_paquet_ne_sort_pas_de_son_dossier(tmp_path, nom):
    app = _app(tmp_path)
    with zipfile.ZipFile(tmp_path / "p.zip", "w") as z:
        for n in ("paquet.json", "requirements.txt", "installer/paquet.py", nom):
            z.writestr(n, "x")
    with pytest.raises(mw.MajEchouee):
        mw.poser_code(app, tmp_path / "p.zip")
    assert (app / "backend/ancien.py").exists(), "rien ne doit être effacé avant le contrôle"


def test_un_pc_eteint_n_est_pas_une_panne(auteur, tmp_path, monkeypatch):
    def eteint(adresse):
        raise urllib.error.URLError("refusé")

    e = exe.verifier(lire=eteint, racine=_app(tmp_path, source="https://pc/x/TRES-SECRET"))
    assert e.reessayer and not e.erreur and e.a_jour is None and "TRES-SECRET" not in json.dumps(e.to_dict())
    monkeypatch.setattr(c, "VERIFICATEURS", {})
    centre.verifier(verificateurs={c.HERMES_OS: lambda: e})
    assert centre._a_reessayer()


# ── Ce qui ne doit pas être publié ───────────────────────────────────────

def test_un_travail_non_enregistre_ou_deja_publie_ne_part_pas(auteur):
    _publier(auteur)
    with pytest.raises(RuntimeError, match="rien de nouveau"):
        _publier(auteur)
    (auteur.depot / "backend/neuf.py").write_text("en cours")
    with pytest.raises(RuntimeError, match="modifiés"):
        _publier(auteur)


def test_un_nom_reste_dans_l_interface_arrete_tout(auteur):
    def construire(cible):
        _interface(cible)
        (cible / "frontend/.next/trace.json").write_text('{"jeton": "gh' + 'p_' + "a1B2" * 9 + '"}')

    with pytest.raises(RuntimeError, match="données personnelles"):
        publication.fabriquer(lambda m: None, construire=construire, atelier=auteur.tmp / "atelier")
    assert not publication.derniere() and not list(publication.versions().glob("*.zip")) and not (auteur.tmp / "atelier").exists()


def test_un_controle_rouge_ne_publie_rien(auteur):
    """2026-12-29 : la première mise à jour reçue par un autre PC y a cassé un onglet du Studio. Rien ne l'avait essayée avant."""
    vus = []

    def rouge(commit, version, noter, *, deja_verts, precedente=None):
        vus.append((commit / "backend/neuf.py").is_file() and (version / "frontend/.next/BUILD_ID").is_file() and not deja_verts)
        raise controles.ControleRouge("un écran ne s'affiche pas")

    with pytest.raises(RuntimeError, match="ne s'affiche pas"):
        publication.fabriquer(lambda m: None, construire=_interface, atelier=auteur.tmp / "atelier", controler=rouge)
    assert vus == [True], "le contrôle voit le commit et la version construite"
    assert not publication.derniere() and not list(publication.versions().glob("*")) and not publication._verts()


def test_le_bouton_passe_par_les_controles():
    import inspect

    assert inspect.signature(publication.fabriquer).parameters["controler"].default is controles.controler


def test_l_essai_a_blanc_ne_publie_rien_et_le_vrai_clic_ne_rejoue_pas_les_tests(auteur):
    publication.fabriquer(lambda m: None, construire=_interface, atelier=auteur.tmp / "atelier", controler=_tout_vert, essai=True)
    assert not publication.derniere() and not list(publication.versions().glob("*"))
    vus = []
    publication.fabriquer(lambda m: None, construire=_interface, atelier=auteur.tmp / "atelier",
                          controler=lambda c, v, n, *, deja_verts, precedente: vus.append(deja_verts))
    assert vus == [True] and publication.derniere()["version"]


def test_ce_que_l_essai_ecrit_dans_la_version_ne_part_pas(auteur):
    def salir(commit, version, noter, *, deja_verts, precedente=None):
        (version / "laisse_par_l_essai.txt").write_text("non", encoding="utf-8")

    fiche = publication.fabriquer(lambda m: None, construire=_interface, atelier=auteur.tmp / "atelier", controler=salir)
    with zipfile.ZipFile(publication.versions() / f"{fiche['version']}.zip") as z:
        assert "backend/neuf.py" in z.namelist() and "laisse_par_l_essai.txt" not in z.namelist()


def test_un_rouge_est_nomme_et_un_vert_se_tait(tmp_path):
    import sys

    dire = [sys.executable, "-c", "print('FAILED backend/tests/test_x.py::test_y - assert 1 == 2'); raise SystemExit(1)"]
    assert controles._lancer("tests", dire, tmp_path) == "tests : FAILED backend/tests/test_x.py::test_y - assert 1 == 2"
    assert controles._lancer("tests", [sys.executable, "-c", "print('ok')"], tmp_path) == ""


def test_toute_la_suite_est_rejouee_sans_en_oublier():
    from installer.systeme import RACINE

    lances = [a for _, argv, _ in controles.serveur(RACINE) for a in argv if a.endswith(".py")]
    attendus = [f.relative_to(RACINE).as_posix() for f in (RACINE / "backend/tests").rglob("test_*.py")]
    assert sorted(lances) == sorted(attendus) and controles.serveur(RACINE)[-1][1][-1] == "tests"


def test_un_banc_en_cours_repousse_la_publication(auteur, monkeypatch):
    monkeypatch.setattr(publication, "_banc_en_cours", lambda: True)
    monkeypatch.setattr(publication.subprocess, "run", _git_seulement(publication.subprocess.run))
    with pytest.raises(RuntimeError, match="un banc de modèles tourne"):
        publication.lancer()


def _git_seulement(vrai):
    def run(argv, **k):
        assert argv[0] == "git", f"rien ne doit partir : {argv}"
        return vrai(argv, **k)
    return run


def test_l_empreinte_du_script_de_l_agent_suit_la_version_de_l_agent():
    """2026-12-29 : l'agent était passé en 1.1.2 sans son empreinte, et la première publication s'est arrêtée là."""
    from installer.paquet import AGENT_COMMIT

    assembler, _ = publication._outils_paquet()
    assert assembler.AGENT_SHA_RELEVEE_POUR == AGENT_COMMIT, "relever aussi AGENT_SHA (packaging/windows/assembler.py)"


def test_un_outil_du_paquet_qui_s_arrete_dit_pourquoi_a_l_ecran(auteur, monkeypatch):
    def arret(_noter):
        raise SystemExit("empreinte différente de celle attendue")

    monkeypatch.setattr(publication, "fabriquer", arret)
    monkeypatch.setattr(publication.sys, "argv", ["publication", "fabriquer"])
    assert publication.main() == 1
    assert publication._suivi()["message"] == "empreinte différente de celle attendue"


def test_deux_publications_le_meme_jour_se_suivent():
    import time

    jour = time.strptime("2026-12-28", "%Y-%m-%d")
    assert publication.prochaine("", jour) == "2026.12.28.10"
    assert publication.prochaine("2026.12.28.10", jour) == "2026.12.28.11"
    assert publication.prochaine("2026.12.27.14", jour) == "2026.12.28.10"
    assert exe.rang("2026.12.28.10") > exe.rang("2026.12.28.2")


def test_l_empreinte_du_cockpit_est_la_meme_ecrite_par_linux_et_lue_par_windows(tmp_path):
    """Elle hachait `frontend\\page.tsx` d'un côté, `frontend/page.tsx` de l'autre, dans l'ordre de chaque système."""
    for nom in ("frontend/B.ts", "frontend/a.ts"):
        (tmp_path / nom).parent.mkdir(exist_ok=True)
        (tmp_path / nom).write_text(nom)
    attendu = hashlib.sha1(b"".join(n.encode() + b"\0" + n.encode() for n in ("frontend/B.ts", "frontend/a.ts"))).hexdigest()
    assert etapes.empreinte_frontend(tmp_path) == attendu


def test_une_coupure_qui_perd_des_donnees_retient_la_version(tmp_path, monkeypatch):
    sortie = "coupure 1 : repart en 3.4 s, 12 écritures confirmées, 1 défaut(s)\ncoupure 1 : tâche confirmé puis perdu : tâchbaaaaa\n"
    vus = []
    monkeypatch.setattr(controles.subprocess, "run",
                        lambda argv, **k: vus.append(argv) or SimpleNamespace(returncode=1, stdout=sortie, stderr=""))
    with pytest.raises(controles.ControleRouge, match="tâche confirmé puis perdu"):
        controles.coupures(tmp_path, tmp_path / "avant", lambda m: None)
    assert vus[0][-1] == str(tmp_path / "avant"), "l'aller-retour se fait avec la version que les autres ont installée"
