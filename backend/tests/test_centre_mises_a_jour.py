"""Le centre de mises à jour du Cockpit (2026-10-16).

Chaque test nomme le défaut qu'il empêche. Aucun ne touche le réseau, le
vrai checkout de l'agent, le vrai llama-server ni la vraie racine d'état :
dépôts git jetables, binaires factices, racine dans `tmp_path`.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from backend.maj import centre, composants as c


@pytest.fixture(autouse=True)
def pc_de_l_auteur(monkeypatch):
    """Les composants ne se mettent à jour que là : `test_maj_reservee.py` tient l'autre côté."""
    monkeypatch.setattr(c, "chez_l_auteur", lambda: True)


@pytest.fixture
def racine_jetable(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    monkeypatch.setenv("HERMES_LLAMACPP_VERSIONS", str(tmp_path / "llamacpp"))
    etat.racine.cache_clear()
    yield tmp_path / "etat"
    etat.racine.cache_clear()


def _git(depot: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=depot, check=True, capture_output=True, text=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}).stdout.strip()


def _commit(depot: Path, nom: str, contenu: str, message: str) -> str:
    (depot / nom).parent.mkdir(parents=True, exist_ok=True)
    (depot / nom).write_text(contenu)
    _git(depot, "add", nom)
    _git(depot, "commit", "-q", "-m", message)
    return _git(depot, "rev-parse", "HEAD")


@pytest.fixture
def depots(tmp_path):
    """Un « distant » et un clone, comme une installation Omarchy."""
    distant = tmp_path / "distant"
    distant.mkdir()
    _git(distant, "init", "-q", "-b", "main")
    _commit(distant, "backend/maj/version.py", 'VERSION = "1.0.0"\n', "v1")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(distant), str(clone))
    return distant, clone


def _executable(chemin: Path, script: str) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("#!/bin/sh\n" + script)
    chemin.chmod(chemin.stat().st_mode | stat.S_IEXEC)
    return chemin


# ── Hermes OS ────────────────────────────────────────────────────────

class TestHermesOS:
    def test_a_jour_quand_le_distant_n_a_rien_de_nouveau(self, depots):
        _, clone = depots
        e = c.verifier_hermes_os(clone)
        assert e.a_jour is True and not e.bloque and not e.erreur

    def test_avance_rapide_disponible_avec_sa_version(self, depots):
        distant, clone = depots
        _commit(distant, "backend/maj/version.py", 'VERSION = "1.1.0"\n', "v1.1")
        e = c.verifier_hermes_os(clone)
        assert e.a_jour is False and e.disponible.startswith("1.1.0") and not e.bloque

    def test_une_branche_divergente_n_est_pas_mise_a_jour_par_fusion(self, depots):
        """Fusionner, c'est décider à la place de l'opérateur."""
        distant, clone = depots
        _commit(distant, "a.txt", "distant", "distant")
        _commit(clone, "b.txt", "local", "local")
        e = c.verifier_hermes_os(clone)
        assert e.a_jour is False and "divergé" in e.bloque

    def test_un_arbre_modifie_bloque_le_retour_arriere_destructeur(self, depots):
        """Le retour arrière passe par git reset --hard : il effacerait ce travail."""
        distant, clone = depots
        _commit(distant, "a.txt", "distant", "distant")
        (clone / "backend/maj/version.py").write_text('VERSION = "bricole"\n')
        e = c.verifier_hermes_os(clone)
        assert "modifiés" in e.bloque


# ── Hermes Agent ─────────────────────────────────────────────────────

class TestAgent:
    def test_ne_suit_que_les_releases_jamais_rc_ni_canary(self):
        """`hermes update` annonçait 13 611 commits de retard sur la dernière release."""
        tags = ["v0.21.5", "rc.14-v0.21.5", "v0.21.4+canary.20260926T065603Z", "v2026.9.24", "abandoned-rc.13-v0.21.5"]
        # Amendé le 2026-10-23 : ce test attendait « v2026.9.24 », un tag calendaire
        # antérieur à la semver — c'était lui qui figeait le défaut (voir
        # test_les_tags_calendaires_de_l_agent_ne_sont_pas_des_releases).
        assert c.derniere_release(tags) == "v0.21.5"

    def test_une_release_plus_recente_est_proposee(self, depots):
        distant, clone = depots
        _git(distant, "tag", "v1.0.0")
        _git(clone, "fetch", "-q", "--tags")
        _git(clone, "checkout", "-q", "--detach", "v1.0.0")
        _commit(distant, "x.txt", "x", "dev")  # un commit de main, pas une release
        assert c.verifier_agent(clone).a_jour is True
        _git(distant, "tag", "v1.1.0")
        e = c.verifier_agent(clone)
        assert (e.installee, e.disponible, e.a_jour) == ("v1.0.0", "v1.1.0", False)

    def test_un_checkout_modifie_est_signale_et_rien_n_est_jete(self, depots):
        distant, clone = depots
        _git(distant, "tag", "v1.0.0")
        _git(clone, "fetch", "-q", "--tags")
        _git(clone, "checkout", "-q", "--detach", "v1.0.0")
        _git(distant, "tag", "v1.1.0", "HEAD")
        _commit(distant, "y.txt", "y", "suite")
        _git(distant, "tag", "v1.2.0")
        (clone / "backend/maj/version.py").write_text("modifié\n")
        e = c.verifier_agent(clone)
        assert e.a_jour is False and "modifications locales" in e.bloque
        assert (clone / "backend/maj/version.py").read_text() == "modifié\n"


# ── llama.cpp ────────────────────────────────────────────────────────

class TestLlamaVerification:
    def test_un_dev_precede_sa_release(self, tmp_path):
        b = _executable(tmp_path / "co" / "build" / "bin" / "llama-server",
                        'echo "version: 0.4.0-dev (build 0, commit unknown)"\n')
        e = c.verifier_llamacpp(str(b), lire_release=lambda: {"tag_name": "v0.7.0"})
        assert (e.installee, e.disponible, e.a_jour) == ("v0.4.0-dev", "v0.7.0", False)

    def test_les_pre_releases_bNNNN_ne_sont_pas_suivies(self, tmp_path):
        b = _executable(tmp_path / "co" / "build" / "bin" / "llama-server", 'echo "version: 0.4.0-dev (build 10809, commit 5266f24da7)"\n')
        e = c.verifier_llamacpp(str(b), lire_release=lambda: {"tag_name": "b11696"})
        assert e.a_jour is None and "inattendu" in e.erreur

    def test_le_marqueur_d_un_build_maison_prime(self, tmp_path):
        co = tmp_path / "co"
        b = _executable(co / "build" / "bin" / "llama-server", 'echo "version: 0.7.0-dev (build 0, commit unknown)"\n')
        (co / c.NOM_MARQUEUR).write_text(json.dumps({"version": [0, 7, 0], "build": 11700, "commit": "abc"}))
        e = c.verifier_llamacpp(str(b), lire_release=lambda: {"tag_name": "v0.7.0"})
        assert e.a_jour is True

    def test_version_illisible_n_est_jamais_dite_a_jour(self, tmp_path):
        b = _executable(tmp_path / "co" / "build" / "bin" / "llama-server", "echo rien\n")
        e = c.verifier_llamacpp(str(b), lire_release=lambda: {"tag_name": "v0.7.0"})
        assert e.a_jour is None and e.installee == "inconnue"


class TestLlamaBascule:
    def test_essai_comparatif_refuse_un_recul_de_debit(self):
        """Un binaire sans noyaux FA mixtes compile très bien et tourne cinq fois moins vite."""
        from backend.maj.llamacpp import Essai, comparer

        ancien = Essai("a", True, 100.0, "29/29")
        assert comparer(ancien, Essai("n", True, 95.0, "29/29"))[0] is True
        ok, raison = comparer(ancien, Essai("n", True, 20.0, "29/29"))
        assert not ok and "recul" in raison
        ok, raison = comparer(ancien, Essai("n", False, raison="calques sur le GPU : 10/29"))
        assert not ok and "10/29" in raison

    def test_les_calques_partiels_sur_le_gpu_font_echouer_l_essai(self):
        from backend.maj.llamacpp import _calques

        assert _calques("load_tensors: offloaded 29/29 layers to GPU") == (29, 29)
        assert _calques("rien") is None

    def test_un_journal_sans_ligne_de_decharge_ne_refuse_pas_un_binaire_sain(self):
        """2026-10-17 : llama.cpp v0.7.0 (et l'ancien binaire, à cette
        verbosité) n'écrit plus « offloaded N/N layers to GPU ». La mise à jour
        était refusée sur « calques : inconnu » alors que le nouveau binaire
        servait à 114 tok/s contre 116, avec 3,1 Gio de VRAM occupés."""
        from backend.maj.llamacpp import sur_la_carte

        gio = 1024**3
        assert sur_la_carte("journal muet", int(3.1 * gio), int(2.9 * gio))[0] is True
        # Rien n'a bougé sur la carte : le modèle tourne sur le processeur.
        ok, preuve = sur_la_carte("journal muet", int(0.1 * gio), int(2.9 * gio))
        assert not ok and "VRAM" in preuve
        # Ni journal ni compteur : on ne devine pas.
        assert sur_la_carte("journal muet", None, int(2.9 * gio))[0] is False
        # Un journal qui annonce un déchargement partiel reste un refus, VRAM ou non.
        assert sur_la_carte("offloaded 10/29 layers to GPU", 3 * gio, 2 * gio)[0] is False

    def test_bascule_et_retour_sans_recompiler(self, racine_jetable, tmp_path):
        from backend.maj import llamacpp as l

        v1, v2 = tmp_path / "v1", tmp_path / "v2"
        v1.mkdir(), v2.mkdir()
        l.basculer_lien(l.lien_actif(), v1)
        l.basculer_lien(l.lien_precedent(), v1)
        l.basculer_lien(l.lien_actif(), v2)
        assert os.readlink(l.lien_actif()) == str(v2)
        l.revenir()
        assert os.readlink(l.lien_actif()) == str(v1) and os.readlink(l.lien_precedent()) == str(v2)

    def test_migration_de_env_garde_une_copie_et_reste_idempotente(self, racine_jetable, tmp_path):
        from backend.maj import llamacpp as l

        env = tmp_path / ".env"
        env.write_text("A=1\nLLAMACPP_BINARY=/ancien/llama-server\nB=2\n")
        assert l.migrer_env(env, lambda m: None) is True
        lignes = env.read_text().splitlines()
        assert "A=1" in lignes and "B=2" in lignes
        assert [x for x in lignes if x.startswith("LLAMACPP_BINARY=")] == [f"LLAMACPP_BINARY={l.binaire_via_actif()}"]
        assert any(p.name.startswith(".env.avant-maj-") for p in tmp_path.iterdir())
        assert l.migrer_env(env, lambda m: None) is False


# ── Hermes Agent : application et retour arrière ─────────────────────

@pytest.fixture
def agent_jetable(tmp_path, depots):
    """Un checkout d'agent sur une release, avec un faux `hermes` et un faux `uv`."""
    distant, _ = depots
    _commit(distant, "acp_adapter/__init__.py", "", "acp")
    _commit(distant, "acp_adapter/entry.py", "", "entry")
    _commit(distant, "cli.py", "import sys\nsys.exit(0)\n", "cli")
    _commit(distant, "pyproject.toml", 'version = "1.0.0"\n', "pyproject")
    _git(distant, "tag", "v1.0.0")
    home = tmp_path / "home"
    racine = home / "hermes-agent"
    _git(tmp_path, "clone", "-q", str(distant), str(racine))
    _git(racine, "checkout", "-q", "--detach", "v1.0.0")
    (racine / "venv" / "bin").mkdir(parents=True)
    (racine / "venv" / "bin" / "python").symlink_to(sys.executable)
    _git(racine, "update-index", "--assume-unchanged", "cli.py")  # rien
    (racine / ".git" / "info" / "exclude").write_text("venv/\n")
    _executable(home / "bin" / "uv", "exit 0\n")
    (home / "config.yaml").write_text("ancienne: config\n")
    hermes = _executable(tmp_path / "hermes", f"""case "$1 $2" in
  "config check") exit 0 ;;
  "config migrate") echo "nouvelle: config" > {home}/config.yaml; exit 0 ;;
  backup*) shift; while [ "$1" != "-o" ]; do shift; done; echo zip > "$2"; exit 0 ;;
esac
exit 0
""")
    return distant, racine, hermes


class TestAgentApplication:
    def test_release_appliquee_et_sauvegarde_prise(self, agent_jetable, tmp_path):
        from backend.maj import agent

        distant, racine, hermes = agent_jetable
        _commit(distant, "pyproject.toml", 'version = "1.1.0"\n', "1.1")
        _git(distant, "tag", "v1.1.0")
        _git(racine, "fetch", "-q", "--tags")
        message = agent.mettre_a_jour("v1.1.0", lambda m: None, racine=racine, hermes=str(hermes), session=lambda r: (True, ""),
                                      dossier_sauvegarde=tmp_path / "sauv")
        assert c.version_agent_installee(racine) == "v1.1.0"
        assert "Sauvegarde" in message
        assert any((tmp_path / "sauv").glob("agent-*/etat.zip"))

    def test_validation_ratee_revient_au_commit_et_a_la_config_d_avant(self, agent_jetable, tmp_path):
        """Une release dont le harnais ACP ne s'importe plus ne doit pas rester en place."""
        from backend.maj import agent

        distant, racine, hermes = agent_jetable
        _commit(distant, "acp_adapter/entry.py", "raise ImportError('cassé')\n", "casse")
        _commit(distant, "pyproject.toml", 'version = "1.1.0"\n', "1.1")
        _git(distant, "tag", "v1.1.0")
        _git(racine, "fetch", "-q", "--tags")
        avant = _git(racine, "rev-parse", "HEAD")
        with pytest.raises(RuntimeError, match="revenu à"):
            agent.mettre_a_jour("v1.1.0", lambda m: None, racine=racine, hermes=str(hermes),
                                dossier_sauvegarde=tmp_path / "sauv")
        assert _git(racine, "rev-parse", "HEAD") == avant
        assert (racine.parent / "config.yaml").read_text() == "ancienne: config\n"

    def test_une_version_dont_aucune_session_ne_repond_est_rendue(self, agent_jetable, tmp_path):
        """La 1.1.0 a retiré le serveur du chat : tout s'importait encore. Seul un vrai tour le montre."""
        from backend.maj import agent

        distant, racine, hermes = agent_jetable
        _commit(distant, "pyproject.toml", 'version = "1.1.0"\n', "1.1")
        _git(distant, "tag", "v1.1.0")
        _git(racine, "fetch", "-q", "--tags")
        avant = _git(racine, "rev-parse", "HEAD")
        with pytest.raises(RuntimeError, match="aucune session ne répond.*flux fermé"):
            agent.mettre_a_jour("v1.1.0", lambda m: None, racine=racine, hermes=str(hermes), dossier_sauvegarde=tmp_path / "sauv",
                                session=lambda r: (False, "flux fermé"))
        assert _git(racine, "rev-parse", "HEAD") == avant

    def test_checkout_modifie_refuse_avant_toute_modification(self, agent_jetable, tmp_path):
        from backend.maj import agent

        distant, racine, hermes = agent_jetable
        (racine / "cli.py").write_text("# modifié localement\n")
        _git(racine, "update-index", "--no-assume-unchanged", "cli.py")
        with pytest.raises(agent.MajAgentImpossible, match="rien n'est jeté"):
            agent.mettre_a_jour("v1.0.0", lambda m: None, racine=racine, hermes=str(hermes),
                                dossier_sauvegarde=tmp_path / "sauv")
        assert (racine / "cli.py").read_text() == "# modifié localement\n"
        assert not (tmp_path / "sauv").exists()


# ── le centre ────────────────────────────────────────────────────────

def _faux(id_: str, **champs) -> object:
    return lambda: c.EtatComposant(id_, c.NOMS[id_], **champs)


class TestCentre:
    def test_une_notification_par_version_pas_par_passage(self, racine_jetable, monkeypatch):
        publies = []
        monkeypatch.setattr(centre, "_publier", lambda cle, charge: publies.append((cle, charge)))
        v = {c.HERMES_AGENT: _faux(c.HERMES_AGENT, installee="v1", disponible="v2", a_jour=False)}
        centre.verifier(verificateurs=v)
        centre.verifier(verificateurs=v)
        assert [p[0] for p in publies] == ["disponible"]
        v = {c.HERMES_AGENT: _faux(c.HERMES_AGENT, installee="v1", disponible="v3", a_jour=False)}
        centre.verifier(verificateurs=v)
        assert len(publies) == 2

    def test_refusee_pendant_un_travail_sans_rien_toucher(self, racine_jetable):
        """Une mise à jour remplace le code d'un agent qui travaille peut-être."""
        centre.verifier(verificateurs={c.HERMES_AGENT: _faux(c.HERMES_AGENT, disponible="v2", a_jour=False)})
        with pytest.raises(centre.MajRefusee, match="campagne"):
            centre.lancer([c.HERMES_AGENT], conditions=lambda: ["une campagne de qualification tourne"],
                          en_fil=False)
        assert centre.lire().get("operation") is None

    @pytest.mark.parametrize("etat, attendu", [
        ({"a_jour": True, "disponible": "v1"}, "aucune mise à jour"),
        ({"a_jour": None, "disponible": "v2"}, "aucune mise à jour"),
        ({"a_jour": False, "disponible": "v2", "bloque": "checkout modifié"}, "checkout modifié"),
    ])
    def test_refusee_sans_mise_a_jour_connue_ou_si_bloquee(self, racine_jetable, etat, attendu):
        centre.verifier(verificateurs={c.HERMES_AGENT: _faux(c.HERMES_AGENT, **etat)})
        with pytest.raises(centre.MajRefusee, match=attendu):
            centre.lancer([c.HERMES_AGENT], conditions=lambda: [], en_fil=False)

    def test_ordre_hermes_os_en_dernier_et_resultats_dits(self, racine_jetable):
        """Hermes OS redémarre le backend qui pilote les autres : il passe en dernier."""
        centre.verifier(verificateurs={i: _faux(i, disponible="x", a_jour=False) for i in c.ORDRE})
        appels = []
        executants = {
            c.HERMES_AGENT: lambda cible: (appels.append("agent") or True, "ok agent", False),
            c.LLAMACPP: lambda cible: (_ for _ in ()).throw(RuntimeError("compilation en échec")),
        }
        centre.lancer([c.HERMES_OS, c.LLAMACPP, c.HERMES_AGENT], conditions=lambda: [],
                      executants=executants, lancer_hermes_os=lambda: appels.append("hermes_os"),
                      en_fil=False)
        assert appels == ["agent", "hermes_os"]
        op = centre.lire()["operation"]
        assert op["resultats"][c.HERMES_AGENT]["ok"] is True
        assert op["resultats"][c.LLAMACPP] == {**op["resultats"][c.LLAMACPP], "ok": False,
                                               "message": "compilation en échec"}
        assert op["statut"] == "en_cours" and op["en_cours"] == c.HERMES_OS
        centre.terminer_composant(c.HERMES_OS, True, "1.0 → 1.1")
        op = centre.lire()["operation"]
        assert op["statut"] == "echouee"  # llama.cpp a échoué : l'opération ne se dit pas réussie
        assert centre.lire()["historique"][0]["id"] == op["id"]

    def test_l_operation_ne_se_bloque_pas_elle_meme_entre_deux_composants(self, racine_jetable):
        """2026-11-27 : llama.cpp refusé « déjà en cours » derrière l'agent, dans la même demande."""
        with centre._verrou() as d:
            d["operation"] = {"id": "op1", "statut": "en_cours"}
        assert "une mise à jour est déjà en cours" in centre.bloquants()
        assert "une mise à jour est déjà en cours" not in centre.bloquants(operation_admise="op1")

    def test_conditions_relues_avant_chaque_composant(self, racine_jetable, monkeypatch):
        """La recompilation dure 25 min : une mission peut démarrer entre-temps."""
        centre.verifier(verificateurs={i: _faux(i, disponible="x", a_jour=False)
                                       for i in (c.HERMES_AGENT, c.LLAMACPP)})
        # La revérification finale ferait un vrai `git fetch` : 60 s de délai et un rouge dès que le réseau traîne.
        monkeypatch.setattr(centre, "verifier", lambda *a, **k: [])
        reponses = iter([[], ["1 exécution(s) en cours"]])
        centre.lancer([c.HERMES_AGENT, c.LLAMACPP], conditions=lambda: next(reponses),
                      executants={c.HERMES_AGENT: lambda cible: (True, "ok", False),
                                  c.LLAMACPP: lambda cible: pytest.fail("lancé malgré une exécution")},
                      en_fil=False)
        assert "non lancée" in centre.lire()["operation"]["resultats"][c.LLAMACPP]["message"]

    def test_operation_perdue_au_redemarrage_dite_interrompue(self, racine_jetable, monkeypatch):
        """Jamais « en cours » pour toujours."""
        monkeypatch.setattr(centre, "_unite_active", lambda: False)
        with centre._verrou() as d:
            d["operation"] = {"id": "x", "debut": 0, "composants": [c.LLAMACPP], "statut": "en_cours",
                              "en_cours": c.LLAMACPP, "journal": [], "resultats": {}}
        centre.reprendre_apres_redemarrage()
        op = centre.lire()["operation"]
        assert op["statut"] == "echouee" and "interrompue" in op["resultats"][c.LLAMACPP]["message"]

    def test_hermes_os_en_cours_dans_son_unite_n_est_pas_interrompu(self, racine_jetable, monkeypatch):
        monkeypatch.setattr(centre, "_unite_active", lambda: True)
        with centre._verrou() as d:
            d["operation"] = {"id": "x", "debut": 0, "composants": [c.HERMES_OS], "statut": "en_cours",
                              "en_cours": c.HERMES_OS, "journal": [], "resultats": {}}
        centre.reprendre_apres_redemarrage()
        assert centre.lire()["operation"]["statut"] == "en_cours"

    def test_la_veille_attend_avant_son_premier_passage(self):
        """Un test qui monte l'application ne doit jamais déclencher de requête réseau."""
        assert centre.PREMIER_PASSAGE_S >= 30


def test_routes_montees_et_refus_en_409(client, racine_jetable, monkeypatch):
    monkeypatch.setattr(centre, "bloquants", lambda: ["une campagne de qualification tourne"])
    r = client.get("/api/v1/maj")
    assert r.status_code == 200 and "bloquants" in r.json()
    r = client.post("/api/v1/maj/appliquer", json={"composants": ["hermes_agent"]})
    assert r.status_code == 409 and "campagne" in r.json()["detail"]


def test_les_tags_calendaires_de_l_agent_ne_sont_pas_des_releases():
    """Incident 2026-10-23 : le cockpit annonçait « Hermes Agent v0.22.5 →
    v2026.9.24 ». Les tags calendaires (année.mois.jour) que l'agent publiait
    avant sa semver passaient pour une version 2026.9.24, supérieure à 0.22.5."""
    from backend.maj.composants import derniere_release

    tags = ["v2026.9.21", "v2026.9.24", "v0.21.5", "v0.22.5", "v0.22.5-rc1"]
    assert derniere_release(tags) == "v0.22.5"
    assert derniere_release(["v2026.9.24"]) is None
