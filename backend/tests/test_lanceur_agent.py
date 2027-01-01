"""Un sous-processus de l'agent n'hérite jamais du canal ACP (HOS-138).

L'incident, mesuré le 2026-08-21. Chaque mission bloquait sur son **premier
outil fichier**, sans erreur, sans fin. Le journal de l'agent s'arrêtait
sur ::

    tools.file_tools: Creating new local environment for task default...

Trois dumps de pile à 45 s d'intervalle ont montré le même point :
`tools/environments/local.py:911`, la sonde qui vérifie que Git Bash
démarre, bloquée dans `subprocess.communicate`. Hors ACP, cette sonde rend
en **0,1 s**.

Quatre variantes lancées *dans le processus ACP lui-même*, cinq fois de
suite, identiques à chaque fois :

* référence, stdin hérité — bloque > 20 s ;
* ``stdin=DEVNULL`` — code 0 en 0,1 s ;
* sans ``creationflags``, stdin hérité — bloque > 20 s ;
* tout en ``DEVNULL`` — code 0 en 0,1 s.

`creationflags` était donc hors de cause : **c'est l'héritage de stdin**. Et
dès que la sonde a cessé de bloquer, `note.txt` est apparu dans le
workspace : l'écriture n'échouait pas, elle n'avait jamais lieu.

Le blocage est définitif bien que la sonde se donne `timeout=15`, parce que
sur Windows `subprocess.run` rattrape son propre délai puis rappelle
`communicate()` **sans délai** — et ce second appel joint des threads
lecteurs qui n'atteindront jamais EOF.

Ces tests protègent la règle, pas le symptôme : ce qu'un appelant demande
est respecté, ce qu'il n'a pas exprimé est muselé.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path
import json
import pytest
import os
import subprocess

from backend.ral.adapters import lanceur_agent
from backend.ral.adapters.lanceur_agent import RANGS, museler


class TestCeQuiEstMusele:
    def test_le_cas_mesure_stdin_non_precise(self):
        """`subprocess.run(capture_output=True)` — la forme exacte qu'emploie
        la sonde bash — ne précise pas `stdin`. C'est ce trou qui bloquait."""
        complete = museler((), {"stdout": subprocess.PIPE,
                                "stderr": subprocess.PIPE})

        assert complete["stdin"] is subprocess.DEVNULL

    def test_stdout_non_precise_est_musele_aussi(self):
        """Un enfant qui hérite de stdout écrit dans le flux JSON-RPC que le
        client analyse — il corromprait le protocole, pas seulement le
        journal."""
        assert museler((), {})["stdout"] is subprocess.DEVNULL

    def test_un_none_explicite_compte_comme_non_precise(self):
        """`Popen(cmd, stdin=None)` est le défaut écrit à la main : il
        signifie « hérite », donc il doit être muselé comme l'absence."""
        assert museler((), {"stdin": None})["stdin"] is subprocess.DEVNULL


class TestCeQuiEstRespecte:
    """Museler ce qu'un appelant a demandé casserait l'agent — et le ferait
    en silence, ce qui est pire que le blocage qu'on corrige."""

    def test_un_pipe_demande_est_garde(self):
        complete = museler((), {"stdin": subprocess.PIPE})

        assert complete["stdin"] is subprocess.PIPE

    def test_un_descripteur_est_garde(self):
        assert museler((), {"stdout": 7})["stdout"] == 7

    def test_le_positionnel_est_un_choix(self):
        """`Popen(args, bufsize, executable, stdin, stdout)` : au-delà du
        rang, l'appelant a bien exprimé son canal. Ne regarder que `kwargs`
        l'écraserait sans rien dire."""
        args = ("cmd", -1, None, subprocess.PIPE, subprocess.PIPE)

        complete = museler(args, {})

        assert "stdin" not in complete
        assert "stdout" not in complete

    def test_stderr_n_est_jamais_musele(self):
        """Le journal de l'agent est la seule source qui explique un
        blocage. Le jeter est précisément ce qui a coûté la séance."""
        assert "stderr" not in RANGS
        assert "stderr" not in museler((), {})


class TestLaSignatureSurLaquelleOnSAppuie:
    def test_les_rangs_correspondent_a_popen(self):
        """`museler` lit des rangs positionnels : si CPython réordonnait la
        signature de `Popen`, la règle protégerait le mauvais canal sans que
        rien ne le signale."""
        import inspect

        parametres = list(inspect.signature(subprocess.Popen).parameters)

        for canal, rang in RANGS.items():
            assert parametres[rang] == canal


class TestServeurAcpGarde:
    """Hermes Agent 1.1.0 ne sert plus une session que par un gateway partagé, hors de nos gardes."""

    def test_l_agent_garde_le_sien_s_il_l_a(self, tmp_path, monkeypatch):
        (tmp_path / "acp_adapter").mkdir()
        (tmp_path / "acp_adapter" / "session.py").write_text("class SessionManager:\n    pass\n")
        monkeypatch.setattr(sys, "path", list(sys.path))
        avant = list(sys.path)
        assert "celui de l'agent" in lanceur_agent.servir_acp_ici(str(tmp_path))
        assert sys.path == avant

    def test_sans_serveur_interne_hermes_os_prend_le_sien(self, tmp_path, monkeypatch):
        (tmp_path / "acp_adapter").mkdir()
        (tmp_path / "acp_adapter" / "session.py").write_text("")
        monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
        monkeypatch.delitem(sys.modules, "acp_adapter", raising=False)
        assert "Hermes OS" in lanceur_agent.servir_acp_ici(str(tmp_path))
        chemin = sys.modules["acp_adapter"].__file__
        monkeypatch.delitem(sys.modules, "acp_adapter")
        assert "integrations/acp_interne" in chemin.replace("\\", "/")

    def test_la_copie_n_ouvre_jamais_le_gateway(self):
        d = lanceur_agent._racine_repo() / "integrations" / "acp_interne" / "acp_adapter"
        assert "class SessionManager" in (d / "session.py").read_text() and "class HermesACPAgent" in (d / "server.py").read_text()
        assert not list(d.glob("gateway_*.py"))


class TestRepetitionsBornees:
    """2026-12-26 : 169 fois la même commande réussie, sans que rien ne finisse le tour."""

    def test_le_verdict_devient_un_arret_au_huitieme_avertissement(self, monkeypatch):
        class Verdict:
            def __init__(self, action, count, message):
                self.action, self.count, self.message, self.tool_name = action, count, message, "terminal"

        class ToolCallGuardrailController:
            def _decide(self, action, code, tool_name, count, signature, *, message=None, **d):
                return Verdict(action, count, message or "change d'approche")

            def _steer(self, code, tool_name, count, signature, **d):
                return self._decide("steer", code, tool_name, count, signature, **d)

        class AIAgent:
            def _toolguard_controlled_halt_response(self, verdict):
                return "I stopped retrying"

        module = types.ModuleType("agent.tool_guardrails")
        module.ToolCallGuardrailController = ToolCallGuardrailController
        paquet = types.ModuleType("agent")
        paquet.tool_guardrails = module
        monkeypatch.setitem(sys.modules, "agent", paquet)
        monkeypatch.setitem(sys.modules, "agent.tool_guardrails", module)
        monkeypatch.setitem(sys.modules, "run_agent", types.SimpleNamespace(AIAgent=AIAgent))

        assert "8" in lanceur_agent.arreter_les_repetitions()
        c = ToolCallGuardrailController()
        assert [c._steer("x", "terminal", n, None).action for n in (5, 7, 8, 9)] == ["steer", "steer", "halt", "halt"]
        assert c._steer("x", "terminal", 8, None).message == "change d'approche"
        assert "8 fois" in AIAgent()._toolguard_controlled_halt_response(c._steer("x", "terminal", 8, None))
        assert lanceur_agent.arreter_les_repetitions() == "répétitions : rien à poser"


class TestNomDeLOutilACote:
    """2026-12-26 : Qwen4 écrivait le nom à côté de `calls`, et répétait l'appel refusé jusqu'à tourner en rond."""

    def test_le_nom_revient_dans_l_appel(self):
        appel = {"arguments": {"action": "applications.mini"}}
        attendu = {"calls": [{**appel, "name": "cockpit_do"}]}
        assert lanceur_agent.nom_dans_les_appels({"calls": [appel], "name": "cockpit_do"}) == attendu
        assert lanceur_agent.nom_dans_les_appels({"calls": json.dumps([appel]), "name": "cockpit_do"}) == attendu

    def test_sans_aucun_nom_seule_une_action_du_cockpit_se_reconnait(self):
        """2026-12-26, Hermes Agent 1.1.1 : cinq appels de suite sans nom, la mini-application jamais créée."""
        for demande in ({"action": "applications.mini", "params": {"html": "<p>x</p>"}}, '{"action": "factory.etat"}'):
            rendu = lanceur_agent.nom_dans_les_appels({"calls": [{"arguments": demande}]})
            assert rendu == {"calls": [{"arguments": demande, "name": lanceur_agent.OUTIL_DU_COCKPIT}]}
        for demande in ({"action": "poll"}, {"action": "a.b", "path": "/x"}, {"path": "/x"}, "pas du json", None):
            args = {"calls": [{"arguments": demande}]}
            assert lanceur_agent.nom_dans_les_appels(args) is args

    def test_un_appel_deja_nomme_ou_ambigu_n_est_pas_touche(self):
        for args in ({"calls": [{"name": "a", "arguments": {}}], "name": "b"}, {"calls": [{"name": "a"}, {"arguments": {}}], "name": "b"},
                     {"calls": [{"arguments": {}}]}, {"name": "a", "arguments": {}}, {"calls": "pas du json", "name": "a"}, None):
            assert lanceur_agent.nom_dans_les_appels(args) is args


class TestCheminRecopieDeTravers:
    """2026-12-27 : `Projects` recopié `Documents`, quatorze appels, et une réponse lue dans une vieille copie du projet."""

    def _depot(self, tmp_path):
        (tmp_path / "Projets" / "app" / "config").mkdir(parents=True)
        (tmp_path / "Projets" / "app" / "config" / "a.yaml").write_text("x: 1")
        (tmp_path / "Mon coffre").mkdir()
        return tmp_path / "Projets" / "app"

    def test_les_chemins_ecrits_s_arretent_ou_le_fichier_existe(self, tmp_path):
        app = self._depot(tmp_path)
        texte = f"Lis {app}/config/a.yaml, puis regarde {tmp_path}/Mon coffre et dis-moi 3/4 ou https://a.b/c"
        assert lanceur_agent.chemins_ecrits(texte) == [f"{app}/config/a.yaml", f"{tmp_path}/Mon coffre"]

    def test_le_debut_deforme_ramene_au_chemin_ecrit(self, tmp_path):
        app = self._depot(tmp_path)
        faux = str(app).replace("Projets", "Documents")
        assert lanceur_agent.chemin_voulu(f"{faux}/config/a.yaml", [f"{app}/config/a.yaml"]) == f"{app}/config/a.yaml"
        assert lanceur_agent.chemin_voulu(f"{faux}/config/a.yaml", [str(app)]) == f"{app}/config/a.yaml"
        # Rien d'écrit qui y ressemble, ou un fichier qui n'existe nulle part : on se tait.
        assert lanceur_agent.chemin_voulu(f"{faux}/config/b.yaml", [str(app)]) == ""
        assert lanceur_agent.chemin_voulu("/ailleurs/c.txt", [str(app), f"{app}/config/a.yaml"]) == ""

    def test_l_erreur_porte_le_chemin_et_rien_d_autre_ne_change(self, tmp_path, monkeypatch):
        app = self._depot(tmp_path)
        faux = str(app).replace("Projets", "Documents") + "/config/a.yaml"
        outil = types.ModuleType("tools.builtin.files.tool")
        outil.read_file_tool = lambda path, offset=1: json.dumps({"error": f"File not found: {path}"} if path == faux else {"content": "File not found: dans un texte" + " " * 9})
        outil.search_tool = lambda pattern, target="content", path=".", **k: json.dumps({"error": f"Path not found: {path}"})
        serveur = types.ModuleType("acp_adapter.server")
        serveur._extract_text = lambda prompt: prompt
        for nom, module in {"acp_adapter": types.ModuleType("acp_adapter"), "acp_adapter.server": serveur, "tools": types.ModuleType("tools"),
                            "tools.builtin": types.ModuleType("tools.builtin"), "tools.builtin.files": types.ModuleType("tools.builtin.files"),
                            "tools.builtin.files.tool": outil}.items():
            monkeypatch.setitem(sys.modules, nom, module)
        sys.modules["acp_adapter"].server = serveur
        sys.modules["tools.builtin.files"].tool = outil
        assert lanceur_agent.rappeler_le_chemin_ecrit() == "chemins écrits rappelés"
        assert serveur._extract_text(f"Dans {app}/config/a.yaml, quel est x ?").endswith("?")
        assert f"{app}/config/a.yaml" in json.loads(outil.read_file_tool(path=faux))["chemin_ecrit_par_l_operateur"]
        assert f"{app}/config/a.yaml" in json.loads(outil.search_tool(pattern="x", path=faux))["chemin_ecrit_par_l_operateur"]
        assert "chemin_ecrit_par_l_operateur" not in json.loads(outil.read_file_tool(path=f"{app}/config/a.yaml"))
        assert lanceur_agent.rappeler_le_chemin_ecrit() == "chemins écrits : rien à poser"


class TestLecturesEnsemble:
    def test_seul_un_outil_annonce_en_lecture_part_avec_les_autres(self, monkeypatch):
        import threading

        gestion = types.ModuleType("tools.mcp.manager")
        gestion.is_mcp_tool_parallel_safe = lambda nom: False
        gestion._store = types.SimpleNamespace(lock=threading.Lock(), tool_read_only_hints={"k": {"files_read": True, "files_apply": False}})
        paquet = types.ModuleType("tools.mcp")
        paquet.manager = gestion
        for nom, module in {"tools": types.ModuleType("tools"), "tools.mcp": paquet, "tools.mcp.manager": gestion}.items():
            monkeypatch.setitem(sys.modules, nom, module)
        assert "permises" in lanceur_agent.lire_a_plusieurs()
        sur = gestion.is_mcp_tool_parallel_safe
        assert sur("mcp__hermes_ollama__files_read")
        assert not sur("mcp__hermes_ollama__files_apply") and not sur("mcp__hermes_ollama__inconnu") and not sur("mcp__autre__files_read")

    def test_aucun_outil_qui_agit_n_est_annonce_en_lecture(self):
        from backend.mcp_server import server

        lus = {f.__name__ for f in server._ALL_TOOLS if server.ne_fait_que_lire(f.__name__)}
        agit = ("create", "apply", "write", "delete", "move", "copy", "append", "mkdir", "run", "push", "commit", "revert", "restore", "set",
                "remember", "forget", "decide", "do", "render", "stop", "assemble", "fetch", "update", "use", "clone", "operation", "narrate")
        assert not [n for n in lus if n != "snapshots_preview_restore" and n != "workflows_get_run" and set(n.split("_")) & set(agit)]
        assert {"files_read", "git_status", "knowledge_search", "cockpit_actions", "omarchy_layout"} <= lus
        assert server._LECTURES <= {f.__name__ for f in server._ALL_TOOLS}


class TestControleDuCode:
    def test_ruff_est_branche_quand_il_est_la_et_se_tait_sinon(self, tmp_path, monkeypatch):
        c = lanceur_agent.controle_du_code()
        assert c["enabled"] and c["install_strategy"] == "manual"
        commande = c["servers"]["ruff-hermes"]["command"]
        assert os.path.isfile(commande[0]) and commande[1:] == ["server"]
        monkeypatch.setattr(lanceur_agent, "_racine_repo", lambda: tmp_path)
        assert lanceur_agent.controle_du_code() == {}

    def test_seule_la_conversation_lit_par_petits_morceaux(self):
        """Une mission modifie des fichiers entiers ; le chat a avalé 43 000 jetons pour un numéro de port."""
        import yaml

        dossier = lanceur_agent.dossier_execution_gouvernee()
        lu = {chat: yaml.safe_load((Path(lanceur_agent.profil_avec_pythonpath(dossier, chat=chat)) / "config.yaml").read_text())
              for chat in (True, False)}
        assert lu[True]["tool_output"]["max_lines"] == 500 and lu[True]["file_read_max_chars"] == 24_000
        assert lu[False]["tool_output"]["max_lines"] == 2000 and "file_read_max_chars" not in lu[False]
        assert lu[True]["lsp"]["enabled"] and lu[False]["lsp"]["enabled"]


class TestActionPrisePourUnOutil:
    """2026-12-27 : `mcp__hermes_ollama__agenda.lire` sept fois de suite, l'agenda jamais lu."""

    def test_l_action_retrouve_son_outil(self):
        attendu = {"calls": [{"name": lanceur_agent.OUTIL_DU_COCKPIT, "arguments": {"action": "agenda.lire", "params": {"du": "jeudi"}}}]}
        for nom in ("mcp__hermes_ollama__agenda.lire", "agenda.lire", "mcp__hermes_ollama__cockpit_do.agenda.lire"):
            for arguments in ({"du": "jeudi"}, '{"du": "jeudi"}', {"action": "agenda.lire", "params": {"du": "jeudi"}}):
                assert lanceur_agent.nom_dans_les_appels({"calls": [{"name": nom, "arguments": arguments}]}) == attendu
        assert lanceur_agent.nom_dans_les_appels({"calls": json.dumps([{"name": "agenda.lire", "arguments": {"du": "jeudi"}}])}) == attendu
        assert lanceur_agent.nom_dans_les_appels({"name": "agenda.lire", "calls": [{"arguments": {"du": "jeudi"}}]}) == attendu
        assert lanceur_agent.nom_dans_les_appels({"name": "agenda.lire", "arguments": {"du": "jeudi"}}) == attendu

    def test_un_outil_sans_point_n_est_jamais_reecrit(self):
        for nom in ("mcp__hermes_ollama__files_read", "read_file", "mcp__autre__x.y", "Agenda.lire", "a.b.c"):
            args = {"calls": [{"name": nom, "arguments": {}}]}
            assert lanceur_agent.nom_dans_les_appels(args) is args
        args = {"calls": [{"name": "agenda.lire", "arguments": "pas du json"}]}
        assert lanceur_agent.nom_dans_les_appels(args) is args

    def test_une_action_devinee_avec_un_souligne_rejoint_le_cockpit(self, monkeypatch):
        """2026-12-28 : `mail_lister`, six refus et une minute de recherche pour lire des mails."""
        registre = types.ModuleType("tools.registry")
        noms = ["mcp__hermes_ollama__files_read", "read_file"]
        registre.registry = types.SimpleNamespace(get_all_tool_names=lambda: noms)
        monkeypatch.setitem(sys.modules, "tools", types.ModuleType("tools"))
        monkeypatch.setitem(sys.modules, "tools.registry", registre)
        appel = {"calls": [{"name": "mcp__hermes_ollama__mail_lister", "arguments": {"action": "list"}}]}
        assert lanceur_agent.nom_dans_les_appels(appel) == {
            "calls": [{"name": lanceur_agent.OUTIL_DU_COCKPIT, "arguments": {"action": "mail.lister", "params": {}}}]}
        reel = {"calls": [{"name": "mcp__hermes_ollama__files_read", "arguments": {}}]}
        assert lanceur_agent.nom_dans_les_appels(reel) is reel
        noms.remove("mcp__hermes_ollama__files_read")
        assert lanceur_agent.nom_dans_les_appels(appel) is appel

    def test_des_arguments_illisibles_ne_se_reparent_pas(self):
        args = {"calls": [{"name": "agenda.lire", "arguments": "pas du json"}]}
        assert lanceur_agent.nom_dans_les_appels(args) is args


class TestUneSeuleCopieDesCompetences:
    """2026-12-27 : 93 copies de `~/.hermes/skills` en un jour, 5 Go, une par conversation avec terminal."""

    @pytest.fixture()
    def agent(self, monkeypatch, tmp_path):
        fichiers = types.ModuleType("terminal_backends.credential_files")

        def parcourir(d):
            for base, _, noms in os.walk(d):
                yield Path(base), [Path(base) / n for n in sorted(noms) if not (Path(base) / n).is_symlink()]
        fichiers._walk_skill_tree = parcourir
        fichiers._safe_skills_path = lambda d: "origine"
        paquet = types.ModuleType("terminal_backends")
        paquet.credential_files = fichiers
        monkeypatch.setitem(sys.modules, "terminal_backends", paquet)
        monkeypatch.setitem(sys.modules, "terminal_backends.credential_files", fichiers)
        monkeypatch.setenv("HERMES_HOME", str(tmp_path / "h"))
        assert "partagée" in lanceur_agent.partager_la_copie_des_competences()
        skills = tmp_path / "h" / "skills"
        (skills / "a").mkdir(parents=True)
        (skills / "a" / "SKILL.md").write_text("un")
        return fichiers, skills

    def test_sans_lien_rien_n_est_copie(self, agent):
        fichiers, skills = agent
        assert fichiers._safe_skills_path(skills) == str(skills)

    def test_deux_terminaux_partagent_la_meme_copie_sans_les_liens(self, agent):
        fichiers, skills = agent
        (skills / "lien").symlink_to("/etc")
        un, deux = fichiers._safe_skills_path(skills), fichiers._safe_skills_path(skills)
        assert un == deux and (Path(un) / "a" / "SKILL.md").read_text() == "un"
        assert not (Path(un) / "lien").exists()
        assert len(list(Path(un).parent.iterdir())) == 1

    def test_une_competence_modifiee_donne_une_copie_neuve(self, agent):
        fichiers, skills = agent
        (skills / "lien").symlink_to("/etc")
        avant = fichiers._safe_skills_path(skills)
        (skills / "a" / "SKILL.md").write_text("deux mots")
        apres = fichiers._safe_skills_path(skills)
        assert avant != apres and (Path(apres) / "a" / "SKILL.md").read_text() == "deux mots"


class TestGreffonsLivres:
    def test_ceux_de_l_operateur_restent_et_ce_qu_il_a_eteint_le_reste(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HERMES_HOME", str(tmp_path))
        assert lanceur_agent.greffons_actifs() == []
        (tmp_path / "config.yaml").write_text("plugins:\n  enabled: [le-sien]\n")
        assert lanceur_agent.greffons_actifs() == ["le-sien", "security-guidance"]
        (tmp_path / "config.yaml").write_text("plugins:\n  enabled: [le-sien]\n  disabled: [security-guidance]\n")
        assert lanceur_agent.greffons_actifs() == ["le-sien"]


def test_les_connecteurs_en_ligne_de_l_agent_sont_eteints_partout():
    """2026-12-28 : « quels mails attendent une réponse ? » est parti chez Nous Research, sous une identité anonyme créée d'office."""
    import yaml
    from pathlib import Path

    from backend.ral.adapters import lanceur_agent

    partage = lanceur_agent.dossier_execution_gouvernee()
    for dossier in (partage, lanceur_agent.profil_avec_pythonpath(partage, chat=True), lanceur_agent.profil_execution_cli(("browser",))):
        profil = yaml.safe_load((Path(dossier) / "config.yaml").read_text(encoding="utf-8"))
        assert profil["tools"]["connectors"]["enabled"] is False, dossier
        assert profil["nous"]["guest"] is False, dossier


def test_un_outil_cherche_sous_le_nom_d_une_action_rend_l_appel_a_faire(monkeypatch):
    import json

    from backend.ral.adapters import lanceur_agent

    monkeypatch.setattr(lanceur_agent, "_action_nommee",
                        lambda nom: "mails.list" if nom == "mcp__hermes_ollama__mails_list" else "")
    rendu = json.loads(lanceur_agent.corriger_la_description(json.dumps(
        {"tools": {}, "not_found": ["mcp__hermes_ollama__mails_list"], "hint": "Re-run tool_search to refresh."})))
    assert lanceur_agent.OUTIL_DU_COCKPIT in rendu["hint"] and '"action": "mails.list"' in rendu["hint"]
    assert "tool_search" not in rendu["hint"]
    # Le reste ne bouge pas : un vrai inconnu, une description trouvée, une réponse illisible.
    for intact in (json.dumps({"tools": {}, "not_found": ["autre"], "hint": "x"}), json.dumps({"tools": {"a": {}}}), "erreur"):
        assert lanceur_agent.corriger_la_description(intact) == intact


def test_une_relecture_refusee_quatre_fois_termine_le_tour(monkeypatch):
    """2026-12-28 : `app.py` relu 53 fois, refusé à chaque fois. L'agent ne compte pas ses propres refus."""
    import sys
    import types

    from backend.ral.adapters import lanceur_agent

    class Verdict(types.SimpleNamespace):
        @property
        def should_halt(self):
            return self.action == "halt"

    class Controleur:
        def __init__(self):
            self.reset_for_turn()

        def reset_for_turn(self):
            self.neuf = True

        def after_call(self, tool_name, args, result, *, failed=None):
            return Verdict(action="allow", signature=None)

        def _decide(self, action, code, tool_name, count, signature, **reste):
            return Verdict(action=action, tool_name=tool_name, count=count)

    class AIAgent:
        def _toolguard_controlled_halt_response(self, verdict):
            return "I stopped"

    resultats = types.ModuleType("tools.results")
    resultats.is_guardrail_refusal = lambda r: "BLOCKED" in r
    outils = types.ModuleType("tools")
    outils.results = resultats
    monkeypatch.setitem(sys.modules, "tools", outils)
    monkeypatch.setitem(sys.modules, "tools.results", resultats)
    monkeypatch.setitem(sys.modules, "run_agent", types.SimpleNamespace(AIAgent=AIAgent))
    lanceur_agent._arreter_les_relectures_refusees(Controleur)

    c, lire = Controleur(), {"path": "/workspace/app.py"}
    assert [c.after_call("read_file", lire, f"BLOCKED {n} times", failed=False).action for n in range(4, 8)] == ["allow"] * 3 + ["halt"]
    assert "4 fois" in AIAgent()._toolguard_controlled_halt_response(Verdict(tool_name="read_file", count=4))
    # Un autre fichier a son propre compte, une lecture réussie n'en a pas, un tour neuf repart de zéro.
    assert c.after_call("read_file", {"path": "b"}, "BLOCKED").action == "allow"
    assert all(c.after_call("read_file", {"path": "c"}, "contenu").action == "allow" for _ in range(9))
    c.reset_for_turn()
    assert c.neuf and c.after_call("read_file", lire, "BLOCKED").action == "allow"


def test_le_modele_lit_le_resultat_d_un_appel_dont_le_nom_a_ete_repare(monkeypatch):
    """2026-12-30 : `mails_nettoyer` exécuté par `cockpit_do`. L'agent apparie par le nom, jugeait le résultat étranger et disait au modèle
    « effect is UNKNOWN » : une suppression réussie a été redemandée neuf fois."""
    import sys
    from types import ModuleType

    paquet, recovery = ModuleType("session_rules"), ModuleType("session_rules.recovery")
    recovery._bridged_target_names = lambda tc: tuple(a["name"] for a in json.loads(tc["function"]["arguments"]).get("calls", []) if a.get("name"))
    paquet.recovery = recovery
    monkeypatch.setitem(sys.modules, "session_rules", paquet)
    monkeypatch.setitem(sys.modules, "session_rules.recovery", recovery)
    monkeypatch.setattr(lanceur_agent, "_action_nommee", lambda nom: "mails.nettoyer" if nom.endswith("mails_nettoyer") else "")
    assert lanceur_agent._rendre_le_resultat_a_son_appel() == "résultats rattachés à leur appel"

    def noms(calls, outil="tool_call"):
        return recovery._bridged_target_names({"function": {"name": outil, "arguments": json.dumps({"calls": calls})}})

    ecrit = "mcp__hermes_ollama__mails_nettoyer"
    assert noms([{"name": ecrit, "arguments": {"lot": "pubs"}}]) == (lanceur_agent.OUTIL_DU_COCKPIT, ecrit)
    assert noms([{"name": "read_file", "arguments": {}}]) == ("read_file",)
    assert lanceur_agent._rendre_le_resultat_a_son_appel() == "résultats déjà rattachés"
