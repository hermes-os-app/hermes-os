"""La porte Aegis d'une exécution, et la file d'accord derrière elle.

## Ce que faisaient les deux portes jusqu'ici

`mission/routes._check_mission_security` et la garde de
`AutonomousOrchestrator.start_goal` interrogeaient Aegis avant de lancer
un travail lié à un vrai projet. Sur `require_human_validation`, elles
posaient `paused` — et c'est tout. Aucune demande n'entrait dans la file
d'approbations : l'écran de sécurité ne la voyait pas, rien ne disait
**quoi** approuver, et `/resume` faisait office d'accord. Le commentaire
le disait : « once a human has acted (via /resume), that act *is* the
approval ». Un bouton générique de reprise valait donc consentement à
une action que personne n'avait nommée.

## Ce que fait celle-ci

Elle passe par la file existante (`backend/security/approvals.py`), sans
en créer une seconde :

* un accord déjà donné pour **cette** exécution est consommé — une fois,
  dans son délai, par empreinte exacte ;
* sinon la demande est déposée, nommée, rattachée à l'exécution
  (`task_id` = la clé d'exécution, `discriminants` = la même), et la porte
  répond « en attente », avec l'identifiant de la demande.

La reprise ne vaut plus accord : elle **repasse par cette porte**, qui ne
s'ouvre que sur un accord réellement donné. Un refus ferme l'exécution.

## Ce qu'elle ne change pas

Le verdict lui-même reste celui d'`AegisEngine`, avec la même liste
blanche dynamique (`active_validated_project_roots`). Un `deny` n'est
jamais transformé en attente : aucun accord humain ne déverrouille une
frontière dure.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger("hermes_os.security.porte_execution")

AUTORISEE = "autorisee"
REFUSEE = "refusee"
EN_ATTENTE = "en_attente"


@dataclass
class Porte:
    issue: str
    raison: str = ""
    approbation_id: str = ""
    #: L'action telle qu'elle a été soumise — affichée dans la vue, pour
    #: que l'opérateur sache ce qu'il accorde.
    action: dict = field(default_factory=dict)

    @property
    def ouverte(self) -> bool:
        return self.issue == AUTORISEE

    def to_dict(self) -> dict[str, Any]:
        return {"issue": self.issue, "raison": self.raison,
                "approbation_id": self.approbation_id, "action": self.action}


def _session():
    from backend.core.config import get_settings
    from backend.memory.db import init_db, make_engine, make_session_factory

    moteur = make_engine(get_settings().sqlite_path)
    init_db(moteur)
    return make_session_factory(moteur)()


def accord_ou_demande(*, cle: str, genre: str, action_type: str, cible: Optional[str],
                      description: str, raison: str, project_id: Optional[str] = None) -> Porte:
    """Sur un verdict `require_human_validation` : consommer ou déposer."""
    from backend.security import approvals

    discriminants = {"execution": cle}
    action = {"action_type": action_type, "cible": cible or "", "description": description,
              "politique": raison}
    try:
        with _session() as session:
            consomme = approvals.consume_approval(
                session, action_type=action_type, target_path=cible,
                description=description, discriminants=discriminants)
            if consomme is not None:
                return Porte(AUTORISEE, f"accord humain {consomme.id} consommé",
                             consomme.id, action)
            demande = approvals.record_pending(
                session, action_type=action_type, description=description,
                reason=raison, target_path=cible, requesting_agent=f"{genre}:{cle}",
                task_id=cle, project_id=project_id, discriminants=discriminants)
            return Porte(EN_ATTENTE, raison, demande.id, action)
    except Exception as exc:  # noqa: BLE001
        # Fermé : une file illisible ne doit jamais valoir accord.
        logger.warning("file d'approbation inaccessible pour %s", cle, exc_info=True)
        return Porte(REFUSEE, f"file d'approbation inaccessible : {exc}", "", action)


def statut_de(approbation_id: str) -> Optional[dict]:
    """L'état d'une demande, tel que la file le connaît."""
    if not approbation_id:
        return None
    from backend.security import approvals

    try:
        with _session() as session:
            entree = approvals.get_approval(session, approbation_id)
            return approvals.to_dict(entree) if entree is not None else None
    except Exception:  # noqa: BLE001
        logger.debug("approbation %s illisible", approbation_id, exc_info=True)
        return None


def demandes_de(cle: str) -> list[dict]:
    """Toutes les demandes rattachées à une exécution — la sienne propre
    (porte de lancement) et celles de ses tâches (`task_id` des nœuds)."""
    if not cle:
        return []
    from sqlalchemy import or_, select

    from backend.security import approvals

    try:
        with _session() as session:
            lignes = session.execute(
                select(approvals.PendingApproval)
                .where(or_(approvals.PendingApproval.task_id == cle,
                           approvals.PendingApproval.task_id.like(f"{cle}:%"),
                           approvals.PendingApproval.requesting_agent.like(f"%:{cle}")))
                .order_by(approvals.PendingApproval.created_at)
            ).scalars().all()
            return [approvals.to_dict(l) for l in lignes]
    except Exception:  # noqa: BLE001
        logger.debug("demandes de %s illisibles", cle, exc_info=True)
        return []



class MoteurAegisPartage:
    """Le moteur d'`AegisAgent` — celui que `PUT /security/autonomy` règle.

    Les portes des missions et des objectifs construisaient chacune leur
    `AegisEngine`, avec une copie de la matrice prise au démarrage. Le
    réglage d'autonomie, qui ne modifie que la matrice d'`AegisAgent`, ne
    les atteignait donc pas : passé à `low` depuis le Cockpit, une mission
    démarrait encore « auto-allowed at autonomy level 'full' » (smoke test
    du 2026-10-07). Déléguer à chaque évaluation, plutôt que copier, garde
    une seule source de verdict.
    """

    def _moteur(self) -> Any:
        from backend.core.agent_registry import get_agent_registry

        return get_agent_registry().get("aegis")._engine  # noqa: SLF001

    def evaluate(self, *args: Any, **kwargs: Any) -> Any:
        return self._moteur().evaluate(*args, **kwargs)


__all__ = ["AUTORISEE", "EN_ATTENTE", "MoteurAegisPartage", "Porte", "REFUSEE", "accord_ou_demande",
           "demandes_de", "statut_de"]
