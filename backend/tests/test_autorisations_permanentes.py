"""Aegis demandait trop, et refusait sans demander (2026-12-24, demande de l'opérateur).

Mesuré sur un mois : 21 écritures refusées sans carte dans une seule session, une carte pour chaque `ls` du terminal
local, et 22 questions posées au modèle par l'agent, qui chassaient la conversation du serveur."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.ral.adapters.hermes_agent_acp import HermesAgentACP, SessionAgent
from backend.security import acp_bridge, dossiers_lecture, ecritures_hors_projet, modes_accord
from backend.security import regles_permanentes as regles
from backend.security.aegis_engine import AegisDecision, Verdict


@pytest.fixture(autouse=True)
def etat_a_part(tmp_path, monkeypatch):
    etat = tmp_path / "etat"
    etat.mkdir()
    for module, nom in ((regles, "r.json"), (modes_accord, "m.json"), (dossiers_lecture, "d.json")):
        monkeypatch.setattr(module, "_fichier", lambda nom=nom: etat / nom)
    monkeypatch.setattr(dossiers_lecture, "_defauts", lambda: [])
    monkeypatch.setattr(ecritures_hors_projet, "_dossier", lambda: etat)
    # `/tmp` n'est pas un dossier du système : le projet et ses voisins y vivent le temps du test.


@pytest.fixture
def projet(tmp_path):
    p = tmp_path / "projet"
    (p / "src").mkdir(parents=True)
    (p / "a.txt").write_text("a")
    (tmp_path / "dehors").mkdir()
    (p / "lien").symlink_to(tmp_path / "dehors")
    return p


# ── Lire ne se demande pas ───────────────────────────────────────────────


@pytest.mark.parametrize("commande", [
    "ls -la", "git status", "git diff 2>&1 | head -20", "sed -n 1,20p a.txt", "cd src && ls", "find . -name '*.py' | wc -l",
    "grep -rn 'a;b' src", "cat a.txt 2>/dev/null",
])
def test_une_lecture_dans_le_projet_passe_sans_carte(commande, projet):
    assert regles.lecture_seule(commande, str(projet))


@pytest.mark.parametrize("commande", [
    "cat ../dehors/x", "cat /etc/hostname", "cat lien/secret", "cat lien/*", "cat ~/.ssh/config", "cat .env",
    "ls\nrm a.txt", "ls & rm a.txt", "ls; rm a.txt", "ls $(rm a.txt)", "ls `rm a.txt`", "echo x > a.txt",
    "find . -delete", "find . -exec rm {} +", "find . ';' ls -delete", "sort -oa.txt a.txt", "sort --outp=a.txt a.txt",
    "sed -i s/a/b/ a.txt", "sed -n 'w a.txt' a.txt", "git -c core.pager=sh log", "git diff --output=a.txt",
    "git diff --ext-diff", "rg --pre sh x", "FOO=1 ls", "cd lien && ls", "cd .. && ls", "tree -o a.txt",
    "curl http://127.0.0.1:8000/api/v1/security/approvals", "",
])
def test_ce_qui_ecrit_sort_ou_se_cache_garde_sa_carte(commande, projet):
    assert not regles.lecture_seule(commande, str(projet))


def test_une_recherche_ne_montre_pas_une_cle_que_cat_n_ouvre_pas(projet):
    assert regles.lecture_seule("grep -rn x .", str(projet)) and regles.lecture_seule("cat a*", str(projet))
    (projet / "src" / ".env").write_text("CLE=1")
    for c in ("grep -rn CLE .", "grep -R CLE src", "rg CLE", "git show HEAD:src/.env", "cat src/.en*", "cat src/.e?v"):
        assert not regles.lecture_seule(c, str(projet)), c
    # Un seul fichier nommé, ou une liste : rien de caché ne s'affiche.
    assert regles.lecture_seule("grep x a.txt", str(projet)) and regles.lecture_seule("ls -la src", str(projet))


# ── Toujours autoriser ───────────────────────────────────────────────────


def test_une_regle_couvre_le_debut_de_la_commande_et_compte_ses_passages(projet):
    regles.ajouter("npm run build", str(projet))
    assert regles.couverte("npm run build -- --mode dev", str(projet))
    assert regles.couverte("cd src && npm run build | tail -3", str(projet))
    assert regles.couverte("npm run deploy", str(projet)) is None
    assert regles.couverte("npm run build && python x.py", str(projet)) is None
    assert regles.lister()[0]["utilisations"] == 2


def test_un_programme_quelconque_ne_donne_qu_une_regle_a_la_lettre(projet):
    regles.ajouter("python outil.py --sec", str(projet))
    assert regles.couverte("python outil.py --sec", str(projet))
    assert regles.couverte("python outil.py --tout", str(projet)) is None


def test_une_regle_ne_vaut_que_dans_son_projet_sauf_partout(projet, tmp_path):
    autre = tmp_path / "autre"
    autre.mkdir()
    regles.ajouter("npm test", str(projet))
    assert regles.couverte("npm test", str(autre)) is None
    regles.ajouter("npm test", str(projet), partout=True)
    assert regles.couverte("npm test", str(autre))
    assert len(regles.lister()) == 1  # la règle du projet n'a plus d'objet


@pytest.mark.parametrize("commande", ["sudo ls", "rm -rf src", "git push", "ssh hote", "cp a.txt /etc/x", "cp a.txt lien/x",
                                      "curl http://localhost:8000/api/v1/security/regles", "npm test > x"])
def test_ce_qui_ne_se_rattrape_pas_n_a_jamais_de_regle(commande, projet, tmp_path):
    with pytest.raises(ValueError):
        regles.ajouter(commande, str(projet), partout=True)
    # Une règle écrite à la main dans le fichier n'y change rien.
    regles._ecrire([{"id": "x", "modele": commande, "projet": ""}])
    assert regles.couverte(commande, str(projet)) is None


def test_une_regle_retiree_redemande(projet):
    r = regles.ajouter("npm test", str(projet))
    assert regles.retirer(r["id"]) and regles.couverte("npm test", str(projet)) is None


# ── La porte des commandes ───────────────────────────────────────────────


def _porte(monkeypatch, session, commande):
    from backend.api.routes import security
    from backend.ral.adapters import hermes_agent_acp

    monkeypatch.setattr(hermes_agent_acp, "session_vivante", lambda _sid: session)
    monkeypatch.setattr(security, "_aegis", lambda: SimpleNamespace(evaluate=lambda _a: AegisDecision(
        verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason="à valider", action_type="system_command")))
    return asyncio.run(security.gate(security.GateRequest(
        action_type="system_command", description=f"Hermes Agent native 'terminal' call: {commande}",
        tool_name="terminal", session_id="s1")))


def test_la_porte_laisse_passer_une_lecture_et_une_regle_mais_pas_le_reste(monkeypatch, projet):
    session = SessionAgent(session_id="s1", cwd=str(projet), proc=None, terminal_local=True)
    assert _porte(monkeypatch, session, "git status")["accord_humain"] is True
    assert _porte(monkeypatch, session, "npm test")["verdict"] == "require_human_validation"
    regles.ajouter("npm test", str(projet))
    assert _porte(monkeypatch, session, "npm test")["verdict"] == "allow"
    assert session.commandes_accordees == {"git status", "npm test"}


def test_le_mode_autonome_ne_leve_pas_les_commandes_sensibles(monkeypatch, projet):
    session = SessionAgent(session_id="s1", cwd=str(projet), proc=None, terminal_local=True, cle="conversation:c1")
    modes_accord.choisir("c1", "autonome")
    assert _porte(monkeypatch, session, "python x.py")["verdict"] == "allow"
    for commande in ("sudo ls", "git push", "rm -rf src", "cp a.txt /etc/x"):
        assert _porte(monkeypatch, session, commande)["verdict"] == "require_human_validation"


def test_une_session_isolee_ne_profite_d_aucune_regle(monkeypatch, projet):
    session = SessionAgent(session_id="s1", cwd=str(projet), proc=None, terminal_local=False)
    assert _porte(monkeypatch, session, "git status")["verdict"] == "require_human_validation"


# ── La frontière ACP ─────────────────────────────────────────────────────


class _Stdin:
    def __init__(self):
        self.recus = []

    def write(self, octets):
        self.recus.append(json.loads(octets.decode()))


class _Porte:
    """La file d'accords : elle note ce qu'on lui demande et répond ce qu'on lui dit."""

    def __init__(self, statut="approved"):
        self.demandes, self._statut = [], statut

    def demander(self, params, contexte, *, raison):
        self.demandes.append(raison)
        return AegisDecision(verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason=raison, action_type="x", approval_id="a1")

    def evaluate(self, params, contexte):
        return AegisDecision(verdict=Verdict.ALLOW, reason="projet", action_type="file_write")

    def statut(self, params, contexte):
        return self._statut


def _demander(monkeypatch, projet, appel, *, local=True, chat=True, statut="approved", **champs):
    porte, vus = _Porte(statut), []
    monkeypatch.setattr(acp_bridge, "_gate", lambda: porte)
    monkeypatch.setattr(acp_bridge, "fichiers_dans_le_conteneur", lambda: not local)
    session = SessionAgent(session_id="s1", cwd=str(projet), proc=SimpleNamespace(stdin=_Stdin()), terminal_local=local,
                           **champs)
    session.observateur = (lambda genre, _t, charge: vus.append((genre, charge))) if chat else None
    asyncio.run(HermesAgentACP._repondre(HermesAgentACP(), session, {
        "id": 1, "method": "session/request_permission", "params": {"toolCall": appel}}))
    issue = session.proc.stdin.recus[-1]["result"]["outcome"]["outcome"]
    return issue == "selected", porte, vus


def _ecriture(chemin):
    return {"kind": "edit", "title": "write", "content": [{"type": "diff", "path": str(chemin), "newText": "neuf"}]}


def _commande(texte):
    return {"kind": "execute", "title": texte, "rawInput": {"command": texte, "description": "risquée"}}


def test_hors_du_projet_le_chat_demande_et_une_mission_reste_refusee(monkeypatch, projet, tmp_path):
    cible = tmp_path / "dehors" / "note.md"
    accorde, porte, vus = _demander(monkeypatch, projet, _ecriture(cible))
    assert accorde and porte.demandes == ["ce fichier est en dehors du projet"]
    assert vus[0][0] == "approbation" and vus[0][1][0]["toujours"] == str(tmp_path / "dehors")
    accorde, porte, _ = _demander(monkeypatch, projet, _ecriture(cible), chat=False)
    assert not accorde and porte.demandes == []


@pytest.mark.parametrize("chemin", ["/etc/hosts", "~/.ssh/config", "~/.hermes/config.yaml", "~/.config/hermes-os/api_token",
                                    "~/.claude/settings.json"])
def test_le_systeme_et_les_cles_ne_se_demandent_meme_pas(monkeypatch, projet, chemin):
    accorde, porte, _ = _demander(monkeypatch, projet, _ecriture(chemin))
    assert not accorde and porte.demandes == []


def test_un_lien_du_projet_vers_l_exterieur_se_demande(monkeypatch, projet):
    _, porte, _ = _demander(monkeypatch, projet, _ecriture(projet / "lien" / "x"))
    assert porte.demandes == ["ce fichier est en dehors du projet"]


def test_le_brouillon_de_l_agent_et_un_dossier_ouvert_passent_sans_carte(monkeypatch, projet, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "foyer"))
    accorde, porte, _ = _demander(monkeypatch, projet, _ecriture(tmp_path / "foyer/cache/scratch/s1/x.py"))
    assert accorde and porte.demandes == []
    dossiers_lecture.ajouter(str(tmp_path / "dehors"), ecriture=True)
    accorde, porte, _ = _demander(monkeypatch, projet, _ecriture(tmp_path / "dehors" / "n.md"))
    assert accorde and porte.demandes == []


def test_dans_le_conteneur_un_dossier_non_monte_se_propose_au_lieu_de_se_perdre(monkeypatch, projet, tmp_path):
    dehors = tmp_path / "dehors"
    accorde, _, vus = _demander(monkeypatch, projet, _ecriture(dehors / "n.md"), local=False)
    assert not accorde
    assert vus == [("acces_dossier", [[{"chemin": str(dehors), "nom": "dehors", "refus": "", "ecriture": True}]])]
    dossiers_lecture.ajouter(str(dehors), ecriture=True)
    accorde, _, _ = _demander(monkeypatch, projet, _ecriture(dehors / "n.md"), local=False)
    assert not accorde  # ouvert, mais cette session-ci ne l'a pas monté : l'écriture se perdrait
    accorde, _, _ = _demander(monkeypatch, projet, _ecriture(dehors / "n.md"), local=False,
                              dossiers_lecture=(f"{dehors}:{dehors}:rw",))
    assert accorde


def test_la_configuration_de_git_se_demande(monkeypatch, projet):
    """Libre, elle ferait lancer un programme par `git diff`, qui passe désormais sans carte."""
    _, porte, _ = _demander(monkeypatch, projet, _ecriture(projet / ".git" / "config"))
    assert len(porte.demandes) == 1


def test_le_mode_demander_soumet_chaque_modification(monkeypatch, projet):
    _, porte, _ = _demander(monkeypatch, projet, _ecriture(projet / "a.txt"), cle="conversation:c1")
    assert porte.demandes == []
    modes_accord.choisir("c1", "demander")
    _, porte, _ = _demander(monkeypatch, projet, _ecriture(projet / "a.txt"), cle="conversation:c1:plan")
    assert len(porte.demandes) == 1


def test_la_question_de_l_agent_sur_une_commande_n_appelle_aucun_modele(monkeypatch, projet):
    """Elle était refusée faute de chemin (« User denied »), et l'agent la posait au modèle lui-même."""
    accorde, porte, _ = _demander(monkeypatch, projet, _commande("rm x"), commandes_accordees={"rm x"})
    assert accorde and porte.demandes == []
    accorde, porte, _ = _demander(monkeypatch, projet, _commande("rm y"), commandes_accordees={"rm x"}, statut="refused")
    assert not accorde and len(porte.demandes) == 1
    accorde, porte, _ = _demander(monkeypatch, projet, _commande("rm -rf node_modules"), local=False, chat=False)
    assert accorde and porte.demandes == []


@pytest.mark.parametrize("commande", ["rm -rf /workspace", "rm -rf .", "cd x && rm -fr *", "rm -rf .git", "git push --force",
                                      "git reset --hard", "find . -name x -delete"])
def test_effacer_le_projet_depuis_le_conteneur_se_demande(monkeypatch, projet, commande):
    _, porte, _ = _demander(monkeypatch, projet, _commande(commande), local=False)
    assert len(porte.demandes) == 1
    accorde, porte, _ = _demander(monkeypatch, projet, _commande(commande), local=False, chat=False)
    assert not accorde and porte.demandes == []


# ── Revenir en arrière ───────────────────────────────────────────────────


def test_chaque_modification_du_chat_s_annule_et_l_annulation_aussi(monkeypatch, projet):
    fichier = projet / "a.txt"
    assert _demander(monkeypatch, projet, _ecriture(fichier), cle="conversation:c1")[0]
    fichier.write_text("changé")
    copie = ecritures_hors_projet.lister("c1")[0]
    ecritures_hors_projet.annuler(copie["id"])
    assert fichier.read_text() == "a"
    ecritures_hors_projet.annuler(ecritures_hors_projet.lister("c1")[0]["id"])
    assert fichier.read_text() == "changé"


def test_annuler_une_creation_retire_le_fichier(monkeypatch, projet):
    neuf = projet / "neuf.txt"
    _demander(monkeypatch, projet, _ecriture(neuf))
    neuf.write_text("neuf")
    ecritures_hors_projet.annuler(ecritures_hors_projet.lister()[0]["id"])
    assert not neuf.exists()


# ── Le profil du chat ────────────────────────────────────────────────────


def test_le_chat_ne_reecrit_pas_son_historique_et_n_interroge_pas_le_modele():
    """Tiel, 2026-12-21 : 78 minutes de relecture sur 115 d'attente."""
    from pathlib import Path

    import yaml

    from backend.ral.adapters import lanceur_agent

    dossier = lanceur_agent.dossier_execution_gouvernee()
    lu = {chat: yaml.safe_load((Path(lanceur_agent.profil_avec_pythonpath(dossier, chat=chat)) / "config.yaml").read_text())
          for chat in (True, False)}
    assert lu[True]["compression"]["proactive_prune_tokens"] == 0
    assert lu[False]["compression"]["proactive_prune_tokens"] > 0
    # Mistral, 2026-12-30 : 38 s pour préparer un résumé qui n'a pas servi, 533 s pour relire la conversation qu'il avait chassée de la mémoire.
    assert all(p["compression"]["prepare_ahead"] is False for p in lu.values())
    assert all(p["approvals"]["mode"] == "manual" for p in lu.values())


def test_au_terminal_local_workspace_renvoie_vers_le_vrai_chemin(monkeypatch):
    from config.hooks import garde_workspace, terminal_isole

    monkeypatch.setenv("HERMES_MANAGED_DIR", "/x/profil-acp-abc123")
    for cle, valeur in terminal_isole.environnement_local_aegis("/projet").items():
        monkeypatch.setenv(cle, valeur)
    refus = garde_workspace.verdict({"tool_name": "write_file", "tool_input": {"path": "/workspace/a.html", "content": "x"}},
                                    "/projet")
    assert refus and "/projet/a.html" in refus["message"]
    assert garde_workspace._est_profil_acp()


# ── Prévenir quand une longue réponse est prête ──────────────────────────


@pytest.mark.parametrize("duree,seul,statut,attendu", [
    (90, True, "termine", "Ta réponse est prête"), (90, False, "termine", None), (200, False, "termine", "Ta réponse est prête"),
    (90, True, "erreur", "La réponse s'est arrêtée"),
])
def test_le_telephone_ne_sonne_que_pour_une_attente_qui_le_merite(duree, seul, statut, attendu):
    from backend.mobile.notifications import _TRADUCTEURS

    avis = _TRADUCTEURS["chat.reponse.prete"]({"duree_s": duree, "seul": seul, "statut": statut})
    assert (avis[1] if avis else None) == attendu


# ── Le chat au terminal isolé : n'importe quel fichier, sous une carte ───


def test_un_fichier_hors_du_projet_se_lit_se_change_et_s_annule(tmp_path):
    """Premier essai réel, 2026-12-24 : « ce chemin est hors de mon périmètre ». Rien ne pouvait poser la question."""
    f = tmp_path / "ailleurs" / "note.txt"
    assert ecritures_hors_projet.ecrire_fichier(str(f), "un\ndeux\n")["change"]
    assert ecritures_hors_projet.lire_fichier(str(f), 2)["texte"] == "deux\n"
    r = ecritures_hors_projet.ecrire_fichier(str(f), ancien="deux", nouveau="trois")
    assert f.read_text() == "un\ntrois\n" and r["change"]
    ecritures_hors_projet.annuler(r["copie"])
    assert f.read_text() == "un\ndeux\n"
    # Un passage absent ou répété ne se devine pas.
    for ancien in ("dix", "u"):
        with pytest.raises(ValueError):
            ecritures_hors_projet.ecrire_fichier(str(f), ancien=ancien, nouveau="x")
    assert f.read_text() == "un\ndeux\n" and [p.name for p in f.parent.iterdir()] == ["note.txt"]


@pytest.mark.parametrize("chemin", ["/etc/hosts", "~/.ssh/config", "~/Projects/x/.env", "relatif.txt",
                                    str(Path(ecritures_hors_projet.__file__))])
def test_les_cles_le_systeme_et_hermes_os_restent_fermes_meme_accordes(chemin):
    with pytest.raises((PermissionError, ValueError)):
        ecritures_hors_projet.ecrire_fichier(chemin, "x")


def test_la_carte_montre_le_texte_qui_va_changer(tmp_path):
    from backend.conversation import accords_omarchy

    f = tmp_path / "a.txt"
    f.write_text("bonjour\n")
    appel = {"action": "fichiers.ecrire", "params": {"chemin": str(f), "ancien": "bonjour", "nouveau": "bonsoir"}}
    diff = accords_omarchy._diff_du_cockpit(appel)
    assert "-bonjour" in diff and "+bonsoir" in diff
    assert accords_omarchy.cible_attendue("mcp__hermes_ollama__cockpit_do", appel)[0] == "cockpit"
    assert accords_omarchy._diff_du_cockpit({"action": "factory.annuler", "params": {"travail": "x"}}) == ""
