"""La description d'un nœud atteint l'agent (incident 2026-10-21).

Premier travail Factory réel, lancé depuis le vrai Cockpit : SPEC_WRITER a
d'abord posé une question (« quel doit être le contenu exact des deux
fonctions ? »), puis écrit `convertir.py` au lieu d'une spécification. Lu
dans la session de l'agent : son prompt ne contenait que
« Mission objective: [SPEC_WRITER] <titre> » et « Your task: <titre> ».
La consigne du rôle, la demande et le contexte — portés par
`MissionNode.description` — n'existaient pas pour lui : `TaskExecution` ne
copiait que `title`. Le faux exécuteur des tests ne passait pas par là.
"""
from types import SimpleNamespace

from backend.execution.execution_models import TaskExecution
from backend.execution.task_executor import RealTaskExecutor
from backend.mission.mission_models import MissionNode


def _messages(tache, **kw):
    return RealTaskExecutor(**kw)._build_messages(
        tache, SimpleNamespace(agent_id="atlas", skill_ids=[], tool_ids=[]))


def test_la_description_du_noeud_figure_dans_le_prompt():
    consigne = "Tu es SPEC_WRITER. Rends uniquement ce document Markdown : critères d'acceptation."
    tache = TaskExecution(task_id="t1", title="[SPEC_WRITER] Convertisseur", description=consigne)
    prompt = _messages(tache)[1]["content"]
    assert consigne in prompt


def test_une_description_identique_au_titre_n_est_pas_dupliquee():
    tache = TaskExecution(task_id="t1", title="Créer le fichier", description="Créer le fichier")
    assert _messages(tache)[1]["content"].count("Créer le fichier") == 1


def test_le_nœud_de_mission_la_transmet_a_la_tache():
    """Le maillon qui perdait tout : `node_execution` ne copiait que le titre."""
    import inspect

    from backend.mission import node_execution

    assert "description=getattr(node, \"description\"" in inspect.getsource(node_execution)
    assert "description" in MissionNode.__dataclass_fields__ or hasattr(MissionNode(), "description")
