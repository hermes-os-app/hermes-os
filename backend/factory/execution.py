"""Exécuter un rôle par le moteur de missions partagé — rien d'autre.

Chaque intervention d'un rôle devient une mission à nœuds explicites, créée
et lancée par les mêmes fonctions que `POST /missions` et `/start` : porte
Aegis du workspace, graphe partagé, `RealTaskExecutor`, Hermes Agent, bail
d'exécution, vérification sur le disque. Aucun modèle n'est appelé ici, aucune
boucle d'outils n'est ajoutée (garde : `test_hermes_agent_is_the_brain.py`).

Ce que la mission rend : la réponse complète de chaque nœud
(`MissionNode.resultat`), le modèle réellement servi et la vérification
mesurée (`mission.metadata["verification"]`) — jamais le seul récit.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any

from backend.factory import porte_fin, vivacite
from backend.factory.orchestrateur import DemandeRole, ResultatRole

logger = logging.getLogger(__name__)


#: Une intervention n'a pas de durée infinie. Fact du site (2026-10-28) : deux CODE_REVIEW de ~32 min chacune, perdues,
#: puis une UI_REVIEW à 85 min et toujours en cours, sur un modèle IQ2 à fenêtre doublée (~70 s par appel à 95 k jetons).
#: Rien ne bornait le temps d'un rôle : l'opérateur attendait sans rien voir venir. Réglable (secondes) ; une revue,
#: qui ne produit qu'un avis, est plus courte qu'une construction.
DELAI_REVUE_S = int(os.environ.get("HERMES_FACTORY_DELAI_REVUE_S", "2400"))
DELAI_ROLE_S = int(os.environ.get("HERMES_FACTORY_DELAI_ROLE_S", "7200"))
#: Factory v2 (2026-10-30) : un incrément (une tâche du plan, ou sa réparation) tient en 30 min. Carnet, essai 5 : une
#: réparation de 94 min sur une cause qu'elle ne pouvait pas toucher ; rien ne l'arrêtait avant le délai du rôle.
DELAI_INCREMENT_S = int(os.environ.get("HERMES_FACTORY_DELAI_INCREMENT_S", "1800"))
#: Un rôle qui écrit et n'a modifié aucun fichier depuis 20 min ne construit plus : il tourne en rond (lectures,
#: tentatives d'installation, réflexion qui ne débouche pas). Arrêté, et l'opérateur prévenu.
#: *Amendé le 2026-10-30* : 10 min d'abord (page de validation). Premier site de la v2 (fact_c5a695a26a90) : les quatre
#: fichiers écrits à 11:16, puis un seul appel de génération de plus de 8 min (modèle 27B à ~25 jetons/s, llama-server
#: à 193 % de CPU) — arrêté à 11:29 alors qu'il travaillait. Sur ce matériel un gros fichier réécrit d'un coup dépasse
#: 10 min sans qu'aucun fichier ne bouge ; 20 min laissent passer cela et coupent encore bien avant les 30 min d'un
#: incrément.
#: Tests presque tous verts et compte inchangé depuis ce délai : le rôle n'avance plus, quel qu'en soit la raison.
STATIONNAIRE_S = 300
PART_STATIONNAIRE = 0.6
#: Proposition 7 du 2026-11-11 : un incrément qui va compacter repart dans une session neuve. Depuis le 2026-11-01, 9 sessions
#: sur 36 du constructeur Q3 (fenêtre 64k) ont compacté, jusqu'à 5 fois, 100 à 145 s chacune, puis relu les mêmes fichiers ;
#: le résumé vient du modèle et perd des consignes. Une session neuve paie le préremplissage du socle et du prompt (~20 000
#: jetons à ~400 tok/s, 50 s) et reprend de `.hermes/avancement.md`, écrit d'après le disque. Au-delà de ce nombre, la
#: compaction suit son cours : un incrément qui déborde trois fenêtres a un autre problème qu'un résumé.
SESSIONS_NEUVES_MAX = 2
#: Ce qui reste au moins du délai de l'incrément pour qu'une session neuve vaille la peine.
RESTE_MIN_S = 300
COMPACTION = "compaction"
REPRISE_NEUVE = (
    "Reprise dans une session neuve : la précédente allait résumer son contexte, Hermes OS l'a arrêtée. Lis d'abord "
    "`.hermes/avancement.md` (ce que le disque montre : fichiers touchés, tests, ce qui reste), puis continue la tâche sans "
    "refaire ce qui est fait.\n\n")
#: C2 (2026-11-12, « session neuve partout ») : un rôle qui n'écrit pas n'a pas d'avancement sur le disque à relire ; il
#: reprend sa lecture, plus court. Du 1er au 7 novembre, SPEC_WRITER avait compacté 11 fois.
REPRISE_NEUVE_LECTURE = (
    "Reprise dans une session neuve : la précédente allait résumer son contexte, Hermes OS l'a arrêtée. Ne relis que ce "
    "qui est nécessaire, puis rends ta réponse au format demandé, plus courte.\n\n")


def presque_vert(compte: tuple[int, int] | None) -> bool:
    """`(verts, rouges)` qu'un arrêt stationnaire peut juger. Beaucoup de rouge : il construit encore. Aucun rouge : les
    tests n'ont rien à arbitrer, et c'est un livrable qui manque ; l'arrêter là couperait un rôle qui l'écrit."""
    return bool(compte and compte[1] and compte[0] / sum(compte) >= PART_STATIONNAIRE)
SANS_ECRITURE_S = int(os.environ.get("HERMES_FACTORY_SANS_ECRITURE_S", "1200"))
#: La surveillance relit le workspace à ce rythme.
SONDE_S = 30.0
#: Ce qui n'est pas une écriture du rôle : caches, environnement de l'atelier, dépendances.
_PAS_UNE_ECRITURE = {".git", ".hermes", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache",
                     ".mypy_cache", ".ruff_cache", "dist", "build"}


#: Le plus long qu'une tâche attend un bail tenu par un autre (`task_executor.ATTENTE_OCCUPATION_S`), marge comprise.
ATTENTE_CARTE_MAX_S = 1800


def _carte_prise_ailleurs() -> bool:
    """llama-server est-il tenu par autre chose qu'une mission ? Un rôle qui attend son tour n'a pas commencé."""
    from backend.runtime.execution_lease import get_execution_scheduler

    ordo = get_execution_scheduler()
    tenant = ordo.llama_server_tenu()
    # Prêtée à Jarvis (décision Q13) : le rôle attend la fin de la session vocale, son délai ne court pas.
    return (tenant is not None and tenant.source != "mission") or ordo.carte_pretee_a_la_voix()


def _modele_servi(d: DemandeRole) -> str:
    from backend.factory import modeles

    return getattr(d, "modele", "") or modeles.modele_impose(d.role.id) or modeles.modele_par_defaut(d.role) or ""


def delai_du_role(d: DemandeRole) -> int:
    """Le délai d'une intervention. Les plafonds (`DELAI_*`) restent ceux de l'opérateur ; sous eux, un rôle qui n'écrit
    pas dans le workspace reçoit le temps que son modèle met à produire ce que sa classe produit.

    Banc du 2026-11-07 : le plafond fixe de 40 min a laissé tourner trois revues perdues (m5 : 2 400, 1 203 et 1 203 s,
    le travail entier consommé) sur un modèle à 38 tok/s qui rend une revue saine en 5 min, et le même plafond coupait
    un audit sain servi à 9,5 tok/s. Le constructeur garde ses délais : il a ses propres arrêts (écriture, tests)."""
    if getattr(d, "delai_s", 0):
        return int(d.delai_s)
    if getattr(d.role, "ecrit", False):
        return DELAI_INCREMENT_S if getattr(d, "par_tache", False) else DELAI_ROLE_S
    plafond = DELAI_REVUE_S if d.role.revue else DELAI_ROLE_S
    try:
        from backend.factory import conduite

        return int(conduite.delai(d.role.id, _modele_servi(d), plafond))
    except Exception:  # noqa: BLE001 — jamais un rôle refusé pour un réglage illisible
        logger.warning("délai du rôle %s non calculé : plafond gardé", getattr(d.role, "id", "?"), exc_info=True)
        return plafond


#: Factory v4 : un incrément qui génère et écrit encore n'est plus coupé à `DELAI_INCREMENT_S` murales, jusqu'à ce plafond.
PLAFOND_INCREMENT_S = int(os.environ.get("HERMES_FACTORY_PLAFOND_INCREMENT_S", str(2 * DELAI_INCREMENT_S)))


def plafond_increment(d: DemandeRole) -> int | None:
    """Le temps mural maximal d'un rôle qui écrit, prolongé tant qu'il génère sous son délai et écrit encore ; `None`
    pour un rôle qui n'écrit pas ou un délai imposé.

    Bancs du 2026-11-06 au 12 : trois constructeurs coupés à « n'a pas rendu en 30 min », dont un avec des tests encore en
    cours de réparation. Le délai d'un incrément comptait l'attente des outils (tests, installations) comme du travail."""
    if getattr(d, "delai_s", 0) or not getattr(d.role, "ecrit", False):
        return None
    return PLAFOND_INCREMENT_S


def plafond_mural(d: DemandeRole) -> int | None:
    """Le temps mural maximal d'un rôle qui n'écrit pas, dont le délai se compte en génération ; `None` sinon.

    m11 du 2026-11-12 : SPEC_WRITER devait décrire un site sur Hermes OS sans un mot du projet dans le workspace. Il s'est
    documenté (25 recherches, fenêtre de 17 000 à 61 000 jetons) et a été coupé à 13 min sans rien rendre : 6 min de
    lecture du contexte, 6 min de génération. Le délai calculé (`conduite.delai`) compte ce que le modèle produit ; lire
    et attendre les outils n'est pas produire. Le plafond de l'opérateur borne toujours le temps mural."""
    if getattr(d, "delai_s", 0) or getattr(d.role, "ecrit", False):
        return None
    return DELAI_REVUE_S if getattr(d.role, "revue", False) else DELAI_ROLE_S


def derniere_ecriture(workspace: str) -> float:
    """La date de la dernière modification d'un fichier du workspace, hors caches et atelier ; 0 si vide."""
    plus_recente = 0.0
    try:
        for racine, dossiers, fichiers in os.walk(workspace):
            dossiers[:] = [x for x in dossiers if x not in _PAS_UNE_ECRITURE]
            for f in fichiers:
                try:
                    plus_recente = max(plus_recente, (Path(racine) / f).stat().st_mtime)
                except OSError:
                    continue
    except OSError:
        return plus_recente
    return plus_recente


def _condamner_les_sessions(travail_id: str) -> None:
    """Un travail annulé n'ouvre plus de session. m4 du 2026-11-06 : annulé à 19:39, son tour a été repris comme celui d'un agent
    mort et a gardé la carte jusqu'à 19:59, sur le temps de la mission suivante."""
    try:
        from backend.ral.adapters.sessions_de_mission import registre

        registre().condamner(f"travail:{travail_id}:")
    except Exception:  # noqa: BLE001 — l'interruption qui suit reste tentée
        logger.warning("sessions du travail %s non condamnées", travail_id, exc_info=True)


async def _interrompre_les_sessions(travail_id: str) -> int:
    """Émet `session/cancel` vers chaque session d'agent vivante du travail ; rend le nombre d'ordres émis (émis, pas
    constatés : voir `SessionsDeMission.interrompre`)."""
    try:
        from backend.ral.adapters.sessions_de_mission import registre

        reg = registre()
        prefixe = f"travail:{travail_id}:"
        emis = 0
        for s in await reg.sessions_actives():
            if s["cle"].startswith(prefixe) and await reg.interrompre(s["cle"]):
                emis += 1
        return emis
    except Exception:  # noqa: BLE001 — l'arrêt de la mission a eu lieu ; la purge d'inactivité reste le filet
        logger.warning("sessions du travail %s non interrompues", travail_id, exc_info=True)
        return 0


def noeuds_pour(d: DemandeRole) -> list[dict[str, Any]]:
    """Les nœuds de la mission d'un rôle. Le constructeur suit le plan (une
    tâche = un nœud, dépendances conservées) ; tout autre rôle tient en un
    nœud. Chaque nœud porte le contexte préparé du rôle en entier."""
    if not d.taches:
        return [{"cle": "role", "title": d.titre, "description": d.prompt, "type": d.role.type_tache}]
    noeuds = []
    for t in d.taches:
        consigne = (f"\n\n## Ta tâche dans ce plan : {t['id']} — {t['titre']}\n{t['objectif']}"
                    + (f"\nLivrables : {', '.join(t['livrables'])}" if t.get("livrables") else "")
                    + (f"\nValidation : {t['validation']}" if t.get("validation") else ""))
        noeuds.append({"cle": t["id"], "title": f"{d.titre} · {t['titre']}"[:200],
                       "description": d.prompt + consigne, "type": d.role.type_tache,
                       "depends_on": list(t.get("depend_de") or []),
                       "expected_outputs": list(t.get("livrables") or [])})
    return noeuds


class ExecuteurParMission:
    """Le port `ExecuteurDeRole` de production."""

    async def executer(self, d: DemandeRole) -> ResultatRole:
        """Une intervention ; un incrément qui allait compacter est relancé dans une session neuve (`SESSIONS_NEUVES_MAX`)."""
        from dataclasses import replace

        from backend.runtime.planning_carte import laisser_passer

        # Avant de créer la mission : elle tiendrait la seule place d'exécution, et son délai courrait, sans rien faire.
        await laisser_passer(f"L'Atelier ({d.titre})")
        debut, delai, neuves = time.monotonic(), delai_du_role(d), 0
        demande = d
        while True:
            reste = int(delai - (time.monotonic() - debut))
            metadata = {"portee_session": demande.portee_session, "factory_travail": d.travail_id,
                        "factory_role": d.role.id,
                        # La Factory décide seule des reprises (NEEDS_REPAIR) ; la
                        # reprise automatique des missions rejouait les rôles en
                        # lecture seule en leur ordonnant d'écrire.
                        "sans_reprise_automatique": True,
                        # Un plan de plusieurs tâches : une session d'agent par tâche (voir `_portee_session`).
                        **({"session_par_tache": True} if len(d.taches) > 1 or getattr(d, "par_tache", False) else {})}
            res = await self._une_mission(demande, metadata, reste if neuves else delai,
                                          couper_la_compaction=neuves < SESSIONS_NEUVES_MAX and reste >= RESTE_MIN_S)
            if res.raison_blocage != COMPACTION:
                return res
            neuves += 1
            logger.warning("rôle %s du travail %s : compaction évitée, session neuve %d/%d", d.role.id, d.travail_id,
                           neuves, SESSIONS_NEUVES_MAX)
            from backend.factory.evenements import publier

            publier("session_neuve", {"travail_id": d.travail_id, "role": d.role.id, "numero": neuves})
            reprise = REPRISE_NEUVE if getattr(d.role, "ecrit", False) else REPRISE_NEUVE_LECTURE
            demande = replace(d, portee_session=f"{d.portee_session}:neuve{neuves}", prompt=reprise + d.prompt)

    async def _une_mission(self, d: DemandeRole, metadata: dict[str, Any], delai: int, *,
                           couper_la_compaction: bool = False) -> ResultatRole:
        from backend.mission import routes as mission_routes

        from backend.factory import modeles

        # Le modèle est **toujours** nommé : celui que l'opérateur a imposé au
        # rôle (Intelligence → Personnalisation), sinon celui que l'éditeur
        # affiche comme défaut. Laisser le routeur choisir seul faisait servir
        # autre chose que ce qui était affiché — test du site, 2026-10-21 : la
        # spécification écrite par frognano-4b et la planification par ornith,
        # alors que l'éditeur annonçait qwen3.8-27b-iq2s et lfm2.5-24b. Les
        # résultats d'un essai ne valent rien si le modèle n'est pas celui qu'on
        # croit avoir mesuré.
        demande = d.modele or modeles.modele_impose(d.role.id) or modeles.modele_par_defaut(d.role)
        if demande:
            metadata["routage"] = {"modele": demande}
        cree = await mission_routes.create_mission({
            "title": d.titre, "description": d.prompt[:2000], "objective": d.titre,
            "local_path": d.workspace, "project_id": d.projet_id,
            "nodes": noeuds_pour(d),
            "metadata": metadata,
        })
        if "error" in cree or not cree.get("mission_id"):
            return ResultatRole(statut="erreur", erreur=str(cree.get("error") or cree))
        mid = cree["mission_id"]
        if cree.get("validation_issues"):
            return ResultatRole(statut="erreur", mission_id=mid,
                                erreur="graphe invalide : " + "; ".join(cree["validation_issues"]))
        # Le budget de la mission doit valoir le délai du rôle. Il restait au défaut de 3600 s alors que la Factory
        # accorde 7200 s : Carnet (fact_45f0e4fc68b7, 2026-10-30) a vu t3 coupée à 3600 s pile, puis t5 refusée
        # (« 5582 s consommées sur 3600 s ») après 93 min de travail, et le travail s'est bloqué.
        mission_creee = mission_routes.get_mission_by_id(mid)
        if mission_creee is not None:
            # Plus l'attente de la carte, que la surveillance ne compte pas : le délai réel du rôle est là-bas.
            mission_creee.max_duration_seconds = float(max(delai, plafond_mural(d) or 0, plafond_increment(d) or 0)) \
                + ATTENTE_CARTE_MAX_S
        lance, arret = await self._lancer_sous_surveillance(d, mid, delai, couper_la_compaction=couper_la_compaction)
        if arret is not None:
            return arret
        if lance.get("approbation_id"):
            return ResultatRole(statut="bloque", mission_id=mid, raison_blocage="approbation",
                                approbation_id=lance["approbation_id"],
                                erreur="la porte Aegis du workspace attend une décision")
        if "error" in lance:
            return ResultatRole(statut="erreur", mission_id=mid, erreur=str(lance["error"]))
        mission = mission_routes.get_mission_by_id(mid)
        if mission is None:
            return ResultatRole(statut="erreur", mission_id=mid, erreur="mission introuvable après exécution")
        resultat = lire_mission(mission)
        resultat.modele_demande = demande or ""
        return resultat

    async def _lancer_sous_surveillance(self, d: DemandeRole, mid: str, delai: int, *,
                                        couper_la_compaction: bool = False) -> tuple[dict[str, Any], ResultatRole | None]:
        """Lancer la mission et la surveiller : délai du rôle, et — pour un rôle qui écrit — aucun fichier modifié
        depuis `SANS_ECRITURE_S`. Rend `(réponse de lancement, arrêt)` ; l'arrêt est `None` quand la mission a rendu."""
        from backend.mission import routes as mission_routes

        surveiller = getattr(d.role, "ecrit", False) and SANS_ECRITURE_S > 0 and bool(d.workspace)
        marque = await asyncio.to_thread(derniere_ecriture, d.workspace) if surveiller else 0.0
        # La porte de fin (`porte_fin`) : une tâche du plan dont les livrables sont posés et immobiles est contrôlée par
        # Hermes OS, sans attendre que l'agent conclue.
        livrables = list((d.taches[0].get("livrables") or []) if (surveiller and len(getattr(d, "taches", None) or []) == 1
                                                                    and getattr(d, "par_tache", False)) else [])
        noms = list(getattr(d, "acceptation", None) or []) if surveiller else []
        avant = await asyncio.to_thread(porte_fin.instantane, d.workspace) if surveiller else {}
        marque_initiale, controle_fait, echec_porte, note_faite = marque, 0.0, "", marque
        compte_rouge, rouge_depuis = None, 0.0
        # Lancée après les instantanés : une écriture du tout début serait sinon prise pour l'état initial.
        tache = asyncio.ensure_future(mission_routes.start_mission(mid, detache=False))
        debut = lance_a = time.monotonic()
        actif_depuis = dernier_jeton = sonde = debut
        en_generation, prolonge = plafond_mural(d), False
        increment = plafond_increment(d)
        from backend.runtime import relais_agent as relais_agent_
        derniere_sonde = None
        while True:
            try:
                fini, _ = await asyncio.wait({tache}, timeout=SONDE_S if prolonge else
                                             min(SONDE_S, max(1.0, delai - (time.monotonic() - debut))))
            except asyncio.CancelledError:
                # `asyncio.wait` n'annule pas ce qu'il attend : sans ceci, annuler une tâche Jarvis laissait sa
                # mission tourner, et son slot occupé, sans plus personne pour la lire.
                # D'un seul bloc sous le bouclier : `Controleur.annuler` annule l'étape puis la tâche, et cette seconde
                # annulation tombait ici. Sans `cancel_mission`, la mission relançait des agents, tâche déclarée annulée
                # (2026-11-05 : deux agents vivants, 11 cœurs d'embedding, l'oreille passée de 0,4 à 1,8 s).
                async def arreter_et_annuler() -> None:
                    await self._arreter(tache, mid, d.travail_id)
                    await mission_routes.cancel_mission(mid)

                await asyncio.shield(arreter_et_annuler())
                raise
            if fini:
                return tache.result(), None
            maintenant = time.monotonic()
            # m9 du 2026-11-07 : le constructeur a reçu son premier jeton à 1747 s sur 1800, le briefing tenait la carte.
            if _carte_prise_ailleurs():
                attente = maintenant - sonde
                debut, actif_depuis, dernier_jeton = debut + attente, actif_depuis + attente, dernier_jeton + attente
            sonde = maintenant
            if maintenant - debut >= delai and en_generation and maintenant - debut < en_generation:
                portee = getattr(d, "portee_session", "")
                genere = relais_agent_.generation_sous(portee, lance_a) if portee else None
                if genere is not None and genere < delai:
                    if not prolonge:
                        logger.info("rôle %s du travail %s : %d s murales, %.0f s de génération sur %d : il continue",
                                    d.role.id, d.travail_id, maintenant - debut, genere, delai)
                        prolonge = True
                    continue
            if (maintenant - debut >= delai and increment and maintenant - debut < increment
                    and maintenant - actif_depuis < SANS_ECRITURE_S):
                portee = getattr(d, "portee_session", "")
                genere = relais_agent_.generation_sous(portee, lance_a) if portee else None
                if genere is not None and genere < delai:
                    if not prolonge:
                        logger.info("rôle %s du travail %s : %d s murales, %.0f s de génération sur %d, écrit encore : "
                                    "il continue", d.role.id, d.travail_id, maintenant - debut, genere, delai)
                        prolonge = True
                    continue
            if maintenant - debut >= delai:
                logger.warning("rôle %s du travail %s : délai de %d s dépassé, mission %s arrêtée",
                               d.role.id, d.travail_id, delai, mid)
                await self._arreter(tache, mid, d.travail_id)
                return {}, ResultatRole(statut="erreur", mission_id=mid,
                                        erreur=f"délai dépassé : {d.role.id} n'a pas rendu en {delai // 60} min"
                                               + (f" — dernier contrôle de Hermes OS : {echec_porte}" if echec_porte else ""))
            if couper_la_compaction and d.portee_session:
                from backend.runtime import relais_agent

                cle = relais_agent.compaction_de_la_portee(d.portee_session)
                if cle:
                    logger.warning("rôle %s du travail %s : %s compacte, mission %s arrêtée pour une session neuve",
                                   d.role.id, d.travail_id, cle, mid)
                    await self._arreter(tache, mid, d.travail_id)
                    try:
                        from backend.ral.adapters.sessions_de_mission import registre as sessions

                        # Fermée, pas seulement interrompue : le harnais plafonne les sessions vivantes (6).
                        await sessions().fermer(cle)
                    except Exception:  # noqa: BLE001 — la purge d'inactivité reste le filet
                        logger.warning("session %s non fermée", cle, exc_info=True)
                    if surveiller:
                        await asyncio.to_thread(porte_fin.noter_avancement, d.workspace, d.role.id, avant,
                                                {"raison": echec_porte} if echec_porte else None)
                    return {}, ResultatRole(statut="erreur", mission_id=mid, raison_blocage=COMPACTION,
                                            erreur="compaction évitée : session neuve")
            if not surveiller:
                continue
            m = await asyncio.to_thread(derniere_ecriture, d.workspace)
            if m > marque:
                marque, actif_depuis = m, maintenant
            if ((livrables or noms) and marque > marque_initiale and marque != controle_fait
                    and time.time() - marque >= porte_fin.STABLE_S):
                controle_fait = marque
                verdict = await asyncio.to_thread(porte_fin.controler, d.workspace, livrables, d.projet_id,
                                                  acceptation=self._tests_d_acceptation(d, noms) if noms else None)
                note_faite = marque
                await asyncio.to_thread(porte_fin.noter_avancement, d.workspace, d.role.id, avant, verdict)
                if verdict["ok"]:
                    logger.info("rôle %s du travail %s : porte de fin franchie (%s), mission %s close par Hermes OS",
                                d.role.id, d.travail_id, ", ".join(livrables or noms), mid)
                    await self._arreter(tache, mid, d.travail_id)
                    apres = await asyncio.to_thread(porte_fin.instantane, d.workspace)
                    return {}, ResultatRole(
                        statut="termine", mission_id=mid,
                        sortie=("STATUS: READY\n## Résumé\nIncrément conclu par la porte de fin de Hermes OS : "
                                "livrables présents, syntaxe valide"
                                + (", tests verts" if (verdict.get("tests") or {}).get("ran") else "") + "."),
                        verification=porte_fin.verification(avant, apres, verdict))
                if verdict["pret"]:
                    echec_porte = verdict["raison"]
                tests = verdict.get("tests") or {}
                compte = (tests.get("verts", 0), tests.get("rouges", 0)) if tests.get("ran") else None
                if compte != compte_rouge:
                    compte_rouge, rouge_depuis = compte, time.monotonic()
                if not presque_vert(compte):
                    compte_rouge = None
                continue
            if marque != note_faite and time.time() - marque >= porte_fin.STABLE_S:
                note_faite = marque
                await asyncio.to_thread(porte_fin.noter_avancement, d.workspace, d.role.id, avant)
            if compte_rouge and time.monotonic() - rouge_depuis >= STATIONNAIRE_S:
                # m2 du 2026-11-06 : 17 tests sur 18 verts dès 09:55, puis 29 min de Tiel à se battre contre un test faux. Ce qu'un
                # rôle ne fait pas bouger en cinq minutes, l'orchestrateur le fait arbitrer.
                logger.warning("rôle %s du travail %s : tests inchangés (%s), mission %s close par Hermes OS",
                               d.role.id, d.travail_id, compte_rouge, mid)
                await self._arreter(tache, mid, d.travail_id)
                apres = await asyncio.to_thread(porte_fin.instantane, d.workspace)
                return {}, ResultatRole(
                    statut="termine", mission_id=mid,
                    sortie=(f"STATUS: READY\n## Résumé\nIncrément arrêté par Hermes OS : {compte_rouge[1]} test(s) rouge(s) sans "
                            f"progrès depuis {STATIONNAIRE_S // 60} min. La suite se décide sur la mesure."),
                    verification=porte_fin.verification(avant, apres, {"ok": False, "tests": {"ran": True, "passed": False}}))
            produit = vivacite.avance(derniere_sonde, sonde := await asyncio.to_thread(vivacite.sonde))
            derniere_sonde = sonde
            # Le relais voit passer chaque octet, quel que soit le moteur : Strata ne dit pas à `/slots` ce qu'il décode.
            flux = relais_agent_.activite_sous(getattr(d, "portee_session", ""))
            if produit or (flux is not None and maintenant - flux < 2 * SONDE_S):
                dernier_jeton = maintenant
            # Le modèle décode encore : une longue génération n'est pas un blocage (grâce bornée).
            grace = vivacite.GRACE_MAX if maintenant - dernier_jeton < 2 * SONDE_S else 1.0
            if maintenant - actif_depuis >= SANS_ECRITURE_S * grace:
                logger.warning("rôle %s du travail %s : aucun fichier modifié depuis %d s, mission %s arrêtée",
                               d.role.id, d.travail_id, SANS_ECRITURE_S, mid)
                await self._arreter(tache, mid, d.travail_id)
                return {}, ResultatRole(statut="bloque", mission_id=mid, raison_blocage="sans_progression",
                                        erreur=f"{d.role.id} n'a modifié aucun fichier depuis "
                                               f"{SANS_ECRITURE_S // 60} min : arrêté par Hermes OS"
                                               + (f" — dernier contrôle de Hermes OS : {echec_porte}" if echec_porte else ""),
                                        verification=({"tests": {"ran": True, "passed": False}} if echec_porte else None))

    @staticmethod
    def _tests_d_acceptation(d: DemandeRole, noms: list[str]) -> Any:
        from backend.factory import acceptation, atelier

        return lambda: acceptation.executer(d.workspace, noms, d.projet_id or None, atelier.tester_acceptation)

    @staticmethod
    async def _arreter(tache: asyncio.Future, mid: str, travail_id: str = "") -> None:
        from backend.mission import routes as mission_routes

        await mission_routes.pause_mission(mid)
        tache.cancel()
        try:
            await tache
        except (asyncio.CancelledError, Exception):  # noqa: BLE001 — l'arrêt est voulu, son bruit n'importe pas
            pass
        # Mettre la mission en pause n'arrête pas le tour d'agent. Carnet (fact_964a5dc0666f, 2026-10-30) : le
        # constructeur de t4 coupé à 17:41 a continué d'écrire pendant la réparation (un `patch` refusé à 18:09, le
        # texte ayant bougé sous lui), et la réparation coupée à 18:11 générait encore à 18:13. Seul `session/cancel`,
        # émis par le transport qui porte le tour, l'atteint.
        if travail_id:
            await _interrompre_les_sessions(travail_id)

    async def annuler(self, mission_id: str) -> None:
        from backend.mission import routes as mission_routes

        await mission_routes.pause_mission(mission_id)


def lire_mission(mission: Any) -> ResultatRole:
    """Traduire une mission terminée en résultat de rôle."""
    noeuds = list(getattr(mission, "nodes", []) or [])
    non_executes = [n for n in noeuds if (n.result_summary or "").startswith("not executed:")]
    if noeuds and len(non_executes) == len(noeuds):
        # Le runtime n'a pas pu servir : attente de ressource, pas échec du modèle.
        return ResultatRole(statut="bloque", mission_id=mission.mission_id, raison_blocage="ressource",
                            erreur=non_executes[0].result_summary)
    echecs = [f"{n.title} : {n.result_summary}" for n in noeuds
              if getattr(n.status, "value", n.status) == "failed"]
    if len(noeuds) == 1:
        sortie = noeuds[0].resultat or ""
    else:
        sortie = "\n\n".join(f"### {n.title}\n{n.resultat}" for n in noeuds if n.resultat)
    modeles = sorted({n.model_used for n in noeuds if n.model_used})
    verification = (getattr(mission, "metadata", None) or {}).get("verification")
    statut = "termine"
    if echecs and not sortie:
        statut = "erreur"
    return ResultatRole(statut=statut, sortie=sortie, mission_id=mission.mission_id,
                        modele=", ".join(modeles), verification=verification,
                        erreur="; ".join(echecs)[:4000])
