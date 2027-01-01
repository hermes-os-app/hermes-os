"""Un seul document par type, et aucun renvoi vers un document disparu.

L'opérateur a demandé un fichier unique par type de document (« un seul document de roadmap plutôt que plusieurs ») parce que cinq
roadmaps se contredisaient, dont l'une, celle de la mise en production, avait été oubliée. Ces gardes empêchent que la confusion
revienne : un second fichier « roadmap », ou un code, un test, un YAML ou un écran qui cite un document supprimé.

Hors du périmètre, volontairement : `CHANGELOG.md` (texte historique), `.scratch/` (espace de travail daté) et `experiments/`
(mesures figées, dont certaines lisent des documents comme corpus).
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]

#: Les documents du dépôt, un par type. Tout autre fichier Markdown de `docs/` est un doublon en puissance.
DOCUMENTS_DE_REFERENCE = {
    # La page d'accueil du dépôt en deux langues, et la page que GitHub attend sous ce nom pour signaler une faille.
    "README.md", "README.fr.md", "SECURITY.md", "CODE_OF_CONDUCT.md", "ARCHITECTURE.md", "ROADMAP.md", "CHANGELOG.md", "CONTRIBUTING.md", "CLAUDE.md",
    "docs/UTILISATION.md", "docs/MODELES.md", "docs/EXPLOITATION.md", "docs/SECURITE.md",
    "docs/INTEGRATIONS.md", "docs/STUDIO.md", "docs/LICENCES.md",
}
#: Dossiers de `docs/` qui gardent leurs propres fichiers (consignes d'agents, préférences de l'opérateur).
DOSSIERS_DOCS_PERMIS = ("docs/agents/", "docs/utilisateur/")

#: Noms des documents fusionnés puis supprimés. Les citer encore, c'est renvoyer le lecteur vers rien.
SUPPRIMES = {
    "HERMES_OS_MASTER_ROADMAP.md", "HERMES_OS_ROADMAP_STATE.md", "HERMES_OS_CURRENT_ROADMAP.md",
    "HERMES_OS_COMMERCIAL_ROADMAP.md", "HERMES_OS_HISTORY.md", "HERMES_OS_OMARCHY_CURRENT_ROADMAP.md",
    "HERMES_OS_OPERATIONAL_ROADMAP.md", "model-selection.md", "qualification-modeles.md", "benchmark-suite.md",
    "benchmarks-historiques.md", "routage-hybride.md", "puissance-electrique.md", "mises-a-jour.md",
    "studio-center.md", "software-factory.md", "software-factory-workflow.mmd", "knowledge.md", "voice-center.md",
    "hermes-mobile.md", "HERMES_MOBILE_CAHIER_DES_CHARGES.md", "PLAN_TERMINAL_ISOLE.md", "assistant-tours-et-mesures.md",
    "preparation-demande.md", "frontend-backlog.md", "cahier-des-charges-hermes-2.md", "acp-integration-findings.md",
    "llamacpp-optimisation.md", "strata-optimisation.md", "hermes_agent.md", "LEGACY_INVENTAIRE.md",
    "OMARCHY_CONTROL_PLANE_HANDOFF.md", "OMARCHY_PR_WORKSTREAMS.md", "HERMES_AGENT_BRIDGE_WORKSTREAM.md",
    "COGNITIVE_SCHEDULER_WORKSTREAM.md", "CLAUDE_CODE_RUNTIME_WORKSTREAM.md", "HERMES_OS_RUNTIME_UX_REFACTOR.md",
    "HERMES_OS_FRONTEND_INFORMATION_ARCHITECTURE.md", "HERMES_OS_CLAUDE_CODE_PROMPT_PROTOCOL.md",
    "HERMES_OS_CLAUDE_CODE_TOKEN_POLICY.md", "DESIGN_DECISIONS.md", "VISION.md", "EVENT_CATALOG.md",
    "SECURITY_TRUST_ARCHITECTURE.md", "UNIFIED_MEMORY_ARCHITECTURE.md", "MODEL_INTELLIGENCE_ARCHITECTURE.md",
    "MISSION_GRAPH_ARCHITECTURE.md", "FACTORY_ARCHITECTURE.md", "AUDIT_CONFORMITE.md",
    "AGENT_SUPERVISOR_ARCHITECTURE.md",
    "API_NAMESPACE_CONSISTENCY.md",
    "AUTONOMOUS_EXECUTION_ARCHITECTURE.md",
    "AUTONOMOUS_OS_ARCHITECTURE.md",
    "BRIEF-implementation.md",
    "BRIEF-maquettes.md",
    "CODE_INTELLIGENCE_ARCHITECTURE.md",
    "COMPOSITION_ROOT_ARCHITECTURE.md",
    "DEPENDENCY_REPORT.md",
    "DOCUMENTATION_FREEZE_REPORT.md",
    "DYNAMIC_SKILL_ENGINE_ARCHITECTURE.md",
    "HERMES_COCKPIT_ARCHITECTURE.md",
    "HERMES_OS_CHATGPT_EXECUTION_PROTOCOL.md",
    "HERMES_OS_COMPLETE_ARCHITECTURE.md",
    "HERMES_OS_FINAL_AUDIT.md",
    "HERMES_OS_RC1_AUDIT.md",
    "HERMES_OS_RC2_AUDIT.md",
    "HERMES_OS_RC3_AUDIT.md",
    "HUMAN_EXPERIENCE_ARCHITECTURE.md",
    "KNOWLEDGE_GRAPH_ARCHITECTURE.md",
    "KTRANSFORMERS_INTEGRATION_ARCHITECTURE.md",
    "MCP_ARCHITECTURE.md",
    "MEMORY_LEARNING_WORKSTREAM.md",
    "MODEL_INTELLIGENCE_INTEGRATION_ARCHITECTURE.md",
    "MULTI_AGENT_COLLABORATION_ARCHITECTURE.md",
    "OHMYPI_DEEP_INTEGRATION_ARCHITECTURE.md",
    "OHMYPI_INTEGRATION_AUDIT.md",
    "P-001_MISSING_CENTERS.md",
    "P-002_API_MIGRATION_REPORT.md",
    "PR4_CLAUDE_INTEGRATION.md",
    "PR4_MEMORY_NEXT.md",
    "PR5_CLAUDE_INTEGRATION.md",
    "PR6_CLAUDE_INTEGRATION.md",
    "PR7_CLAUDE_INTEGRATION.md",
    "PR8_CLAUDE_INTEGRATION.md",
    "PRODUCTION_ARCHITECTURE.md",
    "PROPOSITIONS_INTERFACE_2026-09-27.md",
    "R-001_SIMULATION_INVENTORY.md",
    "R-002_FINAL_INTEGRATION.md",
    "R-003_LOCAL_VALIDATION.md",
    "R-004_LOCAL_PRODUCT_VALIDATION.md",
    "R-006_CODE_INTELLIGENCE_VALIDATION.md",
    "SELF_EVOLUTION_ARCHITECTURE.md",
    "TOOL_PLATFORM_ARCHITECTURE.md",
    "WORKSPACE_ARCHITECTURE.md",
    "essai-projets360.md",
    "omarchy.md",
    "sondage-cahier-111-points.md",
    "strata.md",
    "CAHIER_DES_CHARGES_HERMES_OLLAMA.md", "OMARCHY_CONTROL_PLANE_CURRENT_STATUS.md", "OMARCHY_PR_WORKSTREAMS.md",
    "ecart-memoire.md", "backend-map.md", "frontend-map.md", "security-systems.md",
}

EXTENSIONS_LUES = (".py", ".md", ".yaml", ".yml", ".ts", ".tsx", ".js", ".mjs", ".sh", ".toml", ".ps1", ".kt", ".kts",
                   ".service", ".conf", ".txt")
PREFIXES_IGNORES = (".scratch/", "experiments/", "frontend/node_modules/", "graphify-out/", ".venv/", "frontend/.next/",
                    "docs/release/")
#: Là seulement un chemin `docs/…` cité est un renvoi de documentation. Dans le code et les tests, `docs/decisions.md` est le
#: plus souvent un fichier d'un faux espace de travail : il n'a aucun rapport avec les documents du dépôt.
EXTENSIONS_DE_DOCUMENTATION = (".md", ".yaml", ".yml", ".sh", ".toml", ".service", ".conf", ".ps1")


def _fichiers_du_depot() -> list[str]:
    # Les fichiers neufs non encore suivis comptent aussi : le garde doit parler avant le commit, pas après.
    sortie = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=RACINE,
                            capture_output=True, text=True, check=True).stdout
    return [f for f in sortie.splitlines() if f and (RACINE / f).is_file()]


def _fichiers_lus() -> list[str]:
    moi = Path(__file__).resolve().relative_to(RACINE).as_posix()
    return [f for f in _fichiers_du_depot()
            if f.endswith(EXTENSIONS_LUES) and not f.startswith(PREFIXES_IGNORES) and f not in ("CHANGELOG.md", moi)]


def test_un_seul_fichier_du_depot_porte_roadmap_dans_son_nom():
    """Cinq roadmaps coexistaient ; la mise en production vivait dans une sixième que personne ne relisait."""
    trouves = sorted(f for f in _fichiers_du_depot() if "roadmap" in Path(f).name.lower() and not f.startswith(".scratch/"))
    assert trouves == ["ROADMAP.md"], f"un seul fichier de roadmap est permis, trouvés : {trouves}"


def test_les_documents_de_docs_sont_ceux_de_la_liste():
    """Un nouveau Markdown dans `docs/` se range dans le document de son type, il ne s'y ajoute pas à côté."""
    en_trop = sorted(
        f for f in _fichiers_du_depot()
        if f.startswith("docs/") and f.endswith((".md", ".mmd"))
        and f not in DOCUMENTS_DE_REFERENCE and not f.startswith(DOSSIERS_DOCS_PERMIS))
    assert not en_trop, f"documents en doublon en puissance : {en_trop}"


def test_les_documents_de_reference_existent():
    manquants = sorted(d for d in DOCUMENTS_DE_REFERENCE if not (RACINE / d).is_file())
    assert not manquants, f"documents de référence absents : {manquants}"


_LIEN_MARKDOWN = re.compile(r"\]\(([^)\s#]+\.(?:md|mmd))(?:#[^)]*)?\)")
_CHEMIN_DOCS = re.compile(r"(?<![\w/.-])((?:\.\./)*docs/[\w./-]+\.(?:md|mmd))")


def _cibles_citees(fichier: str, texte: str) -> list[str]:
    cibles = []
    for m in _LIEN_MARKDOWN.finditer(texte):
        cible = m.group(1)
        if cible.startswith(("http:", "https:", "mailto:")):
            continue
        cibles.append(("lien", cible))
    if fichier.endswith(EXTENSIONS_DE_DOCUMENTATION):
        for m in _CHEMIN_DOCS.finditer(texte):
            cibles.append(("chemin", m.group(1)))
    return cibles


def _existe(fichier: str, cible: str) -> bool:
    if any(c in cible for c in "*<>{}$"):
        return True
    depuis = (RACINE / fichier).parent
    return any((base / cible).resolve().is_file() for base in (depuis, RACINE))


def test_aucun_lien_ni_chemin_de_document_ne_pointe_vers_un_fichier_absent():
    """Un renvoi vers un document supprimé envoie le lecteur, ou l'agent, chercher une vérité qui n'existe plus."""
    morts = []
    for f in _fichiers_lus():
        texte = (RACINE / f).read_text(encoding="utf-8", errors="replace")
        for genre, cible in _cibles_citees(f, texte):
            if not _existe(f, cible):
                morts.append(f"{f} -> {cible} ({genre})")
    assert not morts, "renvois vers des documents absents :\n" + "\n".join(morts[:40])


def test_aucun_document_fusionne_n_est_encore_cite_par_son_nom():
    """Les noms des documents supprimés ne figurent plus nulle part (hors historique, espace de travail et mesures figées)."""
    motif = re.compile(r"(?<![\w.-])(" + "|".join(re.escape(n) for n in sorted(SUPPRIMES, key=len, reverse=True)) + r")")
    cites = []
    for f in _fichiers_lus():
        texte = (RACINE / f).read_text(encoding="utf-8", errors="replace")
        for m in motif.finditer(texte):
            cites.append(f"{f} cite {m.group(1)}")
    assert not cites, "documents supprimés encore cités :\n" + "\n".join(cites[:40])
