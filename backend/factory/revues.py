"""Politique des revues : qui doit relire, et comment lire un verdict.

## Applicabilité

Décidée sur les **changements réels** (chemins modifiés), pas sur une
classification sémantique : le workflow connaît déjà sa phase, et la nature
d'un changement se lit dans le diff. Chaque rôle non applicable porte sa
raison — une absence de vérification n'est jamais affichée comme un PASS.

- `CODE_REVIEW` et `SECURITY_REVIEW` : tout travail logiciel qui modifie au
  moins un fichier (comme les quatre revues de ZazenCodes, qui tournent
  toujours ; une revue de sécurité sans objet rend PASS avec une note).
- `UI_REVIEW` : un fichier de rendu ou un parcours modifié (styles, composants, écrans, routes, textes).

## Verdict

Première ligne non vide = exactement `VERDICT: PASS` ou `VERDICT: CHANGES`
(contrat ZazenCodes). Tout autre chose est `INVALIDE` : ni un PASS par
défaut, ni un CHANGES inventé — le travail se bloque (`verdict_invalide`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Iterable

#: Motifs par revue conditionnelle (chemins relatifs au workspace).
MOTIFS: dict[str, tuple[str, ...]] = {
    # B1 (2026-11-14) : UX_REVIEW fondue ici, ses motifs avec. ARCHITECTURE_INTEGRATION_REVIEW passe dans CODE_REVIEW,
    # RESOURCE_PERFORMANCE_REVIEW est retirée : sur 28 bancs, ni l'une ni l'autre n'avait changé un verdict.
    "UI_REVIEW": ("*.css", "*.scss", "*.tsx", "*.jsx", "*.vue", "*.svelte", "*.html",
                  "*/components/*", "*/ui/*", "*tailwind*", "*/styles/*", "*/theme*",
                  "*/app/*", "*/pages/*", "*/routes/*", "*/features/*", "*/i18n/*", "*/locales/*"),
}
TOUJOURS = ("CODE_REVIEW", "SECURITY_REVIEW")
#: Un dossier `app` ou `routes` contient aussi du code serveur : le 2026-12-31, `app/routes/taches.py` a coûté 372 s de revue d'interface.
_SANS_ECRAN = (".py", ".go", ".rs", ".sql", ".sh")
#: Du texte qu'aucun interpréteur ne lit : la revue de sécurité n'a rien à y trouver. Mesuré (2026-10-28) : une mission
#: d'un seul `essai-fumee.txt` payait CODE_REVIEW 327 s, SECURITY_REVIEW 279 s et EVIDENCE_AUDIT 145 s — douze minutes
#: de revue pour un fichier de deux octets. La revue de code, elle, reste toujours requise.
TEXTE_INERTE = (".txt", ".md", ".rst")


@dataclass(frozen=True)
class Applicabilite:
    role: str
    requis: bool
    raison: str

    def en_dict(self) -> dict:
        return {"role": self.role, "requis": self.requis, "raison": self.raison}


#: Ce qui donne du travail à une revue de sécurité dans du code modifié. Lu sur le disque, sans modèle : un convertisseur de
#: journaux sans réseau ni secret n'a pas à payer 5 min d'un relecteur qui rendra « sans objet ». `.exec(` n'en est pas : c'est
#: `RegExp.exec` (m9 du 2026-11-07 : 14 min de revue pour un trieur de versions) ; `child_process` a son propre motif.
_SENSIBLE = re.compile(
    r"pass(word|wd)|mot.?de.?passe|secret|token|jeton|\bjwt\b|\bauth|\bsession|cookie|subprocess|os\.system|\beval\(|(?<!\.)\bexec\(|"
    r"pickle|yaml\.load|\.execute\(|innerHTML|dangerouslySetInnerHTML|\bupload|multipart|requests\.|httpx\.|urllib|socket|"
    r"child_process|\bfetch\(", re.I)
_EST_UN_TEST = re.compile(r"(^|/)(tests?/|test_[^/]*$|[^/]*_test\.[a-z]+$|[^/]*\.test\.[a-z]+$)", re.I)
_CODE_LU = (".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".html", ".sh", ".sql", ".kt", ".java", ".go", ".rs", ".php", ".rb")


def sensible(workspace: str, chemins: list[str]) -> bool:
    """Un fichier de code modifié touche-t-il à l'authentification, aux secrets, au réseau, au système ou à du SQL ?
    Illisible = sensible : le doute garde la revue."""
    for c in chemins:
        # Un test lance le script par `subprocess` : ça ne dit rien du produit, et ça rouvrait la revue de sécurité sur tout script.
        if not c.lower().endswith(_CODE_LU) or _EST_UN_TEST.search(c):
            continue
        try:
            if _SENSIBLE.search((Path(workspace) / c).read_text(encoding="utf-8", errors="replace")):
                return True
        except OSError:
            return True
    return False


def _correspond(chemin: str, motifs: Iterable[str]) -> bool:
    c = "/" + chemin.lstrip("/")
    return any(fnmatch(c, m) or fnmatch(c, "*/" + m) or fnmatch(chemin, m) for m in motifs)


def applicabilite(chemins_modifies: list[str], roles_revue: Iterable[str]) -> list[Applicabilite]:
    chemins = [c for c in chemins_modifies if c]
    sortie: list[Applicabilite] = []
    for role in roles_revue:
        if not chemins:
            sortie.append(Applicabilite(role, False, "aucun fichier modifié : rien à relire"))
            continue
        if role == "SECURITY_REVIEW" and all(c.lower().endswith(TEXTE_INERTE) for c in chemins):
            sortie.append(Applicabilite(role, False, "texte seul (.txt, .md, .rst) : rien d'exécutable à examiner"))
            continue
        if role in TOUJOURS:
            sortie.append(Applicabilite(role, True, f"{len(chemins)} fichier(s) modifié(s)"))
            continue
        touches = [c for c in chemins if _correspond(c, MOTIFS.get(role, ()))
                   and not (role == "UI_REVIEW" and c.lower().endswith(_SANS_ECRAN))]
        if touches:
            sortie.append(Applicabilite(role, True, "touche : " + ", ".join(touches[:5])
                                        + (" …" if len(touches) > 5 else "")))
        else:
            sortie.append(Applicabilite(role, False, "aucun chemin modifié ne relève de cette revue"))
    return sortie


#: Ce que l'agent écrit à la place d'un avis quand l'inférence a échoué sous lui : une panne, jamais un verdict.
#: Rejeu fact_5fc1b42e3c38 (2026-10-22) : trois revues « INVALIDE » ; l'une parce que le fournisseur n'a pas répondu,
#: deux parce que la fenêtre avait débordé (« request (68013 tokens) exceeds the available context size ») — que le
#: texte de l'agent habillait en « Context compression is temporarily paused ». Les trois se lisaient pareil.
PANNES = (
    ("fenetre_depassee", ("exceeds the available context size", "exceed_context_size", "context length exceeded",
                          "Context compression is temporarily paused", "compression made no progress")),
    # Fact du site (2026-10-28), CODE_REVIEW : deux essais de ~32 min chacun, perdus. Le premier a fini son tour sur
    # « Running the acceptance checks now. » (une annonce, pas un avis) ; le second sur la coupure de l'agent
    # après une boucle de répétition. Deux pannes distinctes, que « aucune ligne VERDICT » confondait.
    ("delai_depasse", ("délai dépassé",)),
    # La note que notre relais pose quand il coupe une boucle (`relais_agent._fin_de_boucle`). Absente d'ici, m4 du
    # 2026-11-14 a été classé « illisible » six fois et bloqué, sans second essai allégé.
    ("boucle_repetition", ("Repetition Detected", "fell into a repetition loop", "génération coupée, le modèle répétait")),
    ("panne_fournisseur", ("didn't answer after", "does not match the expected", "Streaming failed",
                           "Provider said", "temporarily unavailable", "Loading model")),
)


def est_une_annonce(sortie: str) -> bool:
    """Un tour qui s'arrête sur une phrase d'intention, sans verdict ni section : le modèle a annoncé le travail
    au lieu de le rendre. Court, sans `VERDICT:`, sans liste : jamais un avis."""
    texte = (sortie or "").strip()
    return bool(texte) and len(texte) < 400 and "VERDICT" not in texte and "\n- " not in texte and "\n1." not in texte


def classer_panne(sortie: str) -> tuple[str, str]:
    """`(code, début de la sortie)` si la réponse d'un rôle est une panne d'inférence, `("", "")` sinon."""
    texte = sortie or ""
    for code, marques in PANNES:
        if any(m.lower() in texte.lower() for m in marques):
            return code, next((l.strip() for l in texte.splitlines() if l.strip()), "")[:160]
    return "", ""


_VERDICT = re.compile(r"^VERDICT:\s*(PASS|CHANGES)\s*$")
_FINDING = re.compile(r"^\s*(\d+)[.)]\s+(.*)$")


@dataclass(frozen=True)
class Verdict:
    verdict: str            # PASS | CHANGES | INVALIDE
    findings: list[dict]
    raison: str = ""


def lire_verdict(sortie: str) -> Verdict:
    """Lire la réponse d'un relecteur. Rien n'est supposé.

    Le verdict est le **dernier** bloc `VERDICT: PASS|CHANGES` suivi de ses
    sections `## Findings` et `## Notes`. Ce qui le précède — la narration que
    l'agent écrit entre deux appels d'outils — n'est jamais lu comme un
    verdict. Constaté au test du site (2026-10-21) : un relecteur avait bien
    conclu `VERDICT: PASS` (9 tests sur 9, dix images vérifiées), précédé de
    « Je commence par inspecter le workspace… » ; l'ancien lecteur, qui exigeait
    le verdict en première ligne, bloquait le travail sur un faux échec.
    Deux verdicts qui se contredisent, un verdict sans ses sections, un
    `CHANGES` sans finding : toujours `INVALIDE`, jamais un PASS par défaut."""
    lignes = [l.rstrip() for l in (sortie or "").splitlines()]
    trouves = [(i, _VERDICT.match(l.strip())) for i, l in enumerate(lignes)]
    trouves = [(i, m) for i, m in trouves if m]
    if not trouves:
        code, debut = classer_panne(sortie)
        if code:
            return Verdict("INVALIDE", [], f"{code} : {debut}")
        premiere = next((l.strip() for l in lignes if l.strip()), "")
        return Verdict("INVALIDE", [], f"aucune ligne « VERDICT: PASS|CHANGES », début reçu « {premiere[:80]} »")
    if len({m.group(1) for _, m in trouves}) > 1:
        return Verdict("INVALIDE", [], "verdicts contradictoires : PASS et CHANGES dans la même réponse")
    debut, m = trouves[-1]
    apres = lignes[debut + 1:]
    titres = [l.strip().lower() for l in apres if l.strip().startswith("## ")]
    # Un PASS nu, sans aucune section : rien à lister, donc rien à perdre. Test
    # du site (2026-10-22) : gpt-oss concluait `VERDICT: PASS` en 15 caractères,
    # le lecteur le refusait et bloquait le travail sur un faux échec. Un PASS
    # à moitié structuré, lui, reste invalide, comme tout CHANGES sans sections.
    if m.group(1) == "PASS" and not titres:
        return Verdict("PASS", [])
    if not any(t.startswith("## findings") for t in titres) or not any(t.startswith("## notes") for t in titres):
        return Verdict("INVALIDE", [], "sections « ## Findings » et « ## Notes » attendues après le verdict")
    findings: list[dict] = []
    dans_findings = False
    for l in apres:
        titre = l.strip().lower()
        if titre.startswith("## "):
            dans_findings = titre.startswith("## findings")
            continue
        if dans_findings:
            f = _FINDING.match(l)
            if f:
                texte = f.group(2).strip()
                emplacement = texte.split(" ", 1)[0] if ":" in texte.split(" ", 1)[0] else ""
                findings.append({"n": int(f.group(1)), "texte": texte, "emplacement": emplacement,
                                 "bloquant": m.group(1) == "CHANGES"})
    if m.group(1) == "CHANGES" and not findings:
        return Verdict("INVALIDE", [], "CHANGES sans aucun finding numéroté : rien à corriger")
    return Verdict(m.group(1), findings)


def phase_terminee(attendus: list[str], resultats: dict[str, str]) -> bool:
    """Le cycle de revue n'est fini que quand **toutes** les revues requises
    ont rendu un verdict lisible ou une erreur explicite (WAIT FOR ALL)."""
    return all(resultats.get(r) in ("PASS", "CHANGES", "INVALIDE", "ERREUR") for r in attendus)


_FICHIER_LIGNE = re.compile(r"`[\w./\\-]+\.\w+(?::\d+(?:[-–]\d+)?)?`")
_PROPOSE = re.compile(r"\b(correction|corrige|corriger|remplace[rz]?|ajoute[rz]?|retire[rz]?|supprime[rz]?|rendre|utilise[rz]?|doit)\b", re.I)


def findings_precis(findings: list[str]) -> bool:
    """Chaque remarque nomme un fichier (avec sa ligne) et dit quoi faire : un diagnostic n'apprendrait rien.

    Mesuré sur le premier site de la v2 (2026-10-30) : FAILURE_DIAGNOSIS, 10 à 15 min et un chargement de modèle à chaque
    cycle, sur des remarques de revue qui donnaient déjà `style.css:459` et la correction."""
    return bool(findings) and all(_FICHIER_LIGNE.search(f) and _PROPOSE.search(f) and len(f) >= 80 for f in findings)
