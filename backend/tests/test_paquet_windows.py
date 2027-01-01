"""Le `.exe` : ce qui part, le moteur choisi, et l'ordre de l'installation. Le vrai essai tourne sur Windows
(`.github/workflows/windows.yml`) ; ici, ce qui se voit sans Windows."""
from __future__ import annotations

import importlib.util
import re
import zipfile
from pathlib import Path

import pytest

from backend.runtime.resources.materiel import AMD, GIO, NVIDIA, Carte, Materiel
from installer import moteurs_windows as mw
from installer import paquet
from installer.systeme import RACINE, EtapeEchouee, Execution

_spec = importlib.util.spec_from_file_location("assembler", RACINE / "packaging" / "windows" / "assembler.py")
assembler = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(assembler)


def _machine(constructeur=None) -> Materiel:
    champs = {f: None for f in Carte.__dataclass_fields__}
    cartes = (Carte(**{**champs, "constructeur": constructeur, "modele": "essai", "vram_totale": 12 * GIO}),) if constructeur else ()
    return Materiel("Windows", "AMD64", "essai", 8, 32 * GIO, 20 * GIO, cartes)


def test_rien_de_personnel_ne_part(tmp_path):
    """Le paquet va chez quelqu'un d'autre : ni les noms de `prive/`, ni ce dossier, n'y ont leur place (2026-12-23)."""
    assert assembler.copier(tmp_path) == []
    partis = {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file()}
    assert "backend/main.py" in partis and "installer/paquet.py" in partis
    assert not [p for p in partis if p.startswith(("docs/utilisateur", ".scratch", "experiments", "backend/tests", ".claude", "prive"))]


def test_une_mention_personnelle_nouvelle_arrete_l_assemblage(tmp_path, monkeypatch):
    (tmp_path / "source" / "config").mkdir(parents=True)
    (tmp_path / "source" / "config" / "x.yaml").write_text("chez: Rochefort\n", encoding="utf-8")
    monkeypatch.setattr(assembler, "liste", lambda racine: ["config/x.yaml"])
    monkeypatch.setattr(assembler, "INTERDITS", re.compile("Rochefort"))
    assert assembler.copier(tmp_path / "cible", tmp_path / "source") == ["config/x.yaml:1: Rochefort"]


@pytest.mark.parametrize("carte, cuda, attendu", [
    (NVIDIA, (13, 1), "cuda-13.5"), (NVIDIA, (12, 8), "cuda-12.4"), (NVIDIA, (11, 4), "vulkan"), (NVIDIA, (0, 0), "vulkan"),
    (AMD, (0, 0), "vulkan"), (None, (0, 0), "cpu")])
def test_le_moteur_suit_la_carte_et_son_pilote(carte, cuda, attendu):
    assert mw.choisir_archive(_machine(carte), cuda) == attendu


def test_la_version_du_pilote_se_lit_dans_nvidia_smi():
    assert mw.version_cuda("| NVIDIA-SMI 581.29   Driver Version: 581.29   CUDA Version: 13.1 |") == (13, 1)
    assert mw.version_cuda(None) == (0, 0)


def test_un_moteur_qui_ne_se_lance_pas_ne_remplace_pas_l_ancien(tmp_path):
    cible = tmp_path / "llama.cpp"
    cible.mkdir()
    (cible / "llama-server.exe").write_text("ancien")

    def recevoir(f, dossier, *, url):
        dossier.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dossier / f.local, "w") as z:
            z.writestr("llama-server.exe", "neuf")
        return dossier / f.local

    with pytest.raises(mw.TelechargementRefuse):
        mw.installer("cpu", cible, recevoir=recevoir, verifier=lambda b: False)
    assert (cible / "llama-server.exe").read_text() == "ancien"
    mw.installer("cpu", cible, recevoir=recevoir, verifier=lambda b: True)
    assert (cible / "llama-server.exe").read_text() == "neuf"


def test_l_agent_va_la_ou_hermes_os_le_cherche(tmp_path):
    """Son installeur le pose par défaut dans %LOCALAPPDATA%\\hermes : le backend aurait refusé de démarrer."""
    mots = paquet.commande_agent(tmp_path, Path("C:/Users/x"))
    assert mots[mots.index("-InstallDir") + 1] == str(Path("C:/Users/x") / ".hermes" / "hermes-agent")
    assert mots[mots.index("-Commit") + 1] == paquet.AGENT_COMMIT and "-NoGatewayService" in mots


def test_un_agent_installe_ailleurs_est_un_echec_dit(tmp_path):
    class Fini:
        returncode = 0

    ex = Execution(oui=True, racine=tmp_path, systeme="Windows", lancer_processus=lambda *a, **k: Fini())
    with pytest.raises(EtapeEchouee, match="introuvable"):
        paquet.installer_agent(ex, accueil=tmp_path)


def test_la_fenetre_d_installation_connait_chaque_etape():
    """Les repères partent de Python, la fenêtre les lit : un numéro oublié la figerait sans rien dire."""

    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    code = (RACINE / "installer" / "paquet.py").read_text(encoding="utf-8")
    envoyes = set(re.findall(r"repere\((\d)\)", code))
    assert envoyes == set(re.findall(r"^\s+(\d): WizardForm", iss, re.MULTILINE)) == {"1", "2", "3", "4", "5"}
    from backend.installation.registre import LOTS

    assert set(re.findall(r"--lot (\w+)'", iss)) == set(LOTS)


def test_les_certificats_livres_servent_a_python(tmp_path):
    """Sur un Windows neuf, Python n'en a aucun : chaque téléchargement échouait (machine virtuelle, 2026-12-25)."""
    import ssl
    import sys

    sys.path.insert(0, str(RACINE / "packaging" / "windows"))
    import assembler

    contexte = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    contexte.load_verify_locations(str(assembler.certificats()))
    assert contexte.cert_store_stats()["x509_ca"] > 50
    code = (RACINE / "installer" / "__init__.py").read_text(encoding="utf-8")
    assembleur = (RACINE / "packaging" / "windows" / "assembler.py").read_text(encoding="utf-8")
    assert '"outils" / "cacert.pem"' in code and 'ici / "cacert.pem"' in assembleur


def test_les_bibliotheques_de_microsoft_vont_a_cote_de_chaque_programme(tmp_path):
    """Un Windows neuf n'a pas Visual C++ : `llama-server` ne se lançait pas, aucun modèle n'aurait répondu (2026-12-25)."""
    from installer.bibliotheques import NOMS, poser

    source, prog = tmp_path / "vc", tmp_path / "prog"
    (prog / "bin").mkdir(parents=True)
    (prog / "doc").mkdir()
    source.mkdir()
    for nom in NOMS:
        (source / nom).write_bytes(b"neuve")
    (prog / "bin" / "llama-server.exe").write_bytes(b"")
    (prog / "bin" / "msvcp140.dll").write_bytes(b"celle du programme")
    assert poser(prog, source=source) == len(NOMS) - 1
    assert (prog / "bin" / "msvcp140.dll").read_bytes() == b"celle du programme"
    assert (prog / "bin" / "vcruntime140_1.dll").is_file() and not list((prog / "doc").iterdir())
    assert poser(prog, source=tmp_path / "absent") == 0
    for f in ("installer/moteurs_windows.py", "installer/studio_windows.py", "packaging/windows/strata_qwen4.py"):
        assert "poser(" in (RACINE / f).read_text(encoding="utf-8"), f


def test_le_cmd_garde_ses_fins_de_ligne_windows():
    """`cmd.exe` se perd dans un fichier à fins de ligne Unix ; un script d'édition les a converties le 2026-12-25."""
    octets = (RACINE / "packaging" / "windows" / "hermes-os.cmd").read_bytes()
    assert octets.count(b"\n") == octets.count(b"\r\n") > 0


def test_les_scripts_powershell_portent_la_marque_utf8():
    """Sans elle, Windows PowerShell 5.1 les lit en cp1252 et le premier tiret long ferme une chaîne."""
    for nom in ("controle.ps1", "essai.ps1", "outils.ps1"):
        assert (RACINE / "packaging" / "windows" / nom).read_bytes().startswith(b"\xef\xbb\xbf"), nom


def test_les_scripts_de_l_installeur_quittent_le_powershell_32_bits():
    """Le .exe est un programme 32 bits, son PowerShell aussi : wsl.exe, nvidia-smi.exe et le dossier de Docker y sont cachés. WSL et Docker ont été
    notés « échec » sur un Windows neuf alors que les mêmes scripts passaient lancés à la main (2027-01-01)."""
    dossier = RACINE / "packaging" / "windows"
    iss = (dossier / "HermesOS.iss").read_text(encoding="utf-8-sig")
    lances = set(re.findall(r"\{tmp\}\\(\w+\.ps1)", iss))
    assert lances == {"controle.ps1", "outils.ps1"}
    for nom in lances:
        lignes = (dossier / nom).read_text(encoding="utf-8-sig").splitlines()
        debut = next(i for i, ligne in enumerate(lignes) if ligne.startswith("param("))
        relance = next(i for i, ligne in enumerate(lignes) if ligne.startswith("if ($env:PROCESSOR_ARCHITEW6432)"))
        assert all(ligne.startswith("#") for ligne in lignes[debut + 1:relance]), f"{nom} : rien ne doit tourner en 32 bits avant la relance"
        assert "Sysnative" in "\n".join(lignes[relance:relance + 7]), nom
        # Chaque paramètre suit, sinon la relance perd ce que l'installeur a demandé.
        for parametre in re.findall(r"\[string\]\$(\w+)", lignes[debut]):
            assert f"'-{parametre}'" in "\n".join(lignes[relance:relance + 7]), f"{nom} : -{parametre}"


def test_docker_manquant_se_dit_a_la_fin():
    """L'assistant annonçait « Hermes OS est prêt » après l'échec de WSL et de Docker (2027-01-01)."""
    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    for repere in ("echec|wsl", "echec|docker", "(CurPageID = wpFinished) and OutilsRates", "fr.FinishedRestartLabel=", "en.FinishedRestartLabel=", "--sans-ouvrir"):
        assert repere in iss, repere


def test_le_premier_lancement_de_docker_n_ouvre_pas_la_bienvenue_de_wsl():
    """Essai à la souris du 2027-01-01 : après le redémarrage, une page « Bienvenue dans WSL » couvrait Hermes OS."""
    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    registre = iss.split("[Registry]", 1)[1].split("\n[", 1)[0]
    assert r"CurrentVersion\Lxss" in registre and 'ValueName: "OOBEComplete"; ValueData: 1' in registre
    assert "createvalueifdoesntexist" in registre, "le réglage d'un PC qui a déjà WSL reste le sien"


def test_deux_doubles_clics_n_ouvrent_pas_deux_installations():
    """Vu le 2027-01-01 : la première fenêtre met une trentaine de secondes à venir, et le second double-clic en ouvrait une autre."""
    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    assert re.search(r"^SetupMutex=\S+$", iss, re.M)


def test_la_licence_de_docker_se_lit_quelle_que_soit_la_formule():
    """`outils.ps1` accepte les conditions de Docker pour toutes les formules ; « Commencer léger » ne les citait pas (2027-01-01)."""
    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    page = iss.split("if CurPageID = Licences.ID then begin", 1)[1].split("Montrer(Licences", 1)[0]
    assert "Docker Desktop" in page.split("Formule >= 0", 1)[0], "avant toute condition sur la formule"
    passer = iss.split("function ShouldSkipPage", 1)[1].split("end;", 1)[0]
    assert "Licences.ID" not in passer, "la page ne se saute plus : Hermes Agent et Docker sont posés dans tous les cas"


def test_le_cockpit_muet_n_est_pas_une_installation_reussie():
    def refuse(*a, **k):
        raise OSError("refusé")

    assert paquet.attendre(delai=0.05, dormir=lambda s: None, ouvrir=refuse) is False


def test_le_journal_garde_la_sortie_des_programmes_lances(tmp_path, capfd):
    """Sans lui, un testeur dont l'installation échoue n'a rien à renvoyer."""
    import sys

    enfant = "import subprocess,sys; print('avant', flush=True); subprocess.run([sys.executable, '-c', 'print(\"dedans\")']); sys.exit(3)"
    assert paquet.suivre([sys.executable, "-c", enfant], tmp_path / "installation.log") == 3
    assert (tmp_path / "installation.log").read_text().split() == ["avant", "dedans"]
    assert "dedans" in capfd.readouterr().out


def test_une_question_ne_peut_pas_figer_l_installation(tmp_path):
    """2026-12-23, essai n° 6 : « Choisir maintenant les modèles ? », posée sans retour à la ligne, donc jamais affichée, a
    attendu une réponse pendant 58 minutes. L'enfant ne doit pas voir de terminal."""
    import os
    import pty
    import sys

    maitre, esclave = pty.openpty()
    clavier = os.dup(0)
    os.dup2(esclave, 0)
    try:
        assert os.isatty(0)
        assert paquet.suivre([sys.executable, "-c", "import sys; print(sys.stdin.isatty()); print(repr(sys.stdin.read()))"],
                             tmp_path / "j.log") == 0
    finally:
        os.dup2(clavier, 0)
        for d in (maitre, esclave, clavier):
            os.close(d)
    assert (tmp_path / "j.log").read_text().split() == ["False", "''"]


def test_une_question_sans_reponse_possible_vaut_non(monkeypatch):
    """Essai n° 7 : NUL répond `isatty() == True` sous Windows, et `input()` y lève EOFError au milieu de l'installation."""
    from installer.systeme import Execution

    def muet(_):
        raise EOFError

    ex = Execution(oui=True, interactif=lambda: True, lire_reponse=muet)
    assert ex.demander("Télécharger ?", oui_vaut=False) is False
    monkeypatch.setenv("HERMES_PAQUET_SUIVI", "1")
    assert Execution(oui=True, interactif=lambda: True, lire_reponse=lambda _: "o").demander("Télécharger ?", oui_vaut=False) is False


def test_triton_prend_son_nom_windows():
    from installer.studio_windows import besoins_windows

    assert besoins_windows("triton\nopencv-python-headless\n") == "triton-windows==3.9.0.post30\nopencv-python-headless\n"


def _atelier():
    spec = importlib.util.spec_from_file_location("atelier_docker", RACINE / "packaging" / "windows" / "atelier_docker.py")
    atelier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(atelier)
    return atelier


def test_l_image_de_l_agent_se_passe_du_coffre_d_identifiants_de_windows():
    """2027-01-01, deux minutes après un redémarrage : « error getting credentials », pour une image publique."""
    atelier, appels = _atelier(), []

    def lancer(*mots, **_):
        appels.append(mots)
        if mots[0] == "--config":
            assert not list(Path(mots[1]).iterdir()), "la configuration doit être vide, sinon le coffre est de nouveau interrogé"
            return 0
        return int(mots[0] == "pull")

    assert atelier._telecharger(lancer) == 0
    assert [a[0] for a in appels] == ["pull", "--config"] and appels[1][2:] == ("pull", atelier.BASE)
    assert atelier._telecharger(lambda *a, **k: 0) == 0 and atelier._telecharger(lambda *a, **k: 1) == 1


def test_l_atelier_n_est_pret_que_si_le_conteneur_ecrit_sur_le_disque(capsys):
    atelier = _atelier()
    assert atelier.preparer(lambda *a, **k: 1) == 1 and "Docker Desktop" in capsys.readouterr().out
    # Docker répond 0 à tout, mais aucun fichier n'apparaît : dossier non partagé.
    assert atelier.preparer(lambda *a, **k: 0) == 1 and "File sharing" in capsys.readouterr().out


def test_l_habillage_nomme_par_l_installeur_est_dans_le_depot():
    """Une image ou une police absente n'arrête que la fabrication, sur Windows, après six minutes d'attente."""
    dossier = RACINE / "packaging" / "windows"
    iss = (dossier / "HermesOS.iss").read_text(encoding="utf-8-sig")
    images = re.findall(r"(?<!windows\\)habillage\\([\w-]+\.(?:png|ico))", iss)
    polices = re.findall(r"Police\('([\w.-]+)'\)", iss)
    assert len(images) >= 11 and len(polices) == 3
    assert not [n for n in images + polices if not (dossier / "habillage" / n).is_file()]
    assert all(f"RemoveFontResourceEx(ExpandConstant('{{tmp}}\\{n}')" in iss for n in polices)


def test_le_style_de_l_installeur_passe_du_bleu_a_la_braise():
    """Le rouge de la croix de fermeture et le blanc des textes ne bougent pas."""
    spec = importlib.util.spec_from_file_location("braise", RACINE / "packaging" / "windows" / "habillage" / "braise.py")
    braise = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(braise)
    points = b"\xff\xc2\x4c\xff" + b"\x1c\x2b\xc4\xff" + b"\xff\xff\xff\xff" + b"\0\0\0\0"
    clair = braise.NOM + "style.png".encode("utf-16le") + (4).to_bytes(4, "little") + (1).to_bytes(4, "little") + points + "$00D07703".encode("utf-16le")
    neuf, changes = braise.braiser(braise.TETE + braise.zlib.compress(clair))
    rendu = braise.zlib.decompress(neuf[len(braise.TETE):])
    assert changes == 1 and len(rendu) == len(clair)
    assert braise._teinter(126, 198, 111) == braise.BRAISE[::-1], "le désinstalleur montrait une barre verte"
    assert rendu[-18:].decode("utf-16le")[-2:] == "D0"  # l'accent écrit en texte : son rouge devient le plus fort
    b, v, r = rendu[-18 - 16:-18 - 13]
    assert r > v > b
    assert rendu[-18 - 12:-18] == points[4:]


def test_hermes_os_s_ouvre_dans_sa_fenetre_et_pas_dans_un_onglet(tmp_path, monkeypatch):
    from installer import fenetre

    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.touch()
    for variable in ("ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.setenv(variable, str(tmp_path / "rien"))
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path))
    monkeypatch.setattr(fenetre, "ecran", lambda: (1024, 768))
    lances = []
    fenetre.ouvrir(lambda args, **sorties: lances.append((args, sorties)))
    args, sorties = lances[0]
    assert args[0] == str(edge) and f"--app={fenetre.ADRESSE}" in args
    assert any(a.startswith("--user-data-dir=") and a.endswith("fenetre") for a in args)
    assert "--window-size=942,660" in args, "la fenêtre dépassait d'un petit écran (2026-12-25)"
    (tmp_path / "HermesOS" / fenetre.PROFIL).mkdir(parents=True)
    assert not [a for a in fenetre.commande(edge, tmp_path / "HermesOS", (1024, 768)) if a.startswith("--window-")]
    # Une sortie héritée de l'installeur le ferait attendre la fermeture de la fenêtre.
    assert set(sorties) == {"stdin", "stdout", "stderr"} and set(sorties.values()) == {fenetre.subprocess.DEVNULL}


def test_brave_ouvre_aussi_hermes_os_dans_sa_fenetre(tmp_path, monkeypatch):
    """Un Windows allégé arrive sans Edge : avec Brave seul, Hermes OS s'ouvrait en simple onglet (2027-01-01)."""
    from installer import fenetre, windows

    brave = tmp_path / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"
    brave.parent.mkdir(parents=True)
    brave.touch()
    for variable in ("ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.setenv(variable, str(tmp_path / "rien"))
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    assert fenetre.navigateur() == brave
    assert "Name='brave.exe'" in windows.script_retirer(), "ouverte, sa fenêtre tiendrait le dossier des données à la désinstallation"


def test_la_configuration_du_cockpit_se_lit_sans_typescript():
    """`npm prune` retire TypeScript du paquet : devant un `next.config.ts`, `next start` réinstallait 300 paquets chez l'utilisateur, et ne
    démarrait pas sans réseau (2027-01-01)."""
    assert (RACINE / "frontend" / "next.config.mjs").is_file() and not (RACINE / "frontend" / "next.config.ts").exists()
    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    efface = iss.split("[InstallDelete]", 1)[1].split("\n[", 1)[0]
    for reste in (r"frontend\next.config.ts", r"frontend\src", r"frontend\.next", r"frontend\node_modules"):
        assert rf'"{{app}}\{reste}"' in efface, f"{reste} d'une version d'avant ferait reconstruire le cockpit"


def test_powershell_7_ne_legue_pas_ses_modules_a_celui_de_windows():
    """Lancé depuis PowerShell 7, `powershell.exe` n'avait plus `Get-FileHash` ni `Get-AuthenticodeSignature` : ni Docker ni Hermes Agent ne
    s'installaient (2027-01-01). Chaque porte d'entrée efface la variable."""
    windows = RACINE / "packaging" / "windows"
    assert "SetEnvironmentVariable('PSModulePath', 0);" in (windows / "HermesOS.iss").read_text(encoding="utf-8-sig")
    assert 'set "PSModulePath="' in (windows / "hermes-os.cmd").read_text(encoding="utf-8")
    assert 'os.environ.pop("PSModulePath", None)' in (RACINE / "installer" / "__init__.py").read_text(encoding="utf-8")


def test_sans_navigateur_connu_la_page_s_ouvre_quand_meme(tmp_path, monkeypatch):
    from installer import fenetre

    for variable in ("ProgramFiles", "LOCALAPPDATA", "ProgramFiles(x86)"):
        monkeypatch.setenv(variable, str(tmp_path))
    ouvertes = []
    monkeypatch.setattr(fenetre.os, "startfile", ouvertes.append, raising=False)
    fenetre.ouvrir(lambda *a, **k: pytest.fail("rien à lancer"))
    assert ouvertes == [fenetre.ADRESSE]


def test_le_cockpit_livre_ne_se_reconstruit_pas_chez_l_utilisateur(tmp_path):
    """Essai du 2026-12-26 : `npm prune` change `package-lock.json`, la marque ne valait plus, 610 paquets repartaient."""
    from installer import etapes

    f = tmp_path / "frontend"
    (f / "node_modules").mkdir(parents=True)
    (f / ".next").mkdir()
    (f / "package-lock.json").write_text("{}")
    (f / "page.tsx").write_text("x")
    (f / ".next" / "BUILD_ID").write_text("1")
    (f / "node_modules" / ".hermes-dependances").write_text(etapes._empreinte(f / "package-lock.json"))
    (f / ".next" / "hermes-empreinte").write_text(etapes.empreinte_frontend(tmp_path))
    assert etapes.cockpit_pret(tmp_path)
    (f / "package-lock.json").write_text("{ }")
    assert not etapes.cockpit_pret(tmp_path)
    code = (RACINE / "packaging" / "windows" / "assembler.py").read_text(encoding="utf-8")
    assert code.index('"prune"') < code.index("verrou.write_bytes(avant)") < code.index("if not cockpit_pret(cible)")


def test_reparer_garde_la_formule_et_la_raison_de_la_panne(tmp_path, monkeypatch):
    """La formule n'était écrite qu'à la fin : une étape ratée, et « Réparer » n'installait aucun modèle. Il effaçait aussi le journal."""
    import json
    import sys

    monkeypatch.setattr(paquet.etapes, "dossier_donnees", lambda: tmp_path / "donnees")
    monkeypatch.setattr(paquet.windows, "arreter", lambda ex: None)
    monkeypatch.setattr(paquet.windows, "chemin_avec_outils", lambda env, racine: env.get("PATH", ""))

    def rate(ex):
        raise EtapeEchouee("pas de réseau")

    monkeypatch.setattr(paquet.etapes, "environnement_python", rate)
    with pytest.raises(EtapeEchouee):
        paquet.installer(Execution(oui=True, racine=tmp_path, systeme="Windows"), lot="essentiel")
    assert json.loads((tmp_path / "donnees" / "config" / "installation.json").read_text())["lot_demande"] == "essentiel"
    journal = tmp_path / "installation.log"
    for n in range(6):
        paquet.suivre([sys.executable, "-c", f"print('essai {n}')"], journal)
    assert [f.name for f in sorted(tmp_path.glob("installation*.log"))] == ["installation.1.log", "installation.2.log", "installation.3.log", "installation.log"]
    assert (tmp_path / "installation.1.log").read_text().strip() == "essai 4"


def test_le_rapport_marche_sans_environnement_python_et_ne_dit_rien_de_personnel(tmp_path):
    from installer import rapport

    maison = Path("/home/camille")
    texte = rapport.masquer("C /home/camille/x, camille, camille.d@exemple.org, 192.168.1.9, 127.0.0.1, hf_abcdefghijkl, TOKEN=abc -EncodedCommand QUJD",
                            accueil=maison, utilisateur="camille")
    assert "camille" not in texte and "192.168" not in texte and "hf_abc" not in texte and "=abc" not in texte and "QUJD" not in texte
    assert "~/x" in texte and "127.0.0.1" in texte
    (tmp_path / "installation.log").write_text("Installation arrêtée : pas de réseau\n", encoding="utf-8")
    (tmp_path / "Setup Log 1.txt").write_text("a   Dest filename: x\nb   ETAPE 2\n", encoding="utf-8")
    dit = rapport.composer(rapport.journaux(tmp_path, tmp_path))
    assert "pas de réseau" in dit and "ETAPE 2" in dit and "Dest filename" not in dit
    source = (RACINE / "installer" / "rapport.py").read_text(encoding="utf-8")
    assert "from backend" not in source and "import yaml" not in source
    assert "-m installer.rapport" in (RACINE / "packaging" / "windows" / "hermes-os.cmd").read_text(encoding="utf-8")


def test_un_telechargement_coupe_reprend_seul(tmp_path):
    import hashlib
    import urllib.error

    from installer.modeles import ATTENTES_S, Fichier, telecharger

    contenu, demandes, attendu = b"0123456789", [], []

    class Reponse:
        def __init__(self, depart):
            self.status, self.reste = (206 if depart else 200), [contenu[depart:depart + 4]]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            if self.reste:
                return self.reste.pop()
            return b""

    def ouvrir(requete, timeout):
        demandes.append(requete.headers.get("Range"))
        if len(demandes) == 2:
            raise urllib.error.URLError("coupé")
        return Reponse(int((demandes[-1] or "bytes=0-")[6:-1]))

    f = Fichier(local="m.gguf", modele="m", roles=(), licence="MIT", lien="", commercial="oui", octets=10, sha256=hashlib.sha256(contenu).hexdigest())
    assert telecharger(f, tmp_path, url="http://x", ouvrir=ouvrir, dormir=attendu.append).read_bytes() == contenu
    assert demandes == [None, "bytes=4-", "bytes=4-", "bytes=8-"] and attendu

    def absent(requete, timeout):
        demandes.append("404")
        raise urllib.error.HTTPError("http://x", 404, "absent", {}, None)

    g = Fichier(local="n.gguf", modele="n", roles=(), licence="MIT", lien="", commercial="oui", octets=10)
    with pytest.raises(urllib.error.HTTPError):
        telecharger(g, tmp_path, url="http://x", ouvrir=absent, dormir=attendu.append)
    assert demandes.count("404") == 1, "une adresse qui n'existe pas ne se redemande pas"

    def arret(fait, total):
        raise InterruptedError("arrêté")

    def coupe(requete, timeout):
        raise urllib.error.URLError("coupé")

    with pytest.raises(InterruptedError):
        telecharger(g, tmp_path, url="http://x", ouvrir=coupe, avancer=arret, dormir=attendu.append)
    attendu.clear()
    with pytest.raises(urllib.error.URLError):
        telecharger(g, tmp_path, url="http://x", ouvrir=coupe, dormir=attendu.append)
    assert len(attendu) == sum(ATTENTES_S)


def test_les_modeles_vont_sur_le_disque_choisi(tmp_path, monkeypatch):
    from installer import emplacement

    choisi, donnees = tmp_path / "D" / emplacement.NOM, tmp_path / "donnees"
    env = {"HERMES_DATA_DIR": str(donnees)}
    emplacement.charger(env)
    assert len(env) == 1, "rien de choisi : rien ne change"
    with pytest.raises(ValueError):  # la désinstallation efface ce dossier : jamais la racine d'un disque
        emplacement.retenir(tmp_path / "D", donnees)
    emplacement.retenir(choisi, donnees)
    emplacement.charger(env)
    assert env["LLAMACPP_GGUF_DIR"] == str(choisi / "GGUF") and env["HERMES_MODELS_DIR"] == str(choisi)
    assert emplacement.gros_fichiers(donnees / "studio", env) == choisi / "studio"
    assert emplacement.gros_fichiers(donnees / "studio", {}) == donnees / "studio"
    from backend.voice.locale import dossier_des_modeles

    monkeypatch.setenv("HERMES_MODELS_DIR", env["HERMES_MODELS_DIR"])
    assert dossier_des_modeles() == choisi
    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    assert f"NOM_MODELES = '{emplacement.NOM}'" in iss and f"'{emplacement.CLE}'" in iss and "config\\emplacement.env" in iss


def test_le_pc_reste_eveille_puis_retrouve_sa_veille():
    from installer.eveil import CONTINU, SYSTEME, eveille

    demandes = []
    with pytest.raises(RuntimeError), eveille(demandes.append):
        raise RuntimeError
    assert demandes == [CONTINU | SYSTEME, CONTINU]


def test_la_voix_est_dans_chaque_formule_et_les_tailles_affichees_sont_vraies():
    """Demandé le 2026-12-27 : la formule par défaut n'avait pas la voix."""
    from backend.installation.registre import LOTS
    from installer import petits_modeles as pm

    assert all({"ecoute", "parole"} <= set(ids) for ids in LOTS.values())
    voix = sum(pm.octets(p) for p in pm.PETITS if p.lot == "voix")
    assert 0.7e9 < voix < 0.8e9  # Whisper et Pocket TTS, sans le Python de la voix
    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    poids = [int(x) for x in re.findall(r"\d: Result := (\d+);", iss.split("function Poids")[1].split("function Place")[0])]
    assert poids == [3, 38, 45, 111]


def test_les_deux_langues_disent_les_memes_choses():
    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    fr, en = set(re.findall(r"^fr\.(\w+)=", iss, re.M)), set(re.findall(r"^en\.(\w+)=", iss, re.M))
    assert fr == en and len(fr) > 20
    code = "\n".join(l for l in iss.split("[Code]")[1].splitlines() if not l.strip().startswith("//"))
    chaines = list(re.finditer(r"'(?:[^']|'')*'", code))
    seuls = [m[0] for m in chaines if re.search("[éèàêç]", m[0]) and code[m.start() - 2:m.start()] != "T("]
    assert seuls == [], "une phrase française sans sa traduction"
    assert (RACINE / "packaging" / "windows" / "README-EN.txt").is_file()


def test_l_agent_n_est_a_nous_que_si_nous_avons_cree_son_dossier(tmp_path, monkeypatch):
    class Fini:
        returncode = 0

    monkeypatch.setattr(paquet.etapes, "dossier_donnees", lambda: tmp_path / "donnees")
    ex = Execution(oui=True, racine=tmp_path, systeme="Windows", lancer_processus=lambda *a, **k: Fini())
    for nom, existait in (("neuf", False), ("ancien", True)):
        accueil = tmp_path / nom
        accueil.mkdir()
        if existait:
            (accueil / ".hermes").mkdir()
        (tmp_path / "donnees" / "agent-a-nous.txt").unlink(missing_ok=True)
        with pytest.raises(EtapeEchouee):
            paquet.installer_agent(ex, accueil=accueil)
        assert (tmp_path / "donnees" / "agent-a-nous.txt").is_file() is not existait


CONTROLE = (RACINE / "packaging" / "windows" / "controle.ps1").read_text(encoding="utf-8-sig")
ISS = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")


def _python(expression: str) -> str:
    for ps, py in (("-and", "and"), ("-or", "or"), ("-ge", ">="), ("$", "")):
        expression = expression.replace(ps, py)
    return expression


def test_la_fenetre_annonce_les_memes_seuils_que_hermes_os():
    """Elle demandait 24 Go de mémoire et une carte NVIDIA, quand Hermes OS se contentait de 16 et servait AMD et Intel (2026-12-31)."""
    from backend.installation.principal import choisir
    from backend.runtime.resources.materiel import INTEL

    grand = _python(re.search(r"^\$grand = (.+)$", CONTROLE, re.M)[1])
    champs = {f: None for f in Carte.__dataclass_fields__}
    for marque, nom in ((NVIDIA, "NVIDIA GeForce RTX 3060"), (AMD, "AMD Radeon RX 6800"), (AMD, "AMD Radeon RX 5700 XT"), (INTEL, "Intel Arc B580")):
        for vram in (4, 6, 8, 10, 12, 16, 24):
            for ram in (8, 16, 32, 64):
                carte = Carte(**{**champs, "constructeur": marque, "modele": nom, "vram_totale": vram * GIO})
                tag, _ = choisir(Materiel("Windows", "AMD64", "essai", 8, int((ram - .3) * GIO), int(ram * .7 * GIO), (carte,)))
                assert bool(tag) == eval(grand, {"vram": vram, "ram": ram}), (nom, vram, ram, tag)  # noqa: S307


@pytest.mark.parametrize("marque, nom", [
    ("NVIDIA", "NVIDIA GeForce RTX 4070"), ("AMD", "AMD Radeon RX 6800"), ("AMD", "AMD Radeon RX 6600 XT"), ("AMD", "AMD Radeon RX 7900 XTX"),
    ("AMD", "AMD Radeon RX 9070"), ("AMD", "AMD Radeon RX 5700 XT"), ("AMD", "Radeon RX 580 Series"), ("Intel", "Intel(R) Arc(TM) B580 Graphics")])
def test_le_studio_s_offre_aux_memes_cartes_que_hermes_os(marque, nom):
    from backend.runtime.resources.materiel import _constructeur_du_nom
    from installer.studio_carte import empechement

    champs = {f: None for f in Carte.__dataclass_fields__}
    carte = Carte(**{**champs, "constructeur": _constructeur_du_nom(nom), "modele": nom, "vram_totale": 8 * GIO})
    motif = re.search(r"\$carte\.Nom -match '([^']+)'\)\)$", CONTROLE, re.M)[1]
    offert = marque == "NVIDIA" or (marque == "AMD" and bool(re.search(motif, nom)))
    assert offert == (empechement(carte, "Windows") == "")


def test_chaque_mesure_cachee_est_lue_par_la_fenetre():
    """Une ligne que l'installeur ne connaît pas s'afficherait telle quelle à l'écran."""
    etats = set(re.findall(r"\bDire (\w+)\b", CONTROLE)) - {"ok", "alerte", "bloque"}
    assert etats == {"disque", "studio", "page", "debit", "conseil", "outils"} and all(f"(Etat = '{e}')" in ISS for e in etats)


def test_une_carte_amd_ou_intel_n_est_pas_dite_non_prevue():
    assert "préparé pour une carte NVIDIA" not in CONTROLE and "demande une carte NVIDIA de 8 Go" not in ISS


@pytest.mark.parametrize("pose, recu", [("b1 cpu", ["vulkan"]), (f"{mw.VERSION} vulkan", []), (f"{mw.VERSION} cpu", ["vulkan"])])
def test_un_pilote_arrive_apres_hermes_os_change_le_moteur(tmp_path, monkeypatch, pose, recu):
    """Le pilote posé après coup, la carte restait inutilisée : le moteur du processeur n'était jamais remplacé."""
    (tmp_path / "version.txt").write_text(pose, encoding="utf-8")
    monkeypatch.setattr(mw, "detecter", lambda: _machine(AMD))
    monkeypatch.setattr(mw, "dossier", lambda: tmp_path)
    monkeypatch.setattr(mw, "_nvidia_smi", lambda: None)
    faits: list[str] = []
    monkeypatch.setattr(mw, "installer", lambda archive, cible: faits.append(archive))
    mw.suivre_la_carte(lambda m: None)
    assert faits == recu
    monkeypatch.setattr(mw, "detecter", lambda: _machine(None))
    mw.suivre_la_carte(lambda m: None)
    assert faits == recu, "sans carte, le moteur en place reste"


def test_la_ligne_de_commande_installe_le_meme_paquet_verifie():
    """`install.ps1` (2027-01-01) : rien ne se lance avant l'empreinte, et l'installeur sans page pose quand même WSL et Docker."""
    ps = (RACINE / "install.ps1").read_bytes()
    assert not ps.startswith(b"\xef\xbb\xbf"), "`irm | iex` refuse un fichier qui commence par un BOM"
    texte = ps.decode("utf-8")
    assert texte.index("Get-FileHash") < texte.index("Start-Process $exe")
    assert "exit" not in re.sub(r"ExitCode|LASTEXITCODE", "", texte).split("& {", 1)[1], "sous iex, `exit` fermerait la fenêtre de la personne"
    iss = (RACINE / "packaging" / "windows" / "HermesOS.iss").read_text(encoding="utf-8-sig")
    for option in re.findall(r"/(\w+)=", texte):
        assert f"{{param:{option}|" in iss, option
    from backend.installation.registre import LOTS

    assert all(f"'{lot}'" in texte for lot in LOTS)
    for notice in ("README.md", "README.fr.md"):
        assert "main/install.ps1 | iex" in (RACINE / notice).read_text(encoding="utf-8")
