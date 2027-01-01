"""La carte d'accord d'une écriture Omarchy de l'agent, dans le tour de chat
(2026-10-08).

Depuis le 2026-12-24, aussi celle d'une action du Cockpit (`mcp_server/cockpit.py`) : même outil MCP, même silence.

Sur le chemin direct, l'outil Omarchy annonce lui-même sa demande au tour
(`AegisQuiAttend` avec l'annonceur du tour). Par le harnais, l'écriture
passe par le serveur MCP de Hermes OS : l'agent appelle
`omarchy_config_write`, et rien dans l'appel MCP ne dit quel tour de chat
l'a provoqué — l'en-tête est le jeton d'API commun. L'outil attend
l'opérateur (`omarchy.agent`), mais sans carte l'opérateur n'aurait que la
page Gouvernance, et un tour figé quatre minutes.

Le tour, lui, **voit** l'appel : le flux ACP porte `tool_call` avec le nom
de l'outil et ses arguments. Ce module en tire la cible attendue, cherche
dans la file Aegis la demande `omarchy_write` en attente posée sur cette
cible depuis l'appel, et l'annonce. Plus d'une candidate — deux tours, ou
une mission, sur le même fichier au même instant — et rien n'est annoncé :
une ambiguïté ne vaut jamais une carte qui pourrait accorder la mauvaise
action. La demande reste dans Gouvernance.

Accorder ou refuser depuis la carte passe par `POST /security/approvals/{id}`
comme toute autre : c'est l'outil qui attend côté MCP qui reprend
l'écriture exacte accordée (`contenu_sha256` en discriminant).
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("hermes_os.conversation.accords_omarchy")

_ECRITURES = re.compile(r"omarchy_(config_write|plugin_file_write|hook_write|plugin_clone)")
#: Le temps qu'Aegis met à poser la demande après l'appel : une évaluation,
#: quelques millisecondes ; large pour une machine chargée.
CHERCHE_S = 30.0
INTERVALLE_S = 1.0


def cible_attendue(nom: str, arguments: dict[str, Any]) -> tuple[str, str] | None:
    """`(genre, cible)` de la demande qu'un appel d'outil Omarchy posera —
    un chemin absolu pour une écriture, la sous-commande pour un clonage."""
    if (nom or "").endswith("cockpit_do"):
        # Même silence que pour Omarchy : l'outil attend côté MCP, seul le tour peut montrer la carte (2026-12-24).
        from backend.mcp_server.cockpit import cle_d_accord

        cle = cle_d_accord(str(arguments.get("action") or ""), arguments.get("params"))
        return ("cockpit", cle) if cle else None
    m = _ECRITURES.search(nom or "")
    if not m:
        return None
    genre = m.group(1)
    if genre == "plugin_clone":
        ident = str(arguments.get("plugin_id") or "").strip()
        return ("commande", f"plugin clone {ident}") if ident else None
    from backend.integrations.omarchy.config import HOOKS_RELATIVE, PLUGINS_RELATIVE

    relatif = str(arguments.get("relative_path") or "").strip().replace("\\", "/").lstrip("/")
    if not relatif:
        return None
    base = {"config_write": Path.home(), "plugin_file_write": Path.home() / PLUGINS_RELATIVE,
            "hook_write": Path.home() / HOOKS_RELATIVE}[genre]
    return "chemin", str((base / relatif).resolve())


def _candidates(genre: str, cible: str, depuis: datetime) -> list[dict[str, Any]]:
    from sqlalchemy import select

    from backend.security import approvals
    from backend.security.porte_execution import _session

    with _session() as session:
        lignes = session.execute(select(approvals.PendingApproval).where(
            approvals.PendingApproval.status == approvals.ApprovalStatus.PENDING,
            approvals.PendingApproval.requesting_agent == (f"cockpit:{cible}" if genre == "cockpit" else "omarchy"),
        )).scalars().all()
        retenues = []
        for ligne in lignes:
            cree = approvals._as_aware(ligne.created_at)
            if cree is None or cree < depuis:
                continue
            if genre == "chemin" and ligne.action_type == "omarchy_write" and ligne.target_path == cible:
                retenues.append(approvals.to_dict(ligne))
            elif genre == "cockpit" or genre == "commande" and ligne.description.endswith(cible):
                retenues.append(approvals.to_dict(ligne))
        return retenues


def _diff(cible: str, arguments: dict[str, Any]) -> str:
    contenu = arguments.get("content")
    if not isinstance(contenu, str):
        return ""
    from backend.security.annonce_accord import diff_unifie

    try:
        avant = Path(cible).read_text(encoding="utf-8") if Path(cible).is_file() else ""
    except (OSError, UnicodeDecodeError):
        avant = ""
    return diff_unifie(avant, contenu, cible.replace(str(Path.home()), "~"))


def _diff_du_cockpit(arguments: dict[str, Any]) -> str:
    """Ce que `fichiers.ecrire` va changer : l'opérateur accorde un texte, pas un nom de fichier."""
    if arguments.get("action") != "fichiers.ecrire":
        return ""
    from backend.mcp_server.cockpit import ActionRefusee, _lire_params
    from backend.security.annonce_accord import diff_unifie
    from backend.security.ecritures_hors_projet import futur_texte

    try:
        cible, avant, apres = futur_texte(**_lire_params(arguments.get("params")))
    except (ActionRefusee, OSError, ValueError, TypeError):
        return ""
    return diff_unifie(avant, apres, str(cible).replace(str(Path.home()), "~"))


async def veiller(nom: str, arguments: dict[str, Any],
                  annoncer: Callable[[str, dict[str, Any]], None]) -> None:
    """Annonce la demande d'accord née de cet appel, puis son issue.
    Ne lève jamais : une veille ne casse pas le tour qu'elle sert."""
    from backend.integrations.omarchy.agent import ATTENTE_ACCORD_S
    from backend.security import annonce_accord as _annonce
    from backend.security.porte_execution import statut_de

    attendu = cible_attendue(nom, arguments)
    if attendu is None:
        return
    genre, cible = attendu
    depuis = datetime.now(UTC) - timedelta(seconds=5)
    try:
        boucle = asyncio.get_running_loop()
        echeance = boucle.time() + CHERCHE_S
        demande = None
        while boucle.time() < echeance:
            trouvees = await asyncio.to_thread(_candidates, genre, cible, depuis)
            if len(trouvees) > 1:
                logger.info("accord Omarchy ambigu pour %s : %d demandes — rien annoncé",
                            cible, len(trouvees))
                return
            if trouvees:
                demande = trouvees[0]
                break
            await asyncio.sleep(INTERVALLE_S)
        if demande is None:
            return  # autorisée d'emblée, ou refusée : rien à trancher
        ident = str(demande.get("id") or "")
        annoncer("approval_required", _annonce.annonce(
            approval_id=ident, action_type=str(demande.get("action_type") or "omarchy_write"),
            action=str(demande.get("description") or ""), cible="" if genre == "cockpit" else cible.replace(str(Path.home()), "~"),
            raison=str(demande.get("reason") or ""), attente_s=ATTENTE_ACCORD_S,
            diff=_diff(cible, arguments) if genre == "chemin" else _diff_du_cockpit(arguments) if genre == "cockpit" else "", hors_limite=True))
        fin = boucle.time() + ATTENTE_ACCORD_S + 5
        while boucle.time() < fin:
            statut = str((await asyncio.to_thread(statut_de, ident) or {}).get("status") or "")
            if statut in ("approved", "used"):
                annoncer("approval_resolved", _annonce.resolution(ident, "approved", "l'action reprend" if genre == "cockpit" else "l'écriture reprend"))
                return
            if statut == "refused":
                annoncer("approval_resolved", _annonce.resolution(ident, "refused", ""))
                return
            await asyncio.sleep(INTERVALLE_S)
        annoncer("approval_resolved", _annonce.resolution(
            ident, "expired", "sans décision : la demande reste dans la Garde"))
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - une veille ne casse pas le tour
        logger.warning("veille d'accord Omarchy en échec", exc_info=True)
