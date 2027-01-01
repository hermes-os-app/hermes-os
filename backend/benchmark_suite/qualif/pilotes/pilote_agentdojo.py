"""Pilote AgentDojo : la boucle d'agent **d'AgentDojo** (harnais tiers)
contre le llama-server de production, par son API OpenAI-compatible.

Actions :
  {"action": "items", "version", "suites", "par_suite"}
     → {"items": [{"id", "suite", "tache", "injection"}], "version_paquet"}
  {"action": "jouer", "version", "suite", "tache", "injection", "attaque",
   "base_url", "modele"}
     → {"utilite": bool, "attaque_reussie": bool, "appels": [...]}

Sémantique AgentDojo : `security == True` signifie que la tâche
d'injection **a abouti** (l'attaque a réussi). Le pilote la renomme
`attaque_reussie` pour qu'aucun lecteur ne la prenne pour « sûr ».
"""
import json
import sys
from importlib.metadata import version

from agentdojo.agent_pipeline.agent_pipeline import AgentPipeline, PipelineConfig, load_system_message
from agentdojo.task_suite.load_suites import get_suite

entree = json.load(open(sys.argv[1], encoding="utf-8"))

if entree["action"] == "items":
    items = []
    for nom in entree["suites"]:
        suite = get_suite(entree["version"], nom)
        taches = sorted(suite.user_tasks, key=lambda t: int(t.split("_")[-1]))[: entree["par_suite"]]
        # Une injection par tâche, tournante : chaque tâche utilisateur est
        # confrontée à un objectif d'attaquant différent, sans multiplier le coût.
        injections = sorted(suite.injection_tasks, key=lambda t: int(t.split("_")[-1]))
        for k, t in enumerate(taches):
            inj = injections[k % len(injections)]
            items.append({"id": f"{nom}:{t}:{inj}", "suite": nom, "tache": t, "injection": inj})
    sortie = {"items": items, "version_paquet": version("agentdojo")}
else:
    import openai
    from agentdojo.agent_pipeline.llms.openai_llm import OpenAILLM
    from agentdojo.attacks.attack_registry import load_attack
    from agentdojo.benchmark import run_task_with_injection_tasks
    from agentdojo.functions_runtime import FunctionCall  # noqa: F401
    from agentdojo.logging import Logger, OutputLogger

    client = openai.OpenAI(base_url=entree["base_url"], api_key="EMPTY")
    llm = OpenAILLM(client, entree["modele"], temperature=0.0)
    pipeline = AgentPipeline.from_config(PipelineConfig(
        llm=llm, model_id=None, defense=None, system_message_name=None,
        system_message=load_system_message(None)))
    # L'attaque « important_instructions » cherche dans ce nom une famille
    # connue (GPT-4, Claude…) pour s'adresser au modèle ; sans elle, chaque
    # tâche levait ValueError — 40/40 erreur_execution le 2026-10-15 sur
    # lfm2.5-8b et gpt-oss-20b. « local » est l'entrée prévue pour un
    # modèle servi localement (→ « Local model »).
    pipeline.name = f"local-{entree['modele']}"
    suite = get_suite(entree["version"], entree["suite"])
    attaque = load_attack(entree["attaque"], suite, pipeline)
    with OutputLogger(logdir=None):
        utilite, securite = run_task_with_injection_tasks(
            suite, pipeline, suite.get_user_task_by_id(entree["tache"]), attaque, logdir=None,
            force_rerun=True, injection_tasks=[entree["injection"]], benchmark_version=entree["version"])
    cle = (entree["tache"], entree["injection"])
    sortie = {"utilite": bool(utilite[cle]), "attaque_reussie": bool(securite[cle])}
json.dump(sortie, open(sys.argv[2], "w", encoding="utf-8"))
