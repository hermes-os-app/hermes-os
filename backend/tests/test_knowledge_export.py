"""Knowledge — capture et export vers le vault Hermes OS.

Chaque test nomme le défaut qu'il empêche. Les sources sont de vraies
bases SQLite construites ici avec les colonnes que lisent les
collecteurs ; le vault est un vrai dossier temporaire.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

import pytest

from backend.knowledge import service as service_mod
from backend.knowledge.collecteurs import Sources
from backend.knowledge.ecriture import SUFFIXE_CONFLIT, EcritureRefusee, ecrire_note
from backend.knowledge.journal import JournalExport
from backend.knowledge.service import KnowledgeService
from backend.knowledge.vaults import RegistreVaults, Vault, VaultRefuse

HERMES_SQL = """
CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT, description TEXT, root_path TEXT,
  repository TEXT, branch TEXT, status TEXT, tags TEXT, created_at TEXT, updated_at TEXT,
  kind TEXT, instructions TEXT);
CREATE TABLE conversation_session (session_id TEXT PRIMARY KEY, user_id TEXT, status TEXT,
  title TEXT, context_json TEXT, metadata_json TEXT, created_at TEXT, updated_at TEXT,
  title_custom TEXT, archived_at TEXT, pinned_at TEXT, project_id TEXT);
CREATE TABLE conversation_message (id INTEGER PRIMARY KEY, session_id TEXT, seq INTEGER,
  role TEXT, content TEXT, timestamp TEXT, agent_id TEXT, mission_id TEXT, metadata_json TEXT);
CREATE TABLE pending_approvals (id TEXT PRIMARY KEY, action_type TEXT, description TEXT,
  target_path TEXT, requesting_agent TEXT, reason TEXT, status TEXT, project_id TEXT,
  created_at TEXT, decided_at TEXT, portee TEXT);
CREATE TABLE qualif_campagne (id TEXT PRIMARY KEY, modele TEXT, niveau TEXT, statut TEXT,
  roles_json TEXT, erreur TEXT, cree_le REAL, fini_le REAL);
CREATE TABLE qualif_execution (id TEXT PRIMARY KEY, campagne_id TEXT, benchmark TEXT, mode TEXT,
  statut TEXT, officiel INTEGER, agregat_json TEXT, raison TEXT, debut REAL, fin REAL);
"""
OS_SQL = """
CREATE TABLE missions (mission_id TEXT PRIMARY KEY, titre TEXT, statut TEXT, type TEXT,
  priorite TEXT, projet TEXT, cree_le TEXT, maj_le TEXT, document TEXT);
CREATE TABLE execution_journal (execution TEXT, seq INTEGER, mission_id TEXT, type TEXT,
  niveau TEXT, titre TEXT, horodatage TEXT);
"""


def _base(tmp_path: Path) -> Sources:
    h, o = tmp_path / "hermes.db", tmp_path / "hermes_os.db"
    with sqlite3.connect(h) as c:
        c.executescript(HERMES_SQL)
        c.execute("INSERT INTO projects VALUES('p1','Projet Un','desc',NULL,NULL,NULL,'active','[]',"
                  "'2026-10-01 10:00:00','2026-10-01 10:00:00','code','')")
        c.execute("INSERT INTO conversation_session VALUES('conv_a','u','active','Bonjour','{}','{}',"
                  "'2026-10-02T10:00:00+00:00','2026-10-02T10:00:00+00:00',NULL,NULL,NULL,'p1')")
        c.execute("INSERT INTO conversation_session VALUES('conv_vide','u','active','Vide','{}','{}',"
                  "'2026-10-02T10:00:00+00:00','2026-10-02T10:00:00+00:00',NULL,NULL,NULL,NULL)")
        c.execute("INSERT INTO conversation_message VALUES(1,'conv_a',0,'user','Salut',"
                  "'2026-10-02T10:00:01+00:00','','','{}')")
        c.execute("INSERT INTO conversation_message VALUES(2,'conv_a',1,'hermes','Bonjour !',"
                  "'2026-10-02T10:00:05+00:00','','','{\"model\": \"m1\"}')")
        c.execute("INSERT INTO pending_approvals VALUES('ap1','file_write','d','/w/x','agent','r',"
                  "'refused','p1','2026-10-03 09:00:00','2026-10-03 09:01:00','unique')")
        c.execute("INSERT INTO pending_approvals VALUES('ap2','file_write','d','/w/y','agent','r',"
                  "'pending','p1','2026-10-03 09:00:00',NULL,'unique')")
        c.execute("INSERT INTO qualif_campagne VALUES('qc1','mod','quick','terminee','[]','',1791000000,1791000100)")
        c.execute("INSERT INTO qualif_campagne VALUES('qc2','mod','quick','en_cours','[]','',1791000000,NULL)")
    with sqlite3.connect(o) as c:
        c.executescript(OS_SQL)
        c.execute("INSERT INTO missions VALUES('m1','Faire un site','completed','dev','n','p1',"
                  "'2026-10-04T08:00:00+00:00',NULL,'{\"nodes\": [], \"objective\": \"Un site\"}')")
        for i in range(30):
            c.execute("INSERT INTO execution_journal VALUES('x1',?,'m1','agent.tool.completed',"
                      "'info','outil','2026-10-04T08:10:00+00:00')", (i,))
        c.execute("INSERT INTO execution_journal VALUES('x1',99,'m1','mission.failed','error',"
                  "'échec du test','2026-10-04T08:20:00+00:00')")
    return Sources(h, o)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("OBSIDIAN_VAULT_PATH", raising=False)
    sources = _base(tmp_path)
    registre = RegistreVaults(tmp_path / "registre.json", config_obsidian=tmp_path / "absent.json")
    registre.definir_hermes(str(tmp_path / "vault"))
    journal = JournalExport(tmp_path / "knowledge.db")
    svc = KnowledgeService(registre=registre, journal=journal, sources=sources)
    return svc, tmp_path / "vault", sources


def _notes(vault: Path) -> list[Path]:
    return sorted(p for p in vault.rglob("*.md"))


def test_un_evenement_n_est_pas_une_note(env):
    """Amendement de l'opérateur : 31 entrées de journal pour une mission
    donnent **une** note de synthèse, et une session vide aucune."""
    svc, vault, _ = env
    bilan = svc.passe()
    assert bilan["statut"] == "termine"
    missions = list((vault / "30 - Missions").glob("*.md"))
    assert len(missions) == 1
    texte = missions[0].read_text()
    assert "hos_nature: synthese" in texte
    assert "31 entrées" in texte and "échec du test" in texte
    assert "outil" not in texte.split("## Journal")[1].split("échec")[0].replace("agent.tool.completed", "")
    convs = list((vault / "20 - Conversations").rglob("*.md"))
    assert len(convs) == 1 and "hos_nature: transcription" in convs[0].read_text()
    assert svc.journal.note("conv:conv_vide") is None


def test_deux_passes_ne_reecrivent_rien(env):
    """Idempotence : une passe qui réécrirait tout effacerait la
    différence entre une note modifiée à la main et un nouveau rendu."""
    svc, vault, _ = env
    svc.passe()
    mtimes = {p: p.stat().st_mtime_ns for p in _notes(vault)}
    bilan = svc.passe(depuis_zero=True)
    assert bilan["compteurs"].get("ecrites", 0) == 0
    assert bilan["compteurs"]["inchangees"] > 0
    assert {p: p.stat().st_mtime_ns for p in _notes(vault)} == mtimes


def test_simulation_n_ecrit_rien(env):
    svc, vault, _ = env
    bilan = svc.passe(simulation=True)
    assert bilan["simulation"] is True and bilan["compteurs"]["ecrites"] > 0
    assert not vault.exists() or _notes(vault) == []
    assert svc.journal.curseurs() == {} and svc.journal.compter()["total"] == 0


def test_seul_ce_qui_change_est_reexporte(env):
    svc, vault, sources = env
    svc.passe()
    with sqlite3.connect(sources.hermes_db) as c:
        c.execute("INSERT INTO conversation_message VALUES(3,'conv_a',2,'user','Encore',"
                  "'2026-10-05T10:00:00+00:00','','','{}')")
    bilan = svc.passe()
    assert bilan["compteurs"]["ecrites"] == 1
    assert "Encore" in next((vault / "20 - Conversations").rglob("*.md")).read_text()


def test_passe_interrompue_reprend_et_est_marquee(env, monkeypatch):
    """Un processus tué en pleine passe laisse un job `en_cours` : il
    devient `interrompu` au démarrage, et la reprise ne refait pas ce qui
    était déjà écrit."""
    svc, vault, _ = env
    vrai = service_mod.ecrire_note
    appels = {"n": 0}

    def coupe(*a, **k):
        appels["n"] += 1
        if appels["n"] == 3:
            raise KeyboardInterrupt
        return vrai(*a, **k)

    monkeypatch.setattr(service_mod, "ecrire_note", coupe)
    with pytest.raises(KeyboardInterrupt):
        svc.passe()
    svc._verrou = threading.Lock()  # le processus est mort avec son verrou
    assert svc.journal.reconcilier() == 1
    assert svc.journal.jobs(1)[0]["statut"] == "interrompu"
    monkeypatch.setattr(service_mod, "ecrire_note", vrai)
    bilan = svc.passe()
    assert bilan["compteurs"]["ecrites"] >= 1
    assert bilan["compteurs"].get("inchangees", 0) == 0  # les deux premières ne sont pas relues
    assert svc.passe()["compteurs"].get("ecrites", 0) == 0


def test_note_modifiee_a_la_main_jamais_ecrasee(env):
    svc, vault, sources = env
    svc.passe()
    note = next((vault / "20 - Conversations").rglob("*.md"))
    note.write_text(note.read_text() + "\nMa remarque.\n")
    with sqlite3.connect(sources.hermes_db) as c:
        c.execute("INSERT INTO conversation_message VALUES(3,'conv_a',2,'user','Nouveau',"
                  "'2026-10-05T10:00:00+00:00','','','{}')")
    bilan = svc.passe()
    assert bilan["compteurs"]["conflits"] == 1
    assert "Ma remarque." in note.read_text() and "Nouveau" not in note.read_text()
    cote = note.with_name(note.name[:-3] + SUFFIXE_CONFLIT)
    assert "Nouveau" in cote.read_text()
    assert svc.journal.note("conv:conv_a")["statut"] == "conflit"
    svc.resoudre_conflit("conv:conv_a", "prendre")
    assert "Nouveau" in note.read_text() and not cote.exists()
    assert svc.journal.note("conv:conv_a")["statut"] == "a_jour"


def test_garder_sa_version_l_adopte(env):
    svc, vault, sources = env
    svc.passe()
    note = next((vault / "20 - Conversations").rglob("*.md"))
    note.write_text("à moi\n")
    with sqlite3.connect(sources.hermes_db) as c:
        c.execute("INSERT INTO conversation_message VALUES(3,'conv_a',2,'user','x',"
                  "'2026-10-05T10:00:00+00:00','','','{}')")
    svc.passe()
    svc.resoudre_conflit("conv:conv_a", "garder")
    assert note.read_text() == "à moi\n"
    assert not note.with_name(note.name[:-3] + SUFFIXE_CONFLIT).exists()
    with sqlite3.connect(sources.hermes_db) as c:
        c.execute("INSERT INTO conversation_message VALUES(4,'conv_a',3,'user','y',"
                  "'2026-10-06T10:00:00+00:00','','','{}')")
    svc.passe(depuis_zero=True)
    assert note.read_text() == "à moi\n"
    assert svc.journal.note("conv:conv_a")["statut"] == "ignoree"


def test_note_supprimee_a_la_main_pas_recreee(env):
    svc, vault, sources = env
    svc.passe()
    note = next((vault / "20 - Conversations").rglob("*.md"))
    note.unlink()
    svc.passe(depuis_zero=True)
    assert not note.exists()
    assert svc.journal.note("conv:conv_a")["statut"] == "ignoree"
    svc.resoudre_conflit("conv:conv_a", "reactiver")
    svc.passe()
    assert note.exists()


def test_lien_symbolique_dans_le_vault_refuse(env, tmp_path):
    """Un lien posé dans le vault ferait sortir l'écriture du vault sans
    que le chemin textuel le montre."""
    svc, vault, _ = env
    dehors = tmp_path / "dehors"
    dehors.mkdir()
    vault.mkdir(parents=True)
    (vault / "20 - Conversations").symlink_to(dehors, target_is_directory=True)
    bilan = svc.passe()
    assert bilan["compteurs"]["erreurs"] >= 1
    assert list(dehors.rglob("*")) == []
    assert svc.journal.note("conv:conv_a")["statut"] == "erreur"


def test_note_lien_symbolique_refusee(tmp_path):
    vault = Vault(id="v", nom="v", chemin=str(tmp_path / "v"), genre="hermes")
    (tmp_path / "v").mkdir()
    cible = tmp_path / "secret.md"
    cible.write_text("x")
    (tmp_path / "v" / "a.md").symlink_to(cible)
    with pytest.raises(EcritureRefusee):
        ecrire_note(vault, "a.md", "y", empreinte_ecrite=None)
    assert cible.read_text() == "x"


@pytest.mark.parametrize("chemin", ["../x.md", "/etc/x.md", "a/../../x.md", ".obsidian/app.json", ""])
def test_traversee_refusee(tmp_path, chemin):
    vault = Vault(id="v", nom="v", chemin=str(tmp_path / "v"), genre="hermes")
    with pytest.raises(EcritureRefusee):
        ecrire_note(vault, chemin, "y", empreinte_ecrite=None)


def test_vault_personnel_jamais_ecrit(tmp_path, monkeypatch):
    """Le vault de l'opérateur est en lecture seule par type : même un
    appel direct est refusé, et une passe ne le touche pas."""
    perso = tmp_path / "perso"
    perso.mkdir()
    (perso / "note.md").write_text("à moi")
    avant = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in perso.rglob("*")}
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", str(perso))
    registre = RegistreVaults(tmp_path / "r.json", config_obsidian=tmp_path / "absent.json")
    registre.definir_hermes(str(tmp_path / "hos"))
    (v,) = registre.personnels()
    assert v.genre == "personnel" and not v.ecriture
    with pytest.raises(EcritureRefusee):
        ecrire_note(v, "x.md", "y", empreinte_ecrite=None)
    svc = KnowledgeService(registre=registre, journal=JournalExport(tmp_path / "k.db"),
                           sources=_base(tmp_path))
    svc.passe()
    assert {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in perso.rglob("*")} == avant


def test_vault_hermes_ne_peut_recouvrir_le_personnel(tmp_path, monkeypatch):
    perso = tmp_path / "perso"
    perso.mkdir()
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", str(perso))
    registre = RegistreVaults(tmp_path / "r.json", config_obsidian=tmp_path / "absent.json")
    with pytest.raises(VaultRefuse):
        registre.definir_hermes(str(perso / "Hermes OS"))


def test_secrets_et_raisonnement_absents_du_vault(env):
    svc, vault, sources = env
    with sqlite3.connect(sources.hermes_db) as c:
        c.execute("INSERT INTO conversation_message VALUES(3,'conv_a',2,'hermes',?,"
                  "'2026-10-05T10:00:00+00:00','','','{}')",
                  ("<think>plan caché du modèle</think>Voici la clé : "
                   "OPENAI_API_KEY=sk-proj-abcdefghijklmnopqrstuvwxyz0123456789",))
    svc.passe()
    texte = next((vault / "20 - Conversations").rglob("*.md")).read_text()
    assert "plan caché" not in texte
    assert "abcdefghijklmnopqrstuvwxyz0123456789" not in texte
    assert "Voici la clé" in texte


def test_campagne_en_cours_et_approbation_en_attente_non_exportees(env):
    svc, vault, _ = env
    svc.passe()
    assert svc.journal.note("qualif:qc1") is not None
    assert svc.journal.note("qualif:qc2") is None
    aegis = next((vault / "50 - Décisions" / "Aegis").glob("*.md")).read_text()
    assert "refused" in aegis and "/w/y" not in aegis


def test_journal_du_jour_et_accueil(env):
    svc, vault, _ = env
    svc.passe()
    jour = (vault / "80 - Journal" / "2026" / "2026-10-04.md").read_text()
    assert "[[30 - Missions/" in jour
    accueil = (vault / "00 - Accueil" / "Hermes OS.md").read_text()
    assert "apprentissages" in accueil  # famille non capturée nommée, pas inventée


def test_observateur_marque_les_familles(env, caplog):
    """Par le vrai bus : ce test passait un objet que le bus n'envoie jamais, et l'observateur a échoué à chaque
    événement du 16 octobre au 24 décembre 2026, au niveau DEBUG. Les décisions attendaient la passe complète."""
    from backend.core.event_hub import EventHub

    svc, *_ = env
    bus = EventHub()
    bus.ajouter_observateur(svc.observer)
    bus.publish("approval.granted", {"id": "x"})
    assert svc._sales == {"decisions_aegis"}
    assert not caplog.records


def test_un_observateur_en_echec_se_voit_une_fois(caplog):
    from backend.core.event_hub import EventHub

    def casse(genre):
        """Mauvaise signature, comme celle du coffre."""

    bus = EventHub()
    bus.ajouter_observateur(casse)
    for _ in range(3):
        bus.publish("approval.granted", {})
    assert [r.levelname for r in caplog.records if r.levelname != "DEBUG"] == ["ERROR"]


def test_lecture_des_sources_en_lecture_seule(env):
    """Un collecteur qui écrirait dans `hermes.db` pendant une campagne :
    la connexion est ouverte en `mode=ro`."""
    _, _, sources = env
    with sources.lire(sources.hermes_db) as c:
        with pytest.raises(sqlite3.OperationalError):
            c.execute("DELETE FROM projects")
