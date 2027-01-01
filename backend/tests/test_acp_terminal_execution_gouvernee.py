"""P0 : le terminal de Hermes Agent hors session ACP (2026-09-17).

## Ce que la trace a montré

`session/request_permission` ne porte que sur les éditions de fichiers
(`kind: "edit"`) — le terminal ACP n'en demande aucune, et c'est une
propriété de l'agent, pas une régression du harnais
(`hermes_agent_acp.py::_repondre`, commentaire déjà présent). La seule
frontière réelle pour ce chemin est la suppression du toolset
`terminal`/`code_execution`, appliquée par
`config/hermes-agent-managed/config.yaml`.

## Le piège trouvé derrière le premier correctif

La première version de ce correctif pointait un env var `HERMES_CONFIG`
vers ce fichier. Mesuré sous l'interpréteur réel de l'agent installé
(`~/.hermes/hermes-agent/venv/bin/python`, `hermes_cli.config`) :
`get_config_path()` vaut **inconditionnellement**
`$HERMES_HOME/config.yaml` — `HERMES_CONFIG` n'est jamais lu pour choisir
un fichier de configuration, seulement listé dans un allowlist d'env vars
ailleurs dans l'agent. `load_config()` chargeait donc silencieusement
`~/.hermes/config.yaml` (le vrai profil utilisateur, sans
`disabled_toolsets`) au lieu du profil voulu, et le premier correctif
aurait laissé passer exactement le bypass qu'il prétendait fermer — sans
qu'aucun test unitaire (mocké) ne puisse le voir, puisqu'aucun n'exerçait
le vrai chargeur de configuration de l'agent.

Le seul levier réel est la surcouche « managed scope »
(`hermes_cli/managed_scope.py`) : `$HERMES_MANAGED_DIR/config.yaml`,
fusionnée par `load_config()` par-dessus `$HERMES_HOME/config.yaml`.
Vérifié en direct (voir `test_le_managed_scope_reel_de_l_agent_fusionne_la_politique`
ci-dessous, sauté si l'agent n'est pas installé sur la machine).

## Les trois chemins qui lancent `cli.py`

1. le harnais ACP (`hermes_agent_acp.py` via `lanceur_agent.py`) — gouverné,
   déjà couvert par `backend/tests/test_lanceur_agent.py` et
   `tests/security/test_lanceur_agent.py` ;
2. le mode jetable (`backend/ral/adapters/hermes_agent_cli.py`), pris par
   `task_executor._par_le_harnais` chaque fois que le harnais dégrade —
   prérequis absents, session occupée, tour non abouti — un chemin décrit
   comme **nominal**, pas exceptionnel ;
3. la sonde agentique (`backend/model_intelligence/agentic_probe.py`), qui
   lance le même `cli.py --query` pour mesurer si un modèle sait piloter
   la boucle d'outils.

Les deux derniers copiaient `os.environ`, ne fixaient aucune surcouche
managée, et passaient `--toolsets coding` — un bundle qui inclut
`terminal` (mesuré dans l'agent installé,
`~/.hermes/hermes-agent/toolsets.py`). Ni l'un ni l'autre n'enregistre de
hook `pre_tool_call` : `agent.shell_hooks.register_from_config` n'est
appelé, dans `cli.py`, que sous `HERMES_DEFER_AGENT_STARTUP=1` (chemin
Termux que ces deux adaptateurs n'empruntent jamais). La suppression de
toolset est donc le **seul** levier qui existe pour ces deux chemins — et
rien ne le posait.
"""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from backend.ral.adapters import lanceur_agent
from backend.ral.adapters.hermes_agent_cli import (
    HermesAgentCliChatCapability,
    HermesAgentCliConfig,
    HermesAgentCliError,
)

RACINE = Path(__file__).resolve().parents[2]
_VENV_AGENT = Path.home() / ".hermes" / "hermes-agent" / "venv" / "bin" / "python"


# ═══ Une seule définition de la politique, partagée par les trois chemins ═

def test_le_profil_reel_du_depot_desactive_bien_l_execution():
    """Garde de non-régression sur `config/hermes-agent-managed/config.yaml`
    lui-même : si un futur édit retire `terminal`/`code_execution` de
    `agent.disabled_toolsets`, ce test devient rouge avant qu'un mode
    jetable ou une sonde ne le remarque en silence."""
    dossier = lanceur_agent.verifier_profil_execution_gouvernee()
    assert Path(dossier).name == "hermes-agent-managed"
    assert (Path(dossier) / "config.yaml").is_file()


def test_verifier_toolsets_desactives_leve_si_incomplet():
    with pytest.raises(RuntimeError, match="code_execution"):
        lanceur_agent.verifier_toolsets_desactives(
            {"agent": {"disabled_toolsets": ["terminal"]}})


def test_verifier_toolsets_desactives_leve_si_vide():
    with pytest.raises(RuntimeError):
        lanceur_agent.verifier_toolsets_desactives({})


def test_verifier_toolsets_desactives_accepte_le_couple_requis():
    lanceur_agent.verifier_toolsets_desactives(
        {"agent": {"disabled_toolsets": ["terminal", "code_execution", "browser"]}})


def test_verifier_profil_execution_gouvernee_leve_si_le_fichier_est_absent(
    monkeypatch, tmp_path,
):
    monkeypatch.setattr(
        lanceur_agent, "dossier_execution_gouvernee", lambda: str(tmp_path / "absent"))
    with pytest.raises(RuntimeError):
        lanceur_agent.verifier_profil_execution_gouvernee()


def test_verifier_profil_execution_gouvernee_leve_si_la_politique_est_affaiblie(
    monkeypatch, tmp_path,
):
    """La mutation qui doit devenir rouge : un profil qui ne désactive plus
    `terminal` — exactement ce qui laissait passer le mode jetable avant
    ce correctif."""
    dossier = tmp_path / "affaibli"
    dossier.mkdir()
    (dossier / "config.yaml").write_text(
        yaml.safe_dump({"agent": {"disabled_toolsets": ["browser"]}}))
    monkeypatch.setattr(
        lanceur_agent, "dossier_execution_gouvernee", lambda: str(dossier))

    with pytest.raises(RuntimeError, match="terminal"):
        lanceur_agent.verifier_profil_execution_gouvernee()


# ═══ Mode jetable : la voie qui était sans gouvernance ═════════════════

@pytest.fixture
def config_cli(tmp_path) -> HermesAgentCliConfig:
    python_exe = tmp_path / "python"
    python_exe.write_text("#!/bin/sh\n")
    cli_py = tmp_path / "cli.py"
    cli_py.write_text("")
    return HermesAgentCliConfig(python_exe=str(python_exe), cli_py=str(cli_py))


class _ProcFactice:
    returncode = 0

    async def communicate(self):
        return b"2 tool calls\nsession_id: s1\n", b""

    def kill(self):
        pass

    async def wait(self):
        return 0


def test_mode_jetable_force_HERMES_MANAGED_DIR_vers_le_profil_gouverne(
    monkeypatch, tmp_path, config_cli,
):
    """La preuve directe du correctif : l'environnement du sous-processus
    jetable porte le même `HERMES_MANAGED_DIR` que le harnais ACP, et non
    celui hérité du parent."""
    captures: dict = {}

    async def _faux_create_subprocess_exec(*args, **kwargs):
        captures["cmd"] = args
        captures["env"] = kwargs.get("env")
        return _ProcFactice()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _faux_create_subprocess_exec)
    monkeypatch.setenv("HERMES_MANAGED_DIR", "/tmp/un-dossier-quelconque-du-parent")

    ws = tmp_path / "workspace"
    ws.mkdir()
    cap = HermesAgentCliChatCapability(config_cli)
    response = asyncio.run(cap.chat(
        [{"role": "user", "content": "bonjour"}],
        runtime_ctx={"workspace": str(ws)},
    ))

    assert response.content
    # Depuis eb66d85 : la copie stricte du profil (terminal fermé), plus le
    # dossier partagé — aucun crochet ne tourne en `--query`.
    assert captures["env"]["HERMES_MANAGED_DIR"] == lanceur_agent.profil_execution_cli()
    assert captures["env"]["HERMES_MANAGED_DIR"] != "/tmp/un-dossier-quelconque-du-parent"
    profil = yaml.safe_load(
        (Path(captures["env"]["HERMES_MANAGED_DIR"]) / "config.yaml").read_text())
    assert {"terminal", "code_execution"} <= set(profil["agent"]["disabled_toolsets"])


def test_mode_jetable_refuse_de_lancer_si_le_profil_est_affaibli(
    monkeypatch, tmp_path, config_cli,
):
    """Fail-closed : aucun sous-processus ne doit démarrer quand la
    politique n'interdit plus l'exécution locale."""
    dossier = tmp_path / "affaibli"
    dossier.mkdir()
    (dossier / "config.yaml").write_text(yaml.safe_dump({"agent": {"disabled_toolsets": []}}))
    monkeypatch.setattr(
        lanceur_agent, "dossier_execution_gouvernee", lambda: str(dossier))

    appele = {"oui": False}

    async def _ne_doit_jamais_etre_appele(*args, **kwargs):
        appele["oui"] = True
        return _ProcFactice()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _ne_doit_jamais_etre_appele)

    ws = tmp_path / "workspace"
    ws.mkdir()
    cap = HermesAgentCliChatCapability(config_cli)

    with pytest.raises(HermesAgentCliError):
        asyncio.run(cap.chat(
            [{"role": "user", "content": "bonjour"}],
            runtime_ctx={"workspace": str(ws)},
        ))
    assert not appele["oui"], "un sous-processus a démarré malgré un profil affaibli"


def test_mode_jetable_refuse_de_lancer_si_le_profil_est_absent(
    monkeypatch, tmp_path, config_cli,
):
    monkeypatch.setattr(
        lanceur_agent, "dossier_execution_gouvernee",
        lambda: str(tmp_path / "n-existe-pas"))

    ws = tmp_path / "workspace"
    ws.mkdir()
    cap = HermesAgentCliChatCapability(config_cli)

    with pytest.raises(HermesAgentCliError):
        asyncio.run(cap.chat(
            [{"role": "user", "content": "bonjour"}],
            runtime_ctx={"workspace": str(ws)},
        ))


# ═══ Sonde agentique : le troisième chemin, mêmes garanties ═══════════

def test_sonde_agentique_force_HERMES_MANAGED_DIR_vers_le_profil_gouverne(monkeypatch):
    from backend.model_intelligence import agentic_probe

    captures: dict = {}

    class _Complete:
        returncode = 0
        stdout = "1 tool call\n"
        stderr = ""

    def _faux_run(command, cwd, env, capture_output, text, encoding, errors, timeout):
        captures["env"] = env
        return _Complete()

    monkeypatch.setattr(agentic_probe, "executer_groupe", _faux_run)

    resultat = agentic_probe._probe_once("un-modele", HermesAgentCliConfig())

    racine = str(Path(lanceur_agent.__file__).resolve().parents[3])
    assert captures["env"]["HERMES_MANAGED_DIR"] == lanceur_agent.profil_execution_cli(pythonpath_crochets=racine)
    # L'artefact n'a pas été écrit par le faux `subprocess.run` : la sonde
    # doit rendre un échec honnête, pas planter sur l'assertion elle-même.
    assert resultat.success is False


def test_sonde_agentique_refuse_de_lancer_si_le_profil_est_affaibli(
    monkeypatch, tmp_path,
):
    """Un profil cassé est une panne d'environnement, pas une incapacité du
    modèle : elle doit lever, jamais se transformer en
    `AgenticProbeResult(success=False)` qui la ferait passer pour un
    verdict de mesure (exactement la classe de faux échec que ce projet a
    déjà payée cinq fois)."""
    from backend.model_intelligence import agentic_probe

    dossier = tmp_path / "affaibli"
    dossier.mkdir()
    (dossier / "config.yaml").write_text(
        yaml.safe_dump({"agent": {"disabled_toolsets": ["terminal"]}}))
    monkeypatch.setattr(
        lanceur_agent, "dossier_execution_gouvernee", lambda: str(dossier))

    appele = {"oui": False}

    def _ne_doit_jamais_etre_appele(*args, **kwargs):
        appele["oui"] = True

    monkeypatch.setattr(agentic_probe, "executer_groupe", _ne_doit_jamais_etre_appele)

    with pytest.raises(RuntimeError, match="code_execution"):
        agentic_probe._probe_once("un-modele", HermesAgentCliConfig())
    assert not appele["oui"]


# ═══ `process_manage` : le vrai tool_name, pas l'alias ═════════════════

def test_process_manage_est_couvert_par_les_trois_sources_de_verite():
    """`process` n'existe pas comme tool_name réel dans l'agent installé
    (le vrai nom est `process_manage`, `tools/process_registry.py`). Les
    trois endroits qui décident quoi bloquer doivent tous connaître le vrai
    nom, sinon la suppression de toolset reste la seule défense réelle
    pendant qu'un hook censé être une seconde ligne se tait sur ce cas
    précis."""
    from config.hooks import acp_tool_guard

    profil = yaml.safe_load(
        (RACINE / "config" / "hermes-agent-managed" / "config.yaml")
        .read_text(encoding="utf-8"))
    matcher = profil["hooks"]["pre_tool_call"][0]["matcher"]

    assert re.match(matcher, "process_manage"), (
        f"le matcher du hook ACP {matcher!r} ne couvre pas process_manage")
    assert "process_manage" in acp_tool_guard.BLOCKED

    garde_workspace = _charger_garde_workspace(RACINE)
    assert "process_manage" in garde_workspace.ACP_EXECUTION


def test_le_matcher_du_yaml_correspond_exactement_a_ce_que_le_lanceur_exige():
    """Si quelqu'un édite le matcher dans le yaml sans mettre à jour
    `lanceur_agent.MATCHER_HOOK_EXECUTION`, `enregistrer_les_hooks` ne
    reconnaît plus le hook et refuse de démarrer le harnais ACP — ce test
    prouve que ces deux chaînes ne peuvent pas déjà avoir divergé."""
    profil = yaml.safe_load(
        (RACINE / "config" / "hermes-agent-managed" / "config.yaml")
        .read_text(encoding="utf-8"))
    matcher = profil["hooks"]["pre_tool_call"][0]["matcher"]

    assert matcher == lanceur_agent.MATCHER_HOOK_EXECUTION


def test_garde_workspace_est_declare_et_fonctionnel_dans_le_profil_reel():
    """Ferme la dette notée dans `CHANGELOG.md` §P0 (ex-`ROADMAP.md`) :
    `config/hooks/garde_workspace.py` protège `write_file`/`patch` contre
    l'écrasement d'un document protégé, mais n'était déclaré dans aucun
    profil — `register_from_config` ne l'enregistrait donc jamais, quel
    que soit son contenu. Ce test vérifie à la fois la déclaration (le
    second hook du yaml, pas seulement `acp_tool_guard`) et le comportement
    réel : invoqué exactement comme le hook le sera (sous-processus,
    stdin JSON, cwd hors dépôt), il bloque une écriture visant un document
    protégé."""
    profil = yaml.safe_load(
        (RACINE / "config" / "hermes-agent-managed" / "config.yaml")
        .read_text(encoding="utf-8"))
    hooks = profil["hooks"]["pre_tool_call"]
    garde = next(
        (h for h in hooks if h.get("command") == "python -m config.hooks.garde_workspace"),
        None)
    assert garde is not None, "le hook garde_workspace n'est plus déclaré dans le profil managé"
    assert re.match(garde["matcher"], "write_file")
    assert re.match(garde["matcher"], "patch")
    assert garde["fail_closed"] is True

    import json
    import tempfile

    with tempfile.TemporaryDirectory() as workspace:
        Path(workspace, ".hermes").mkdir()
        Path(workspace, ".hermes", "proteges.txt").write_text("SPEC.md\n", encoding="utf-8")
        # cwd volontairement hors du dépôt : seul PYTHONPATH doit permettre
        # la résolution du module, exactement comme au vrai lancement où le
        # cwd du hook est celui de l'agent (`~/.hermes/hermes-agent`), pas
        # celui du dépôt Hermes OS.
        proc = subprocess.run(
            ["python3", "-m", "config.hooks.garde_workspace"],
            input=json.dumps({"tool_name": "write_file",
                              "tool_input": {"path": "SPEC.md", "content": "x"}}),
            capture_output=True, text=True, cwd=tempfile.gettempdir(),
            env={**os.environ, "PYTHONPATH": str(RACINE), "HERMES_OS_WORKSPACE": workspace},
        )
    reponse = json.loads(proc.stdout)
    assert reponse["action"] == "block"
    assert "SPEC.md" in reponse["message"]


def test_acp_tool_guard_ne_charge_pas_sqlalchemy():
    """L'incident du 2026-09-19 : `python -m backend.security.acp_tool_guard`
    exécute d'abord `backend/security/__init__.py`, qui importe SQLAlchemy —
    absent du venv de l'agent installé. Chaque appel réel `terminal` a donc
    fait planter le hook avec `ImportError` avant qu'il ne lise le payload,
    et la seconde ligne de défense était silencieusement absente à chaque
    invocation, malgré `fail_closed: true`. Aucun test existant ne l'a vu :
    tous importaient le module dans **ce** venv, qui a SQLAlchemy.

    Ce test ne mocke rien d'aussi indirect qu'un venv sans dépendance —
    trop fragile à faire tenir dans CI. Il vérifie la propriété qui compte
    réellement : importer le hook, dans un interpréteur neuf, ne tire pas
    SQLAlchemy dans `sys.modules`. C'est exactement ce que le déplacement
    vers `config/hooks/` (namespace package, comme `garde_workspace.py`)
    garantit, et ce qu'un import sous `backend.security` ne peut pas tenir."""
    resultat = subprocess.run(
        ["python3", "-c",
         "import sys; import config.hooks.acp_tool_guard; "
         "print('sqlalchemy' in sys.modules)"],
        cwd=str(RACINE), capture_output=True, text=True, timeout=15,
    )
    assert resultat.returncode == 0, resultat.stderr
    assert resultat.stdout.strip() == "False", (
        f"importer le hook a chargé sqlalchemy : {resultat.stderr}")


def _charger_garde_workspace(racine: Path):
    import importlib.util
    import sys

    chemin = racine / "config" / "hooks" / "garde_workspace.py"
    spec = importlib.util.spec_from_file_location("garde_workspace_verif", chemin)
    module = importlib.util.module_from_spec(spec)
    sys.modules["garde_workspace_verif"] = module
    spec.loader.exec_module(module)
    return module


# ═══ Validation machine réelle : le vrai chargeur de config de l'agent ═

@pytest.mark.skipif(not _VENV_AGENT.is_file(),
                    reason="Hermes Agent non installé sur cette machine")
def test_le_managed_scope_reel_de_l_agent_fusionne_la_politique():
    """Pas un mock : lance le vrai `hermes_cli.config.load_config()` sous
    le vrai interpréteur de l'agent installé, avec `HERMES_MANAGED_DIR`
    pointé sur notre profil, et prouve que `disabled_toolsets`/`hooks` en
    ressortent réellement fusionnés. C'est exactement le test qui aurait
    attrapé le défaut `HERMES_CONFIG` avant qu'il n'atteigne une machine
    réelle : aucun des tests mockés ci-dessus n'exerce le vrai chargeur."""
    dossier = lanceur_agent.dossier_execution_gouvernee()
    script = (
        "import sys; sys.path.insert(0, '.'); "
        "from hermes_cli.config import load_config; "
        "cfg = load_config(); "
        "import json; "
        "print(json.dumps({"
        "'disabled_toolsets': cfg.get('agent', {}).get('disabled_toolsets'), "
        "'terminal': cfg.get('terminal'), "
        "'hooks': cfg.get('hooks')}))"
    )
    resultat = subprocess.run(
        [str(_VENV_AGENT), "-c", script],
        cwd=str(Path.home() / ".hermes" / "hermes-agent"),
        env={**os.environ, "HERMES_MANAGED_DIR": dossier,
             "HERMES_HOME": str(Path.home() / ".hermes")},
        capture_output=True, text=True, timeout=30,
    )
    assert resultat.returncode == 0, resultat.stderr

    import json
    sortie = json.loads(resultat.stdout.strip().splitlines()[-1])
    # Depuis le 2026-10-01, `terminal` peut rester ouvert s'il est isolé
    # dans Docker — sur la configuration *fusionnée*, celle que l'agent
    # applique, pas seulement sur le fichier du dépôt.
    from config.hooks.terminal_isole import ecart_du_profil

    assert "code_execution" in set(sortie["disabled_toolsets"])
    assert ("terminal" in set(sortie["disabled_toolsets"])
            or ecart_du_profil(sortie["terminal"]) == ""), sortie["terminal"]
    assert sortie["hooks"]["pre_tool_call"][0]["command"] == \
        "python -m config.hooks.acp_tool_guard"


@pytest.mark.skipif(not _VENV_AGENT.is_file(),
                    reason="Hermes Agent non installé sur cette machine")
def test_le_vrai_lanceur_enregistre_reellement_le_hook_avant_de_ceder_la_main():
    """`lanceur_agent.py`, lancé exactement comme `HermesAgentACP.ouvrir()`
    le fait (même interpréteur, même argv), doit atteindre
    `enregistrer_les_hooks()` avec succès et l'écrire sur stderr avant de
    céder la main à `acp_adapter` — pas un plantage muet, pas un
    démarrage silencieux sans politique. Le process est tué après un
    court délai : `acp_adapter` attend ensuite un message ACP sur stdin,
    ce test ne va pas jusqu'à une vraie session."""
    workspace = "/tmp/hermes_runtime_check_avec_politique"
    Path(workspace).mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [str(_VENV_AGENT), str(RACINE / "backend" / "ral" / "adapters" / "lanceur_agent.py"),
         str(Path.home() / ".hermes" / "hermes-agent")],
        cwd=str(RACINE),
        env={**os.environ, "HERMES_OS_WORKSPACE": workspace},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True,
    )
    try:
        stderr_accum = ""
        for _ in range(50):
            ligne = proc.stderr.readline()
            if not ligne:
                break
            stderr_accum += ligne
            if "hook pre_tool_call enregistré" in stderr_accum:
                break
            if "politique ACP de sécurité impossible" in stderr_accum:
                break
    finally:
        proc.kill()
        proc.wait(timeout=10)

    assert "hook pre_tool_call enregistré, exécution locale interdite" in stderr_accum, (
        f"le lanceur réel n'a pas confirmé l'enregistrement du hook : {stderr_accum!r}")
    assert "politique ACP de sécurité impossible" not in stderr_accum


def test_le_lanceur_se_passe_de_pyyaml(monkeypatch):
    """2026-12-24 : une installation neuve de l'agent n'apporte plus PyYAML ; aucune mission n'aurait démarré."""
    import builtins
    import sys
    import types

    from backend.ral.adapters import lanceur_agent

    vrai, faux = builtins.__import__, types.SimpleNamespace(nom="module yaml de l'agent")

    def sans_pyyaml(nom, *a, **k):
        if nom == "yaml":
            raise ModuleNotFoundError(nom)
        return vrai(nom, *a, **k)

    monkeypatch.setitem(sys.modules, "hermes_yaml", faux)
    monkeypatch.setattr(builtins, "__import__", sans_pyyaml)
    assert lanceur_agent._yaml() is faux  # noqa: SLF001
