"""Ce que Hermes OS apprend de lui-même : il compte juste, il propose sans insister, et il ne change seul que ce qui se défait (2026-12-30)."""
import asyncio
import json
import shutil
import sqlite3
import subprocess
import sys
import time
import types
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from backend.progres import battements, cycle, echecs, magasin, preuve, repetitions

JOUR = 86_400


@pytest.fixture(autouse=True)
def _racine(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setattr(etat, "racine", lambda: tmp_path)
    (tmp_path / "db").mkdir()
    return tmp_path


def _bases(racine: Path, *, runs=(), tours=(), messages=()):
    with sqlite3.connect(racine / "db" / "hermes_os.db") as c:
        c.execute("CREATE TABLE runs (raison, cree_le, statut)")
        c.executemany("INSERT INTO runs VALUES (?, ?, ?)", runs)
    with sqlite3.connect(racine / "db" / "hermes.db") as c:
        c.execute("CREATE TABLE conversation_tour (session_id, raison_fin, debut, fin, statut)")
        c.executemany("INSERT INTO conversation_tour VALUES (?, ?, ?, ?, ?)", tours)
        c.execute("CREATE TABLE conversation_session (session_id, archived_at, metadata_json)")
        c.execute("CREATE TABLE conversation_message (id INTEGER PRIMARY KEY, session_id, role, content, timestamp)")
        for n, (texte, quand, archive, meta) in enumerate(messages):
            c.execute("INSERT INTO conversation_session VALUES (?, ?, ?)", (f"s{n}", archive, json.dumps(meta)))
            c.execute("INSERT INTO conversation_message (session_id, role, content, timestamp) VALUES (?, 'user', ?, ?)", (f"s{n}", texte, quand.isoformat()))


# ── Le carnet ────────────────────────────────────────────────────────────


def test_la_meme_panne_se_compte_une_fois_et_un_arret_voulu_n_en_est_pas_une(_racine):
    t = time.time()
    _bases(_racine, runs=[("no VRAM admission for 'bonsai' (13.2GB requested) after 60s", t - 50, "echoue"),
                          ("no VRAM admission for 'tiel' (9.1GB requested) after 12s", t - 40, "echoue"),
                          ("KeyError 'abc' in /home/x/y/z.py line 12", t - 30, "echoue"), ("KeyError 'def' in /home/x/y/z.py line 40", t - 20, "echoue"),
                          ("no VRAM admission", t - 90 * JOUR, "echoue")],
           tours=[("s", "annulé par l'opérateur", t, None, "erreur")])
    c = echecs.carnet()
    assert sorted((g["fois"], g["nature"]) for g in c) == [(2, "defaut"), (2, "ressource")]


def test_une_panne_corrigee_revient_si_elle_se_reproduit_une_ignoree_jamais(_racine):
    _bases(_racine, runs=[("ZeroDivisionError dans le calcul", time.time() - 100, "echoue")])
    ident = echecs.carnet()[0]["id"]
    echecs.noter(ident, "corrige")
    assert echecs.carnet()[0]["etat"] == "corrige" and echecs.ouverts(time.time() - JOUR) == []
    with sqlite3.connect(_racine / "db" / "hermes_os.db") as c:
        c.execute("INSERT INTO runs VALUES ('ZeroDivisionError dans le calcul', ?, 'echoue')", (time.time() + 5,))
    assert echecs.carnet()[0]["etat"] == "revenue"
    echecs.noter(ident, "ignoree")
    assert echecs.carnet()[0]["etat"] == "ignoree"


def test_un_pc_neuf_n_a_rien_a_montrer():
    assert echecs.carnet() == [] and battements.pannes() == [] and repetitions.chercher() == 0


# ── Les mécanismes muets ─────────────────────────────────────────────────


def test_un_mecanisme_qui_echoue_deux_fois_ou_se_tait_se_montre():
    battements.battre("relecture", erreur="TypeError : schema")
    assert battements.pannes() == [], "une panne isolée n'alerte pas"
    battements.battre("relecture", erreur="TypeError : schema")
    assert [p["id"] for p in battements.pannes()] == ["relecture"]
    battements.battre("relecture")
    assert battements.pannes() == []
    assert [p["id"] for p in battements.pannes(time.time() + 5 * JOUR)] == ["relecture"]


def test_des_choix_de_modele_sans_resultat_alertent(_racine):
    with sqlite3.connect(_racine / "db" / "hermes.db") as c:
        c.execute("CREATE TABLE intel_decision (created_at, outcome_at, kind)")
        c.executemany("INSERT INTO intel_decision VALUES (?, NULL, 'primary')", [(time.time() - 7200 - i,) for i in range(25)])
    assert [p["id"] for p in battements.pannes()] == ["decisions"]
    with sqlite3.connect(_racine / "db" / "hermes.db") as c:
        c.execute("UPDATE intel_decision SET outcome_at = 1 WHERE rowid = 3")
    assert battements.pannes() == []


# ── Les répétitions ──────────────────────────────────────────────────────

MIDI = datetime.now().astimezone().replace(hour=8, minute=10, second=0, microsecond=0) - timedelta(days=1)


def _msg(texte, jours, minute=0, archive=None, meta=None):
    return (texte, MIDI - timedelta(days=jours) + timedelta(minutes=minute), archive, meta or {})


def test_une_demande_reguliere_devient_une_routine_et_montre_ce_qu_elle_aurait_fait(_racine):
    _bases(_racine, messages=[_msg("Résume les actualités sur les modèles locaux", 0), _msg("résume-moi les actualités des modèles locaux", 1, 20),
                              _msg("Résume les actualités modèles locaux stp", 2, -15), _msg("Quelle est la capitale du Pérou", 1)])
    assert repetitions.chercher() == 1
    p = repetitions.lister()[0]
    assert (p["genre"], p["heure"], p["jours"], p["fois"]) == ("routine", "08:10", [], 3)
    assert sum(e["demandee"] for e in p["essai"]) == 3 and 6 <= len(p["essai"]) <= 8
    assert repetitions.chercher() == 0, "la même proposition ne revient pas à chaque passage"


@pytest.mark.parametrize("messages", [
    [_msg("Résume les actualités sur les modèles locaux", 0, i) for i in range(5)],
    [_msg("Résume les actualités sur les modèles locaux", i, meta={"travail_de_fond": True}) for i in range(4)],
    [_msg("Résume les actualités sur les modèles locaux", i, archive="2026-12-30") for i in range(4)]])
def test_ni_un_meme_jour_ni_un_travail_de_fond_ni_des_essais_archives_ne_font_une_habitude(_racine, messages):
    _bases(_racine, messages=messages)
    assert repetitions.chercher() == 0


def test_jamais_vaut_pour_toujours_et_plus_tard_attend(_racine):
    _bases(_racine, messages=[_msg("Range mes factures du garage", i, i * 240) for i in range(3)])
    repetitions.chercher()
    p = repetitions.lister()[0]
    assert p["genre"] == "competence", "aucune heure régulière"
    repetitions.repondre(p["id"], "jamais")
    assert repetitions.chercher(time.time() + 20 * JOUR) == 0 and repetitions.lister()[0]["etat"] == "jamais"
    with pytest.raises(ValueError):
        repetitions.repondre(p["id"], "oui")


def test_un_rappel_devient_une_regle_sans_modele_et_s_arrete(_racine, monkeypatch):
    from backend.automatismes import regles

    monkeypatch.setattr(regles, "_fichier", lambda: _racine / "regles.json")
    _bases(_racine, messages=[_msg("Rappelle-moi de sortir les poubelles", i * 7) for i in range(3)])
    repetitions.chercher()
    p = repetitions.lister()[0]
    assert p["genre"] == "regle" and p["jours"] == [MIDI.weekday()]
    assert repetitions.repondre(p["id"], "oui")["etat"] == "acceptee"
    r = regles.lister()[0]
    assert (r["quand"], r["alors"], r["texte"], r["jours"]) == ("horaire", "telephone", "sortir les poubelles", [MIDI.weekday()])
    repetitions.arreter(p["id"])
    assert regles.lister() == []


def test_une_routine_acceptee_attend_l_accord_d_aegis_puis_reprend_seule(_racine, monkeypatch):
    from backend.services import routines_agent

    reponses = [{"statut": "approbation_requise"}, {"statut": "creee", "id": "r1"}]
    vus = []
    monkeypatch.setattr(routines_agent, "creer", lambda *a, **k: vus.append(a) or reponses.pop(0))
    _bases(_racine, messages=[_msg("Résume les actualités sur les modèles locaux", i) for i in range(3)])
    repetitions.chercher()
    p = repetitions.lister()[0]
    assert repetitions.repondre(p["id"], "oui")["etat"] == "accord"
    assert repetitions.apres_accord("Autre chose", vus[0][1]) is False
    assert repetitions.apres_accord(vus[0][0], vus[0][1]) is True and vus[0] == vus[1]
    assert vus[0][1] == "10 8 * * *"


def test_les_jours_de_la_routine_suivent_le_calendrier_de_cron():
    assert repetitions.cron("07:05", [0, 6]) == "5 7 * * 1,0"


# ── L'autonomie ──────────────────────────────────────────────────────────


def _ouvrir(*domaines):
    cycle._changer(domaines={d: True for d in domaines})


def test_ouvrir_un_domaine_demande_un_accord_le_couper_non(monkeypatch):
    from backend.core import agent_registry
    from backend.security.aegis_engine import Verdict

    verdicts = [Verdict.REQUIRE_HUMAN_VALIDATION, Verdict.ALLOW]
    aegis = types.SimpleNamespace(evaluate=lambda r: types.SimpleNamespace(verdict=verdicts.pop(0), reason=""))
    monkeypatch.setattr(agent_registry, "get_agent_registry", lambda: {"aegis": aegis})
    assert cycle.basculer("code", True)["statut"] == "approbation_requise" and not cycle.ouvert("code")
    cycle.apres_accord({"status": "approved", "discriminants": json.dumps({"domaine": "code"})})
    assert cycle.ouvert("code")
    cycle.basculer("code", False)
    assert not cycle.ouvert("code") and not verdicts


def test_l_ouverture_d_un_domaine_est_a_validation_obligatoire():
    import yaml

    d = yaml.safe_load((Path(__file__).parents[2] / "config" / "security.yaml").read_text(encoding="utf-8"))
    regles = next(v for v in d.values() if isinstance(v, dict) and cycle.ACTION_AEGIS in v)
    assert regles[cycle.ACTION_AEGIS]["mandatory_validation"] is True


def test_tout_coupe_rien_ne_bouge(monkeypatch):
    async def interdit(*a, **k):
        raise AssertionError("aucun domaine n'est ouvert")

    for nom in ("_chat", "_modeles", "_code", "_relancer"):
        monkeypatch.setattr(cycle, nom, interdit)
    monkeypatch.setattr("backend.factory.ameliorations.actif", lambda *a: False)
    assert asyncio.run(cycle.passer()) is None


def test_un_doublon_de_consigne_part_seul_et_revient_d_un_clic(_racine, monkeypatch):
    from backend.conversation import corrections

    monkeypatch.setattr(corrections, "_fichier", lambda: _racine / "corrections.json")
    for texte in ("Réponds en français", "Ne réponds pas en français", "Réponds en 3 lignes", "Réponds en 5 lignes"):
        corrections.retenir(texte)
    assert asyncio.run(cycle._chat()) is None, "un nombre ou une négation change le sens"
    corrections.retenir("Réponds en français, stp")
    _ouvrir("chat")
    e = asyncio.run(cycle.passer())
    assert e["statut"] == "pose" and len(corrections.lister()) == 4
    cycle.annuler(e["id"])
    assert len(corrections.lister()) == 5
    with pytest.raises(cycle.Refus):
        cycle.annuler(e["id"])


def test_un_seul_changement_par_nuit_et_pause_apres_deux_essais_rates(monkeypatch):
    faits = []

    async def rate(**k):
        faits.append("code")
        return cycle._noter("code", "essai", statut="ecarte", detail="raté")

    async def chat():
        faits.append("chat")
        return cycle._noter("chat", "x", statut="pose")

    async def rien():
        return []

    monkeypatch.setattr(cycle, "_code", rate)
    monkeypatch.setattr(cycle, "_chat", chat)
    monkeypatch.setattr(cycle, "_relancer", rien)
    _ouvrir("code", "chat")
    asyncio.run(cycle.passer())
    assert faits == ["code"], "un essai par nuit, même raté"
    asyncio.run(cycle.passer())
    assert faits == ["code", "chat"], "chaque domaine commence à son tour"
    for _ in range(2):
        cycle._noter("code", "essai", statut="ecarte")
    assert cycle.etat()["pause"] is True and "pause" in cycle.du_matin()
    assert asyncio.run(cycle.passer()) is None and len(faits) == 2
    assert cycle.reprendre()["pause"] is False


def test_un_reglage_qui_ne_tient_pas_repart_aussitot(monkeypatch):
    from backend.learning import boucle

    p = {"id": "p1", "statut": boucle.PROPOSEE, "cible": "decide.seuil_oui", "actuelle": 0.7, "proposee": 0.6, "porte": {"raison": "mieux"}}
    gestes = []
    monkeypatch.setattr(boucle, "diagnostiquer", lambda: {})
    monkeypatch.setattr(boucle, "lister", lambda: [p])
    monkeypatch.setattr(boucle, "retablir", lambda pid: gestes.append(("retablir", pid)))
    monkeypatch.setattr(boucle, "appliquer", lambda pid, accord_permanent: gestes.append((pid, accord_permanent)) or
                        {"statut": boucle.APPLIQUEE, "verification": {"conforme": len(gestes) > 2}})
    assert asyncio.run(cycle._modeles())["statut"] == "ecarte" and gestes == [("p1", True), ("retablir", "p1")]
    assert asyncio.run(cycle._modeles())["defaire"] == {"genre": "reglage", "proposition": "p1"}
    p["cible"] = "routage.code"
    assert asyncio.run(cycle._modeles()) is None, "le modèle d'un rôle reste à l'opérateur"


def test_aucune_route_n_expose_l_accord_permanent():
    racine = Path(__file__).parents[1]
    assert [f.relative_to(racine).as_posix() for f in racine.rglob("*.py") if "tests" not in f.parts and "accord_permanent=True" in f.read_text("utf-8")] == \
        ["progres/cycle.py"]


@pytest.fixture
def chantier(monkeypatch):
    from backend.amelioration import service

    etats = {}
    monkeypatch.setattr(service, "courante", lambda: None)
    monkeypatch.setattr(service, "commencer", lambda titre: {"id": "am_1", "base": "b"})
    monkeypatch.setattr(service, "abandonner", lambda i: etats.update(etat="abandonnee"))
    monkeypatch.setattr(service, "noter", lambda i, **k: etats.update(k))
    monkeypatch.setattr(service, "voir", lambda i: {"fichiers": [{"chemin": "backend/a.py", "etat": "modifié"}], "refus": []})
    return etats


PANNE = {"id": "x", "titre": "KeyError", "nature": "defaut", "fois": 3, "lieux": ["Chat"], "exemple": "KeyError 'a'", "etat": "ouverte", "amelioration": ""}


@pytest.mark.parametrize("verdict, statut", [("", "pret"), ("aucun test ne reproduit la panne", "ecarte")])
def test_une_correction_n_est_montree_que_prouvee(chantier, monkeypatch, verdict, statut):
    async def agent(texte, fin):
        assert "KeyError 'a'" in texte and "N'installe rien" in texte
        return "fini", "La clé manquait."

    monkeypatch.setattr(preuve, "juger", lambda *a: verdict)
    e = asyncio.run(cycle._code(fin=time.time() + 60, travailler=agent, panne=PANNE))
    assert e["statut"] == statut
    assert chantier.get("prouvee") is (True if not verdict else None) and (chantier.get("etat") == "abandonnee") is bool(verdict)


def test_une_panne_de_l_agent_ne_laisse_pas_de_chantier_ouvert(chantier):
    async def agent(texte, fin):
        raise RuntimeError("carte prise")

    e = asyncio.run(cycle._code(fin=time.time() + 60, travailler=agent, panne=PANNE))
    assert e["statut"] == "ecarte" and "carte prise" in e["detail"] and chantier["etat"] == "abandonnee"


# ── La preuve ────────────────────────────────────────────────────────────


@pytest.fixture
def depot(tmp_path):
    d = tmp_path / "copie"
    d.mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, text=True).stdout.strip()  # noqa: E731
    git("init", "-q")
    (d / "calcul.py").write_text("def double(x):\n    return x + 1\n")
    git("add", "-A")
    git("commit", "-qm", "avant")
    return d, git("rev-parse", "HEAD")


def _pytest(dossier, tests):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests], cwd=dossier, capture_output=True).returncode


def test_la_preuve_exige_un_test_rouge_avant_et_vert_apres(depot):
    d, base = depot
    (d / "test_double.py").write_text("from calcul import double\n\ndef test_double():\n    assert double(4) == 8\n")
    fichiers = [{"chemin": "calcul.py", "etat": "modifié"}, {"chemin": "test_double.py", "etat": "ajouté"}]
    juger = lambda: preuve.juger(fichiers, d, base, lambda x: None, _pytest)  # noqa: E731
    assert "ne passe pas" in juger()
    # Une taille différente : même taille et même seconde, Python relisait la version compilée d'avant (rouge au hasard le 2026-12-31).
    (d / "calcul.py").write_text("def double(x):\n    return 2 * x  # corrigé\n")
    assert juger() == ""
    (d / "test_double.py").write_text("def test_rien():\n    assert True\n")
    assert "ne reproduit pas" in juger()
    assert preuve.juger(fichiers[:1], d, base, lambda x: None, _pytest) and preuve.juger(fichiers[1:], d, base, lambda x: None, _pytest)
    assert [p.name for p in d.parent.iterdir() if p.name.startswith("hermes-avant-")] == []


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="bac à sable absent")
def test_un_test_ecrit_par_un_modele_ne_voit_ni_les_cles_ni_le_reseau(tmp_path, monkeypatch):
    """Joué pour de vrai : ce test-là tourne la nuit sans que personne l'ait lu."""
    maison, code = tmp_path / "maison", tmp_path / "maison" / "code"
    for nom in (".ssh", ".config", ".hermes"):
        (maison / nom).mkdir(parents=True)
        (maison / nom / "secret").write_text("clé")
    code.mkdir()
    monkeypatch.setattr(Path, "home", lambda: maison)
    commande = preuve._commande(code, [])
    # Le dossier temporaire de pytest est sous /tmp, que le bac à sable vide : la maison d'essai y est remontée avant les masques.
    i = commande.index("/run") + 1
    commande[i:i] = ["--ro-bind", str(maison), str(maison)]
    script = ("import os, socket, sys\n"
              f"vu = [n for n in ('.ssh', '.config', '.hermes') if os.path.exists(os.path.join({str(maison)!r}, n, 'secret'))]\n"
              "try:\n    socket.create_connection(('1.1.1.1', 53), 2); vu.append('reseau')\nexcept OSError: pass\n"
              f"try:\n    open(os.path.join({str(maison)!r}, 'trace'), 'w'); vu.append('ecriture')\nexcept OSError: pass\n"
              "open('ici', 'w').close()\nprint(vu, 'HERMES' in str(sorted(os.environ)))\n")
    r = subprocess.run([*commande[:commande.index(str(code / ".venv/bin/python"))], "/usr/bin/python3", "-c", script], capture_output=True, text=True, timeout=60)
    assert r.stdout.startswith("[]"), r.stdout + r.stderr
    assert (code / "ici").exists()
