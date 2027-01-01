"""Le registre des 13 rôles opérationnels — chargé et **validé**, jamais deviné.

Un rôle requis qui n'a pas de mapping valide (phase de relais, type de tâche,
rôle de routage, profil de contexte, rôle de qualification) ne s'exécute pas
avec des valeurs par défaut : le chargement lève. C'est le défaut que
`context_policy.profile_for_role` a encore pour les rôles qu'il ne connaît pas
(repli silencieux sur `interactive`, 8192) — ici, il n'existe pas.

Les vocabulaires restent séparés : le rôle dit la responsabilité ; le
routeur existant choisit le modèle.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from backend.factory.etats import Etat

RACINE = Path(__file__).resolve().parents[2]
FICHIER = RACINE / "config" / "factory_roles.yaml"
FICHIER_MODELES = RACINE / "config" / "models.yaml"
FICHIER_QUALIF = RACINE / "backend" / "benchmark_suite" / "qualif" / "roles.yaml"

ROLES_ATTENDUS = (
    "MISSION_PLANNING", "SPEC_WRITER", "FACTORY_BUILDER", "TEST_DESIGNER", "CODE_REVIEW",
    "SECURITY_REVIEW", "UI_REVIEW", "FAILURE_DIAGNOSIS", "TARGETED_REPAIR",
    "EVIDENCE_AUDIT",
    # Les sous-agents de Jarvis mobile (`config/jarvis.yaml`), hors du parcours d'un travail.
    "JARVIS_CHERCHEUR", "JARVIS_ANALYSTE", "JARVIS_VERIFICATEUR", "JARVIS_SYNTHETISEUR", "JARVIS_ASSISTANT",
)
PERMISSIONS = ("lecture", "ecriture_workspace")
DECLENCHEMENTS = ("chaque_travail", "selon_complexite", "chaque_construction",
                  "chaque_revue_logicielle", "si_interface", "si_parcours", "si_transversal",
                  "si_ressources", "sur_echec", "apres_diagnostic", "avant_decision", "jarvis")
SEGMENTS = ("objectif", "demande", "workspace", "specification", "criteres", "plan", "carte_projet",
            "validations", "changements", "findings", "revue_precedente", "echec",
            "diagnostic", "verdicts", "conventions_projet", "contraintes", "diff",
            "connaissances", "images", "rendu", "acceptation", "skills")
SORTIES = ("plan_json", "specification_markdown", "validations_json", "tests_acceptation", "rapport_construction",
           "verdict", "diagnostic")


#: Ce qu'aucun rôle de la Factory n'a à faire : personne ne répondra à une
#: question, et déléguer à un sous-agent sort le travail du rôle (sa session, sa
#: permission, son modèle, son contrat de sortie).
OUTILS_REFUSES_A_TOUS = ("clarify", "delegate_task", "send_message",
                         # Les skills partent dans les prompts (`consignes.skills_imposes`) : un rôle qui lit une page non
                         # fiable ne doit pas pouvoir réécrire ce que les rôles suivants liront comme une consigne.
                         "skill_manage",
                         # Le coffre d'identifiants du navigateur de l'agent : aucun travail de la Factory
                         # ne se connecte à un compte en ligne, et un rôle qui lit une page non fiable
                         # pourrait se faire dicter d'en vider le contenu (revue du 2026-10-22).
                         "browser_vault_enter_code", "browser_vault_fill", "browser_vault_list",
                         "browser_vault_save_login", "browser_vault_unlock",
                         # 2026-12-24 : piloter Hermes OS appartient au chat. Un ouvrier qui créerait, annulerait ou
                         # fusionnerait des travaux jugerait son propre atelier.
                         "mcp__hermes_ollama__cockpit_actions", "mcp__hermes_ollama__cockpit_do")
#: Ce qu'une revue n'a pas à consulter : elle juge le workspace, pas Internet. Rejeu fact_5fc1b42e3c38
#: (2026-10-22) : UI_REVIEW a lancé `web_search: site:github.com Panniantong Agent-Reach`, 18 235 caractères
#: de contenu non fiable et hors sujet dans une fenêtre qui a ensuite débordé sans verdict.
OUTILS_WEB = ("web_search", "web_extract")
#: Les suites d'outils que l'agent n'envoie plus au modèle pour un rôle de la Factory : leurs schémas pèsent
#: dans chaque requête alors que le garde-fou les refuse déjà à l'appel (mesuré le 2026-10-22 sur le profil
#: gouverné : delegation 4 671 car., browser — le coffre d'identifiants — 4 419, memory 3 529, tts 1 868,
#: clarify 1 705, soit ~16 000 caractères, ~5 000 jetons, payés à chaque appel d'une fenêtre de 64k).
#: Ils partagent une session (`orchestrateur.CADRAGE`), donc forcément les mêmes suites d'outils.
ROLES_DE_CADRAGE = ("SPEC_WRITER", "MISSION_PLANNING", "TEST_DESIGNER")
TOOLSETS_INUTILES = ("delegation", "browser", "memory", "tts", "clarify")
#: Ce qu'aucun rôle d'un travail n'emploie (les sous-agents de Jarvis, si) : les connecteurs de comptes en ligne
#: (`manage_connections`, 4 726 caractères de schéma payés à chaque appel, mesuré le 2026-11-12 sur le profil
#: gouverné), les tableaux et agendas de l'agent, son bureau, la génération d'images et de vidéos.
TOOLSETS_HORS_FACTORY = ("connections", "kanban", "cronjob", "computer_use", "desktop_ui", "project",
                         "image_gen", "video", "video_gen")
#: Ce qui ne sert qu'à lire l'existant. Le cadrage d'un projet neuf n'a rien à lire : sa consigne le lui disait
#: (`consignes.PROJET_NEUF`), il cherchait quand même (m9 du 2026-11-07 : 501 s de recherche pour 60 s de
#: rédaction). Sans ces suites, la requête ne porte plus que le pont des outils différés : 3 891 caractères de
#: schémas au lieu de 16 116, et l'index des skills (7 291) quitte les instructions système avec `skills`.
TOOLSETS_DE_LECTURE = ("file", "search", "web", "skills")
#: Ce que seul un rôle à modèle de vision peut appeler. Test du site, 2026-10-21 :
#: `vision_analyze` d'un rôle à modèle texte retombe sur l'auto-détection d'un
#: fournisseur de vision hors du local (« claude-sonnet-5-5[1m] » par le relais) ;
#: l'agent a lancé huit analyses d'images en parallèle puis s'est coupé. Un
#: second modèle de vision en carte n'est pas non plus permis (un seul modèle
#: GPU à la fois, sous bail) : le rôle à vision reçoit les images en natif.
OUTILS_DE_VISION = ("vision_analyze",)
#: Ce qu'un rôle en lecture seule ne peut pas faire : écrire. Les outils
#: fichiers de l'agent, et leurs équivalents MCP de Hermes OS — sans eux, un
#: refus de `write_file` se contournerait par `files_apply`.
OUTILS_D_ECRITURE = (
    "write_file", "patch", "edit_file", "create_file", "str_replace", "apply_patch", "skill_manage",
    "mcp__hermes_ollama__files_apply", "mcp__hermes_ollama__files_append",
    "mcp__hermes_ollama__files_copy", "mcp__hermes_ollama__files_move",
    "mcp__hermes_ollama__files_mkdir", "mcp__hermes_ollama__write_document",
    "mcp__hermes_ollama__git_commit", "mcp__hermes_ollama__git_revert",
    "mcp__hermes_ollama__git_create_branch",
)


class RegistreInvalide(ValueError):
    pass


@dataclass(frozen=True)
class Role:
    id: str
    responsabilite: str
    declenchement: str
    etat: Etat
    phase_relais: str
    type_tache: str
    role_routage: str
    role_qualification: str
    profil_contexte: str
    permissions: str
    segments_obligatoires: tuple[str, ...]
    segments_facultatifs: tuple[str, ...]
    sortie: str
    criteres_reussite: tuple[str, ...]
    preuves_requises: tuple[str, ...]
    revue: bool = False
    #: Skills de la bibliothèque de l'agent que ce rôle gagne à consulter. Une
    #: suggestion dite dans la consigne, pas un choix d'outil : Hermes Agent
    #: reste seul à décider de les charger.
    skills: tuple[str, ...] = ()
    #: Outils de Hermes OS (serveur MCP `hermes_ollama`) qui servent ce rôle. Même statut que
    #: `skills` : dits dans la consigne, jamais imposés. Mesuré le 2026-10-22 sur 114 sessions de
    #: la Factory : terminal, lecture et écriture de fichiers font 95 % des appels, les outils
    #: MCP (mémoire du projet, lancement des tests, empreinte des dépendances) quasi aucun —
    #: ils sont différés derrière `tool_search`, et l'agent ne sait pas qu'ils existent.
    outils: tuple[str, ...] = ()

    @property
    def ecrit(self) -> bool:
        return self.permissions == "ecriture_workspace"

    @property
    def outils_refuses(self) -> tuple[str, ...]:
        """Les outils que la Factory refuse à ce rôle, quelle que soit la demande
        de l'opérateur : ce qui fait respecter son rôle ne se dit pas dans le
        prompt de lancement, il s'impose au moment de l'appel."""
        return (OUTILS_REFUSES_A_TOUS + (() if self.ecrit else OUTILS_D_ECRITURE)
                + (() if self.role_routage == "vision" else OUTILS_DE_VISION)
                + (OUTILS_WEB if self.revue else ()))

    @property
    def toolsets_desactives(self) -> tuple[str, ...]:
        """Les suites d'outils absentes de la requête de ce rôle (`lanceur_agent.profil_pour_role`)."""
        return self.toolsets_pour()

    def toolsets_pour(self, *, projet_neuf: bool = False) -> tuple[str, ...]:
        """`toolsets_desactives`, et pour le cadrage d'un projet neuf (constaté sur le disque), aussi la lecture."""
        jarvis = self.declenchement == "jarvis"
        # Les skills d'abord : un 1,7B suit cette consigne à la lettre et boucle sur `skill_view`
        # sans jamais agir (10 appels, 0 écriture, 2026-11-04). Le terminal et l'exécution de code : un outil
        # absent de la requête ne dépend d'aucun crochet, alors que `politique_du_role` est `fail_closed: false`.
        # Ce qui reste d'écriture (`write_file`, `patch`) passe par `garde_workspace`, lui fail-closed (D9).
        retires = (TOOLSETS_INUTILES + (() if jarvis else TOOLSETS_HORS_FACTORY) + (("web",) if self.revue else ())
                   + (("skills", "terminal", "code_execution") if jarvis else ())
                   # Le cadrage décrit, il n'expérimente pas. m6 du 2026-11-06 : même consigné à « une dizaine d'appels », SPEC_WRITER a
                   # passé 16 min dans une copie du dépôt à déboguer pytest. Un outil absent ne se discute pas, une consigne si.
                   + (("terminal", "code_execution") if self.id in ROLES_DE_CADRAGE else ())
                   + (TOOLSETS_DE_LECTURE if projet_neuf and self.id in ROLES_DE_CADRAGE else ())
                   + (() if self.role_routage == "vision" else ("vision",)))
        return tuple(dict.fromkeys(retires))

    def en_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "responsabilite": self.responsabilite,
            "declenchement": self.declenchement, "etat": self.etat.value,
            "phase_relais": self.phase_relais, "type_tache": self.type_tache,
            "role_routage": self.role_routage, "role_qualification": self.role_qualification,
            "profil_contexte": self.profil_contexte, "permissions": self.permissions,
            "segments_obligatoires": list(self.segments_obligatoires),
            "segments_facultatifs": list(self.segments_facultatifs),
            "sortie": self.sortie, "criteres_reussite": list(self.criteres_reussite),
            "preuves_requises": list(self.preuves_requises), "revue": self.revue,
            "skills": list(self.skills),
            "outils": list(self.outils),
        }


@dataclass(frozen=True)
class Registre:
    roles: dict[str, Role]
    max_reprises: int = 2
    #: Spécification à ce nombre de critères ou moins : pas de planification
    #: séparée (un seul nœud de construction). 0 désactive le parcours court.
    parcours_court_max_criteres: int = 2
    #: Relire le code pendant la construction (CODE_REVIEW seule, tous les `revue_par_lot_taille` tâches réussies)
    #: au lieu d'attendre la fin du plan. Coûte du GPU : désactivé par défaut.
    revue_par_lot: bool = False
    revue_par_lot_taille: int = 2
    #: `cle → rôle → skills` : ce qui part en entier dans le prompt (`consignes.skills_imposes`).
    skills_imposes: dict[str, dict[str, tuple[str, ...]]] = field(default_factory=dict)
    erreurs: tuple[str, ...] = field(default=())

    def role(self, rid: str) -> Role:
        try:
            return self.roles[rid]
        except KeyError:
            raise RegistreInvalide(f"rôle opérationnel inconnu : {rid}") from None

    def revues(self) -> list[Role]:
        return [r for r in self.roles.values() if r.revue and r.id != "EVIDENCE_AUDIT"]


def _vocabulaires() -> dict[str, set[str]]:
    from backend.mission.relais import Phase
    from backend.runtime.context_policy import PROFILES

    modeles = yaml.safe_load(FICHIER_MODELES.read_text(encoding="utf-8")) or {}
    qualif = yaml.safe_load(FICHIER_QUALIF.read_text(encoding="utf-8")) or {}
    return {
        "phase_relais": {p.value for p in Phase},
        "type_tache": set((modeles.get("routing") or {}).keys()),
        "role_routage": set((modeles.get("roles") or {}).keys()),
        "role_qualification": {r["id"] for r in qualif.get("roles", [])},
        "profil_contexte": set(PROFILES),
    }


def charger(fichier: Path = FICHIER, *, vocabulaires: dict[str, set[str]] | None = None) -> Registre:
    """Charger et valider. Lève `RegistreInvalide` avec **toutes** les erreurs."""
    brut = yaml.safe_load(fichier.read_text(encoding="utf-8")) or {}
    voc = vocabulaires if vocabulaires is not None else _vocabulaires()
    erreurs: list[str] = []
    roles: dict[str, Role] = {}
    for i, r in enumerate(brut.get("roles") or []):
        rid = str(r.get("id", f"#{i}"))
        def err(m: str) -> None:
            erreurs.append(f"{rid} : {m}")
        if rid in roles:
            err("identifiant en double")
        for cle in ("responsabilite", "declenchement", "etat", "phase_relais", "type_tache",
                    "role_routage", "role_qualification", "profil_contexte", "permissions", "sortie"):
            if not r.get(cle):
                err(f"champ manquant : {cle}")
        for cle, valeurs in voc.items():
            if r.get(cle) and r[cle] not in valeurs:
                err(f"{cle} « {r[cle]} » inconnu")
        try:
            etat = Etat(r.get("etat"))
        except ValueError:
            err(f"état « {r.get('etat')} » inconnu")
            etat = Etat.RECEIVED
        if r.get("permissions") not in PERMISSIONS:
            err(f"permissions « {r.get('permissions')} » inconnues")
        if r.get("declenchement") not in DECLENCHEMENTS:
            err(f"déclenchement « {r.get('declenchement')} » inconnu")
        if r.get("sortie") not in SORTIES:
            err(f"sortie « {r.get('sortie')} » inconnue")
        seg = r.get("segments") or {}
        oblig, facult = tuple(seg.get("obligatoires") or ()), tuple(seg.get("facultatifs") or ())
        if not oblig:
            err("aucun segment obligatoire")
        for s in (*oblig, *facult):
            if s not in SEGMENTS:
                err(f"segment « {s} » inconnu")
        revue = bool(r.get("revue", False))
        if revue and r.get("sortie") != "verdict":
            err("une revue rend un verdict")
        if revue and r.get("permissions") != "lecture":
            err("une revue ne modifie pas le code")
        skills = r.get("skills") or []
        if not isinstance(skills, list) or not all(isinstance(x, str) and x for x in skills):
            err("skills : liste de noms attendue")
            skills = []
        outils = r.get("outils") or []
        if not isinstance(outils, list) or not all(isinstance(x, str) and x for x in outils):
            err("outils : liste de noms attendue")
            outils = []
        if not r.get("criteres_reussite") or not r.get("preuves_requises"):
            err("critères de réussite et preuves requises obligatoires")
        roles[rid] = Role(
            id=rid, responsabilite=str(r.get("responsabilite", "")),
            declenchement=str(r.get("declenchement", "")), etat=etat,
            phase_relais=str(r.get("phase_relais", "")), type_tache=str(r.get("type_tache", "")),
            role_routage=str(r.get("role_routage", "")),
            role_qualification=str(r.get("role_qualification", "")),
            profil_contexte=str(r.get("profil_contexte", "")),
            permissions=str(r.get("permissions", "")),
            segments_obligatoires=oblig, segments_facultatifs=facult,
            sortie=str(r.get("sortie", "")),
            criteres_reussite=tuple(r.get("criteres_reussite") or ()),
            preuves_requises=tuple(r.get("preuves_requises") or ()), revue=revue,
            skills=tuple(skills), outils=tuple(outils))
    manquants = [x for x in ROLES_ATTENDUS if x not in roles]
    if manquants:
        erreurs.append("rôles manquants : " + ", ".join(manquants))
    inconnus = [x for x in roles if x not in ROLES_ATTENDUS]
    if inconnus:
        erreurs.append("rôles hors taxonomie : " + ", ".join(inconnus))
    max_reprises = brut.get("max_reprises", 2)
    if not isinstance(max_reprises, int) or isinstance(max_reprises, bool) or not 0 <= max_reprises <= 5:
        erreurs.append("max_reprises doit être un entier entre 0 et 5")
        max_reprises = 2
    court = brut.get("parcours_court_max_criteres", 2)
    if not isinstance(court, int) or isinstance(court, bool) or not 0 <= court <= 10:
        erreurs.append("parcours_court_max_criteres doit être un entier entre 0 et 10")
        court = 2
    par_lot = brut.get("revue_par_lot", False)
    if not isinstance(par_lot, bool):
        erreurs.append("revue_par_lot doit être un booléen")
        par_lot = False
    taille = brut.get("revue_par_lot_taille", 2)
    if not isinstance(taille, int) or isinstance(taille, bool) or not 1 <= taille <= 10:
        erreurs.append("revue_par_lot_taille doit être un entier entre 1 et 10")
        taille = 2
    imposes = {str(c): {str(r): tuple(n) for r, n in (t or {}).items()} for c, t in (brut.get("skills_imposes") or {}).items()}
    for table in imposes.values():
        if set(table) - set(roles):
            erreurs.append("skills_imposes : rôles inconnus " + ", ".join(sorted(set(table) - set(roles))))
    if erreurs:
        raise RegistreInvalide("registre des rôles invalide :\n  " + "\n  ".join(erreurs))
    return Registre(roles=roles, max_reprises=max_reprises, parcours_court_max_criteres=court,
                    revue_par_lot=par_lot, revue_par_lot_taille=taille, skills_imposes=imposes)


@lru_cache(maxsize=1)
def registre() -> Registre:
    return charger()
