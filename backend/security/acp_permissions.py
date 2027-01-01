"""Aegis-backed ACP permission mediation.

Hermes Agent owns its file tools, so an ACP ``session/request_permission``
is a security boundary: it must not select an ``allow_*`` option by itself.
This adapter translates the request into the same deterministic Aegis action
model used by the rest of Hermes OS and persists unresolved consent in the
existing approval queue.

Aegis decides, and only Aegis. Its verdict is applied as-is — the same
contract `tools/file_tools.write_file` applies to Hermes OS's own writes:

* ``DENY`` — refused;
* ``ALLOW`` — granted once (``allow_once``, never ``allow_always``);
* ``REQUIRE_HUMAN_VALIDATION`` — an existing consent is consumed
  atomically, otherwise the request is persisted and ACP is told that
  permission was not granted.

Smoke test 2026-10-07: this gate used to turn **every** non-DENY verdict
into "human consent required", ALLOW included. With autonomy at ``full``
inside a validated project, every ``write_file`` of every mission was
cancelled in ~30 ms ("Edit approval denied by ACP client"), the pending
approvals piled up unseen, and missions reported success over an
unchanged workspace. A stricter second policy layered on Aegis is a second
decision source — the drift Aegis exists to prevent. What stays stricter
than ALLOW is Aegis's own: sensitive files (secrets) and categories with
mandatory validation answer REQUIRE_HUMAN_VALIDATION by themselves.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select

from backend.core.config import get_settings, load_security_config
from backend.memory.db import init_db, make_engine, make_session_factory
from backend.projects.store import authorized_root, get_project_store
from backend.security import approvals
from backend.security.approval_atomic import consume_approval as consume_approval_atomic
from backend.security.aegis_engine import ActionRequest, AegisDecision, AegisEngine, Verdict
from backend.security.permission_matrix import PermissionMatrix

ACP_ACTION_TYPE = "file_write"
ACP_COMMANDE = "system_command"


def commande_demandee(params: dict) -> str:
    """La commande d'une demande `execute`, « » pour une demande qui porte sur un fichier.

    L'agent ne pose cette question que pour ce que **sa** détection juge risqué ; la réponse est à Aegis. Jusqu'au
    2026-12-24, ces demandes n'ayant aucun chemin étaient toutes refusées (« User denied »), sans que l'opérateur les voie."""
    appel = params.get("toolCall") or {}
    if appel.get("kind") != "execute":
        return ""
    brut = appel.get("rawInput") or appel.get("raw_input") or {}
    return str(brut.get("command") or "").strip() if isinstance(brut, dict) else ""


@dataclass(frozen=True)
class ACPPermissionContext:
    cwd: str
    session_id: str = ""
    task_id: str | None = None


def _project_for_workspace(cwd: str) -> str | None:
    """Find the most specific active+validated project containing the session cwd."""
    try:
        cible = Path(cwd).resolve()
        matches: list[tuple[int, str]] = []
        for project in get_project_store().list(status="active"):
            root = authorized_root(project.id)
            if not root:
                continue
            try:
                racine = Path(root).resolve()
                cible.relative_to(racine)
            except (OSError, ValueError):
                continue
            matches.append((len(racine.parts), project.id))
        return max(matches)[1] if matches else None
    except (OSError, ValueError):
        return None


def _espace_du_chat(cwd: str) -> list[str]:
    """Le dossier de travail d'une conversation sans projet, quand c'est bien celui de cette session.

    Aucun projet ne l'habilite : toute écriture y était refusée, et « crée-moi un petit site » sans projet choisi finissait
    sans fichier (2026-12-29). L'opérateur l'a ouvert le 2026-12-30, lui seul : ni un autre dossier d'état de Hermes OS, ni un
    lien qui en sort (Aegis juge le chemin résolu), et un fichier qui porte un secret se demande toujours."""
    from backend.core import etat

    try:
        espace = etat.racine().joinpath("assistant", "espace").resolve()
        return [str(espace)] if cwd and Path(cwd).resolve() == espace else []
    except (OSError, ValueError, RuntimeError):
        return []


def _chemins(tool_call: dict) -> list[str]:
    locations = [
        str(block.get("path"))
        for block in (tool_call.get("content") or [])
        if isinstance(block, dict) and block.get("path")
    ]
    for key in ("path", "locations"):
        value = tool_call.get(key)
        if isinstance(value, str) and value:
            locations.append(value)
        elif isinstance(value, list):
            locations.extend(
                str(item.get("path"))
                for item in value
                if isinstance(item, dict) and item.get("path")
            )
    return list(dict.fromkeys(p for p in locations if p))


class AegisACPPermissionGate:
    """Translate one ACP permission request into an Aegis/approval decision."""

    def __init__(self) -> None:
        settings = get_settings()
        self._engine = AegisEngine(
            PermissionMatrix(load_security_config()),
            settings.allowed_paths_list,
        )
        db_engine = make_engine(settings.sqlite_path)
        init_db(db_engine)
        self._session_factory = make_session_factory(db_engine)

    def evaluate(
        self,
        params: dict[str, Any],
        context: ACPPermissionContext,
    ) -> AegisDecision:
        """Evaluate, consume a matching approval, or enqueue an exact request."""
        tool_call = params.get("toolCall") or {}
        paths = _chemins(tool_call)
        if len(paths) != 1:
            return AegisDecision(
                verdict=Verdict.DENY,
                reason="ACP permission requests must identify exactly one target path.",
                action_type=ACP_ACTION_TYPE,
            )

        action, project_root, extra = self._action(paths[0], tool_call, params, context)
        decision = self._engine.evaluate(
            action,
            project_root=project_root,
            extra_allowed_paths=extra,
        )
        if decision.verdict is Verdict.ALLOW:
            return decision
        if decision.verdict is Verdict.DENY:
            # Un DENY reste un DENY (décision de l'opérateur, 2026-10-08).
            # Du 2026-10-07 au 2026-10-08, il partait dans la file
            # d'approbations : le run 7 avait vu une écriture refusée sans
            # qu'on sache pourquoi — c'était un chemin relatif jugé depuis le
            # répertoire du backend, corrigé dans `_action`. L'escalade
            # transformait la frontière dure en question posée à
            # l'opérateur, une carte « Autoriser » sur `/etc/passwd`. Le
            # refus est consigné au journal ACP avec sa raison ; Omarchy, le
            # seul hors-workspace légitime, a ses outils et son accord.
            return decision
        return self.demander(
            params, context,
            raison="ACP file edit requires explicit human validation; " + decision.reason)

    def _action(self, target: str, tool_call: dict, params: dict,
                context: ACPPermissionContext) -> tuple[ActionRequest, str | None, list]:
        if target.startswith("~"):
            target = str(Path(target).expanduser())
        if context.cwd and not Path(target).is_absolute() and not target.startswith(("/", "\\")):
            # Un chemin relatif l'est au workspace de la session, pas au
            # répertoire du backend. Comparé tel quel à la racine du projet,
            # `ANALYSE.md` sortait du projet : run 7 du 2026-10-07, la
            # première écriture de la mission refusée, l'agent bloqué.
            target = str(Path(context.cwd) / target)
        project_id = _project_for_workspace(context.cwd)
        project_root = authorized_root(project_id) if project_id else None
        extra = [project_root] if project_root else _espace_du_chat(context.cwd)
        action = ActionRequest(
            action_type=ACP_ACTION_TYPE,
            description=str(tool_call.get("title") or params.get("reason") or "ACP file edit"),
            target_path=target,
            requesting_agent="hermes-agent-acp",
            task_id=context.task_id,
            project_id=project_id,
            discriminants=(
                ("protocol", "acp"),
                ("tool_kind", str(tool_call.get("kind") or "edit")),
            ),
        )
        return action, project_root, extra

    def _action_de(self, params: dict, context: ACPPermissionContext) -> ActionRequest | None:
        tool_call = params.get("toolCall") or {}
        commande = commande_demandee(params)
        if commande:
            # Même action que celle du crochet (`aegis_gate.evaluer`) : un accord vaut des deux côtés.
            from config.hermes_agent_hooks.aegis_gate import _racine_de_portee

            return ActionRequest(
                action_type=ACP_COMMANDE,
                description=f"Hermes Agent native 'terminal' call: {commande}",
                target_path=context.cwd if _racine_de_portee(commande, context.cwd) else None,
                requesting_agent="hermes-agent-acp",
                task_id=context.task_id,
                project_id=_project_for_workspace(context.cwd),
                discriminants=(("tool", "terminal"),),
            )
        paths = _chemins(tool_call)
        if len(paths) != 1:
            return None
        return self._action(paths[0], tool_call, params, context)[0]

    def demander(self, params: dict, context: ACPPermissionContext, *,
                 raison: str) -> AegisDecision:
        """Consomme un accord humain existant, ou en demande un.

        Rend ALLOW si l'opérateur a déjà accordé cette écriture exacte,
        REQUIRE_HUMAN_VALIDATION sinon — la demande est alors dans la file
        d'approbations (et publiée en `validation.request`), et l'appelant
        attend la décision avec `attendre`."""
        action = self._action_de(params, context)
        if action is None:
            return AegisDecision(
                verdict=Verdict.DENY,
                reason="ACP permission requests must identify exactly one target path.",
                action_type=ACP_ACTION_TYPE,
            )
        with self._session_factory() as session:
            consumed = consume_approval_atomic(
                session,
                action_type=action.action_type,
                target_path=action.target_path,
                description=action.description,
                discriminants=dict(action.discriminants),
            )
            if consumed is not None:
                return AegisDecision(
                    verdict=Verdict.ALLOW,
                    reason=(
                        f"Human approval {consumed.id} accepted for this exact ACP edit "
                        "(single use or bounded scope)."
                    ),
                    action_type=action.action_type,
                )

            entree = approvals.record_pending(
                session,
                action_type=action.action_type,
                description=action.description,
                reason=raison,
                target_path=action.target_path,
                requesting_agent=action.requesting_agent,
                task_id=action.task_id,
                project_id=action.project_id,
                discriminants=dict(action.discriminants),
            )

        return AegisDecision(
            verdict=Verdict.REQUIRE_HUMAN_VALIDATION,
            reason=f"en attente de l'opérateur : {raison}",
            action_type=action.action_type,
            # Ce que le Chat nomme pour qu'on sache *quoi* approuver
            # (`annonce_accord`) — sans lui, la demande ne vivait que dans
            # Gouvernance.
            approval_id=entree.id,
        )

    def statut(self, params: dict, context: ACPPermissionContext) -> str:
        """Où en est la demande de cette écriture : `approved` (accord
        consommé à l'instant), `refused`, `pending`, ou `""` si aucune."""
        action = self._action_de(params, context)
        if action is None:
            return ""
        with self._session_factory() as session:
            consumed = consume_approval_atomic(
                session,
                action_type=action.action_type,
                target_path=action.target_path,
                description=action.description,
                discriminants=dict(action.discriminants),
            )
            if consumed is not None:
                return "approved"
            empreinte = approvals.fingerprint_for(
                action.action_type, action.target_path,
                discriminants=dict(action.discriminants))
            derniere = session.execute(
                select(approvals.PendingApproval)
                .where(approvals.PendingApproval.fingerprint == empreinte)
                .order_by(approvals.PendingApproval.created_at.desc())
            ).scalars().first()
            return str(derniere.status) if derniere is not None else ""
