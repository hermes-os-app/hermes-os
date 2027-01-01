"""Quality Gate : la décision finale, par contrôles déterministes.

Ce n'est pas un prompt « le travail paraît-il bon ? ». Le constructeur ne
valide pas son propre succès ; les relecteurs rendent des verdicts
indépendants ; `EVIDENCE_AUDIT` confronte le dossier — et c'est **ce module**
qui décide, à partir de faits persistés :

1. des changements existent **sur le disque** (vérification de mission) ;
2. les validations ont tourné et n'ont pas échoué (`qualite` ≠ contredite) ;
3. chaque revue requise du **dernier cycle** a rendu PASS ;
4. aucun finding bloquant ouvert ;
5. l'audit des preuves a rendu PASS ;
6. le travail est restaurable (point de restauration pris avant construction).

Puis l'**escalade** (règles ZazenCodes ∪ Aegis) : argent, accès, identité,
déploiement/CI, schéma de base, dépendance nouvelle, décision produit
ouverte. Une escalade n'est jamais une approbation : elle crée une demande
Aegis (`porte_execution`), et seul l'opérateur la tranche. Une sortie
« APPROVE » d'un modèle n'a ici aucun effet.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from fnmatch import fnmatch
from typing import Any

#: Changements qui exigent un humain, même tests et revues au vert.
ESCALADE: dict[str, tuple[str, ...]] = {
    # B4 (2026-11-14) : des noms précis, plus des fragments. `*auth*` prenait `author.py`, `*token*` un `tokenizer.py`,
    # `*session*` une `session_de_jeu.py` ; le contenu (`fichiers_acces`) attrape le code d'accès quel que soit son nom.
    "acces_identite": ("auth.*", "*/auth.*", "auth/*", "*/auth/*", "authentication*", "*/authentication*",
                       "login.*", "*/login.*", "oauth*", "*/oauth*", "*permission*", "*security*", "*securite*",
                       "*aegis*", "*jeton*", "token.*", "tokens.*", "*/token.*", "*/tokens.*", "*secret*",
                       "*credential*", "*password*", ".env", ".env.*", "*/.env", "*/.env.*", "*paiement*",
                       "*payment*", "*billing*", "*jwt*"),
    # Ni `*.sh` ni `scripts/*` : un script du projet n'est pas un déploiement (m9 et m10 attendaient un accord pour un
    # `run.sh` de démonstration). La CI, les unités et le déploiement restent nommés.
    "deploiement_ci": (".github/*", "*/.github/*", "*Dockerfile*", "*docker-compose*", "*.service",
                       "*systemd*", "*Makefile", "*.gitlab-ci.yml", "*Jenkinsfile", "*deploy*",
                       "*vercel.json", "*netlify.toml"),
    "schema_donnees": ("*/migrations/*", "*migration*", "*.sql", "*schema*", "*/memory/db.py",
                       "*alembic*"),
    "dependance": ("requirements*.txt", "*/requirements*.txt", "package.json", "*/package.json",
                   "pyproject.toml", "*/pyproject.toml", "*lock*", "Cargo.toml", "go.mod",
                   "Gemfile", "*/setup.py", "setup.py"),
}
_SANS_DECISION = re.compile(r"^\s*[-*]?\s*(aucune?|néant|neant|none|rien)\b", re.I)


@dataclass
class Condition:
    nom: str
    ok: bool
    detail: str

    def en_dict(self) -> dict[str, Any]:
        return {"nom": self.nom, "ok": self.ok, "detail": self.detail}


@dataclass
class Decision:
    #: COMPLETED | WAITING_APPROVAL | NEEDS_REPAIR | BLOCKED | FAILED
    issue: str
    conditions: list[Condition]
    escalade: list[str] = field(default_factory=list)
    raison: str = ""
    origine: str = "controles_deterministes"

    def en_dict(self) -> dict[str, Any]:
        return {"issue": self.issue, "raison": self.raison, "origine": self.origine,
                "escalade": self.escalade, "conditions": [c.en_dict() for c in self.conditions]}


def _touche(chemin: str, motifs: tuple[str, ...]) -> bool:
    # `removeprefix`, pas `lstrip("./")` : ce dernier mangeait le point de
    # `.github/` et laissait passer un changement de CI sans escalade.
    c = chemin.removeprefix("./").lstrip("/")
    return any(fnmatch(c, m) or fnmatch(c.lower(), m.lower()) or fnmatch("/" + c, "*/" + m)
               for m in motifs)


#: Du code d'accès, quel que soit le nom du fichier : hachage de mot de passe, jetons signés, OAuth, cookie de session,
#: utilisateur courant. Lu sur les fichiers modifiés hors tests (`fichiers_acces`).
_CODE_ACCES = re.compile(
    r"bcrypt|argon2|pbkdf2|passlib|hashpw|checkpw|check_password|jwt\.(encode|decode)|\bfrom\s+jose\b|oauth2?|"
    r"OAuth2PasswordBearer|get_current_user|set_cookie\(|login_required|requires_auth|authenticate\(|"
    r"verify_password|hash_password", re.I)
_TEST = re.compile(r"(^|/)(tests?/|test_[^/]*$|[^/]*_test\.[a-z]+$|[^/]*\.test\.[a-z]+$)", re.I)


def fichiers_acces(workspace: str, chemins: list[str]) -> list[str]:
    """Les fichiers modifiés (hors tests) dont le contenu gère l'accès ou l'identité. Illisible : ignoré, le nom décide."""
    from pathlib import Path

    trouves = []
    for c in chemins:
        if _TEST.search(c):
            continue
        try:
            if _CODE_ACCES.search((Path(workspace) / c).read_text(encoding="utf-8", errors="replace")):
                trouves.append(c)
        except (OSError, ValueError):
            continue
    return trouves


def raisons_escalade(chemins: list[str], specification: str, acces: list[str] | None = None) -> list[str]:
    raisons = []
    for cle, motifs in ESCALADE.items():
        touches = [c for c in chemins if _touche(c, motifs)]
        if cle == "acces_identite":
            touches = sorted(set(touches) | set(acces or ()))
        if touches:
            raisons.append(f"{cle} : " + ", ".join(sorted(touches)[:5]))
    decisions = decisions_produit_ouvertes(specification)
    if decisions:
        raisons.append("decision_produit : " + "; ".join(decisions[:3]))
    return raisons


def decisions_produit_ouvertes(specification: str) -> list[str]:
    """Les lignes de la section « Décisions à prendre » de la spécification —
    une hypothèse qui est en réalité un choix produit (règle ZazenCodes)."""
    dans, sortie = False, []
    for l in (specification or "").splitlines():
        t = l.strip()
        if t.startswith("#"):
            dans = "décision" in t.lower() or "decision" in t.lower()
            continue
        if dans and t and not _SANS_DECISION.match(t):
            sortie.append(t.lstrip("-* ").strip())
    return sortie


#: Ce que l'agent et ses outils sèment sans que ce soit un travail (même liste que `orchestrateur._BRUIT`) : jamais
#: un fichier à relire, ni de quoi déclencher une revue d'interface ou compter comme un changement.
_BRUIT = ("__pycache__/", ".pytest_cache/", ".mypy_cache/", ".ruff_cache/", ".hermes/", ".git/")


def chemins_modifies(verification: dict | None) -> list[str]:
    v = verification or {}
    tous = {*v.get("created", []), *v.get("modified", []), *v.get("deleted", [])}
    return sorted(c for c in tous
                  if not any(b in (c.replace("\\", "/") + ("/" if not c.endswith("/") else "")) for b in _BRUIT)
                  and not c.endswith(".pyc") and not c.rsplit("/", 1)[-1].startswith("hermes-verify-"))


#: L'audit a tourné sans rendre (délai, service). m5 du 2026-11-07 : site 28/28 au juge, revues PASS, audit coupé à 40 min, et le
#: travail fini partait en BLOCKED. Comme une revue sans verdict sur un travail prouvé : l'opérateur tranche, rien n'est perdu.
AUDIT_SANS_RENDU = "SANS_RENDU"


def decider(*, verification: dict | None, revues_requises: list[str],
            verdicts: dict[str, str], findings_ouverts: list[dict], audit: str,
            checkpoint: str, specification: str, prouve: bool = False,
            reserves_revues: list[str] | None = None, statique: dict | None = None,
            acces: list[str] | None = None, accordes: tuple[str, ...] = ()) -> Decision:
    """La décision du dernier cycle. Pure : pas d'effet de bord.

    `prouve` : des tests d'acceptation (ou la mesure du disque, pour du texte inerte) ont établi le résultat ; une vérification de
    mission « partielle » n'est alors plus un motif d'accord humain. Elle ne couvre jamais une vérification contredite.
    `accordes` : ce que l'opérateur a déjà accordé en validant le plan (`pilotage.ACCORDABLES`) ; l'accès n'en fait jamais partie.
    `reserves_revues` : les revues restées sans verdict sur un travail prouvé, dites à l'opérateur."""
    from backend.mission.verification import qualite_de

    chemins = chemins_modifies(verification)
    qualite = qualite_de(verification)
    if prouve and qualite in ("partielle", "non_mesuree"):
        qualite = "verifiee"
    c: list[Condition] = [
        Condition("changements_sur_disque", bool(chemins) and bool((verification or {}).get("measured", True)),
                  f"{len(chemins)} fichier(s) mesuré(s)" if chemins else "aucun changement mesuré"),
        Condition("validations", qualite in ("verifiee", "partielle"),
                  f"qualité de la vérification : {qualite}"),
    ]
    manquantes = [r for r in revues_requises if verdicts.get(r) not in ("PASS", "CHANGES")]
    c.append(Condition("revues_completes", not manquantes,
                       "toutes rendues" if not manquantes else "sans verdict lisible : " + ", ".join(manquantes)))
    changes = [r for r in revues_requises if verdicts.get(r) == "CHANGES"]
    c.append(Condition("revues_pass", not changes and not manquantes,
                       "toutes PASS" if not changes else "CHANGES : " + ", ".join(changes)))
    c.append(Condition("findings_resolus", not findings_ouverts,
                       f"{len(findings_ouverts)} finding(s) bloquant(s) ouvert(s)" if findings_ouverts else "aucun"))
    # B3 (2026-11-14) : ce qu'un outil prouve (nom indéfini, eval, SQL concaténé, syntaxe JS) renvoie en réparation même
    # quand les relecteurs ont dit PASS ou n'ont pas été appelés (un site n'a pas de revue de sécurité).
    from backend.factory.analyse_statique import bloquants

    outils = bloquants(statique)
    if not (statique or {}).get("ran"):
        detail = "non mesurée"
    elif not outils:
        detail = "aucun constat bloquant"
    else:
        detail = f"{len(outils)} constat(s) : " + "; ".join(f"{o['fichier']}:{o['ligne']} [{o['regle']}]" for o in outils[:5])
    c.append(Condition("analyse_statique", not outils, detail))
    c.append(Condition("audit_preuves", audit == "PASS", f"EVIDENCE_AUDIT : {audit or 'absent'}"))
    c.append(Condition("restaurable", bool(checkpoint),
                       f"point de restauration {checkpoint}" if checkpoint else "aucun point de restauration"))

    if qualite == "contredite":
        return Decision("NEEDS_REPAIR", c, raison="la vérification contredit le succès annoncé")
    if not chemins:
        return Decision("NEEDS_REPAIR", c, raison="aucun changement sur le disque")
    if manquantes:
        return Decision("BLOCKED", c, raison="verdict_invalide")
    if changes or findings_ouverts:
        return Decision("NEEDS_REPAIR", c, raison="revues CHANGES")
    if outils:
        return Decision("NEEDS_REPAIR", c, raison="analyse statique : " + "; ".join(
            f"{o['fichier']}:{o['ligne']} [{o['regle']}] {o['message']}" for o in outils[:10]))
    if audit == "CHANGES":
        return Decision("NEEDS_REPAIR", c, raison="l'audit des preuves demande des corrections")
    if audit not in ("PASS", AUDIT_SANS_RENDU):
        return Decision("BLOCKED", c, raison="verdict_invalide")
    escalade = raisons_escalade(chemins, specification, acces)
    if audit == AUDIT_SANS_RENDU:
        escalade.append("reserve : aucun audit des preuves (EVIDENCE_AUDIT) ; les revues sont PASS, aucune preuve par des tests")
    if not checkpoint:
        escalade.append("integration : aucun point de restauration — intégration non réversible")
    if qualite != "verifiee":
        escalade.append(f"validations : qualité « {qualite} », pas « verifiee »")
    for r in reserves_revues or ():
        escalade.append(f"reserve : {r} n'a pas rendu de verdict lisible, le travail est prouvé par ses tests")
    # Un choix produit sur un travail prouvé se défait d'une phrase et reste écrit dans le rapport. m2 du 2026-11-06 : 12/12 au juge
    # caché, et le travail attendait un accord sur les libellés de sa sortie texte. Accès, déploiement et schéma attendent toujours.
    # De même pour un manifeste que le travail vient de créer : déclarer ses dépendances est ce qu'on lui a demandé. En modifier un
    # existant reste une décision, le projet en dépendait déjà.
    crees = set((verification or {}).get("created") or [])
    manifeste_neuf = bool(crees) and all(c in crees for c in chemins if _touche(c, ESCALADE["dependance"]))
    # Décision Q20 de l'opérateur (2026-11-12) : seules les escalades d'accès et de sécurité l'attendent. Un site n'a pas de
    # tests d'acceptation : sa preuve est l'audit PASS sur une vérification « verifiee ». m11 du 2026-11-14 : 16/16 au juge
    # caché, toutes revues PASS, et le travail attendait un accord sur « monopage ou pages séparées ».
    audite = audit == "PASS" and qualite == "verifiee"
    notes = [e for e in escalade if (prouve and manifeste_neuf and e.startswith("dependance"))
             or ((prouve or audite) and e.startswith("decision_produit"))
             or e.split(" : ", 1)[0] in accordes]
    escalade = [e for e in escalade if e not in notes]
    if escalade:
        return Decision("WAITING_APPROVAL", c, escalade=escalade + notes,
                        raison="changement sensible : décision humaine requise")
    return Decision("COMPLETED", c, escalade=notes, raison="toutes les conditions sont remplies")


def sans_avis(*, verification: dict | None, muettes: list[str], checkpoint: str, statique: dict | None) -> Decision | None:
    """Une décision « à toi de trancher » quand une revue n'a rendu aucun avis lisible, ou `None` si rien n'est livrable : il faut des
    changements vérifiés sur le disque, un point de restauration et des outils qui ne signalent rien. Jamais un PASS."""
    from backend.factory.analyse_statique import bloquants
    from backend.mission.verification import qualite_de

    chemins = chemins_modifies(verification)
    if not chemins or not checkpoint or qualite_de(verification) != "verifiee" or bloquants(statique):
        return None
    return Decision("WAITING_APPROVAL", [
        Condition("changements_sur_disque", True, f"{len(chemins)} fichier(s) mesuré(s)"),
        Condition("validations", True, "vérification : verifiee"),
        Condition("revues", False, "sans avis lisible : " + ", ".join(muettes))],
        escalade=[f"reserve : {r} n'a rendu aucun avis lisible, malgré un second essai" for r in muettes],
        raison="construit et vérifié sur le disque, mais une relecture n'a pas rendu d'avis", origine="revue_sans_avis")


#: Les revues dont un CHANGES restant ne retient pas un travail dont le code est relu, sûr et vérifié sur le disque :
#: interface, parcours, performance. Un CHANGES de CODE_REVIEW, SECURITY_REVIEW ou ARCHITECTURE_INTEGRATION_REVIEW
#: reste bloquant. Premier site de la v2 (fact_c5a695a26a90) : une remarque d'interface cosmétique a laissé un site
#: présentable en « reprises épuisées », sans rien livrer à l'opérateur.
REVUES_A_RESERVES = ("UI_REVIEW",)


def reserves(*, verification: dict | None, verdicts: dict[str, str], findings: dict[str, list[str]],
             checkpoint: str) -> Decision | None:
    """Une décision « livrer avec réserves » quand les reprises sont épuisées, ou `None` si rien n'est livrable.

    Conditions, toutes sur des faits : des changements sur le disque, une vérification « verifiee », un point de
    restauration, CODE_REVIEW et SECURITY_REVIEW (quand elles étaient requises) à PASS, et aucun CHANGES hors
    `REVUES_A_RESERVES`. Ce n'est pas une approbation : l'issue est WAITING_APPROVAL, l'opérateur tranche avec la
    liste des réserves sous les yeux."""
    from backend.mission.verification import qualite_de

    chemins = chemins_modifies(verification)
    if not chemins or not checkpoint or qualite_de(verification) != "verifiee":
        return None
    changes = [r for r, v in verdicts.items() if v == "CHANGES"]
    if not changes or any(r not in REVUES_A_RESERVES for r in changes):
        return None
    if any(verdicts.get(r) not in (None, "PASS") for r in ("CODE_REVIEW", "SECURITY_REVIEW")):
        return None
    restantes = [f"{r} : {t}" for r in changes for t in findings.get(r, [])]
    return Decision("WAITING_APPROVAL", [
        Condition("changements_sur_disque", True, f"{len(chemins)} fichier(s) mesuré(s)"),
        Condition("validations", True, "vérification : verifiee"),
        Condition("code_et_securite", True, "PASS"),
        Condition("reserves", False, f"{len(restantes)} réserve(s) non bloquante(s) : " + ", ".join(changes))],
        escalade=["reserves : " + " | ".join(t[:200] for t in restantes[:4]) if restantes else "reserves : " + ", ".join(changes)],
        raison="livré avec réserves : reprises épuisées, seules des remarques non bloquantes restent",
        origine="reserves_non_bloquantes")
