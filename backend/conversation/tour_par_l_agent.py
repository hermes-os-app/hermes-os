"""Un tour du chat confié à Hermes Agent, du bail à la réponse (sorti de `routes.py` le 2026-12-28)."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from fastapi.responses import StreamingResponse

from backend.conversation import (
    commandes as _commandes,
    points_de_retour as _points_de_retour,
    preparation as _preparation,
    preuve_des_dires as _preuve_des_dires,
)
from backend.conversation.attente_prevue import prevoir as _attente_prevue
from backend.core.audit_log import redact
from backend.core.event_hub import get_event_hub
from backend.memory import extraction_faits as _extraction_faits
from backend.security.masque_flux import MasqueDeTour
from . import ephemere as _ephemere, pannes, resume_fond as _resume_fond
from .chemin_du_tour import (
    _budget_du_tour,
    _consentir_au_cloud,
    _modele_du_chat,
    _raison_fr,
    _reglage_du_chat,
    _rendre_si_accorde,
    _role_et_tier_pour_modele,
    _servir_sous_bail,
)
from .contexte_du_tour import (
    CONSIGNE_MODE_PLAN,
    _amorce_du_chat,
    _connaissances_du_tour,
    _contexte_projet_du_tour,
    _empreintes_connaissances,
    _empreintes_projet,
    _identifiant_agent,
    _mode_terminal_du_projet,
    _plan_a_reprendre,
    _plan_du_resultat,
    _rattrapage_pour_l_agent,
    consigne_audit,
)
from .metriques_tour import debit_generation_mesure
from .trace_du_tour import (
    CHAT_EVENTS,
    _Annonce,
    _TraceDuTour,
    _charge_du_morceau,
    _fusionner,
    _inspection_harnais,
    _mesure_du_relais,
    _noms_des_competences,
)

logger = logging.getLogger("hermes_os.conversation.tour_par_l_agent")


async def _repondre_par_le_harnais(
    mgr, session_id: str, message: str, intent, model_messages,
    *, project_id: str, project_root: str, forced_role: str | None = None,
    reglages_ignores: tuple[str, ...] = (), resolution: Any = None,
    decision: Any = None, id_explication: str = "", cloud: Any = None, plan: bool = False, style: str = "", audit: bool = False,
):
    """Le même contrat NDJSON, servi par la session d'agent du projet.

    `cloud` (§9.4) : un `ModeleCloud` choisi par l'opérateur. Le tour
    demande d'abord l'accord (Aegis, `envoi_cloud`) dans le flux ;
    accordé, il est servi par une session d'agent à part, sur le
    fournisseur, sans bail ni llama-server ; refusé, il repasse en local
    sur `decision` — la décision locale que l'appelant a déjà prise — et un
    événement `routage` le dit au Cockpit, dont les en-têtes annonçaient
    le cloud.

    Écrit à côté du chemin direct plutôt qu'en le remplaçant : les deux
    doivent pouvoir coexister, parce qu'une conversation sans projet lié n'a
    rien à faire durer et que le chemin direct lui reste strictement
    meilleur.

    Ce qui est délibérément identique : la clôture d'historique passe par
    `mgr.finish_stream` dans un `finally`, donc une réponse partielle
    devient de l'historique réel même si l'utilisateur raccroche. La perdre
    désynchroniserait le tour suivant — le module de conversation croirait
    avoir dit ce que l'agent n'a jamais dit.

    `forced_role` porte le choix manuel de modèle du ModelPicker (HOS-075).
    Sans lui, cette route ignorait toujours ce choix et servait `standard`
    envers et contre tout : un opérateur qui sélectionnait `reasoning` dans
    l'Assistant voyait sa conversation rester sur `ornith-9b-256k` dès
    qu'un projet était lié à la session — c'est-à-dire dans le cas normal.
    Lève ``KeyError`` pour un rôle inconnu, même contrat que
    `ModelRouter.decision_for_role` : l'appelant la traduit en erreur 4xx
    plutôt que de retomber en silence sur le routage automatique.
    """
    from backend.conversation import harnais as _harnais
    from backend.runtime import relais_agent as _relais

    # `decision` vient de `_decision_du_harnais` (le routeur, depuis le
    # 2026-10-01). Sans elle — appelants internes et tests — le modèle de
    # session d'avant : choix manuel, `HERMES_MISSION_MODEL`, puis `standard`.
    if decision is not None:
        modele = decision.model
        role_effectif, tier_effectif = decision.role, decision.tier
        fenetre = int(decision.num_ctx or 0) or _harnais.fenetre_de(modele)
        raison = _raison_fr(decision.reason)
    else:
        modele = _modele_du_chat(forced_role)
        role_effectif, tier_effectif = _role_et_tier_pour_modele(modele, forced_role)
        fenetre = _harnais.fenetre_de(modele)
        raison = ("modèle choisi manuellement" if forced_role
                  else "conversation servie par le harnais")
    if cloud is not None:
        modele = cloud.identifiant
        role_effectif, tier_effectif = "cloud", "cloud"
        fenetre = 0
        raison = f"modèle cloud choisi manuellement ({cloud.service.nom}, par Hermes Agent)"
    from backend.core import audit_log
    from backend.core.audit_log import AuditEntry, Timer

    minuteur = Timer()
    erreur_flux: list[str] = []

    async def _corps() -> AsyncIterator[str]:
        nonlocal modele, role_effectif, tier_effectif, fenetre, raison
        recu: list[str] = []
        cloud_actif = None
        courrier_ferme = False
        if cloud is not None:
            issue: dict[str, Any] = {}
            async for ligne in _consentir_au_cloud(cloud, issue, project_id=project_id):
                yield ligne
            if issue.get("accorde"):
                cloud_actif = cloud
            else:
                # Refusé → local (décision de l'opérateur, 2026-09-29), sur
                # la décision locale déjà prise par le routeur.
                modele = decision.model
                role_effectif, tier_effectif = decision.role, decision.tier
                fenetre = int(decision.num_ctx or 0) or _harnais.fenetre_de(modele)
                raison = f"cloud non accordé ({issue.get('raison', '')}) : tour servi en local"
                yield json.dumps({"kind": "routage", "routage": {
                    "model": modele, "role": role_effectif, "tier": tier_effectif,
                    "reason": raison, "runtime": "hermes-agent-acp"}},
                    ensure_ascii=False) + "\n"
        # §9.1 : la session d'agent occupe la carte comme le chemin direct —
        # elle prend donc un bail, dans le corps et non avant : un client
        # parti avant la première ligne ne laisse ainsi aucun bail orphelin.
        from backend.quotidien import courriels_gestes
        from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler, pour_l_operateur

        ordo = get_execution_scheduler()
        bail = None
        if cloud_actif is None:
            # Les deux attentes d'avant le premier mot — la carte, puis le
            # chargement du modèle — dites au déroulé du tour : sans elles, un
            # chargement de 30 s ressemblait à un tour figé, le défaut que les
            # missions ont payé en « blocages silencieux ».
            yield json.dumps({"kind": "etape", "text": f"réservation de la carte pour {modele}"},
                             ensure_ascii=False) + "\n"
            await _preparation.laisser_la_place(modele)
            with pour_l_operateur():
                demande = asyncio.ensure_future(ordo.accorder_async(
                    model=modele, num_ctx=fenetre,
                    source="assistant:harnais", task_type=(
                        resolution.task_type if resolution is not None else ""),
                    decideur=("ModelRouter" if forced_role or decision is not None
                              else "rôle de session du harnais"),
                    raison=raison, attente_s=10.0, si_refus="servir"))
            try:
                # L'accord tourne dans un fil, qui finit même si le tour est
                # annulé pendant l'attente (jusqu'à 10 s) : le bail accordé à un
                # tour déjà parti doit être rendu, pas oublié.
                bail = await asyncio.shield(demande)
            except asyncio.CancelledError:
                demande.add_done_callback(_rendre_si_accorde(ordo))
                raise
            except BailRefuse as exc:
                mgr.finish_stream(session_id, "")
                yield json.dumps({"kind": "error", "session_id": session_id,
                                  "error": str(exc)}, ensure_ascii=False) + "\n"
                return
        # Incident du 2026-10-08 : un tour annulé depuis le téléphone pendant
        # le chargement d'Ornith a gardé son bail pour la nuit — le `finally`
        # du flux, plus bas, ne couvre que ce qui suit le premier mot. Une
        # annulation (CancelledError) ou un client parti (GeneratorExit, au
        # `yield`) n'est pas une `Exception` : sans ce filet, plus rien ne
        # rendait la carte, et le modèle ne se déchargeait plus.
        try:
            if cloud_actif is not None:
                # Le temps de ce tour, le courrier de l'opérateur ne se lit pas : un modèle en ligne est au bout.
                courriels_gestes.tour_en_ligne(True)
                courrier_ferme = True
            # Le modèle mis en service sous ce bail, *avant* le tour : l'agent
            # appelle llama-server lui-même, et rien d'autre ne le démarrait.
            # Mesuré le 2026-09-30, backend fraîchement relancé : 310 s de
            # silence (trois tentatives de l'agent sur un port vide), puis
            # « Connection error » rendu comme une réponse. Les missions le
            # font depuis le 2026-09-29 (`_servir_pour_l_agent`) ; le chat par
            # le harnais l'avait oublié. Et le tour ne démarre qu'ici, jamais
            # avant le bail : lancé plus tôt, il frappait llama-server sans
            # bail (§9.1).
            if cloud_actif is None:
                yield json.dumps({"kind": "etape", "text": f"mise en service de {modele} "
                                                           f"({fenetre:,} jetons de contexte)".replace(",", " "),
                                  "attente_s": await asyncio.to_thread(_attente_prevue, modele, session_id)},
                                 ensure_ascii=False) + "\n"
                try:
                    await _servir_sous_bail(bail, modele, fenetre)
                except Exception as exc:  # noqa: BLE001 - dit, jamais avalé
                    ordo.liberer(bail)
                    mgr.finish_stream(session_id, "")
                    yield json.dumps({"kind": "error", "session_id": session_id,
                                      "error": f"modèle {modele!r} non servi : {exc}"},
                                     ensure_ascii=False) + "\n"
                    return
            cle_agent = _harnais.cle_de(project_id, session_id) + (_harnais.SUFFIXE_PLAN if plan else _harnais.SUFFIXE_AUDIT if audit else "")
            if cloud_actif is not None:
                from backend.ral import cloud_par_agent as _cloud

                cle_agent = _cloud.cle_de_session(cle_agent)
            from .routes import _oublier_ephemere

            _ephemere.armer_oubli(session_id, _oublier_ephemere)
            rattrapage = _rattrapage_pour_l_agent(mgr, session_id, _identifiant_agent(cle_agent))
            amorce = (_amorce_du_chat(project_id, en_ligne=cloud_actif is not None, session_id=session_id,
                                      sans=_ephemere.consignes_retirees(session_id))
                      + _plan_a_reprendre(mgr, session_id))
            if plan:
                amorce += CONSIGNE_MODE_PLAN
            elif audit:
                amorce += await asyncio.to_thread(consigne_audit, project_root)
            if project_root:
                from backend.conversation import bilan_atelier as _bilan

                amorce += _bilan.pour_l_agent(await asyncio.to_thread(
                    _bilan.bilan, project_root, _mode_terminal_du_projet(project_id)))
            inspection = _inspection_harnais(message, rattrapage, amorce, project_id)
            # Le réglage de raisonnement passe par le relais, que l'agent ne
            # traverse pas quand il parle au fournisseur.
            reglage = _reglage_du_chat(decision, modele) if cloud_actif is None else None
            inspection["reglage_raisonnement"] = reglage
            # Juste avant la question : posée plus haut, le rattrapage la recouvrait et l'agent recopiait
            # l'heure fausse de sa réponse précédente (19:30 à 15:47, le 2026-11-05).
            demande = _commandes.preparer(
                message, natives=[c.get("name", "") for c in _harnais.commandes_de(project_id, session_id)]
                if message.lstrip().startswith("/") else (), competences=_noms_des_competences)
            question = f"{_preuve_des_dires.horloge()}\n\n{demande.texte}{style}"
            # Un dossier cité que l'agent ne voit pas (2026-12-23) : l'écran propose de l'ouvrir, et l'agent sait
            # que c'est un accès qui manque. Sans cela, il répondait « ce projet n'existe pas sur cette machine ».
            if cloud_actif is None and _mode_terminal_du_projet(project_id) != "local_aegis":
                # Corrigée le 2026-12-24 : « dis-le en une phrase, sans chercher à les ouvrir » interdisait `fichiers.ecrire`.
                from backend.security import dossiers_lecture as _dossiers

                cites = await asyncio.to_thread(_dossiers.a_proposer, message, project_root or "")
                if cites:
                    yield json.dumps({"kind": "acces_dossier", "dossiers": cites}, ensure_ascii=False) + "\n"
                    question += ("\n\n[Hermes OS : ton terminal ne voit pas "
                                 + ", ".join(f"`{d['chemin']}`" for d in cites)
                                 + ", qui existe pourtant. Pour un fichier précis, appelle `fichiers.lire` ou `fichiers.ecrire` par "
                                 "`mcp__hermes_ollama__cockpit_do` : l'opérateur verra la question. Pour explorer tout le dossier, l'écran "
                                 "lui propose de l'ouvrir : dis-le en une phrase.]")
            texte_du_tour = f"{rattrapage}\n\n{question}" if rattrapage else question
            # Le contexte de l'espace projet (lot 6) : la session d'agent garde
            # son historique, il n'est donc renvoyé que s'il a changé depuis
            # la dernière injection *dans cette session d'agent* — une session
            # neuve le reçoit, une consigne modifiée aussi.
            texte_projet, rapport_projet = _contexte_projet_du_tour(project_id)
            if texte_projet:
                agent_id = _identifiant_agent(cle_agent) or cle_agent
                deja = _empreintes_projet(mgr, session_id)
                if deja.get(agent_id) != rapport_projet.get("empreinte"):
                    texte_du_tour = f"{texte_projet}\n\n{texte_du_tour}"
                    deja[agent_id] = rapport_projet.get("empreinte")
                    rapport_projet["envoye_ce_tour"] = True
                else:
                    rapport_projet["envoye_ce_tour"] = False
                    rapport_projet["note"] = "déjà dans l'historique de la session d'agent, inchangé"
            inspection["projet_injecte"] = rapport_projet or None
            # Knowledge (2026-10-16) : la mémoire durable et les notes
            # Obsidian pertinentes pour ce message, bornées, marquées non
            # fiables, avec leur provenance. Même règle d'envoi que le
            # contexte projet : pas deux fois le même paquet à la même
            # session d'agent.
            # Une éphémère ne lit aucun souvenir, et la trace « pourquoi » garderait sa question.
            texte_savoir, rapport_savoir = ("", {}) if _ephemere.est_ephemere(session_id) else await asyncio.to_thread(
                _connaissances_du_tour, message, project_id,
                "cloud" if cloud_actif is not None else "local")
            if texte_savoir:
                agent_id = _identifiant_agent(cle_agent) or cle_agent
                deja = _empreintes_connaissances(mgr, session_id)
                if deja.get(agent_id) != rapport_savoir.get("empreinte"):
                    texte_du_tour = f"{texte_savoir}\n\n{texte_du_tour}"
                    deja[agent_id] = rapport_savoir.get("empreinte")
                    rapport_savoir["envoye_ce_tour"] = True
                else:
                    rapport_savoir["envoye_ce_tour"] = False
            inspection["connaissances_injectees"] = rapport_savoir or None
            if demande.nue:
                # `/compress` ne vaut qu'en tête du message : tout ce qui précède en ferait une phrase.
                texte_du_tour = demande.texte
            if cloud_actif is not None:
                # Le pare-feu de données sur ce que Hermes OS transmet ; un
                # refus ferme le tour, il ne le bascule pas en local : le
                # consentement donné portait sur un envoi qui n'aura pas lieu.
                racines = (project_root,) if project_root else ()
                texte_du_tour, refus = _cloud.filtrer(texte_du_tour, racines=racines)
                amorce, refus_amorce = (_cloud.filtrer(amorce, racines=racines)
                                        if amorce else ("", ""))
                if refus or refus_amorce:
                    mgr.finish_stream(session_id, "")
                    yield json.dumps({"kind": "error", "session_id": session_id,
                                      "error": f"rien n'est parti au cloud : {refus or refus_amorce}"},
                                     ensure_ascii=False) + "\n"
                    return
                yield json.dumps({"kind": "etape", "text": f"envoi à {cloud_actif.service.nom} "
                                                           f"({cloud_actif.modele}) par Hermes Agent"},
                                 ensure_ascii=False) + "\n"
            avant = _relais.consommation(cle_agent)
            debut_du_tour = time.monotonic()
            # Pour la couche des tours (`tours.py`), jamais pour le client :
            # la clé de relais de cette session d'agent, pour lire chaque
            # appel de modèle tel que llama-server l'a compté, pendant le
            # tour et non seulement à sa fin.
            from backend.conversation.compaction import seuil_agent

            seuil = await asyncio.to_thread(seuil_agent, modele or "", int(fenetre or 0))
            yield json.dumps({"kind": "_sonde_relais", "cle": cle_agent, "modele": modele,
                              "fenetre": fenetre, "seuil_compaction": seuil},
                             ensure_ascii=False) + "\n"
            flux, verdict = await _harnais.repondre(
                texte_du_tour,
                project_id=project_id, project_root=project_root,
                modele=(cloud_actif.pour_l_agent if cloud_actif is not None else modele),
                amorce=amorce,
                delai=_budget_du_tour(), conversation_id=session_id,
                # Le réglage de raisonnement de la décision, appliqué par le
                # relais à chaque requête de l'agent pendant ce tour.
                bail=bail, reglage=reglage,
                **({"cle": cle_agent, "exiger_modele": True} if cloud_actif is not None
                   else {"cle": cle_agent} if plan or audit else {}))
            # §9.3 Lot C item 17 : une clé recopiée par le modèle arrive en
            # morceaux qu'aucun motif ne reconnaît seuls. Le masque retient
            # jusqu'à une coupe sûre ; `recu` garde le texte brut (historique,
            # modèle) — le masquage est à l'émission.
            masque = MasqueDeTour()

            def _emettre(kind: str, texte: str) -> str:
                # Même copie pour les observateurs que le chemin direct : un
                # projet lié est le cas normal, la figure doit le voir aussi.
                get_event_hub().publish(CHAT_EVENTS["token"], {
                    "session_id": session_id, "agent": "hermes_agent",
                    "kind": kind, "text": texte,
                })
                return json.dumps({"kind": kind, "text": texte}, ensure_ascii=False) + "\n"

            trace = _TraceDuTour()
            plan_du_tour: dict[str, Any] = {}
            livraison: dict[str, Any] = {}
            point_du_tour = (await asyncio.to_thread(_points_de_retour.poser, project_root, message[:72])
                             if project_root else "")
            # Les écritures Omarchy de l'agent passent par MCP et attendent
            # l'opérateur sans pouvoir l'annoncer à ce tour : le tour les voit
            # passer et retrouve leur demande (`accords_omarchy`).
            from backend.conversation import accords_omarchy as _accords_omarchy

            annonces_omarchy: asyncio.Queue = asyncio.Queue()
            veilles: list[asyncio.Task] = []

            def _annoncer_omarchy(kind: str, charge: dict[str, Any]) -> None:
                annonces_omarchy.put_nowait(_Annonce(kind=kind, text="", tool_calls=[charge]))

        except BaseException:
            ordo.liberer(bail)
            # Et la conversation ne reste pas « processing » pour toujours
            # (mesuré : conv_3bbd95d12808, coupée en plein chargement).
            try:
                mgr.finish_stream(session_id, "")
            except Exception:  # noqa: BLE001 — ne masque pas l'annulation
                logger.debug("fin de flux après annulation non écrite", exc_info=True)
            raise
        try:
            async for morceau in minuteur.measure_events(_fusionner(flux, annonces_omarchy)):
                trace.noter(morceau.kind, morceau.tool_calls, morceau.text or "")
                plan_recu = _plan_du_resultat(morceau.kind, morceau.tool_calls, plan_du_tour)
                if plan_recu:
                    plan_du_tour = plan_recu
                    yield json.dumps({"kind": "plan", "plan": redact(plan_recu)}, ensure_ascii=False) + "\n"
                if morceau.kind == "tool_calls":
                    for appel in morceau.tool_calls or []:
                        fonction = (appel or {}).get("function") or {}
                        if _accords_omarchy.cible_attendue(str(fonction.get("name") or ""),
                                                           fonction.get("arguments") or {}):
                            veilles.append(asyncio.create_task(_accords_omarchy.veiller(
                                str(fonction.get("name") or ""), fonction.get("arguments") or {},
                                _annoncer_omarchy)))
                if morceau.kind == "content":
                    recu.append(morceau.text)
                for kind, texte in masque.recevoir(morceau.kind, morceau.text):
                    yield _emettre(kind, texte)
                if morceau.kind in MasqueDeTour.FLUX:
                    continue
                payload_out: dict[str, Any] = {"kind": morceau.kind,
                                               "text": redact(morceau.text)}
                # Meme contrat que le chemin direct (lignes ~628-630) : un
                # appel d'outil reel (G-43/G-44) porte des donnees
                # structurees qu'aucun client ne peut reconstruire depuis
                # `text` seul.
                if morceau.tool_calls:
                    # `Morceau.tool_calls` porte toute charge structuree du
                    # harnais (G-43/G-44), pas seulement les appels d'outils —
                    # "commandes" (HOS-138 bis) y range la liste des slash
                    # commands. La cle du fil doit dire ce qu'elle porte.
                    cle, valeur = _charge_du_morceau(morceau.kind, morceau.tool_calls)
                    # §9.3 Lot C item 17 : masqué à l'émission, pas à la
                    # source. L'agent a lu le fichier et doit pouvoir s'en
                    # servir ; c'est l'écran — et quiconque partage le
                    # Cockpit par tunnel — qui n'a pas à voir la clé.
                    payload_out[cle] = redact(valeur)
                yield json.dumps(payload_out, ensure_ascii=False) + "\n"
            for kind, texte in masque.vider():
                yield _emettre(kind, texte)
        except Exception as exc:  # coupure en cours : on garde ce qui est arrivé
            logger.warning("flux de conversation par le harnais interrompu",
                           exc_info=True)
            erreur_flux.append(pannes.dire(exc))
            for kind, texte in masque.vider():
                yield _emettre(kind, texte)
            yield json.dumps({"kind": "error",
                              "error": pannes.dire(exc)},
                             ensure_ascii=False) + "\n"
        finally:
            if courrier_ferme:
                courriels_gestes.tour_en_ligne(False)
            for veille in veilles:
                veille.cancel()
            ordo.liberer(bail)
            reponse = "".join(recu)
            mesure = _mesure_du_relais(avant, _relais.consommation(cle_agent), minuteur)
            inspection["mesure"] = mesure
            trace.verifier_sur_disque(project_root)
            if point_du_tour:
                livraison = {"point": point_du_tour, **(await asyncio.to_thread(
                    _points_de_retour.ecart, project_root, point_du_tour))}
            from backend.knowledge.compilateur import souvenirs_montres

            souvenirs_lus = souvenirs_montres(rapport_savoir)
            sans_outil = _preuve_des_dires.dire_sans_outil(reponse, trace.outils)
            malgre = _preuve_des_dires.dire_malgre_echec(reponse, trace.panne)
            echec_tu = {"phrase": malgre, "panne": trace.panne} if malgre else None
            relues = await asyncio.to_thread(_preuve_des_dires.references, reponse, project_root) if audit else None
            _ephemere.noter_session_agent(session_id, _identifiant_agent(cle_agent))
            position_reponse = mgr.finish_stream(session_id, reponse, metadata={
                "model": modele, "intent": intent.intent.value,
                "runtime": "hermes-agent-acp", "role": role_effectif,
                # La session d'agent qui a produit cette réponse : ce que
                # `_rattrapage_pour_l_agent` lit au tour suivant.
                "agent_session": _identifiant_agent(cle_agent),
                **({"cloud": cloud_actif.service.identifiant} if cloud_actif is not None else {}),
                **trace.metadata(),
                **({"livraison": livraison} if livraison else {}),
                **({"plan": plan_du_tour} if plan_du_tour else {}),
                **({"sans_outil": sans_outil} if sans_outil else {}),
                **({"echec_tu": echec_tu} if echec_tu else {}),
                **({"references": relues} if relues else {}),
                **({"souvenirs": souvenirs_lus} if souvenirs_lus else {}),
                **({"task_type": resolution.task_type,
                    "task_type_source": resolution.source}
                   if resolution is not None else {}),
            })
            # Même suite que le chemin direct. Oubliées ici jusqu'au
            # 2026-09-30 : une conversation servie par Hermes Agent
            # n'alimentait ni le résumé (utile dès qu'on repasse en direct,
            # qui relit l'historique) ni l'extraction de faits du Lot B.
            _resume_fond.planifier(mgr, session_id)
            _extraction_faits.planifier(mgr, session_id)
            # Le journal d'audit, comme le chemin direct : sans lui, les
            # tours servis par Hermes Agent — le cas par défaut — manquaient
            # aux « Latences mesurées » et à `/logs/latency`.
            resultat = ("failed" if erreur_flux
                        else "empty" if minuteur.fragments_contenu == 0 else "success")
            appels_du_tour = _relais.appels_depuis(cle_agent, debut_du_tour) if cle_agent else []
            try:
                with audit_log.open_session() as s_audit:
                    audit_log.record(s_audit, AuditEntry(
                        agent="hermes_agent", request=_ephemere.DEMANDE_TUE if _ephemere.est_ephemere(session_id) else message[:500],
                        session_id=session_id, result=resultat,
                        error=erreur_flux[0] if erreur_flux else None,
                        routing_decision={
                            "task_type": resolution.task_type if resolution is not None else "",
                            "model_selected": modele, "role": role_effectif,
                            "tier": tier_effectif, "reason": raison,
                            "runtime": "hermes-agent-acp",
                            "switch_cost_s": getattr(decision, "switch_cost_s", None),
                            "decision_id": id_explication,
                        },
                        duration_ms=minuteur.duration_ms, first_token_ms=minuteur.first_token_ms,
                        first_thinking_ms=minuteur.first_thinking_ms,
                        # Comptés par llama-server quand le relais les a vus,
                        # sinon rien : des fragments de flux ne sont pas des
                        # jetons. Le débit est celui de la génération pure
                        # (timings de chaque appel), pas celui du tour — qui
                        # inclut les outils (`metriques_tour`, 2026-10-14).
                        tokens_used=mesure.get("completion_tokens"),
                        tokens_per_second=debit_generation_mesure(appels_du_tour),
                    ))
            except Exception:
                logger.warning("journal d'audit du tour (harnais) non écrit", exc_info=True)

        # `inputTokens` est **cumulatif** sur la session, pas une occupation
        # de fenêtre : le lire comme telle affichait 133 687 là où l'agent
        # déclarait 29 176 sur 131 072. On garde donc ici la même estimation
        # que le chemin direct, qui porte sur ce tour et sur rien d'autre.
        caracteres = sum(len(m.get("content", "")) for m in model_messages)
        yield json.dumps({
            "kind": "done", "session_id": session_id,
            "livraison": livraison or None, "plan": plan_du_tour or None,
            "sans_outil": sans_outil or None,
            "echec_tu": echec_tu,
            "references": relues,
            "souvenirs": souvenirs_lus or None,
            "intent": {"type": intent.intent.value,
                       "confidence": intent.confidence,
                       "domain": intent.domain},
            "context": {"used_tokens_estimate": max(1, (caracteres + len(reponse)) // 4),
                        "window": fenetre,
                        # Ce que la fenêtre de l'agent portait au dernier appel
                        # du tour, compté par llama-server — 0 s'il n'a rien vu.
                        "used_tokens_mesure": _relais.derniere_entree(cle_agent)
                        if mesure.get("appels_modele") else 0},
            "resume": _resume_fond.etat(mgr, session_id),
            "runtime": "hermes-agent-acp",
            "message_index": position_reponse,
            "inspection": inspection,
            "fichiers": trace.fichiers,
        }, ensure_ascii=False) + "\n"

    return StreamingResponse(_corps(), media_type="application/x-ndjson",
                             headers={
                                 "X-Hermes-Session": session_id,
                                 "X-Hermes-Model": modele,
                                 "X-Hermes-Tier": tier_effectif,
                                 "X-Hermes-Role": role_effectif,
                                 "X-Hermes-Reason": quote(raison),
                                 "X-Hermes-Decision-Id": id_explication,
                                 "X-Hermes-Thinking": str(bool(
                                     getattr(decision, "thinking", False))).lower(),
                                 "X-Hermes-Intent": intent.intent.value,
                                 # Ce qui n'a pas pu s'appliquer : un tour
                                 # sans décision (appelants internes) garde
                                 # le réglage propre de l'agent.
                                 "X-Hermes-Reasoning-Ignored": ",".join(reglages_ignores),
                                 "Cache-Control": "no-cache",
                                 "X-Hermes-Runtime": "hermes-agent-acp",
                                 **({"X-Hermes-Task-Type": resolution.task_type,
                                     "X-Hermes-Task-Source": resolution.source,
                                     "X-Hermes-Task-Explanation": quote(resolution.explanation)}
                                    if resolution is not None else {}),
                             })
