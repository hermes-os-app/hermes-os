"""Ce que l'Assistant montre d'une action suspendue par Aegis (2026-10-08).

Jusqu'ici, une écriture de l'agent qu'Aegis soumettait à l'opérateur
attendait sa décision jusqu'à dix minutes (`acp_bridge`) sans que le Chat
n'en dise un mot : la demande n'existait que dans Gouvernance. Pour
l'opérateur, un tour qui ne répondait plus ; pour l'agent, une action
suspendue que personne ne voyait.

Ce module ne décide rien. Il met en forme, pour le flux du Chat, une
demande **déjà déposée** dans la file d'approbations : son identifiant, ce
qui va être fait, où, pourquoi, et jusqu'à quand l'action attend. Le
consentement se donne ensuite par la route existante
(`POST /security/approvals/{id}`), et c'est la porte qui attendait qui
reprend — la même action, au même endroit du tour.

Le niveau de risque est lu dans la catégorie Aegis de l'action, jamais
inventé : une validation obligatoire est « élevé », une mutation
« moyen », le reste « faible » ; une action hors des limites du workspace
est « élevé » quelle que soit sa catégorie.
"""
from __future__ import annotations

import difflib
from datetime import UTC, datetime, timedelta
from typing import Any, Optional

#: Assez pour lire ce qui change, pas assez pour noyer le Chat sous un
#: fichier entier réécrit.
DIFF_MAX_LIGNES = 80


def niveau_de_risque(action_type: str, *, hors_limite: bool = False) -> str:
    if hors_limite:
        return "élevé"
    try:
        from backend.core.config import load_security_config
        from backend.security.permission_matrix import PermissionMatrix

        politique = PermissionMatrix(load_security_config()).get_category(action_type)
    except Exception:  # noqa: BLE001 - une politique illisible ne rassure pas
        politique = None
    if politique is None:
        # Catégorie inconnue d'Aegis : on ne la dit pas bénigne.
        return "élevé"
    if politique.mandatory_validation:
        return "élevé"
    return "moyen" if politique.mutating else "faible"


def diff_unifie(avant: str, apres: str, chemin: str) -> str:
    lignes = list(difflib.unified_diff(
        avant.splitlines(keepends=True), apres.splitlines(keepends=True),
        fromfile=f"a/{chemin}", tofile=f"b/{chemin}"))
    if len(lignes) > DIFF_MAX_LIGNES:
        reste = len(lignes) - DIFF_MAX_LIGNES
        lignes = lignes[:DIFF_MAX_LIGNES] + [f"\n… {reste} ligne(s) de diff non affichée(s)\n"]
    return "".join(lignes)


def annonce(*, approval_id: str, action_type: str, action: str, cible: str,
            raison: str, attente_s: float, diff: str = "",
            hors_limite: bool = False, portee_racine: str = "", toujours: str = "") -> dict[str, Any]:
    """La charge de l'événement `approval_required` du flux du Chat."""
    expire = datetime.now(UTC) + timedelta(seconds=attente_s)
    return {
        "approval_id": approval_id,
        "action_type": action_type,
        "action": action,
        "cible": cible,
        "raison": raison,
        "risque": niveau_de_risque(action_type, hors_limite=hors_limite),
        "diff": diff,
        # Jusqu'à quand l'action reste suspendue. Au-delà, l'agent reçoit
        # un refus et la demande reste dans la file (Gouvernance).
        "expire_le": expire.isoformat(),
        "reprise": "suspendue",
        # Présent quand un accord pour tout le projet est possible.
        "portee_racine": portee_racine,
        # Ce que « toujours autoriser » retiendrait : un début de commande, ou un dossier. Vide : le bouton n'existe pas.
        "toujours": toujours,
    }


def resolution(approval_id: str, issue: str, detail: str = "") -> dict[str, Any]:
    """La charge de `approval_resolved` : `approved`, `refused` ou `expired`."""
    return {"approval_id": approval_id, "issue": issue, "detail": detail}


def diff_acp(params: dict) -> str:
    """Le diff d'une demande de permission ACP, depuis ses blocs `diff`
    (`oldText`/`newText`) — ce que l'agent va réellement écrire."""
    blocs = ((params.get("toolCall") or {}).get("content") or [])
    morceaux = []
    for bloc in blocs:
        if isinstance(bloc, dict) and bloc.get("type") == "diff":
            morceaux.append(diff_unifie(str(bloc.get("oldText") or ""),
                                        str(bloc.get("newText") or ""),
                                        str(bloc.get("path") or "fichier")))
    return "".join(morceaux)


def appeler(observateur: Optional[Any], genre: str, charge: dict) -> None:
    """Prévenir le tour qui écoute, s'il y en a un. Ne lève jamais : un
    Chat qui a raccroché ne doit pas casser l'attente de l'accord."""
    if observateur is None:
        return
    try:
        observateur(genre, "", [charge])
    except Exception:  # noqa: BLE001
        pass


#: Combien de temps un outil du Chat attend l'opérateur — la même durée
#: que l'écriture suspendue de l'agent (`acp_bridge.ATTENTE_OPERATEUR_S`).
ATTENTE_OUTIL_S = 600.0
INTERVALLE_S = 1.0


class AegisQuiAttend:
    """Aegis, pour un outil du Chat exécuté hors de la boucle (chemin direct).

    Un `REQUIRE_HUMAN_VALIDATION` accompagné d'une demande dans la file
    n'est plus rendu au modèle comme un refus : la demande s'annonce dans
    le Chat, et l'outil **attend** — dans son fil, la boucle reste libre.
    Accordée, l'action est réévaluée telle quelle : Aegis consomme l'accord
    déposé pour cette action exacte et rend ALLOW, et l'outil s'exécute là
    où il s'était arrêté. Refusée, expirée, ou le tour abandonné : la
    décision d'origine est rendue, inchangée.

    Un DENY n'est jamais attendu ni réévalué : il est rendu tel quel.
    """

    def __init__(self, aegis: Any, annoncer: Any, annule: Any,
                 attente_s: float = ATTENTE_OUTIL_S) -> None:
        self._aegis = aegis
        self._annoncer = annoncer
        self._annule = annule
        self._attente_s = attente_s
        #: Le diff de l'écriture en cours, posé par l'appelant qui le connaît.
        self.diff = ""

    def __getattr__(self, nom: str) -> Any:
        return getattr(self._aegis, nom)

    def evaluate(self, action: Any) -> Any:
        import time

        from backend.security.aegis_engine import AegisDecision, Verdict
        from backend.security.porte_execution import statut_de

        decision = self._aegis.evaluate(action)
        if decision.verdict is not Verdict.REQUIRE_HUMAN_VALIDATION or not decision.approval_id:
            return decision
        ident = decision.approval_id
        self._annoncer("approval_required", annonce(
            approval_id=ident, action_type=action.action_type,
            action=str(action.description or action.action_type),
            cible=str(action.target_path or ""), raison=decision.reason,
            attente_s=self._attente_s, diff=self.diff))
        echeance = time.monotonic() + self._attente_s
        while time.monotonic() < echeance and not self._annule.is_set():
            statut = str((statut_de(ident) or {}).get("status") or "")
            if statut == "approved":
                apres = self._aegis.evaluate(action)
                self._annoncer("approval_resolved", resolution(
                    ident, "approved" if apres.verdict is Verdict.ALLOW else "refused",
                    "l'action reprend" if apres.verdict is Verdict.ALLOW else apres.reason))
                return apres
            if statut == "refused":
                self._annoncer("approval_resolved", resolution(ident, "refused", ""))
                return AegisDecision(verdict=Verdict.DENY,
                                     reason=f"refusée par l'opérateur ({decision.reason})",
                                     action_type=decision.action_type)
            time.sleep(INTERVALLE_S)
        self._annoncer("approval_resolved", resolution(
            ident, "expired", "tour interrompu" if self._annule.is_set()
            else "sans décision : la demande reste dans la Garde"))
        return decision
