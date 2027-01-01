"""Une tâche qui se dit terminée sans toucher le fichier dont elle a la charge.

Incident nommé : mission du site, 2026-10-08. « Ajuster la structure HTML du
schéma » déclarait `index.html`, ne l'a pas modifié, s'est dite terminée, et
la mission a été notée `reussi` au-dessus de trois défauts intacts.
"""
from __future__ import annotations

from types import SimpleNamespace

from backend.mission import manifeste
from backend.mission.mission_models import MissionNode


def test_un_livrable_existant_et_inchange_est_intact(tmp_path):
    (tmp_path / "index.html").write_text("<h1>avant</h1>")
    (tmp_path / "styles.css").write_text("body{}")
    avant = manifeste.empreintes(str(tmp_path), ["index.html", "styles.css", "nouveau.js"])
    (tmp_path / "styles.css").write_text("body{color:red}")
    (tmp_path / "nouveau.js").write_text("// créé")
    apres = manifeste.empreintes(str(tmp_path), ["index.html", "styles.css", "nouveau.js"])
    # Modifié ou créé : touché. Seul index.html est resté tel quel.
    assert manifeste.intacts(avant, apres) == ["index.html"]


def test_un_livrable_intact_est_cite_sans_contredire_ni_relancer_la_mission(tmp_path):
    """Mission « Pong : plantage au lancement » : contradictoire, l'intact a
    relancé six tâches sur un code déjà corrigé et noté `echoue` un succès."""
    (tmp_path / "index.html").write_text("x")
    noeud = MissionNode(title="Ajuster la structure HTML du schéma", expected_outputs=["index.html"])
    noeud.livrables_intacts = ["index.html"]
    verdict = manifeste.verdict(SimpleNamespace(nodes=[noeud]), str(tmp_path))
    assert verdict["intacts"] == ["index.html (tâche « Ajuster la structure HTML du schéma »)"]
    assert verdict["tenu"] and not manifeste.contredit(verdict)


def test_un_livrable_modifie_ne_contredit_rien(tmp_path):
    (tmp_path / "index.html").write_text("x")
    noeud = MissionNode(title="t", expected_outputs=["index.html"])
    verdict = manifeste.verdict(SimpleNamespace(nodes=[noeud]), str(tmp_path))
    assert verdict["tenu"] and not manifeste.contredit(verdict)


def test_le_noeud_note_ce_qu_il_n_a_pas_touche(tmp_path, monkeypatch):
    """Bout en bout sur `make_node_executor` : la tâche « réussit » sans écrire."""
    from backend.mission import node_execution

    (tmp_path / "index.html").write_text("inchangé")
    monkeypatch.setattr(node_execution, "_racine", lambda _m: str(tmp_path))

    class _Controleur:
        def start(self, meta, taches): self.tache = taches[0]
        def execute_task(self, _e, _t):
            from backend.execution.execution_models import TaskExecutionStatus
            self.tache.status = TaskExecutionStatus.COMPLETED
            self.tache.result = "Fait."
            return {}
        def finalize(self, _e): pass

    noeud = MissionNode(title="Ajuster la structure HTML", expected_outputs=["index.html"])
    noeud.mission_id = "m"
    assert node_execution.make_node_executor(_Controleur())(noeud) is True
    assert noeud.livrables_intacts == ["index.html"]


def test_les_caches_de_gradle_ne_sont_pas_du_travail(tmp_path):
    """Mission Pong : « 12 modified », presque tous des verrous de Gradle."""
    from backend.mission.verification import diff, snapshot

    (tmp_path / ".gradle" / "8.10.2").mkdir(parents=True)
    (tmp_path / ".kotlin").mkdir()
    avant = snapshot(str(tmp_path))
    (tmp_path / ".gradle" / "8.10.2" / "fileHashes.lock").write_text("x")
    (tmp_path / ".kotlin" / "session.log").write_text("x")
    (tmp_path / "PongGame.kt").write_text("class PongGame")
    changes = diff(avant, snapshot(str(tmp_path)))
    assert list(changes.created) == ["PongGame.kt"] and not changes.modified


def test_le_journal_cite_l_intact_meme_quand_le_manifeste_est_tenu():
    from backend.mission.journal import _ligne_manifeste

    ligne = _ligne_manifeste({"declares": 2, "tenu": True, "manquants": [],
                              "intacts": ["PongView.kt (tâche « Corriger »)"]})
    assert "tous présents" in ligne and "PongView.kt" in ligne
