"""Les routines de Hermes Agent, écrites sous Aegis (§9.3 Lot E, item 25).

## Ce qui était vrai avant

Le Cerveau listait les tâches planifiées de l'agent (`cron.manage list`,
`vue_agent.routines`) et ne pouvait rien y écrire. Et rien ne les
exécutait : le ticker de l'agent vit dans `hermes gateway` et `hermes
dashboard`, aucun des deux ne tourne sur Omarchy — dernier passage
consigné le 2026-09-23 (`~/.hermes/cron/ticker_last_success`). Une routine
créée aurait attendu pour toujours, sans une ligne d'erreur.

## Ce qu'une routine devient ici

Une consigne que **l'agent** exécute à heure fixe, sans opérateur devant
l'écran. C'est ce qui en fait un objet de sécurité : une routine est la
forme la plus simple de persistance — ce qu'une injection lue un jour
voudrait installer pour revenir chaque matin. D'où trois règles :

1. **Rien ne tourne sans accord humain.** Créer une routine, ou en
   approuver une venue d'ailleurs, passe par Aegis (`routine_agent`,
   validation obligatoire : l'agent détient le jeton d'API). L'accord est
   lié à l'**empreinte** de la définition — consigne entière, horaire,
   destination : une routine modifiée après coup n'est plus approuvée.
2. **Une routine non approuvée est suspendue avant chaque passage du
   ticker**, d'où qu'elle vienne — l'outil `cronjob` de l'agent, la CLI
   `hermes cron`, un tableau de bord. Suspendre retire une capacité :
   sans approbation, comme `retablir` dans `learning/boucle.py`.
3. **La définition reste sur la machine.** Pas de script, pas d'URL ni de
   fournisseur propres (ils contourneraient le relais d'inférence et son
   bail), pas d'autre destination que `local` (une destination est un
   canal de sortie), pas de modèle épinglé (le bail est pris pour le
   modèle de l'agent : llama-server n'en sert qu'un).

Hermes Agent reste propriétaire de son magasin (`~/.hermes/cron/jobs.json`)
: les écritures passent par `cron.manage`, l'API qu'il expose
(`demander_mutation`). La **lecture** de l'empreinte, elle, lit le fichier
en lecture seule : `cron.manage list` tronque la consigne à 100
caractères (`_format_job`), et une empreinte sur l'aperçu laisserait
passer toute modification au-delà.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("hermes_os.services.routines_agent")

ACTION_AEGIS = "routine_agent"

#: Déclarés à l'EventHub (`event_wiring.collect_known_topics`), qui jette en
#: silence tout topic inconnu : une suspension sans trace serait le pire
#: des deux silences.
ROUTINES_EVENTS = {
    "creee": "agent.routine.creee",
    "approuvee": "agent.routine.approuvee",
    "suspendue": "agent.routine.suspendue",
    "modifiee": "agent.routine.modifiee",
    "declenchee": "agent.routine.declenchee",
    "reprise": "agent.routine.reprise",
    "supprimee": "agent.routine.supprimee",
    "passage": "agent.routine.passage",
    # Un `hermes gateway`/`dashboard` apparu ou disparu (2026-10-02) : son
    # ticker ferait passer les routines hors bail.
    "ticker_tiers": "agent.routine.ticker_tiers",
    "briefing_pret": "agent.briefing.pret",
    "briefing_echec": "agent.briefing.echec",
}

#: Les champs **rédigés** d'une routine — ceux que l'empreinte couvre.
#: Copie de `cron.job_definition.JOB_DEFINITION_FIELDS` (hermes-agent) :
#: l'importer exigerait l'interpréteur de l'agent. Le reste du
#: enregistrement (prochain passage, compteurs) appartient au planificateur
#: et change à chaque passage sans rien changer à ce qui s'exécute.
CHAMPS_DEFINITION = (
    "name", "prompt", "skills", "skill", "model", "provider", "base_url",
    "script", "no_agent", "monitor_script", "monitor_url", "context_from",
    "schedule", "schedule_display", "deliver", "origin", "enabled_toolsets",
    "workdir", "attach_to_session", "reasoning_effort", "failure_deliver",
)

#: Ce qu'une routine approuvable ne porte pas, et pourquoi.
INTERDITS = {
    "script": "un script s'exécute hors de l'agent et de ses toolsets",
    "no_agent": "une routine sans agent n'est qu'un script",
    "monitor_script": "un script de surveillance s'exécute hors de l'agent",
    "monitor_url": "une URL surveillée est une sortie réseau hors pare-feu",
    "provider": "un fournisseur propre contourne le relais d'inférence et son bail",
    "base_url": "une URL propre contourne le relais d'inférence et son bail",
    "model": "le bail est pris pour le modèle de l'agent ; llama-server n'en sert qu'un",
    "workdir": "un dossier de travail n'est pas un workspace confié",
    "enabled_toolsets": "les toolsets viennent du profil gouverné, pas de la routine",
}
DESTINATIONS_PERMISES = ("", "local")

APPROUVEE, NON_APPROUVEE, MODIFIEE, HORS_POLITIQUE = (
    "approuvee", "non_approuvee", "modifiee", "hors_politique")

_verrou = threading.RLock()


class RoutineRefusee(ValueError):
    """Une demande que la politique refuse avant tout envoi."""


# ── Le magasin de l'agent, lu ──────────────────────────────────────────


def _hermes_home() -> Path:
    import os

    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def fichier_des_routines() -> Path:
    return _hermes_home() / "cron" / "jobs.json"


def routines_du_disque() -> dict[str, dict]:
    """Les routines telles que l'agent les a enregistrées, par identifiant.

    Lecture seule. Un fichier absent n'est pas une panne : aucune routine
    n'a encore été créée. Un fichier illisible en est une, et lève — le
    ticker ne doit pas conclure « rien à suspendre » d'un fichier qu'il
    n'a pas su lire."""
    chemin = fichier_des_routines()
    if not chemin.exists():
        return {}
    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    jobs = donnees.get("jobs", []) if isinstance(donnees, dict) else donnees
    if isinstance(jobs, dict):
        jobs = list(jobs.values())
    return {str(j.get("id")): j for j in jobs if isinstance(j, dict) and j.get("id")}


def empreinte(job: dict) -> str:
    definition = {k: job.get(k) for k in CHAMPS_DEFINITION}
    brut = json.dumps(definition, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(brut.encode()).hexdigest()


def ecart_de_politique(job: dict) -> str:
    """Pourquoi cette routine ne peut pas être approuvée, ou `""`."""
    for champ, raison in INTERDITS.items():
        if job.get(champ):
            return f"{champ} : {raison}"
    for champ in ("deliver", "failure_deliver"):
        if str(job.get(champ) or "") not in DESTINATIONS_PERMISES:
            return (f"{champ} = {job.get(champ)!r} : seule la destination locale est "
                    "permise, une autre est un canal de sortie")
    if not str(job.get("prompt") or "").strip() and not (job.get("skills") or job.get("skill")):
        return "routine sans consigne"
    return ""


def actif(job: dict) -> bool:
    return bool(job.get("enabled", True)) and job.get("state") not in (
        "paused", "completed", "removed", "failed")


# ── Le registre des approbations (Hermes OS) ───────────────────────────


def _fichier_registre() -> Path:
    from backend.core import etat

    return etat.chemin("routines", "approuvees.json")


def registre() -> dict[str, dict]:
    chemin = _fichier_registre()
    if not chemin.exists():
        return {}
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except ValueError:
        # Illisible : rien n'est approuvé. Le contraire ferait tourner des
        # routines sur la foi d'un fichier qu'on n'a pas su lire.
        logger.error("registre des routines illisible : %s", chemin)
        return {}


def _ecrire_registre(r: dict[str, dict]) -> None:
    chemin = _fichier_registre()
    provisoire = chemin.with_suffix(".tmp")
    provisoire.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    provisoire.replace(chemin)


def _enregistrer(job: dict, genre: str = "") -> None:
    with _verrou:
        r = registre()
        precedent = r.get(str(job["id"])) or {}
        r[str(job["id"])] = {"empreinte": empreinte(job), "nom": job.get("name") or "",
                             "genre": genre or precedent.get("genre", ""),
                             "approuvee_le": time.time()}
        _ecrire_registre(r)


def statut(job: dict, r: Optional[dict] = None) -> str:
    if ecart_de_politique(job):
        return HORS_POLITIQUE
    entree = (r if r is not None else registre()).get(str(job.get("id")))
    if entree is None:
        return NON_APPROUVEE
    return APPROUVEE if entree.get("empreinte") == empreinte(job) else MODIFIEE


def genre_de(job_id: str) -> str:
    return str((registre().get(job_id) or {}).get("genre") or "")


# ── Les écritures, par l'API de l'agent ────────────────────────────────


def _pont():
    from backend.api.routes.bridge import pont

    return pont()


def _tracer(topic: str, charge: dict) -> None:
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(topic, charge)
    except Exception:  # noqa: BLE001 - la trace ne défait pas l'écriture
        logger.debug("trace %s impossible", topic, exc_info=True)


def _cron(action: str, **params: Any) -> dict:
    """Une écriture demandée à l'agent. Lève sur un refus du runtime : un
    `200` sans effet lu comme un succès afficherait une routine qui
    n'existe pas."""
    reponse = _pont().demander_mutation("cron.manage", {"action": action, **params},
                                        timeout=60)
    if "error" in reponse:
        e = reponse["error"]
        raise RuntimeError(f"refus du runtime ({e.get('code')}): {e.get('message')}")
    resultat = reponse.get("result") or {}
    if resultat.get("success") is False:
        raise RuntimeError(f"refus du runtime : {resultat.get('error')}")
    return resultat


def _aegis():
    from backend.core.agent_registry import get_agent_registry

    return get_agent_registry().get("aegis")


def _accord(description: str, discriminants: tuple[tuple[str, str], ...]) -> Optional[dict]:
    """`None` si Aegis autorise ; sinon la réponse à rendre telle quelle.

    Même contrat que `/skills/installer` : le premier appel dépose la
    demande et n'écrit rien ; l'accord humain autorise la tentative
    identique suivante, une fois."""
    from backend.security.aegis_engine import ActionRequest, Verdict

    decision = _aegis().evaluate(ActionRequest(
        action_type=ACTION_AEGIS, description=description,
        requesting_agent="hermes-os.cockpit", discriminants=discriminants))
    if decision.verdict is Verdict.ALLOW:
        return None
    if decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION:
        return {"statut": "approbation_requise", "raison": decision.reason,
                "action_type": ACTION_AEGIS}
    return {"statut": "refusee", "raison": decision.reason}


def _sha(texte: str) -> str:
    return hashlib.sha256(texte.encode()).hexdigest()


def creer(nom: str, horaire: str, consigne: str, *, genre: str = "") -> dict:
    """Créer une routine, après l'accord d'Aegis sur ce nom, cet horaire et
    cette consigne — et rien d'autre : la routine part en destination
    locale, sans script, sans modèle épinglé."""
    nom, horaire, consigne = nom.strip(), horaire.strip(), consigne.strip()
    if not (nom and horaire and consigne):
        raise RoutineRefusee("nom, horaire et consigne sont requis")
    refus = _accord(
        f"Schedule an unattended Hermes Agent routine '{nom}' ({horaire}): {consigne[:300]}",
        (("operation", "creer"), ("nom", nom), ("horaire", horaire),
         ("consigne", _sha(consigne))))
    if refus is not None:
        return refus
    with _verrou:
        resultat = _cron("add", name=nom, schedule=horaire, prompt=consigne,
                         deliver="local")
        job_id = str(resultat.get("job_id") or (resultat.get("job") or {}).get("job_id") or "")
        job = routines_du_disque().get(job_id)
        if job is None:
            raise RuntimeError(f"l'agent a répondu sans routine relisible ({job_id or 'sans id'})")
        ecart = ecart_de_politique(job)
        if ecart:
            # L'agent a enregistré autre chose que ce qu'on a demandé : on
            # ne l'approuve pas, et le ticker la suspendra.
            raise RuntimeError(f"routine enregistrée hors politique : {ecart}")
        _enregistrer(job, genre)
    _tracer("agent.routine.creee", {"id": job_id, "nom": nom, "horaire": horaire,
                                     "genre": genre})
    return {"statut": "creee", "id": job_id, "prochain": job.get("next_run_at")}


def approuver(job_id: str) -> dict:
    """Approuver une routine venue d'ailleurs (ou modifiée), puis la
    reprendre. L'accord porte sur son empreinte du moment."""
    job = routines_du_disque().get(job_id)
    if job is None:
        raise RoutineRefusee(f"aucune routine {job_id}")
    ecart = ecart_de_politique(job)
    if ecart:
        raise RoutineRefusee(f"routine hors politique : {ecart}")
    refus = _accord(
        f"Approve unattended Hermes Agent routine '{job.get('name')}' "
        f"({job.get('schedule_display') or job.get('schedule')}): "
        f"{str(job.get('prompt') or '')[:300]}",
        (("operation", "approuver"), ("id", job_id), ("empreinte", empreinte(job))))
    if refus is not None:
        return refus
    with _verrou:
        _enregistrer(job)
        if not actif(job):
            _cron("resume", name=job_id)
    _tracer("agent.routine.approuvee", {"id": job_id, "nom": job.get("name")})
    return {"statut": "approuvee", "id": job_id}


#: Rendre une routine échue par la fonction de l'agent (`cron.jobs.trigger_job`), sans l'exécuter.
_DECLENCHER = ("import sys\nfrom cron.jobs import trigger_job\n"
               "sys.exit(0 if trigger_job(sys.argv[1]) else 3)")


def declencher(job_id: str) -> dict:
    """Lancer maintenant une routine **approuvée telle quelle**, par le ticker.

    L'agent ne rattrape une occurrence manquée que dans la moitié de sa période, 2 h au plus : remettre
    `next_run_at` à la main n'a fait « No jobs due » qu'à 3 h de retard (2026-10-23). `trigger_job` pose
    l'échéance à maintenant avec l'intention de lancement, et le ticker de Hermes OS passe la routine à la minute
    suivante, sous bail, par le relais, avec le profil gouverné. Jamais `hermes cron run` : il exécute dans le
    processus de l'appelant, hors relais, vers le fournisseur de la configuration personnelle."""
    import subprocess

    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig
    from backend.security.sous_processus import environnement_minimal

    job = routines_du_disque().get(job_id)
    if job is None:
        raise RoutineRefusee(f"aucune routine {job_id}")
    if statut(job) != APPROUVEE:
        raise RoutineRefusee("routine non approuvée telle quelle : l'approuver d'abord")
    config = HermesAgentCliConfig()
    with _verrou:
        r = subprocess.run([config.python_exe, "-c", _DECLENCHER, job_id], cwd=config.agent_root,
                           capture_output=True, text=True, timeout=60,
                           env=environnement_minimal({"HERMES_HOME": str(_hermes_home()),
                                                      "PYTHONUTF8": "1"}), encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"déclenchement refusé par l'agent (code {r.returncode}) : "
                           f"{(r.stderr or r.stdout).strip()[-300:]}")
    _tracer("agent.routine.declenchee", {"id": job_id})
    return {"statut": "declenchee", "id": job_id}


def modifier(job_id: str, *, consigne: Optional[str] = None,
             continuite: Optional[bool] = None) -> dict:
    """Modifier une routine par la commande d'édition de l'agent (le pont n'expose ni `edit` ni `update`).

    N'accorde rien : l'empreinte change, `faire_respecter` la suspend comme « modifiée » et seul
    `approuver` la reprend, sous Aegis. `continuite` : chaque passage reçoit la sortie du précédent."""
    import os
    import subprocess

    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig
    from backend.security.sous_processus import environnement_minimal

    job = routines_du_disque().get(job_id)
    if job is None:
        raise RoutineRefusee(f"aucune routine {job_id}")
    if consigne is None and continuite is None:
        raise RoutineRefusee("rien à modifier")
    config = HermesAgentCliConfig()
    commande = [config.python_exe, "-m", "hermes_cli.main", "cron", "edit", job_id]
    if consigne is not None:
        commande += ["--prompt", consigne]
    if continuite is not None:
        commande.append("--continuity" if continuite else "--no-continuity")
    with _verrou:
        r = subprocess.run(commande, cwd=config.agent_root, capture_output=True, text=True, timeout=60,
                           env=environnement_minimal({"HERMES_HOME": str(_hermes_home()),
                                                      "PYTHONUTF8": "1"}), encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"édition refusée par l'agent (code {r.returncode}) : "
                           f"{(r.stderr or r.stdout).strip()[-300:]}")
    _tracer("agent.routine.modifiee", {"id": job_id})
    return {"statut": "modifiee", "id": job_id}


def apres_accord(demande: dict) -> dict:
    """La suite d'un accord humain donné à `approuver`.

    L'accord n'autorise que « la tentative identique suivante », dans les quinze minutes. Le 2026-10-22,
    l'opérateur a accordé à 17 h 45 sans pouvoir recliquer avant l'expiration de 18 h : l'accord est mort
    inutilisé et le briefing du lendemain n'a pas tourné. Hermes OS refait lui-même la tentative identique,
    pour l'empreinte accordée seulement : si la routine a changé depuis la demande, `approuver` rédige une
    nouvelle demande au lieu de reprendre. Dans un fil à part : `approuver` attend l'agent (60 s au plus)."""
    if demande.get("status") != "approved":
        return {"suite": "aucune"}
    try:
        disc = json.loads(demande.get("discriminants") or "{}")
    except (TypeError, ValueError):
        disc = {}
    if disc.get("operation") == "creer":
        # Une automatisation proposée par Hermes OS et acceptée : la création identique reprend seule.
        def _creer() -> None:
            from backend.progres import repetitions

            try:
                repetitions.apres_accord(str(disc.get("nom") or ""), str(disc.get("horaire") or ""))
            except Exception as exc:  # noqa: BLE001 - l'opérateur peut toujours recliquer
                logger.warning("création de la routine « %s » après accord impossible : %s", disc.get("nom"), exc)

        threading.Thread(target=_creer, name="creation-routine", daemon=True).start()
        return {"suite": "routine_creee"}
    if disc.get("operation") != "approuver" or not disc.get("id"):
        return {"suite": "trace"}
    job_id = str(disc["id"])

    def _reprendre() -> None:
        try:
            resultat = approuver(job_id)
            logger.info("reprise de la routine %s après accord : %s", job_id, resultat.get("statut"))
        except Exception as exc:  # noqa: BLE001 - l'opérateur peut toujours recliquer
            logger.warning("reprise de la routine %s après accord impossible : %s", job_id, exc)

    threading.Thread(target=_reprendre, name=f"reprise-routine-{job_id}", daemon=True).start()
    return {"suite": "routine_reprise", "id": job_id}


def suspendre(job_id: str, raison: str = "suspendue depuis Hermes OS") -> dict:
    with _verrou:
        _cron("pause", name=job_id)
    _tracer("agent.routine.suspendue", {"id": job_id, "raison": raison})
    return {"statut": "suspendue", "id": job_id}


def reprendre(job_id: str) -> dict:
    """Reprendre une routine **approuvée telle quelle** ; sinon c'est
    `approuver` qu'il faut, avec son passage par Aegis."""
    job = routines_du_disque().get(job_id)
    if job is None:
        raise RoutineRefusee(f"aucune routine {job_id}")
    if statut(job) != APPROUVEE:
        raise RoutineRefusee("routine non approuvée telle quelle : l'approuver d'abord")
    with _verrou:
        _cron("resume", name=job_id)
    _tracer("agent.routine.reprise", {"id": job_id})
    return {"statut": "reprise", "id": job_id}


def supprimer(job_id: str) -> dict:
    with _verrou:
        _cron("remove", name=job_id)
        r = registre()
        if r.pop(job_id, None) is not None:
            _ecrire_registre(r)
    _tracer("agent.routine.supprimee", {"id": job_id})
    return {"statut": "supprimee", "id": job_id}


# ── Ce que le ticker demande ───────────────────────────────────────────


def faire_respecter(maintenant: Optional[float] = None) -> list[dict]:
    """Suspendre tout ce qui tournerait sans accord ; rendre les routines
    approuvées dont l'heure est venue.

    Appelée par le ticker avant chaque passage, sous le verrou des
    écritures : une routine créée par `creer` n'est jamais vue entre son
    enregistrement chez l'agent et son approbation ici."""
    maintenant = time.time() if maintenant is None else maintenant
    dues: list[dict] = []
    with _verrou:
        r = registre()
        for job_id, job in routines_du_disque().items():
            if not actif(job):
                continue
            s = statut(job, r)
            if s != APPROUVEE:
                raison = {HORS_POLITIQUE: f"hors politique — {ecart_de_politique(job)}",
                          MODIFIEE: "modifiée depuis son approbation",
                          NON_APPROUVEE: "jamais approuvée dans Hermes OS"}[s]
                try:
                    suspendre(job_id, raison)
                except Exception as exc:  # noqa: BLE001
                    # Pas suspendue : le ticker ne doit pas passer.
                    raise RuntimeError(f"routine {job_id} non approuvée et impossible "
                                       f"à suspendre : {exc}") from exc
                continue
            if _echeance(job) is not None and _echeance(job) <= maintenant:
                dues.append(job)
    return dues


def routine_proche(marge_s: float, maintenant: Optional[float] = None) -> bool:
    """Une routine active tombe-t-elle dans `marge_s` ? Une échéance passée compte : elle est due."""
    limite = (time.time() if maintenant is None else maintenant) + marge_s
    return any(actif(j) and (e := _echeance(j)) is not None and e <= limite for j in routines_du_disque().values())


def _echeance(job: dict) -> Optional[float]:
    from datetime import datetime

    brut = job.get("next_run_at")
    if not brut:
        return None
    try:
        return datetime.fromisoformat(str(brut)).timestamp()
    except ValueError:
        return None


def vue() -> dict:
    """Les routines, chacune avec son statut d'approbation et son dernier
    passage — pour le Cerveau."""
    from backend.runtime import ticker_routines

    try:
        disque = routines_du_disque()
        erreur = None
    except Exception as exc:  # noqa: BLE001 - dit, jamais « aucune routine »
        disque, erreur = {}, f"{type(exc).__name__}: {exc}"
    r = registre()
    elements = []
    for job_id, job in disque.items():
        horaire = job.get("schedule")
        elements.append({
            "id": job_id, "nom": job.get("name") or job_id,
            "horaire": job.get("schedule_display") or (
                horaire.get("display") if isinstance(horaire, dict) else horaire),
            "consigne": str(job.get("prompt") or ""),
            "active": actif(job), "etat": job.get("state"),
            "suspendue_pour": job.get("paused_reason"),
            "prochain": job.get("next_run_at"), "dernier": job.get("last_run_at"),
            "dernier_statut": job.get("last_status"), "derniere_erreur": job.get("last_error"),
            "approbation": statut(job, r), "ecart": ecart_de_politique(job),
            "genre": (r.get(job_id) or {}).get("genre", ""),
        })
    return {"disponible": erreur is None, "erreur": erreur, "elements": elements,
            "ticker": ticker_routines.etat()}


__all__ = ["ACTION_AEGIS", "ROUTINES_EVENTS", "APPROUVEE", "HORS_POLITIQUE", "MODIFIEE", "NON_APPROUVEE",
           "RoutineRefusee", "approuver", "creer", "ecart_de_politique", "empreinte",
           "faire_respecter", "registre", "reprendre", "routines_du_disque", "statut",
           "supprimer", "suspendre", "vue"]
