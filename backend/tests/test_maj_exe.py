"""Mise à jour d'une installation par le `.exe` : ce qui est proposé, reçu, installé, et remis en place si la nouvelle ne répond pas.

Aucun réseau, aucune tâche Windows. Le parcours réel se joue sur Windows (`.github/workflows/windows.yml`)."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import re
import time
from types import SimpleNamespace

import pytest

from backend.maj import centre, composants as c, exe
from installer import maj_windows as mw
from installer import paquet, windows
from installer.systeme import RACINE, Execution


@pytest.fixture
def etat_jetable(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    etat.racine.cache_clear()
    yield tmp_path / "etat"
    etat.racine.cache_clear()


def _release(version, *, pre=False, complete=True, draft=False):
    noms = [exe.NOM_EXE, exe.NOM_FICHE] if complete else [exe.NOM_FICHE]
    return {"tag_name": f"v{version}", "prerelease": pre, "draft": draft,
            "assets": [{"name": n, "browser_download_url": f"https://x/{version}/{n}"} for n in noms]}


def _page(*releases):
    def lire(adresse):
        if adresse.startswith("https://api"):
            return list(releases)
        return {"version": adresse.split("/")[3], "sha256": "a" * 64, "taille": 10, "nouveautes": ["Du neuf"]}
    return lire


def _app(tmp_path, version="2026.12.9.5", depot="a/b"):
    app = tmp_path / "app"
    app.mkdir(exist_ok=True)
    (app / "paquet.json").write_text(json.dumps({"version": version, "commit": "c", "depot": depot}))
    return app


def test_stable_ne_propose_jamais_une_version_d_essai(tmp_path, etat_jetable):
    page = _page(_release("2026.12.25.41", pre=True), _release("2026.12.10.30"), _release("2026.12.30.50", draft=True),
                 _release("2026.12.28.45", complete=False))
    app = _app(tmp_path)
    e = exe.verifier(lire=page, racine=app)
    assert (e.a_jour, e.disponible, e.details) == (False, "2026.12.10.30", ["Du neuf"])
    exe.choisir_canal("essai")
    assert exe.verifier(lire=page, racine=app).disponible == "2026.12.25.41"
    with pytest.raises(ValueError):
        exe.choisir_canal("autre")


def test_une_version_plus_ancienne_n_est_pas_une_mise_a_jour(tmp_path, etat_jetable):
    """`2026.12.9` contre `2026.12.10` : comparées en texte, la plus vieille gagnait."""
    assert exe.verifier(lire=_page(_release("2026.12.8.99")), racine=_app(tmp_path)).a_jour is True
    assert exe.verifier(lire=_page(_release("2026.12.10.1")), racine=_app(tmp_path)).a_jour is False


def test_sans_page_reliee_on_ne_se_dit_pas_a_jour(tmp_path, etat_jetable):
    e = exe.verifier(lire=_page(), racine=_app(tmp_path, depot=""))
    assert e.a_jour is None and "aucune page" in e.erreur


def test_installe_par_le_exe_seul_hermes_os_est_propose(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "chez_l_auteur", lambda: True)
    assert set(c.verificateurs()) == set(c.VERIFICATEURS)
    monkeypatch.setattr(c, "INSTALLATION", _app(tmp_path))
    assert set(c.verificateurs()) == {c.HERMES_OS}


class _Reponse(io.BytesIO):
    status = 200


def test_un_telechargement_coupe_reprend_ou_il_en_etait(tmp_path, monkeypatch):
    contenu = bytes(range(256)) * 9000
    demandes = []
    monkeypatch.setattr(exe.time, "sleep", lambda s: None)

    class Coupe(_Reponse):
        def read(self, n=-1):
            if self.tell():
                raise ConnectionResetError("coupé")
            return super().read(n)

    def ouvrir(requete, timeout):
        plage = requete.get_header("Range")
        demandes.append(plage)
        if not plage:
            return Coupe(contenu)
        r = _Reponse(contenu[int(plage[6:-1]):])
        r.status = 206
        return r

    fiche = {"taille": len(contenu), "sha256": hashlib.sha256(contenu).hexdigest(), "adresse": "https://x/f"}
    recu = exe.telecharger(fiche, tmp_path / "f.exe", lambda m: None, ouvrir=ouvrir)
    assert recu.read_bytes() == contenu
    assert demandes == [None, "bytes=1048576-"]


def test_un_fichier_a_la_mauvaise_empreinte_est_efface(tmp_path):
    fiche = {"taille": 3, "sha256": "0" * 64, "adresse": "https://x/f"}
    with pytest.raises(RuntimeError, match="empreinte"):
        exe.telecharger(fiche, tmp_path / "f.exe", lambda m: None, ouvrir=lambda r, timeout: _Reponse(b"abc"))
    assert not list(tmp_path.iterdir())


@pytest.fixture
def poste(tmp_path):
    """Une installation 1 avec ses données, et un installeur qui pose la 2 en migrant la base."""
    app, donnees, travail = _app(tmp_path, "1"), tmp_path / "donnees", tmp_path / "donnees" / "maj"
    (app / "code.py").write_text("ancien")
    for d in ("db", "config/maj"):
        (donnees / d).mkdir(parents=True)
    travail.mkdir()
    (donnees / "db" / "hermes.db").write_text("schema 1")
    (donnees / "config" / "maj" / "etat.json").write_text("avant")
    installeur = travail / "i.exe"
    installeur.write_bytes(b"exe")
    faits = []

    def installer(_):
        faits.append("installer")
        _app(tmp_path, "2")
        (app / "code.py").write_text("neuf")
        (app / "en_trop.py").write_text("")
        (donnees / "db" / "hermes.db").write_text("schema 2")
        (donnees / "config" / "maj" / "etat.json").write_text("pendant")
        return 0

    g = mw.Gestes(arreter=lambda: faits.append("arreter"), demarrer=lambda: faits.append("demarrer"), installer=installer,
                  reparer=lambda a: faits.append("reparer") or 0, repond=lambda: True)
    ordre = {"op": "o", "app": str(app), "donnees": str(donnees), "exe": str(installeur), "sha256": hashlib.sha256(b"exe").hexdigest(),
             "version": "2", "travail": str(travail), "suivi": str(travail / "suivi.json")}
    return SimpleNamespace(app=app, donnees=donnees, travail=travail, faits=faits, g=g, ordre=ordre, suivi=mw.Suivi(travail / "suivi.json", "o"))


def test_la_nouvelle_version_reste_si_elle_repond(poste):
    assert mw.appliquer(poste.ordre, poste.suivi, poste.g)
    assert (poste.app / "code.py").read_text() == "neuf" and poste.suivi.ok
    assert not (poste.travail / "precedente").exists()


def test_une_version_muette_rend_l_ancienne_et_ses_donnees(poste):
    reponses = iter([False, True])
    poste.g.repond = lambda: next(reponses)
    assert not mw.appliquer(poste.ordre, poste.suivi, poste.g)
    assert (poste.app / "code.py").read_text() == "ancien" and not (poste.app / "en_trop.py").exists()
    assert mw.version_posee(poste.app) == "1"
    assert (poste.donnees / "db" / "hermes.db").read_text() == "schema 1", "l'ancien code ne lit pas une base migrée"
    assert (poste.donnees / "config" / "maj" / "etat.json").read_text() == "pendant", "l'opération en cours serait perdue"
    assert poste.suivi.fini and not poste.suivi.ok and "a été remise" in poste.suivi.message


def test_un_installeur_qui_n_a_rien_pose_n_est_pas_un_succes(poste):
    """Inno Setup rend 0 même quand l'étape finale échoue : la version se lit sur le disque."""
    poste.g.installer = lambda e: 0
    assert not mw.appliquer(poste.ordre, poste.suivi, poste.g)
    assert "pas 2" in poste.suivi.message


def test_un_retour_arriere_rate_garde_la_copie_et_la_nomme(poste):
    poste.g.repond = lambda: False
    assert not mw.appliquer(poste.ordre, poste.suivi, poste.g)
    assert "reparer" in poste.faits
    assert (poste.travail / "precedente" / "app" / "code.py").read_text() == "ancien"
    assert str(poste.travail / "precedente") in poste.suivi.message


def test_une_copie_de_securite_ratee_n_installe_rien(poste):
    def rate(a, b):
        raise OSError("disque")
    poste.g.miroir = rate
    assert not mw.appliquer(poste.ordre, poste.suivi, poste.g)
    assert poste.faits == ["arreter", "demarrer"] and (poste.app / "code.py").read_text() == "ancien"


def test_un_fichier_change_apres_controle_n_est_pas_lance(poste):
    (poste.travail / "i.exe").write_bytes(b"autre")
    assert not mw.appliquer(poste.ordre, poste.suivi, poste.g)
    assert poste.faits == []


def _operation(confiee=True):
    with centre._verrou() as d:
        d["operation"] = {"id": "o", "debut": 1, "composants": [c.HERMES_OS], "statut": "en_cours", "en_cours": c.HERMES_OS,
                          "journal": [], "resultats": {}, "confiee": confiee}


def test_le_backend_revenu_reprend_le_resultat(etat_jetable, monkeypatch):
    monkeypatch.setattr(exe, "fiche_installee", lambda racine=None: {"version": "2"})
    monkeypatch.setattr(centre, "verifier", lambda ids: None)
    _operation()
    s = mw.Suivi(exe.dossier() / "suivi.json", "o")
    s.noter("Arrêt")
    centre.reprendre_apres_redemarrage()
    centre.relever_exe()
    centre.relever_exe()
    op = centre.lire()["operation"]
    assert op["statut"] == "en_cours" and [j["message"] for j in op["journal"]] == ["Arrêt"]
    s.finir(True, "version 2 installée")
    centre.relever_exe()
    assert centre.lire()["operation"]["statut"] == "terminee"


@pytest.mark.parametrize("ecrit", [True, False])
def test_un_programme_mort_ne_laisse_pas_l_operation_en_cours(etat_jetable, monkeypatch, ecrit):
    import os

    monkeypatch.setattr(exe, "fiche_installee", lambda racine=None: {"version": "2"})
    monkeypatch.setattr(centre, "verifier", lambda ids: None)
    _operation()
    if ecrit:
        mw.Suivi(exe.dossier() / "suivi.json", "o").noter("Arrêt")
        vieux = time.time() - 600
        os.utime(exe.dossier() / "suivi.json", (vieux, vieux))
    centre.relever_exe()
    assert centre.lire()["operation"]["statut"] == "echouee"


def test_la_tache_part_du_programme_copie_et_la_desinstallation_la_retire(tmp_path):
    script = windows.script_mise_a_jour(tmp_path / "l'outil", tmp_path / "ordre.json")
    assert "l''outil" in script and "pythonw.exe" in script and "Start-ScheduledTask" in script
    assert "'maj'" in windows.script_retirer()


@pytest.mark.parametrize("marque, relance", [(None, False), (paquet.AGENT_COMMIT, False), ("ancien", True)])
def test_l_agent_que_nous_avons_pose_suit_la_version_testee(tmp_path, monkeypatch, marque, relance):
    monkeypatch.setattr(paquet.etapes, "dossier_donnees", lambda: tmp_path)
    monkeypatch.setattr(paquet, "agent", lambda ex, accueil: SimpleNamespace(etat=paquet.OK, detail=""))
    lances = []
    monkeypatch.setattr(Execution, "lancer", lambda self, cmd, **k: lances.append(cmd) or 0)
    if marque:
        (tmp_path / "agent-installe.txt").write_text(marque)
    paquet.installer_agent(Execution(racine=tmp_path, oui=True), accueil=tmp_path)
    assert bool(lances) is relance


def test_la_mise_a_jour_tourne_sans_le_reste_de_hermes_os(tmp_path):
    """Elle part d'une copie de `installer/` seul : `installer/__init__.py` importait `backend` et l'arrêtait aussitôt (2026-12-25)."""
    import shutil
    import subprocess
    import sys

    shutil.copytree(RACINE / "installer", tmp_path / "installer", ignore=shutil.ignore_patterns("__pycache__"))
    r = subprocess.run([sys.executable, "-I", "-S", "-c", f"import sys; sys.path.insert(0, {str(tmp_path)!r}); import installer.maj_windows as m; print(m.__file__)"],
                       capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0 and str(tmp_path) in r.stdout, r.stderr


def test_une_premiere_installation_cree_le_dossier_de_donnees(tmp_path, monkeypatch):
    """Rien n'existe encore sous %LOCALAPPDATA%/HermesOS : écrire la marque de l'agent y arrêtait tout (2026-12-25)."""
    donnees = tmp_path / "Local" / "HermesOS"
    monkeypatch.setattr(paquet.etapes, "dossier_donnees", lambda: donnees)
    etats = iter(["absent", paquet.OK])
    monkeypatch.setattr(paquet, "agent", lambda ex, accueil: SimpleNamespace(etat=next(etats), detail=""))
    monkeypatch.setattr(Execution, "lancer", lambda self, cmd, **k: 0)
    paquet.installer_agent(Execution(racine=tmp_path, oui=True), accueil=tmp_path)
    assert (donnees / "agent-installe.txt").read_text() == paquet.AGENT_COMMIT


def test_les_nouveautes_ne_nomment_personne(tmp_path):
    spec = importlib.util.spec_from_file_location("publier", RACINE / "packaging" / "windows" / "publier.py")
    publier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(publier)
    publier.INTERDITS = re.compile("Alex")
    diff = "+## Une forge (2026-12-25)\n+## L'essai de Alex (2026-12-24)\n ## Ancien\n+texte\n"
    assert publier.nouveautes(diff) == ["Une forge"]
    assert publier.nouveautes("") == ["Corrections et améliorations internes"]
    f = tmp_path / "i.exe"
    f.write_bytes(b"abc")
    assert publier.fiche(f, "1", "c", "")["taille"] == 3


def test_un_exe_recu_passe_par_la_meme_mise_a_jour(tmp_path, monkeypatch):
    """Relancé à la main, un nouveau `.exe` n'a ni copie de l'ancienne version ni retour arrière (2026-12-27)."""
    app, maison = tmp_path / "app", tmp_path / "maison"
    (maison / "Downloads").mkdir(parents=True)
    app.mkdir()
    (app / "paquet.json").write_text('{"version": "2026.12.26.1", "depot": ""}')
    vieux, neuf = (maison / "Downloads" / f"HermesOS-Installation{s}.exe" for s in ("", " (1)"))
    vieux.write_bytes(b"vieux")
    neuf.write_bytes(b"neuf")
    connues = {vieux: "2026.12.26.1", neuf: "2026.12.27.2"}
    trouvee = exe.recue(app, accueil=maison, versions=lambda fs: {f: connues[f] for f in fs})
    assert trouvee == ("2026.12.27.2", neuf)
    assert exe.recue(app, accueil=maison, versions=lambda fs: {vieux: "2026.12.26.1"}) is None
    monkeypatch.setattr(exe, "recue", lambda racine: trouvee)
    e = exe.verifier(racine=app)
    assert e.a_jour is False and e.disponible == "2026.12.27.2" and "pas signé" in e.details[0]
    monkeypatch.setattr(exe, "dossier", lambda: tmp_path)
    ordres = []
    monkeypatch.setattr(exe, "preparer", lambda op, fiche, fichier, *, racine: ordres.append((fiche, fichier.read_bytes())) or tmp_path / "ordre.json")
    monkeypatch.setattr(exe.subprocess, "run", lambda *a, **k: type("R", (), {"returncode": 0})())
    exe.lancer("op", lambda m: None, version_attendue="2026.12.27.2", racine=app)
    import hashlib

    assert ordres == [({"version": "2026.12.27.2", "sha256": hashlib.sha256(b"neuf").hexdigest()}, b"neuf")]
    monkeypatch.setattr(exe, "recue", lambda racine: None)
    assert "Téléchargements" in exe.verifier(racine=app).erreur
