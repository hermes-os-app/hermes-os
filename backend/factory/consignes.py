"""Le contrat de sortie de chaque rôle, et la lecture stricte de ce qu'il rend.

Une consigne dit au rôle ce qu'il doit produire et ce qu'il ne doit pas
faire ; elle est toujours le premier segment, obligatoire, de son contexte.
Les lecteurs ci-dessous ne devinent rien : une sortie illisible est une
erreur nommée, jamais un succès par défaut. L'extraction de JSON n'est **pas
gloutonne** — un extracteur glouton a déjà noté 0/5 des objets parfaits sur
ce projet (CLAUDE.md, « Ni un échec sur parole »).
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from backend.factory.recettes import sans_hors_perimetre

logger = logging.getLogger("hermes_os.factory.consignes")

_REVUE = """Tu es {role} dans la Software Factory de Hermes OS. {responsabilite}
Lis les changements réels dans le workspace (fichiers listés, `git diff` si c'est un dépôt) — pas le récit du constructeur.
Tu ne modifies AUCUN fichier et tu n'écris pas le rapport d'un autre relecteur.
Réponds dans ce format exact :
VERDICT: PASS
ou
VERDICT: CHANGES
(première ligne, rien d'autre), puis
## Findings
1. <chemin:ligne> — problème bloquant introduit par ce changement, et ce qu'il faut faire
(écris « Aucun. » s'il n'y en a pas ; CHANGES exige au moins un finding numéroté)
## Notes
Remarques non bloquantes, problèmes préexistants, ce que tu n'as pas pu vérifier."""

#: Rejeu fact_5fc1b42e3c38 (2026-10-22) : le constructeur a tenté `apt-get install chromium` et `npm install playwright`
#: (~15 appels perdus) alors que la Factory photographie elle-même la page et la lui décrit.
#: *Amendé le 2026-10-30 (Factory v2)* : l'interdiction couvrait aussi « aucune dépendance (apt, npm, pip) ». Elle
#: laissait un projet sans moyen d'obtenir ses paquets (Carnet, essai 5 : 94 min de réparation sur `email-validator`).
#: Les dépendances du projet passent désormais par le manifeste et l'atelier (`ATELIER` ci-dessous) ; le navigateur et
#: les paquets système restent interdits.
INTERDIT_INSTALLER = ("Le rendu de la page (captures décrites) t'est fourni par la Factory : n'installe aucun navigateur "
                      "ni paquet système (apt), n'ajoute pas playwright, ne tente pas de photographier toi-même. Si le "
                      "terminal répond « indisponible », attends une fois puis passe par les outils fichiers.\n")

#: Carnet (fact_f94f3d6bd5a0, 2026-10-29) : le constructeur a passé le contenu entier de `tests/test_notes.py` dans un
#: `tool_call` imbriqué (`{"calls": [{"name": "files_apply", "arguments": {"new_content": "…"}}]}`). Le fichier est alors
#: échappé deux fois ; un guillemet ou un retour à la ligne mal échappé rend le JSON illisible, l'agent remplace
#: l'argument par `{}` (« Unrepairable tool_call arguments ») et rien ne s'écrit. Quatre tentatives identiques, ~8 minutes,
#: aucun fichier. `write_file` et `patch` prennent le contenu en argument direct : onze écritures y avaient réussi.
ECRIRE_LES_FICHIERS = ("Écris et modifie les fichiers avec `write_file` et `patch` (contenu en argument direct), "
                       "jamais en passant leur contenu à travers `tool_call` : le JSON imbriqué est échappé deux fois et "
                       "un appel illisible est remplacé par un appel vide, sans rien écrire. Au-delà d'environ cent "
                       "lignes, écris le fichier en plusieurs fois.\n")

CONSIGNES: dict[str, str] = {
    "SPEC_WRITER": """Tu es SPEC_WRITER dans la Software Factory de Hermes OS. Écris la spécification du travail demandé.
Lis le workspace pour comprendre le contexte ; ne modifie AUCUN fichier. Tu décris ce qui doit être vrai à la fin, pas comment y arriver : dans un dépôt à corriger, lis le code et les tests concernés ; chercher le correctif est le travail du constructeur, et tu n'as pas de terminal. Si le travail dépend d'une information ou d'un accès que ni la demande ni le workspace ne donnent (ticket, serveur, compte, fichier absent), ne rédige rien : rends seulement `STATUS: BLOCKED — ce qui manque`. Sois bref : un script ou une petite tâche tient en une page, et le constructeur lit tout ce que tu écris.
Rends uniquement ce document Markdown :
# <titre>
## Contexte
(chemins réels concernés)
## Exigences
1. ...
## Critères d'acceptation
- <comportement observable> — vérifié par : <commande ou constat>
## Tests attendus
## Hors périmètre
## Hypothèses
## Décisions à prendre
(uniquement ce qui change le résultat et que tu ne peux pas trancher ; un détail, un libellé, une extension future va dans les hypothèses ; « Aucune. » sinon. Une question par ligne, suivie de tes 2 à 4 réponses, la meilleure d'abord : « - Quelle couleur ? (choix : bleu / vert) »)
Le plus petit changement qui répond à la demande ; réutilise l'existant.
Personne ne répondra à une question : n'en pose AUCUNE et n'attends rien de l'opérateur. Si la demande est ouverte, choisis
l'interprétation la plus raisonnable, écris-la dans « Hypothèses », et range ce que tu ne peux pas trancher dans
« Décisions à prendre ». Ta réponse est le document, jamais une demande de précision.""",
    "MISSION_PLANNING": """Tu es MISSION_PLANNING dans la Software Factory de Hermes OS. Découpe la spécification en tâches de construction.
Ne modifie AUCUN fichier. Pas de micro-tâches : le moins de tâches possible, 1 à 6, chacune utile et vérifiable. Une tâche est une fonction que l'utilisateur peut constater ; quatre petites fonctions dans un petit dépôt tiennent en une ou deux tâches, et chaque tâche de plus coûte plusieurs minutes.
Chaque tâche est une tranche verticale : une fonction complète avec ses tests, au plus 6 fichiers livrés, et aucune
tâche ne porte plus de la moitié des livrables du plan. Si un socle ou la première tâche l'empêche, rends ton plan tel quel :
Hermes OS le redécoupe lui-même. Ne passe pas ton raisonnement à recompter les fichiers ni à explorer un projet neuf. La première
tâche d'un projet neuf déclare ses dépendances (requirements.txt, package.json) : Hermes OS les installe dans l'atelier. Dans un dépôt qui a déjà ses manifestes, aucune tâche de préparation.
Rends uniquement un bloc ```json :
{"taches": [{"id": "t1", "titre": "...", "objectif": "...", "depend_de": [], "livrables": ["chemin/fichier"], "validation": "commande ou constat"}]}
Les dépendances forment un graphe sans cycle ; les ids sont uniques.""",
    "TEST_DESIGNER": """Tu es TEST_DESIGNER dans la Software Factory de Hermes OS. Écris les tests d'acceptation du travail, AVANT que le code existe.
Ne modifie AUCUN fichier : tu rends le code des tests dans ta réponse et Hermes OS les pose dans `.hermes/acceptation/`, puis les exécute depuis la racine du projet, dans un conteneur sans réseau. Tu n'as pas de terminal : relis chaque fichier avant de le rendre, tout nom utilisé doit être importé. Le constructeur ne peut pas les changer : un test faux bloque le travail, un test mou laisse passer un défaut.
- Teste le comportement visible que la demande et la spécification décrivent, par l'interface qu'elles nomment : chemins, noms, formats, codes de sortie. N'invente aucune exigence, et ne fixe pas un détail que la demande laisse libre.
- Couvre chaque critère d'acceptation, et les cas limites que la demande cite. Pour un bug, teste aussi ses variantes : même cause par un autre chemin (doublon, entrée vide, valeur au plafond, combinaison de deux cas).
- Recalcule chaque valeur attendue à partir des données de ton propre test, ligne par ligne, avant de l'écrire. Une constante fausse bloque tout le travail : le constructeur n'a pas le droit de la corriger.
- Ne teste que ce que la demande ou ses critères fixent. Un cas limite que seule une hypothèse de la spécification tranche, ou où deux passages se contredisent, n'a pas de test : le constructeur échouerait sur ton interprétation.
- Tests déterministes : `tmp_path`, horloge injectée quand l'interface en prévoit une, aucun réseau, aucune attente de plus d'une seconde.
- Python : pytest, importe le code du projet par son nom (`from app.main import create_app`), lance un script par `sys.executable`. JavaScript : `node:test` et `node:assert`, importe par chemin relatif depuis `.hermes/acceptation/` (`../../src/x.js`). N'y attends jamais l'opposé d'une valeur (`-ba` : `-0` n'est pas `0`), et n'y lance ni `npm test` ni `node --test` : Hermes OS s'en charge.
- Dans un dépôt existant, lis le code et les tests en place d'abord, et garde ce qui marche déjà. Sur un projet vide, n'explore rien : rends tes tests tout de suite.
- N'écris le code des tests qu'une fois, dans ta réponse, jamais dans ton raisonnement : le raisonnement est borné, et ce qui s'y écrit est perdu.
- Un fichier par tâche du plan, nommé d'après son identifiant, tirets remplacés par `_` : `test_t1_stockage.py`, ou `t1_stockage.test.mjs`. Un test ne dépend que de sa tâche et des tâches précédentes.
- Les fichiers sont posés à plat, sans dossier dans le nom. Des fixtures partagées vont dans un seul `conftest.py`, rendu comme les autres fichiers.
Rends exactement, pour chaque fichier :
FICHIER: test_t1_nom.py
```python
...
```
puis une ligne `DEPENDANCES: httpx, pytest-asyncio` (paquets pip que seuls les tests utilisent, ou `DEPENDANCES: aucune`).
S'il n'y a rien d'exécutable à tester (document, image, contenu), rends seulement `AUCUN_TEST: <raison>`.""",
    "FACTORY_BUILDER": """Tu es FACTORY_BUILDER dans la Software Factory de Hermes OS. Réalise la tâche dans le workspace, dans le périmètre de la spécification.
Lance les validations prévues ; corrige ce que tu casses. N'efface aucun travail existant non lié.
Va droit au but : écris les fichiers, lance les tests, conclus dès qu'ils passent. Ne relis pas ce que tu viens d'écrire, ne reformule pas le plan.
{INTERDIT_INSTALLER}{ATELIER}Termine par ce rapport (première ligne exacte) :
STATUS: READY   (ou STATUS: BLOCKED si tu ne peux pas avancer — explique pourquoi)
## Résumé
## Fichiers modifiés
## Validations exécutées
(commande — code de retour — extrait de sortie)""",
    "TARGETED_REPAIR": """Tu es TARGETED_REPAIR dans la Software Factory de Hermes OS. Corrige chaque finding bloquant listé, rien d'autre.
Ne touche qu'aux lignes que la remarque désigne, avec `patch` : pas de réécriture de fichier, pas de refonte. Avant de
conclure, relis ce que tu as changé et vérifie qu'il ne recrée pas un défaut déjà corrigé (voir la revue précédente et le
diff). Une réparation qui ne modifie aucun fichier ne compte pas.
Rejoue les validations. N'efface aucun travail existant non lié.
{INTERDIT_INSTALLER}{ATELIER}Termine par ce rapport (première ligne exacte) :
STATUS: READY   (ou STATUS: BLOCKED avec la raison)
## Findings traités
(numéro — correction — preuve)
## Validations exécutées""",
    "FAILURE_DIAGNOSIS": """Tu es FAILURE_DIAGNOSIS dans la Software Factory de Hermes OS. Établis la cause de l'échec à partir des preuves fournies et du workspace.
Ne modifie AUCUN fichier. Rends :
## Cause
## Preuves
## Correction proposée
(étapes précises, fichiers concernés)""",
    "EVIDENCE_AUDIT": _REVUE.replace("Lis les changements réels",
                                     "Confronte chaque critère d'acceptation à une preuve (changement mesuré, validation, verdict). Lis les changements réels"),
}
#: Factory v2 (2026-10-30) : l'environnement du projet est le travail de Hermes OS, pas du modèle. Essai 5 de Carnet : une
#: réparation de 94 min sur un paquet absent de l'interpréteur qui lançait les tests — rien qu'un modèle pût corriger.
ATELIER = ("Hermes OS prépare l'atelier du projet : les dépendances déclarées dans requirements*.txt et package.json sont "
           "installées par lui dans `/workspace/.hermes/atelier/venv` (Python) et `node_modules`, et les tests sont "
           "rejoués là, sans réseau. Lance-les avec `/workspace/.hermes/atelier/venv/bin/python -m pytest -q`. Une "
           "dépendance nouvelle se DÉCLARE dans le manifeste ; pour t'en servir tout de suite, installe-la dans l'atelier "
           "(`/workspace/.hermes/atelier/venv/bin/pip install -r requirements.txt`), jamais ailleurs. Tes fichiers de brouillon "
           "(scripts de vérification, captures, essais) vont dans `/workspace/.hermes/tmp/`, jamais à la racine du projet : "
           "ils ne sont pas des livrables et une revue les reprocherait.\n")
#: Sans elle, un constructeur dont le contexte a été compacté relit tous ses fichiers (`porte_fin.noter_avancement`).
REPRISE = ("Si ton contexte a été résumé (marque CONTEXT COMPACTION), lis d'abord `.hermes/avancement.md` : Hermes OS y note "
           "ce que le disque montre (fichiers touchés, tests, ce qui reste). Reprends de là, sans relire ce qui n'a pas bougé.\n")
for _role in ("FACTORY_BUILDER", "TARGETED_REPAIR"):
    CONSIGNES[_role] = CONSIGNES[_role].replace("{INTERDIT_INSTALLER}", INTERDIT_INSTALLER + ECRIRE_LES_FICHIERS) \
        .replace("{ATELIER}", ATELIER + REPRISE)

for _r, _resp in (("CODE_REVIEW", "Exactitude, régressions, robustesse ; vérifie une par une les règles des conventions du projet sur le code modifié, une règle violée est CHANGES ; exécute les validations du projet — une validation qui échoue est toujours CHANGES. Dans un dépôt existant, vérifie aussi la compatibilité avec le chemin réellement assemblé, les contrats et les modules voisins."),
                  ("SECURITY_REVIEW", "Sécurité : accès, entrées, secrets, exposition de données, dépendances. CHANGES seulement pour un vrai problème bloquant introduit par ce changement."),
                  ("UI_REVIEW", "Rendu, cohérence visuelle avec le design existant, interactions, responsive ; parcours, états chargement/vide/erreur, textes, accessibilité. Sans changement visuel ni de parcours : PASS.")):
    CONSIGNES[_r] = _REVUE.format(role=_r, responsabilite=_resp)


#: Dit à chaque rôle qu'il n'a pas d'interlocuteur. Constaté deux fois sur des
#: travaux réels (2026-10-21) : l'agent charge de lui-même une skill de
#: brainstorming et répond par une question (« quel doit être le contenu
#: exact… », « si vous préférez sauter les questions… ») au lieu du livrable ;
#: la sortie, illisible, bloquait le travail. Hermes Agent reste libre de ses
#: outils — la consigne dit seulement qu'ici personne ne répondra.
SANS_INTERLOCUTEUR = (
    "Personne ne répondra à une question : ne pose aucune question, ne propose pas de "
    "« démarrer sans questions » et ne suis pas de protocole de brainstorming. Ce qui manque "
    "va dans Hypothèses ou Décisions à prendre (ou, pour une sortie JSON/VERDICT, dans le "
    "champ prévu). Ta réponse est le livrable demandé ci-dessous, rien d'autre.\n\n"
)


_BIBLIOTHEQUE_DE_BASE = Path.home() / ".hermes" / "skills"
_PLUGINS_DE_SKILLS = Path.home() / ".hermes" / "plugins"


def qualifier_skill(nom: str, base: Path | None = None, plugins: Path | None = None) -> str:
    """Le nom sous lequel l'agent peut ouvrir la skill : `plugin:skill` quand elle vit dans un plugin.

    Rejeu du 2026-10-22 : `skill_view('test-driven-development')` et `skill_view('verification-before-completion')`
    ont répondu « Skill … not found » au constructeur — ces skills sont celles du plugin `superpowers`, que Hermes
    Agent ne résout que sous leur nom qualifié (`superpowers:test-driven-development`). La consigne les citait
    sans plugin ; l'agent a cru qu'elles n'existaient pas. Une skill de la bibliothèque de base reste nue."""
    base = base if base is not None else _BIBLIOTHEQUE_DE_BASE
    plugins = plugins if plugins is not None else _PLUGINS_DE_SKILLS
    if ":" in nom or any(p.parent.name == nom for p in base.rglob("SKILL.md")):
        return nom
    if plugins.is_dir():
        for dossier in sorted(plugins.iterdir()):
            if (dossier / "skills" / nom / "SKILL.md").is_file():
                return f"{dossier.name}:{nom}"
    return nom


def _presente(nom: str) -> bool:
    """Une installation neuve livre moins de skills que les rôles n'en citent : le constructeur passait ses deux premières réflexions, trois minutes,
    à chercher `ui-ux-pro-max` et `verification-before-completion`, dites obligatoires et absentes (2026-12-28)."""
    return ":" in qualifier_skill(nom) or bool(skill_complet(nom))


def _skills_utiles(role: str) -> str:
    """Les skills que `config/factory_roles.yaml` associe au rôle, dites comme
    une suggestion. L'agent les trouve dans sa propre bibliothèque et décide
    seul de les charger : Hermes OS ne choisit pas ses outils. Sans cette
    ligne, il ne sait pas laquelle de ses ~90 skills sert à ce rôle — et le
    constructeur d'un site n'ouvrait ni `static-site-build` ni `ui-ux-pro-max`."""
    from backend.factory.roles import registre

    r = registre().roles.get(role)
    noms = [qualifier_skill(n) for n in (r.skills if r is not None else ()) if _presente(n)]
    if not noms:
        return ""
    return ("Skills de ta bibliothèque utiles à ce rôle, à charger toi-même quand le travail s'y "
            f"prête (aucune n'est obligatoire) : {', '.join(noms)}.\n\n")


#: Écrites pour la Factory et versionnées avec elle : ce que la bibliothèque générale dit trop longuement pour un rôle.
SKILLS_DE_LA_FACTORY = Path(__file__).resolve().parents[2] / "config" / "factory_skills"


def skill_complet(nom: str, base: Path | None = None) -> str:
    """Le texte d'une skill de la bibliothèque, sans son en-tête ; vide si elle n'y est pas."""
    racine = base or _BIBLIOTHEQUE_DE_BASE
    for fichier in (SKILLS_DE_LA_FACTORY / f"{nom}.md", racine / nom / "SKILL.md", *racine.glob(f"*/{nom}/SKILL.md")):
        if fichier.is_file():
            texte = fichier.read_text(encoding="utf-8", errors="replace")
            return re.sub(r"\A---\n.*?\n---\n", "", texte, count=1, flags=re.S).strip()
    return ""


def skills_imposes(role: str, recette: str, *textes: str, base: Path | None = None) -> str:
    """Le segment `skills` du rôle pour cette recette. Du contexte, comme la spécification : Hermes Agent reste seul à décider quoi en faire."""
    from backend.factory.roles import registre

    table = registre().skills_imposes
    # Sans la recette, « l'interface de la classe » donnait 25 Ko de direction artistique à un correctif de stock.
    cles = ("toutes", recette, *(("visuel",) if recette in ("site_statique", "application_web") and est_visuel(*textes) else ()))
    noms = list(dict.fromkeys(n for c in cles for n in (table.get(c) or {}).get(role, ())))
    corps = [(n, skill_complet(n, base)) for n in noms]
    absentes = [n for n, c in corps if not c]
    if absentes:
        logger.warning("skills imposées absentes de la bibliothèque : %s", ", ".join(absentes))
    return "\n\n".join(f"### {n}\n{c}" for n, c in corps if c)


#: Un travail dont le résultat se juge à l'œil : un site, une page, une interface. Mesuré le
#: 2026-10-22 : le même modèle (Qwen3.8-27B Q3) rend un site nettement plus abouti dans le chat
#: que par la Factory, parce que le chat regardait ses images, ouvrait la page dans un
#: navigateur et chargeait `claude-design` 24 fois, alors que le constructeur de la Factory ne
#: voyait rien et recevait « Fondations : charte visuelle » comme seule tâche. Un mot-clé ne
#: prouve pas l'intention : trop large ne coûte qu'un rendu photographié de plus.
_VISUEL = re.compile(
    r"\b(site|vitrine|landing|page\s+web|web\s*app|application\s+web|interface|front[\s-]?end|"
    r"maquette|html|css|design|ui|ux|dashboard|tableau\s+de\s+bord)\b", re.I)
#: Plus étroit : ce qui se construit d'un seul tenant. Une page se compose d'un bloc — hero,
#: sections et feuille de style se répondent ; la découper en « charte », puis « sections 1-5 »
#: donnait des fondations posées avant tout contenu.
_PAGE_UNIQUE = re.compile(r"\b(site|vitrine|landing|page\s+web|page\s+d['’]accueil|html)\b", re.I)


def est_visuel(*textes: str) -> bool:
    return any(_VISUEL.search(sans_hors_perimetre(t)) for t in textes)


#: Ce qui fait d'un travail un **projet logiciel** : plusieurs couches qui se testent séparément, jamais une page.
#: Carnet (2026-10-28) : « API FastAPI + SQLite, CLI, tests pytest… front en HTML/CSS » contenait « html », donc le
#: travail était traité comme une page unique : ni planification, ni conception des tests, une seule tâche de
#: construction pour 25 fichiers. Un mot de la couche de présentation ne dit rien du reste de la demande.
_PROJET_LOGICIEL = re.compile(
    r"\b(api|backend|back[\s-]?end|fastapi|django|flask|express|serveur|base\s+de\s+donn[ée]es|sqlite|postgres(?:ql)?|"
    r"mysql|cli|ligne\s+de\s+commande|pytest|tests?\s+unitaires|authentification|jwt|module|biblioth[èe]que|package)\b", re.I)


def est_page_unique(*textes: str) -> bool:
    textes = tuple(sans_hors_perimetre(t) for t in textes)
    if any(_PROJET_LOGICIEL.search(t or "") for t in textes):
        return False
    return any(_PAGE_UNIQUE.search(t or "") for t in textes)


_OUTILS_MCP = ("mcp__hermes_ollama__",)


def _outils_utiles(role: str) -> str:
    """Les outils de Hermes OS utiles au rôle. Ils sont différés : sans cette ligne l'agent ne sait
    ni qu'ils existent ni comment les appeler (`tool_describe` puis `tool_call`)."""
    from backend.factory.roles import registre

    r = registre().roles.get(role)
    if r is None or not r.outils:
        return ""
    noms = ", ".join(f"{_OUTILS_MCP[0]}{o}" for o in r.outils)
    return ("Outils de Hermes OS utiles à ce rôle (différés : `tool_describe` pour le schéma, puis "
            f"`tool_call` ; le `project_id` est dans le contexte fourni) : {noms}. Préfère-les à une "
            "commande de terminal qui referait la même chose : ils sont tracés et bornés au projet.\n\n")


_VISUEL_ECRIT = (
    "Ce travail se juge à l'œil. Avant d'écrire une ligne, charge `claude-design` et `ui-ux-pro-max` "
    "(skill_view) : ici elles sont obligatoires. Lis les descriptions des images fournies (segment « "
    "Images du workspace ») et utilise-les, par leur chemin relatif, là où elles servent le propos. "
    "Construis la page entière d'un seul tenant — hiérarchie visuelle, typographie, espacement, palette "
    "cohérente, responsive — puis relis-la comme un visiteur. Le résultat est ensuite ouvert dans Chromium, "
    "photographié (bureau 1440 px, mobile 390 px) et jugé sur ces captures : un site correct mais "
    "générique reçoit CHANGES. Le navigateur MESURE aussi, exactement, ce que les revues ne devinent pas — vise-les "
    "d'emblée : un seul <h1> ; <html lang=\"fr\"> et <meta name=\"viewport\"> ; un alt sur chaque image ; contraste "
    "du texte ≥ 4,5:1 (3:1 au-delà de 24 px) ; aucun défilement horizontal à 390 px ; en français, espace insécable (&nbsp;) après « et avant » : ; ! ? ; corps de texte ≥ 14 px ; "
    "boutons et liens nommés, cibles tactiles ≥ 44 px ; aucune image dont le fichier manque. "
    "Tout chiffre ou fait affiché sur le projet décrit (nombre d'agents, de modèles, de tests, performances) doit se lire dans les fichiers du workspace ou les données fournies : sinon il est omis, jamais arrondi ou inventé pour faire crédible.\n\n")
_VISUEL_SPEC = (
    "Ce travail se juge à l'œil : vise la qualité d'un site réellement soigné, pas le minimum — contenu "
    "précis tiré des données du projet (segment « Travaux comparables » et workspace), structure pédagogique, "
    "usage des images fournies (segment « Images du workspace »). Mets dans les critères d'acceptation au moins "
    "un critère de rendu observable (hiérarchie, lisibilité, responsive 390 px), pas seulement des comptages. "
    "Tout chiffre ou fait affiché sur le projet décrit (nombre d'agents, de modèles, de tests, performances) doit se lire dans les fichiers du workspace ou les données fournies : sinon il est omis, jamais arrondi ou inventé pour faire crédible.\n\n")
_VISUEL_REVUE = (
    "Le rendu réel est fourni (segment « Rendu ») : la page a été ouverte dans Chromium, photographiée et décrite. "
    "Juge-le sur : hiérarchie visuelle, typographie, espacement, cohérence de la palette, usage des images "
    "fournies, mise en page (rien de coupé ni de chevauché), responsive mobile 390 px. CHANGES seulement pour "
    "un défaut visible que la description cite (nomme la vue concernée) ou qu'une « mesure du navigateur » établit — ces mesures sont "
    "exactes (contraste WCAG, débordement, images cassées, alt, h1, cibles tactiles) : un écart mesuré est un finding, pas une opinion ; « générique » sans défaut précis n'est "
    "pas un finding. Si le segment « Rendu » manque ou dit que la capture a échoué, dis-le dans Notes et ne juge pas "
    "ce que tu n'as pas vu. "
    "Un chiffre ou un fait affiché sur le projet que le workspace ne confirme pas est un finding (inventé).\n\n")


#: Rejeu fact_5fc1b42e3c38 (2026-10-22) : le diff portait déjà index.html et styles.css en entier
#: (39 708 caractères), et UI_REVIEW les a relus par `read_file` (40 453 de plus) — la moitié de la
#: fenêtre payée deux fois, avant que la session ne déborde sans verdict.
_DIFF_DEJA_LU = (
    "Le segment « Diff » contient chaque fichier texte créé ou modifié, ligne à ligne : c'est ta lecture du "
    "changement. Ne relis pas avec read_file un fichier qui y figure en entier ; ouvre seulement ce qui n'y "
    "est pas (fichiers marqués « non détaillés », contexte autour d'un passage).\n\n")


#: m9 du 2026-11-07, workspace vide : le spécifieur a cherché 501 s avant d'écrire (deux `search_files`, trois `tool_search`
#: vers les outils différés que sa consigne lui recommandait, un `write_file` refusé), pour 60 s de rédaction.
PROJET_NEUF = (
    "Projet neuf : le workspace est vide, Hermes OS l'a constaté sur le disque. C'est normal, jamais une raison de rendre "
    "`STATUS: BLOCKED` : tu décris ce qui va être créé. Il n'y a rien à lire ni à chercher : "
    "n'appelle aucun outil et rends ton livrable tout de suite, en entier, dans ta réponse.\n\n")
#: Même session : deux réflexions arrêtées au plafond contenaient déjà la spécification, critères compris, réécrite ensuite.
REFLEXION_BORNEE = (
    "Ta réflexion est bornée : sers-t'en pour décider, pas pour rédiger. Ce que tu y écris est perdu ; le livrable "
    "s'écrit une seule fois, dans ta réponse.\n\n")


#: Dit d'emblée à un rôle qui n'écrit pas (décision Q19). 86 sessions de rôles en lecture seule ont tenté d'écrire
#: (SPEC_WRITER 11, CODE_REVIEW 10, TEST_DESIGNER 7…) : chaque refus du crochet coûtait un tour de modèle.
LECTURE_SEULE = ("Ton rôle est en lecture seule : `write_file`, `patch` et toute commande qui crée ou modifie un fichier "
                 "seront refusés. Lis ce qu'il te faut, puis rends ton livrable directement dans ta réponse, en texte.\n\n")


def consigne(role: str, visuel: bool = False, neuf: bool = False) -> str:
    from backend.factory.roles import registre as _registre

    r = _registre().roles.get(role)
    lecture = LECTURE_SEULE if r is not None and not r.ecrit else ""
    return lecture + _consigne(role, visuel, neuf)


def _consigne(role: str, visuel: bool = False, neuf: bool = False) -> str:
    from backend.factory import conduite
    from backend.factory.roles import ROLES_DE_CADRAGE

    borne = REFLEXION_BORNEE if conduite.classe_du_role(role) in (conduite.CADRAGE, conduite.JUGEMENT) else ""
    if neuf and role in ROLES_DE_CADRAGE:
        cadre = _VISUEL_SPEC if visuel and role == "SPEC_WRITER" else ""
        if role == "MISSION_PLANNING":
            from backend.factory import socles_projet

            cadre += socles_projet.catalogue()
        return SANS_INTERLOCUTEUR + PROJET_NEUF + borne + cadre + CONSIGNES[role]
    extra = ""
    if visuel:
        extra = (_VISUEL_ECRIT if role in ("FACTORY_BUILDER", "TARGETED_REPAIR")
                 else _VISUEL_SPEC if role == "SPEC_WRITER"
                 else _VISUEL_REVUE if role == "UI_REVIEW" else "")
    skills = _skills_utiles(role)
    if extra is _VISUEL_ECRIT and not _presente("ui-ux-pro-max"):  # `claude-design` est déjà dans la consigne (`skills_imposes`)
        extra = extra.replace(" Avant d'écrire une ligne, charge `claude-design` et `ui-ux-pro-max` (skill_view) : ici elles sont obligatoires.", "")
    elif extra is _VISUEL_ECRIT:
        skills = skills.replace("(aucune n'est obligatoire)", "(les deux premières citées plus bas sont obligatoires ici)")
    from backend.factory.roles import registre

    r = registre().roles.get(role)
    diff = _DIFF_DEJA_LU if r is not None and r.revue and "diff" in (*r.segments_obligatoires,
                                                                       *r.segments_facultatifs) else ""
    return SANS_INTERLOCUTEUR + skills + _outils_utiles(role) + borne + extra + diff + CONSIGNES[role]


class SortieIllisible(ValueError):
    pass


def extraire_json(texte: str, cle: str) -> Any:
    """Le premier objet JSON qui porte `cle`. Non glouton : chaque candidat
    est décodé à partir de sa propre accolade (`raw_decode`)."""
    candidats = re.findall(r"```(?:json)?\s*(.*?)```", texte or "", re.S)
    candidats.append(texte or "")
    dec = json.JSONDecoder()
    for bloc in candidats:
        for m in re.finditer(r"\{", bloc):
            try:
                obj, _ = dec.raw_decode(bloc, m.start())
            except ValueError:
                continue
            if isinstance(obj, dict) and cle in obj:
                return obj[cle]
    raise SortieIllisible(f"aucun objet JSON portant « {cle} »")


def lire_socle(texte: str) -> str:
    """Le socle de projet que le planificateur a nommé (`socles_projet.SOCLES`), vide s'il n'en nomme aucun de connu."""
    from backend.factory import socles_projet

    try:
        valeur = extraire_json(texte, "socle")
    except SortieIllisible:
        return ""
    return valeur if isinstance(valeur, str) and valeur in socles_projet.SOCLES else ""


def lire_plan(texte: str) -> list[dict[str, Any]]:
    taches = extraire_json(texte, "taches")
    if not isinstance(taches, list) or not taches:
        raise SortieIllisible("plan vide")
    ids, propres = set(), []
    for i, t in enumerate(taches, 1):
        if not isinstance(t, dict) or not str(t.get("titre") or t.get("objectif") or "").strip():
            raise SortieIllisible(f"tâche {i} sans titre ni objectif")
        tid = str(t.get("id") or f"t{i}")
        if tid in ids:
            raise SortieIllisible(f"id de tâche en double : {tid}")
        ids.add(tid)
        propres.append({"id": tid, "titre": str(t.get("titre") or t.get("objectif"))[:200],
                        "objectif": str(t.get("objectif") or t.get("titre")),
                        "depend_de": [str(d) for d in (t.get("depend_de") or [])],
                        "livrables": _livrables(t.get("livrables") or []),
                        "validation": str(t.get("validation") or "")})
    for t in propres:
        inconnues = [d for d in t["depend_de"] if d not in ids]
        if inconnues:
            raise SortieIllisible(f"{t['id']} dépend de tâches inconnues : {', '.join(inconnues)}")
    _sans_cycle(propres)
    return propres


def _sans_cycle(taches: list[dict[str, Any]]) -> None:
    graphe = {t["id"]: set(t["depend_de"]) for t in taches}
    fait: set[str] = set()
    while graphe:
        prets = [k for k, v in graphe.items() if v <= fait]
        if not prets:
            raise SortieIllisible("le plan contient un cycle de dépendances")
        for k in prets:
            fait.add(k)
            graphe.pop(k)


#: Factory v2 : un incrément livre au plus six fichiers. Carnet (essai 4) : « Initialisation » portait 19 livrables,
#: le projet entier dans une seule tâche — un défaut n'apparaissait qu'au bout, et toute réparation repartait du tout.
MAX_LIVRABLES_PAR_TACHE = 6
#: Ce qu'un incrément construit réellement (`Orchestrateur._etape_spec`) : au plus deux fichiers par session d'agent.
TAILLE_INCREMENT = int(__import__("os").environ.get("HERMES_FACTORY_TAILLE_INCREMENT", "2"))
#: En dessous, la règle de la moitié n'a pas de sens (deux tâches de trois fichiers seraient refusées).
SEUIL_MOITIE = 8


def defaut_de_plan(plan: list[dict[str, Any]]) -> str:
    """Ce qui fait refuser un plan par Hermes OS ; vide s'il est acceptable. Mesuré sur les livrables déclarés."""
    # En fichiers distincts : quatre fonctions d'une API touchent les mêmes fichiers, et cette somme les comptait quatre fois.
    total = len({l for t in plan for l in (t.get("livrables") or [])})
    for t in plan:
        n = len(t.get("livrables") or [])
        if n > MAX_LIVRABLES_PAR_TACHE:
            return f"la tâche {t['id']} porte {n} livrables (au plus {MAX_LIVRABLES_PAR_TACHE} par tâche)"
        if len(plan) > 1 and total >= SEUIL_MOITIE and n * 2 > total:
            return f"la tâche {t['id']} porte {n} des {total} livrables du plan (plus de la moitié)"
    return ""


def decouper_plan(plan: list[dict[str, Any]], taille: int | None = None) -> list[dict[str, Any]]:
    """Le plan, dont chaque tâche trop lourde est coupée en parties de livrables consécutifs, chaînées. La dernière
    partie garde l'identifiant d'origine : ce qui en dépendait attend donc la tâche entière. `taille` : le nombre de
    livrables par partie (défaut : la règle du plan refusé)."""
    # Jamais sous le plafond : couper une tâche à la moitié du plan sépare le code de ses tests. m7 du 2026-11-06 : 4 fonctions
    # devenues 9 tâches (« 1/2 », « 2/2 »), et 1 h pour en finir 2.
    if taille is None:
        taille = MAX_LIVRABLES_PAR_TACHE
    sortie: list[dict[str, Any]] = []
    for t in plan:
        livrables = list(t.get("livrables") or [])
        if len(livrables) <= taille:
            sortie.append(t)
            continue
        parts = [livrables[i:i + taille] for i in range(0, len(livrables), taille)]
        precedent = None
        for k, part in enumerate(parts, 1):
            pid = t["id"] if k == len(parts) else f"{t['id']}-{k}"
            sortie.append({**t, "id": pid, "titre": f"{t['titre']} ({k}/{len(parts)})"[:200],
                           "objectif": f"{t['objectif']}\n\nPartie {k}/{len(parts)} de cette tâche : écris seulement "
                                       "ces livrables-ci ; les autres parties suivent.",
                           "depend_de": list(t.get("depend_de") or []) if precedent is None else [precedent],
                           "livrables": part})
            precedent = pid
    return sortie


def _relatif(chemin: str) -> str:
    """Un livrable se déclare relatif à la racine du projet. Les modèles
    recopient `/workspace/…` (le point de montage vu de leur conteneur) ; le
    manifeste, qui compare au disque de l'hôte, les disait alors manquants
    (travail Factory réel, 2026-10-21)."""
    c = chemin.strip()
    for prefixe in ("/workspace/", "./"):
        while c.startswith(prefixe):
            c = c[len(prefixe):]
    return c


#: Dossiers que ni l'instantané ni le manifeste ne regardent (`backend/mission/verification.py::_IGNORED_DIRS`) : un
#: livrable qui y vit ne peut pas être « tenu », il est toujours dit manquant.
_DOSSIERS_NON_LIVRES = frozenset({".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache", ".mypy_cache",
                                  ".ruff_cache", ".next", "dist", "build", ".idea", ".vscode", ".hermes"})


def _livrables(bruts: list[Any]) -> list[str]:
    """Les chemins que le manifeste peut réellement confronter au disque.

    Carnet (fact_45f0e4fc68b7, 2026-10-30) : chaque tâche partait en réparation, ~11 à 16 min de GPU pour rien, parce que
    le plan déclarait `backend/.venv` (l'environnement vit à la racine, et le manifeste ne regarde pas `.venv`) et
    `backend/app/main.py (ajout routes auth)` (une glose collée au chemin). Le manifeste les disait manquants, donc
    la vérification « contredite », sans que rien ne puisse être réparé. Ici : la glose entre parenthèses est retirée,
    et ce qui vit dans un dossier jamais mesuré est écarté."""
    propres: list[str] = []
    for brut in bruts:
        c = re.sub(r"\s+\([^)]*\)\s*$", "", _relatif(str(brut))).strip()
        if not c or any(partie in _DOSSIERS_NON_LIVRES for partie in Path(c).parts) or c in propres:
            continue
        propres.append(c)
    return propres


def lire_validations(texte: str) -> list[dict[str, str]]:
    vals = extraire_json(texte, "validations")
    if not isinstance(vals, list):
        raise SortieIllisible("validations : une liste est attendue")
    return [{"critere": str(v.get("critere", "")), "commande": str(v.get("commande", "")),
             "attendu": str(v.get("attendu", ""))} for v in vals if isinstance(v, dict)]


def _norme_titre(texte: str) -> str:
    """Titre comparable : minuscules, apostrophes typographiques ramenées à
    l'ASCII. Les modèles écrivent « d’acceptation » (U+2019) aussi souvent
    que « d'acceptation »."""
    return (texte.lower().replace("\u2019", "'").replace("\u2018", "'")
            .replace("\u02bc", "'").replace("\u00b4", "'").strip())


def section(texte: str, *titres: str) -> str:
    """Le corps d'une section Markdown `## <titre>` (insensible à la casse et
    au type d'apostrophe).

    Incident 2026-10-21 (travail Factory réel, depuis le Cockpit) : une
    spécification parfaite, avec « ## Critères d’acceptation » et quatre
    critères, a bloqué le travail en `sortie_illisible` — le lecteur ne
    connaissait que l'apostrophe ASCII. Un faux échec de l'instrument."""
    lignes, dans, sortie = (texte or "").splitlines(), False, []
    cibles = [_norme_titre(t) for t in titres]
    for l in lignes:
        if l.lstrip().startswith("#"):
            nom = _norme_titre(l.lstrip("# "))
            dans = any(nom.startswith(c) for c in cibles)
            continue
        if dans:
            sortie.append(l)
    return "\n".join(sortie).strip()


_PUCE = re.compile(r"^(\s*)(?:[-*]|\d+[.)])\s+(?:\[[ x]\]\s*)?(.*)$")


_ENTETES_DE_TABLEAU = {"critère", "critere", "comportement observable", "comportement", "critères", "criteres",
                       "acceptance criterion", "criterion", "exigence", "attendu"}


def _criteres_de_premier_niveau(section_criteres: str) -> list[str]:
    """Un critère = une puce de premier niveau. Une sous-puce (« Vérifié par : »)
    se rattache à son parent, un bloc de code n'en contient aucun.

    Premier travail Factory réel (2026-10-21) : « - **Module fonctionnel** …
    ⏎   - Vérifié par : ⏎ ```bash … » donnait trois critères au lieu de deux,
    ce qui écartait le parcours court (seuil 2) et lançait MISSION_PLANNING
    pour rien. Une mesure fausse sur la complexité, pas un avis de modèle."""
    puces: list[tuple[int, str]] = []
    dans_code = False
    lignes = section_criteres.splitlines()
    for ligne in lignes:
        if ligne.strip().startswith("```"):
            dans_code = not dans_code
            continue
        if not dans_code and ligne.lstrip().startswith("|"):
            # Un tableau « | Comportement observable | Vérifié par | » : une ligne = un critère. Carnet, 2026-10-28 :
            # une spécification complète (six critères observables, chacun avec sa commande) refusée deux fois, le
            # travail bloqué en `sortie_illisible` — le lecteur ne connaissait que les puces. Faux échec de l'instrument.
            cellules = [c.strip() for c in ligne.strip().strip("|").split("|")]
            if cellules and cellules[0] and not set("".join(cellules)) <= set("-: "):
                if cellules[0].lower() not in _ENTETES_DE_TABLEAU:
                    puces.append((0, cellules[0] + (f" — vérifié par : {cellules[1]}" if len(cellules) > 1 and cellules[1] else "")))
            continue
        m = None if dans_code else _PUCE.match(ligne)
        if m and m.group(2).strip():
            puces.append((len(m.group(1).expandtabs(4)), m.group(2).strip()))
    if not puces:
        return []
    niveau = min(n for n, _ in puces)
    criteres: list[str] = []
    for n, texte in puces:
        if n == niveau or not criteres:
            criteres.append(texte)
        else:
            criteres[-1] += " — " + texte
    return criteres


def _sans_preambule(texte: str) -> str:
    """Le document Markdown, sans ce que le modèle a écrit avant son premier titre.

    Rejeu réel du 2026-10-22 : avec `gpt-oss-20b` pour le spécifieur, la spécification persistée
    commençait par son raisonnement (« We need to produce a spec markdown… ») avant le vrai
    document. Elle a été transmise telle quelle à tous les rôles ; la revue UX, la lisant comme
    sa propre consigne, a rédigé une spécification au lieu d'un verdict, deux fois de suite, et
    le travail s'est bloqué en `verdict_invalide`. La consigne demande « uniquement ce document
    Markdown » : ce qui précède le premier `# ` n'en fait pas partie. Sans titre, le texte reste tel quel."""
    corps = (texte or "").strip()
    m = re.search(r"(?m)^# \S", corps)
    return corps[m.start():] if m and m.start() > 0 else corps


def lire_specification(texte: str) -> tuple[str, list[str]]:
    """La spécification et ses critères. Sans critère vérifiable, elle est refusée."""
    corps = _sans_preambule(texte)
    crit = section(corps, "critères d'acceptation", "criteres d'acceptation", "acceptance criteria")
    criteres = _criteres_de_premier_niveau(crit)
    if not criteres:
        raise SortieIllisible("la spécification ne contient aucun critère d'acceptation")
    return corps, criteres


def vide_pris_pour_un_blocage(texte: str, raison: str) -> bool:
    """« BLOCKED » dit d'un projet neuf parce que son dossier est vide, suivi pourtant de la spécification entière. Un vrai blocage ne rédige
    rien, la consigne le dit. Premier travail d'un Atelier neuf, 2026-12-28 : une page de spécification juste, jetée pour sa première ligne."""
    if not re.search(r"\bvide\b|\bneuf\b|aucun fichier|n'existe pas encore|\bempty\b", raison, re.I):
        return False
    try:
        return bool(lire_specification(texte)[1])
    except SortieIllisible:
        return False


def lire_rapport_construction(texte: str) -> tuple[str, str]:
    """`(statut, raison)` où statut ∈ READY | BLOCKED | ABSENT."""
    premiere = next((l.strip() for l in (texte or "").splitlines() if l.strip()), "")
    m = re.match(r"^STATUS:\s*(READY|BLOCKED)\b(.*)$", premiere)
    if not m:
        return "ABSENT", "le rapport ne commence pas par « STATUS: READY|BLOCKED »"
    return m.group(1), (m.group(2) or "").strip(" —-:") or section(texte, "résumé", "resume")[:500]
