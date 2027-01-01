"""Un diagnostic d'installation qui dit vrai, et des préréglages qui font ce
qu'ils disent (§9.3 Lot E, items 28 et 30).

Les incidents :

* **un résident CPU arrêté sans que rien ne le dise** — le 2026-09-30,
  douze heures après « Tout arrêter », `/memory/search` rendait 500 et Laya
  routait sur ses règles de repli ;
* **une paire KV mixte servie par le binaire du paquet** : l'attention sur
  le CPU, 4,9 tok/s au lieu de 23,5, sans une ligne d'erreur ;
* **un ticker de routines tiers** (`hermes gateway`/`dashboard`) qui
  ferait tourner les routines hors bail ;
* **un diagnostic qui crierait au loup** : un résident que le préréglage
  a voulu éteint n'est pas un défaut, et un faux échec apprend à ignorer
  les vrais ;
* **un modèle supprimé que son service attendait encore** (résumé, 2026-10-31) :
  28 contrôles corrects, et un service qui ne pouvait plus démarrer (audit A16) ;
* **sept échecs inventés depuis un worktree**, qui n'a pas le `.env` du service.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import diagnostic as d

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging" / "omarchy"


def _systemctl(actifs: set[str], actives_au_demarrage: set[str] = frozenset()):
    def appel(verbe, unite):
        if verbe == "is-active":
            return "active" if unite in actifs else "inactive"
        return "enabled" if unite in actives_au_demarrage else "disabled"
    return appel


def _statut(constats, sujet):
    return next(c.statut for c in constats if c.sujet == sujet)


def test_un_resident_active_mais_arrete_est_un_echec():
    constats = d._services(_systemctl(set(), {"hermes-os-embedding.socket"}), prereglage="")
    assert _statut(constats, "hermes-os-embedding.socket") == d.ECHEC


def test_un_resident_eteint_par_le_prereglage_n_est_pas_un_defaut():
    constats = d._services(_systemctl(set()), prereglage="standard")
    assert _statut(constats, "hermes-os-decide.socket") == d.OK
    # …mais celui que le préréglage veut, éteint, en est un.
    assert _statut(constats, "hermes-os-embedding.socket") == d.ECHEC


def test_un_backend_qui_ne_demarre_pas_avec_la_session_est_signale():
    """Audit du 2026-12-23, point A6 : après un redémarrage du PC, rien ne relançait Hermes OS et le briefing de 5 h ne
    partait pas. L'ancien contrat disait « démarré par la session, c'est normal » et ne proposait que d'ouvrir l'app."""
    unite = "hermes-os-backend.service"
    jamais_active = d._services(_systemctl(set()), prereglage="minimal", demarrage="")
    assert _statut(jamais_active, unite) == d.ALERTE
    assert "--demarrage" in next(c.action for c in jamais_active if c.sujet == unite)
    # Activé et pourtant arrêté : il devait tourner.
    arrete = d._services(_systemctl(set(), {unite}), prereglage="minimal", demarrage="1")
    assert _statut(arrete, unite) == d.ECHEC
    # Refusé par l'opérateur : ce n'est pas un défaut.
    refuse = d._services(_systemctl(set()), prereglage="minimal", demarrage="0")
    assert _statut(refuse, unite) == d.OK


def test_un_modele_servi_par_strata_n_accuse_pas_llama_server(monkeypatch):
    """Gyro (KV q8_0/q4_0) échouait au contrôle du binaire llama.cpp, par lequel il ne passe pas."""
    from dataclasses import replace

    from backend.runtime import llamacpp_catalog

    _catalogue(monkeypatch, {"code": ("m", 65536, 65536, ("q8_0", "q4_0"))})
    ordinaire = llamacpp_catalog.resolve_profile
    monkeypatch.setattr(llamacpp_catalog, "resolve_profile",
                        lambda tag, n: replace(ordinaire(tag, n), lanceur="/x/strata-gyro.sh"))
    assert d._fenetres(binaire_complet=False)[0].statut == d.OK


@pytest.fixture
def moteur_regle(monkeypatch):
    """Le binaire annonce ce qu'on lui fait annoncer, `.env` demande ce qu'on lui fait demander."""
    import backend.core.config as cfg
    from backend.runtime import moteur
    from backend.runtime.resources import materiel

    carte = materiel.Carte("NVIDIA", "RTX", 12 * materiel.GIO, 0, "nvidia-smi")
    machine = materiel.Materiel("Linux", "x86_64", "", 8, None, None, (carte,))
    monkeypatch.setattr(materiel, "detecter", lambda: machine)

    def regler(familles: dict[str, str], demande: str):
        monkeypatch.setattr(cfg, "get_settings", lambda: SimpleNamespace(
            llamacpp_binary="/x/llama-server", llamacpp_device=demande))
        monkeypatch.setattr(moteur, "verifier", lambda b, famille, c, **_: moteur.Moteur(
            b, famille, familles.get(famille, ""), famille in familles, "essai"))
        return d._moteur()[0]
    return regler


def test_un_appareil_regle_que_le_binaire_n_annonce_pas_est_un_echec(moteur_regle):
    """« ROCm0 », la valeur par défaut, sur une carte NVIDIA : llama-server refuserait de démarrer."""
    constat = moteur_regle({"cuda": "CUDA0"}, "ROCm0")
    assert constat.statut == d.ECHEC and constat.action == "LLAMACPP_DEVICE=CUDA0 dans .env"
    assert moteur_regle({"cuda": "CUDA0"}, "CUDA0").statut == d.OK


def test_un_repli_sur_le_processeur_n_est_jamais_ok(moteur_regle):
    constat = moteur_regle({"cpu": "none"}, "none")
    assert constat.statut == d.ALERTE and "cuda" in constat.raison


def _catalogue(monkeypatch, profils: dict):
    """Des rôles et les profils que `resolve_profile` rendrait, sans GGUF."""
    import backend.connectors.inference_client as ic
    import backend.core.config as cfg
    from backend.runtime import llamacpp_catalog
    from backend.runtime.llamacpp_catalog import LlamaCppProfile

    roles = {r: {"model": tag, "num_ctx": voulu} for r, (tag, voulu, _, _) in profils.items()}
    monkeypatch.setattr(cfg, "load_models_config", lambda: {"roles": roles})
    monkeypatch.setattr(ic, "resolved_backend_for", lambda reglages, tag: "llamacpp")
    servis = {tag: (servi, kv) for tag, _, servi, kv in profils.values()}
    monkeypatch.setattr(llamacpp_catalog, "resolve_profile", lambda tag, n: LlamaCppProfile(
        tag=tag, model_path="/x.gguf", ctk=servis[tag][1][0], ctv=servis[tag][1][1],
        context=servis[tag][0]))


def test_une_paire_kv_mixte_sans_binaire_complet_est_un_echec(monkeypatch):
    _catalogue(monkeypatch, {"code": ("m", 65536, 65536, ("q4_0", "f16"))})
    assert d._fenetres(binaire_complet=False)[0].statut == d.ECHEC
    assert d._fenetres(binaire_complet=True)[0].statut == d.OK


def test_un_role_agentique_sous_64k_est_un_echec_mais_pas_l_embedding(monkeypatch):
    """Sous 64k, les schémas d'outils sont tronqués et l'agent dit n'avoir
    aucun outil — ce qui est alors vrai."""
    _catalogue(monkeypatch, {"code": ("a", 32768, 32768, ("f16", "f16")),
                             "embedding": ("e", 4096, 4096, ("f16", "f16"))})
    statuts = {c.sujet: c.statut for c in d._fenetres(binaire_complet=True)}
    assert statuts == {"code": d.ECHEC, "embedding": d.OK}


def test_une_fenetre_plafonnee_sous_le_num_ctx_declare_est_un_echec(monkeypatch):
    _catalogue(monkeypatch, {"standard": ("s", 196608, 131072, ("q8_0", "q8_0"))})
    assert d._fenetres(binaire_complet=True)[0].statut == d.ECHEC


def test_un_ticker_tiers_est_signale():
    processus = lambda: [["/usr/bin/python", "-m", "hermes_cli.main", "gateway", "run"],
                         ["bash"]]
    assert d._tickers_tiers(processus)[0].statut == d.ALERTE
    assert d._tickers_tiers(lambda: [["bash"]])[0].statut == d.OK


def test_un_gateway_de_sessions_seules_n_est_pas_un_ticker():
    """2026-12-23 : une sonde ouvrait un gateway `--sessions-only`, qui ne lance aucun ticker,
    et l'alerte demandait de l'arrêter."""
    ligne = ["python3", "-m", "hermes_cli.main", "gateway", "run", "--idle-exit", "--sessions-only"]
    assert d.tickers_tiers(lambda: [ligne]) == []
    assert d.tickers_tiers(lambda: [ligne[:-1]])


def test_un_controle_qui_plante_devient_un_constat(monkeypatch):
    def casse():
        raise RuntimeError("compteur illisible")

    monkeypatch.setattr(d, "_vram", casse)
    monkeypatch.setattr(d, "_services", lambda: [])
    monkeypatch.setattr(d, "_tickers_tiers", lambda: [])
    monkeypatch.setattr(d, "_moteur", lambda: [])  # il lance le vrai binaire
    constats = d.diagnostiquer()
    assert any(c.domaine == "vram" and c.statut == d.ECHEC for c in constats)


def test_le_code_de_sortie_suit_les_echecs(monkeypatch, capsys):
    monkeypatch.setattr(d, "diagnostiquer",
                        lambda: [d.Constat("x", "y", d.ALERTE, "r")])
    assert d.main([]) == 0
    monkeypatch.setattr(d, "diagnostiquer", lambda: [d.Constat("x", "y", d.ECHEC, "r")])
    assert d.main(["--json"]) == 1


# ── Les préréglages ─────────────────────────────────────────────────


def _preset(home: Path, *args: str, laya_installe: bool = True):
    trace = home / "systemctl.trace"
    venv = home / "laya-venv"
    if laya_installe:
        (venv / "bin").mkdir(parents=True, exist_ok=True)
        (venv / "bin" / "python").write_text("#!/bin/sh\n")
        (venv / "bin" / "python").chmod(0o755)
    env = {**os.environ, "HOME": str(home), "HERMES_OS_SKIP_SYSTEMCTL": "1",
           "HERMES_OS_SYSTEMCTL_TRACE": str(trace), "HERMES_LAYA_VENV": str(venv),
           "HERMES_DECIDE_VENV": str(venv)}
    r = subprocess.run(["bash", str(PACKAGING / "preset.sh"), *args], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=30)
    appels = trace.read_text().splitlines() if trace.exists() else []
    return SimpleNamespace(r=r, appels=appels)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / ".config" / "hermes-os").mkdir(parents=True)
    (h / ".config" / "hermes-os" / "environment").write_text("HERMES_OS_ROOT=/x\n")
    return h


def test_un_prereglage_active_ses_residents_et_eteint_les_autres(home):
    p = _preset(home, "standard")

    assert p.r.returncode == 0, p.r.stderr
    assert "enable hermes-os-embedding.socket" in p.appels
    # Revenu dans les préréglages le 2026-12-23, derrière sa socket : aucun Gio tenu au repos, contre 2,7 avant le
    # retrait du 2026-10-31. Il porte l'extraction des souvenirs du chat.
    assert "enable hermes-os-resume.socket" in p.appels
    assert "disable --now hermes-os-decide.socket" in p.appels
    # Une socket éteinte n'arrête pas le service qui tourne encore : le préréglage le fait (2026-11-12).
    assert "stop hermes-os-decide.service" in p.appels
    env = (home / ".config" / "hermes-os" / "environment").read_text()
    assert "HERMES_PRESET=standard" in env
    # Et le diagnostic lit le même choix, dans le même fichier.
    assert d.prereglage_choisi(home / ".config" / "hermes-os" / "environment") == "standard"


def test_a_blanc_rien_n_est_touche(home):
    p = _preset(home, "complet", "--dry-run", laya_installe=False)

    assert p.r.returncode == 0, p.r.stderr
    assert p.appels == []
    assert "[à blanc]" in p.r.stdout and "install-decide.sh" in p.r.stdout
    assert "HERMES_PRESET" not in (home / ".config" / "hermes-os" / "environment").read_text()


def test_un_prereglage_inconnu_est_refuse_en_nommant_les_connus(home):
    p = _preset(home, "turbo")
    assert p.r.returncode == 2
    assert "complet" in p.r.stderr and p.appels == []


def test_le_script_et_le_diagnostic_lisent_le_meme_fichier():
    assert set(d.prereglages()) == {"complet", "standard", "minimal"}
    assert d.prereglages()["minimal"] == set()
    residents = {u for u, _, g in d.SERVICES if g == d.RESIDENT}
    assert d.prereglages()["complet"] == residents


# ── Fichiers des modèles, et configuration du dépôt en service (audit A16, 2026-12-23) ─

LANCEUR = 'GGUF="${HERMES_RESUME_GGUF:-${HERMES_LLAMACPP_GGUF_DIR:-$HOME/AI/Models/GGUF}/resume.gguf}"\n'


@pytest.fixture
def lanceurs(tmp_path, monkeypatch):
    dossier = tmp_path / "bin"
    dossier.mkdir()
    (dossier / "hermes-os-resume").write_text("#!/bin/bash\n" + LANCEUR)
    monkeypatch.setenv("HERMES_LLAMACPP_GGUF_DIR", str(tmp_path / "gguf"))
    monkeypatch.setenv("HERMES_RESUME_GGUF", "")
    monkeypatch.setattr("backend.core.config.get_settings", lambda: SimpleNamespace(resume_actif=False, extraction_faits_active=False))
    return dossier


def test_un_modele_supprime_que_son_service_attend_est_signale(lanceurs, tmp_path):
    actif = d._modeles_des_services(_systemctl(set(), {"hermes-os-resume.socket"}), lanceurs)
    assert _statut(actif, "service resume") == d.ECHEC and "resume.gguf" in actif[0].raison and actif[0].action
    eteint = d._modeles_des_services(_systemctl(set()), lanceurs)
    assert _statut(eteint, "service resume") == d.ALERTE
    (tmp_path / "gguf").mkdir()
    (tmp_path / "gguf" / "resume.gguf").write_text("x")
    assert _statut(d._modeles_des_services(_systemctl(set()), lanceurs), "service resume") == d.OK


def test_le_modele_vient_de_la_ligne_du_lanceur_pas_d_une_copie(lanceurs, monkeypatch):
    assert d.modele_du_lanceur(lanceurs / "hermes-os-resume", {}) == Path.home() / "AI/Models/GGUF/resume.gguf"
    assert d.modele_du_lanceur(lanceurs / "hermes-os-resume", {"HERMES_RESUME_GGUF": "/x/autre.gguf"}) == Path("/x/autre.gguf")
    # Les vrais lanceurs gardent une ligne que ce lecteur comprend : sinon le contrôle se tairait sans le dire.
    for nom in d.MODELES_DE_SERVICE:
        chemin = d.modele_du_lanceur(PACKAGING / f"hermes-os-{nom}", {})
        assert chemin is not None and chemin.suffix == ".gguf" and "$" not in str(chemin), nom
    for variable, serveur, _ in d.DOSSIERS_DE_SERVICE.values():
        assert variable in (ROOT / serveur).read_text() and 'expanduser("' in (ROOT / serveur).read_text()


def test_un_service_jamais_installe_n_est_pas_un_defaut(tmp_path):
    assert d._modeles_des_services(_systemctl(set()), tmp_path) == []


def test_un_modele_de_jarvis_absent_est_un_echec(tmp_path, monkeypatch):
    """Les modèles de la voix n'ont pas de rôle dans models.yaml : leur absence ne se voyait nulle part."""
    from backend.runtime import llamacpp_catalog as cat

    fichier = tmp_path / "jarvis.yaml"
    fichier.write_text("cerveau: {modele: la}\nomni: {modele: parti}\nagents: {modele: la}\n")

    def resoudre(tag, _):
        if tag == "parti":
            raise cat.LlamaCppCatalogError("GGUF not found")

    monkeypatch.setattr(cat, "resolve_profile", resoudre)
    monkeypatch.setattr(d, "aucun_modele_installe", lambda: False)
    monkeypatch.setattr(d, "prereglage_choisi", lambda: "complet")
    constats = d._modeles_de_la_voix(fichier)
    assert [c.statut for c in constats] == [d.OK, d.ECHEC, d.OK]
    # Linux neuf (2026-12-31) : personne n'a demandé la voix, et tout le reste marchait.
    monkeypatch.setattr(d, "prereglage_choisi", lambda: "")
    assert [c.statut for c in d._modeles_de_la_voix(fichier)] == [d.OK, d.ALERTE, d.OK]


@pytest.mark.parametrize("prereglage, tri", [("", "ALERTE"), ("complet", "ECHEC")])
def test_un_modele_facultatif_jamais_demande_n_est_pas_une_panne(monkeypatch, prereglage, tri):
    """Le modèle des missions, lui, reste un échec quand son fichier manque."""
    from backend.core import config
    from backend.runtime import llamacpp_catalog as cat

    def absent(tag, _):
        raise cat.LlamaCppCatalogError("GGUF not found")

    monkeypatch.setattr(d, "aucun_modele_installe", lambda: False)
    monkeypatch.setattr(d, "prereglage_choisi", lambda: prereglage)
    monkeypatch.setattr(d.sys, "platform", "linux")
    monkeypatch.setattr(config, "load_models_config", lambda: {"roles": {"code": {"model": "a"}, "reranker": {"model": "b"}}})
    monkeypatch.setattr("backend.connectors.inference_client.resolved_backend_for", lambda *a: "llamacpp")
    monkeypatch.setattr(cat, "resolve_profile", absent)
    assert [c.statut for c in d._fenetres(binaire_complet=True)] == [d.ECHEC, getattr(d, tri)]


def test_depuis_un_worktree_on_lit_la_configuration_du_service(tmp_path, monkeypatch):
    """Sans `.env`, le worktree lisait le binaire par défaut et annonçait sept échecs qui n'existaient pas."""
    service = tmp_path / "service"
    (service / "config").mkdir(parents=True)
    (service / "config" / "models.yaml").write_text("roles: {}\n")
    env = tmp_path / "environment"
    env.write_text(f'# commentaire\nHERMES_OS_ROOT={service}\nHERMES_ESSAI_A="lu"\nHERMES_ESSAI_B=ignore\n')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HERMES_ESSAI_A", "x")
    monkeypatch.delenv("HERMES_ESSAI_A")
    monkeypatch.setenv("HERMES_ESSAI_B", "déjà posé")
    monkeypatch.setenv("HERMES_OS_ROOT", "déjà posé")
    assert d.lire_la_configuration_en_service(env) == service
    assert Path.cwd() == service
    assert os.environ["HERMES_ESSAI_A"] == "lu" and os.environ["HERMES_ESSAI_B"] == "déjà posé"


def test_sans_service_installe_on_reste_dans_ce_depot(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert d.lire_la_configuration_en_service(tmp_path / "absent") == ROOT
    assert Path.cwd() == ROOT, "lancé d'ailleurs, il doit quand même trouver ./config/models.yaml"


def test_un_modele_de_l_atelier_sans_preuve_se_voit(monkeypatch):
    """Incident du 27/11 au 23/12/2026 : Gyro et Tiel sans verdict, remplacés par un repli que la carte refusait."""
    from backend.factory import modeles
    from backend.model_intelligence import agentic_probe

    monkeypatch.setattr(modeles, "modele_du_role", lambda role: "gyro-essai")
    monkeypatch.setattr(agentic_probe, "measured_success_for", lambda tag: None)
    constats = d._preuves_de_l_atelier()
    assert [(c.sujet, c.statut) for c in constats] == [("gyro-essai", d.ALERTE)]
    assert "sonder_modeles.py gyro-essai" in constats[0].action

    monkeypatch.setattr(agentic_probe, "measured_success_for", lambda tag: True)
    assert [c.statut for c in d._preuves_de_l_atelier()] == [d.OK]


def test_une_installation_neuve_n_annonce_pas_des_echecs(monkeypatch):
    """Essai Windows n° 8 (2026-12-24) : une installation bonne, sans modèle encore, affichait « 21 échecs »."""
    from backend.runtime import llamacpp_catalog as cat

    def absent(tag, _):
        raise cat.LlamaCppCatalogError("GGUF not found")

    monkeypatch.setattr(cat, "resolve_profile", absent)
    constats = d._fenetres(binaire_complet=True) + d._modeles_de_la_voix()
    assert [c.statut for c in constats] == [d.ALERTE, d.ALERTE]


def test_avant_le_premier_modele_ce_qui_reste_a_poser_n_est_pas_une_panne():
    constats = [d.Constat("moteur", "llama-server", d.ECHEC, "binaire introuvable"), d.Constat("agent", "Hermes Agent", d.ECHEC, "absent"),
                d.Constat("service", "hermes-os-backend.service", d.ECHEC, "arrêté")]
    assert [c.statut for c in d._pas_encore_installes(constats)] == [d.ALERTE, d.ALERTE, d.ECHEC]


def test_le_petit_modele_seul_n_annonce_pas_des_echecs(monkeypatch):
    """Linux neuf avec LFM3 seul (2026-12-31) : le chat répondait, et le diagnostic comptait dix-huit échecs."""
    from types import SimpleNamespace

    from backend.core import config
    from backend.installation.principal import BASE
    from backend.runtime import llamacpp_catalog as cat

    def profil(tag, _):
        if tag != BASE:
            raise cat.LlamaCppCatalogError("GGUF not found")
        return SimpleNamespace(context=16384, mmproj_path="", ctk="q8_0", ctv="q8_0", lanceur="")

    roles = {"standard": {"model": BASE, "num_ctx": 65536}, "code": {"model": "autre"}, "reasoning": {"model": "autre"}}
    monkeypatch.setattr(config, "load_models_config", lambda: {"roles": roles})
    monkeypatch.setattr("backend.connectors.inference_client.resolved_backend_for", lambda *a: "llamacpp")
    monkeypatch.setattr(cat, "resolve_profile", profil)
    constats = d._fenetres(binaire_complet=True)
    assert [c.statut for c in constats] == [d.OK, d.ALERTE] and "2 rôles attendent" in constats[1].raison
    assert [c.statut for c in d._modeles_de_la_voix()] == [d.ALERTE]


def test_les_services_se_controlent_aussi_sous_windows():
    assert [c.statut for c in d._services_windows(lambda port: port == 8000)] == [d.OK, d.ALERTE]


def test_les_releves_marchent_sans_proc(monkeypatch):
    """Sous Windows, `/proc` n'existe pas : le diagnostic s'arrêtait dessus et la mémoire s'affichait à 0 %."""
    import builtins

    from backend.monitoring.system_monitor import SystemMonitor

    monkeypatch.setattr(d.Path, "is_dir", lambda self: False)
    assert any(d._processus())
    vrai = builtins.open

    def sans_proc(chemin, *a, **k):
        if str(chemin).startswith("/proc"):
            raise FileNotFoundError(chemin)
        return vrai(chemin, *a, **k)

    monkeypatch.setattr("backend.monitoring.system_monitor.open", sans_proc, raising=False)
    m = SystemMonitor.__new__(SystemMonitor)
    assert m._get_memory_percent() > 0 and m._get_memory_available_mb() > 0


def test_sans_docker_le_diagnostic_dit_que_l_agent_n_ecrit_pas():
    """L'agent répond sans Docker, mais n'écrit rien : l'échec passait pour celui du modèle."""
    assert d._terminal_isole(lambda mots: 1)[0].statut == d.ALERTE
    sans_image = d._terminal_isole(lambda mots: int(mots[1] == "image"))[0]
    assert sans_image.statut == d.ALERTE and "absente" in sans_image.raison
    assert d._terminal_isole(lambda mots: 0)[0].statut == d.OK


def test_une_table_de_calcul_perimee_se_voit(tmp_path):
    """La mise à jour de ROCm vers 10.2 a rendu muette la table de Gyro : lecture plus lente, aucune erreur (2026-12-24)."""
    fiche = tmp_path / "rocm" / "lib" / "cmake" / "rocblas" / "rocblas-config-version.cmake"
    fiche.parent.mkdir(parents=True)
    fiche.write_text('set(PACKAGE_VERSION "5.8.0")\n')
    controle = lambda: d._table_de_calcul(tmp_path / "rocm", tmp_path / "strata")  # noqa: E731
    assert controle() == [], "sans table, rien n'a été perdu"
    tables = tmp_path / "strata" / "tables-rocblas"
    tables.mkdir(parents=True)
    ancienne = tables / "gfx1030-rocblas-5.2.0.dabb6df2b98-dirty.txt"
    ancienne.write_text("")
    assert [c.statut for c in controle()] == [d.ALERTE]
    juste = tables / "gfx1030-rocblas-5.8.0.txt"
    juste.write_text("")
    os.utime(juste, (fiche.stat().st_ctime + 5,) * 2)
    assert [c.statut for c in controle()] == [d.OK]
    os.utime(juste, (fiche.stat().st_ctime - 5,) * 2)
    assert [c.statut for c in controle()] == [d.ALERTE], "le paquet réinstallé change les indices à version égale"
