"""Controlled lifecycle management for the local Hermes OS service stack.

This module deliberately exposes a tiny, fixed service vocabulary. HTTP callers
choose a logical service id and an action; they never provide a systemd unit,
command, argument, shell expression, or PID. systemd --user remains the process
supervisor and therefore the authority on lifecycle state.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ServiceId(StrEnum):
    BACKEND = "backend"
    FRONTEND = "frontend"
    COMFYUI = "comfyui"
    LAYA = "laya"
    DECIDE = "decide"
    EMBEDDING = "embedding"
    RESUME = "resume"
    HERMES_AGENT = "hermes_agent"
    HERMES_AGENT_DESKTOP = "hermes_agent_desktop"


class ServiceAction(StrEnum):
    START = "start"
    RESTART = "restart"
    STOP = "stop"


@dataclass(frozen=True)
class ServiceSpec:
    id: ServiceId
    label: str
    unit: str
    optional: bool = False


@dataclass(frozen=True)
class ServiceState:
    id: ServiceId
    label: str
    unit: str
    load_state: str
    active_state: str
    sub_state: str
    main_pid: int | None
    controllable: bool
    optional: bool
    error: str | None = None

    @property
    def active(self) -> bool:
        return self.active_state == "active"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id.value,
            "label": self.label,
            "unit": self.unit,
            "load_state": self.load_state,
            "active_state": self.active_state,
            "sub_state": self.sub_state,
            "main_pid": self.main_pid,
            "active": self.active,
            "controllable": self.controllable,
            "optional": self.optional,
            "error": self.error,
        }


@dataclass(frozen=True)
class ServiceActionResult:
    id: ServiceId
    action: ServiceAction
    ok: bool
    state: ServiceState
    error: str | None = None
    #: Vrai quand l'action vise le processus qui répond (le backend) : elle est
    #: déléguée à une minuterie systemd et le résultat n'est pas encore observable.
    planned: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = self.state.to_dict()
        data.update(
            {
                "action": self.action.value,
                "ok": self.ok,
                "planned": self.planned,
                "error": self.error or self.state.error,
            }
        )
        return data


# Unit names are deployment details, not user input. They are resolved when a
# controller is instantiated so tests and deployments can provide explicit
# service names without changing the public HTTP vocabulary.
def _unit(env_name: str, default: str) -> str:
    value = os.environ.get(env_name, "").strip()
    return value or default


def _build_specs() -> dict[ServiceId, ServiceSpec]:
    return {
        ServiceId.BACKEND: ServiceSpec(
            ServiceId.BACKEND,
            "Moteur de Hermes OS",
            _unit("HERMES_OS_BACKEND_UNIT", "hermes-os-backend.service"),
        ),
        ServiceId.FRONTEND: ServiceSpec(
            ServiceId.FRONTEND,
            "Écran de Hermes OS",
            _unit("HERMES_OS_FRONTEND_UNIT", "hermes-os-frontend.service"),
        ),
        ServiceId.COMFYUI: ServiceSpec(
            ServiceId.COMFYUI,
            "ComfyUI, rendus du Studio",
            _unit("HERMES_OS_COMFYUI_UNIT", "hermes-os-comfyui.service"),
            optional=True,
        ),
        ServiceId.LAYA: ServiceSpec(
            ServiceId.LAYA,
            "Aiguillage Laya",
            _unit("HERMES_OS_LAYA_UNIT", "hermes-os-laya.service"),
            optional=True,
        ),
        # Le classifieur de routage System 1 qui tourne réellement (GLiNER2.5-
        # Decide). Piloté par sa socket depuis le 2026-11-12 : le service ne tourne
        # que pendant qu'il sert, et « Démarrer » sur le service seul le verrait
        # arrêté aussitôt (`StopWhenUnneeded`).
        # Il manquait ici : seul « Laya » (désactivé, arrêté) figurait dans
        # l'écran des services, et « Démarrer tout » ne rendait jamais Decide.
        ServiceId.DECIDE: ServiceSpec(
            ServiceId.DECIDE,
            "Aiguillage des demandes",
            _unit("HERMES_OS_DECIDE_UNIT", "hermes-os-decide.socket"),
            optional=True,
        ),
        ServiceId.EMBEDDING: ServiceSpec(
            ServiceId.EMBEDDING,
            "Recherche par le sens",
            _unit("HERMES_OS_EMBEDDING_UNIT", "hermes-os-embedding.socket"),
            optional=True,
        ),
        ServiceId.RESUME: ServiceSpec(
            ServiceId.RESUME,
            "Résumé des conversations",
            _unit("HERMES_OS_RESUME_UNIT", "hermes-os-resume.socket"),
            optional=True,
        ),
        ServiceId.HERMES_AGENT: ServiceSpec(
            ServiceId.HERMES_AGENT,
            "Page de Hermes Agent",
            _unit("HERMES_AGENT_DASHBOARD_UNIT", "hermes-agent-dashboard.service"),
        ),
        ServiceId.HERMES_AGENT_DESKTOP: ServiceSpec(
            ServiceId.HERMES_AGENT_DESKTOP,
            "Application Hermes Agent",
            _unit("HERMES_AGENT_DESKTOP_UNIT", "hermes-agent-desktop.service"),
            optional=True,
        ),
    }


# ── Windows ──────────────────────────────────────────────────────────────
# Les memes services, portes par les taches planifiees de `installer.windows`. « Actif » se lit dans la table des ports du
# systeme, comme `comfyui.pid_du_serveur` : essayer un port ferme coute deux secondes sous Windows, et l'ecran relit souvent.
_TACHES = "\\HermesOS\\"
_PARTAGEE = "petits-modeles"  # une seule tache pour trois services : on les voit, on ne les arrete pas un a un
_WINDOWS: dict[ServiceId, tuple[str, int]] = {
    ServiceId.BACKEND: ("backend", 8000),
    ServiceId.FRONTEND: ("frontend", 3000),
    ServiceId.EMBEDDING: (_PARTAGEE, 8095),
    ServiceId.RESUME: (_PARTAGEE, 8096),
    ServiceId.DECIDE: (_PARTAGEE, 8099),
    ServiceId.COMFYUI: ("comfyui", 8188),
}
#: ComfyUI ouvre son port apres avoir charge ses noeuds : jusque-la, « demarrage… » et non « arrete ».
_DEMARRAGE_WINDOWS_S = 150.0


def _ports_ecoutes() -> dict[int, int]:
    import psutil

    return {c.laddr.port: c.pid or 0 for c in psutil.net_connections(kind="tcp") if c.status == psutil.CONN_LISTEN and c.laddr}


def _tache(verbe: str, nom: str) -> tuple[int, str]:
    r = subprocess.run(["schtasks", verbe, "/tn", _TACHES + nom], capture_output=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode, (r.stderr or r.stdout).decode("oem", errors="replace").strip()


class ServiceController:
    """Stateless facade over systemd --user for the Hermes OS local stack (scheduled tasks on Windows)."""

    # Laya et Embedding avaient leur ServiceSpec depuis 829cc58 et G-46,
    # mais n'étaient pas ici : Runtime & ressources ne les montrait pas et
    # « Démarrer tout » ne les démarrait pas, alors qu'ils tournaient (tour
    # des vues, 2026-09-28). Après le frontend, pour que STOP_ORDER les
    # arrête avant le backend — c'est lui qui exécute la boucle d'arrêt.
    START_ORDER = (
        ServiceId.BACKEND,
        ServiceId.FRONTEND,
        ServiceId.EMBEDDING,
        ServiceId.RESUME,
        ServiceId.DECIDE,
        ServiceId.LAYA,
        ServiceId.HERMES_AGENT,
        ServiceId.HERMES_AGENT_DESKTOP,
        ServiceId.COMFYUI,
    )
    STOP_ORDER = tuple(reversed(START_ORDER))

    #: Délai laissé à la réponse HTTP pour partir avant que le backend ne soit
    #: arrêté par la minuterie qui le vise lui-même.
    SELF_DELAY_S = 2

    def __init__(self, *, timeout_s: float = 20.0) -> None:
        self._timeout_s = timeout_s
        self._systemctl = shutil.which("systemctl") or "/usr/bin/systemctl"
        self._systemd_run = shutil.which("systemd-run") or "/usr/bin/systemd-run"
        # Deux clics rapprochés entrelaçaient deux `systemctl` sur la même unité.
        self._verrou = asyncio.Lock()
        self.SPECS = _build_specs()
        self._lances: dict[ServiceId, float] = {}

    def spec(self, service_id: ServiceId) -> ServiceSpec:
        return self.SPECS[service_id]

    async def _exec(self, *args: str) -> tuple[int, str, str]:
        if os.name != "posix":
            return 1, "", "systemd --user is only supported on POSIX systems."
        process = await asyncio.create_subprocess_exec(
            self._systemctl,
            "--user",
            "--no-pager",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=self._timeout_s
            )
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            return 124, "", "systemctl --user timed out"
        return (
            process.returncode or 0,
            stdout.decode(errors="replace"),
            stderr.decode(errors="replace"),
        )

    def _statuts_windows(self, ids: list[ServiceId]) -> list[ServiceState]:
        ecoutes = _ports_ecoutes()
        return [self._etat_windows(i, ecoutes) for i in ids]

    def _etat_windows(self, service_id: ServiceId, ecoutes: dict[int, int]) -> ServiceState:
        spec = self.spec(service_id)
        tache, port = _WINDOWS.get(service_id, ("", 0))
        pid = os.getpid() if service_id is ServiceId.BACKEND else ecoutes.get(port)
        present = bool(tache) and (pid is not None or _tache("/query", tache)[0] == 0)
        lance = time.monotonic() - self._lances.get(service_id, float("-inf")) < _DEMARRAGE_WINDOWS_S
        return ServiceState(
            id=service_id,
            label=spec.label,
            unit=_TACHES + tache if tache else spec.unit,
            load_state="loaded" if present else "not-found",
            active_state="active" if pid is not None else "activating" if present and lance else "inactive",
            sub_state="running" if pid is not None else "dead",
            main_pid=pid or None,
            controllable=present and tache != _PARTAGEE,
            optional=spec.optional,
        )

    async def _attendre_port(self, service_id: ServiceId, ouvert: bool) -> ServiceState:
        fin = time.monotonic() + self._timeout_s
        while True:
            etat = (await asyncio.to_thread(self._statuts_windows, [service_id]))[0]
            if etat.active is ouvert or time.monotonic() >= fin:
                return etat
            await asyncio.sleep(0.5)

    async def _action_windows(self, service_id: ServiceId, action: ServiceAction) -> ServiceActionResult:
        avant = (await asyncio.to_thread(self._statuts_windows, [service_id]))[0]
        if not avant.controllable:
            raison = ("ce service n'est pas installé sur ce PC" if avant.load_state == "not-found"
                      else "il partage une tâche avec les autres petits modèles : « Redémarrer tout » le relance")
            return ServiceActionResult(service_id, action, False, avant, raison)
        if service_id is ServiceId.BACKEND and action is not ServiceAction.START:
            return await self._backend_windows(action, avant)
        tache = _WINDOWS[service_id][0]
        if action is not ServiceAction.START:
            self._lances.pop(service_id, None)
            await asyncio.to_thread(_tache, "/end", tache)
            etat = await self._attendre_port(service_id, ouvert=False)
            if action is ServiceAction.STOP or etat.active:
                return ServiceActionResult(service_id, action, not etat.active, etat, None if not etat.active else "il ne s'arrête pas")
        code, dit = await asyncio.to_thread(_tache, "/run", tache)
        if code:
            return ServiceActionResult(service_id, action, False, avant, dit or "la tâche planifiée ne démarre pas")
        self._lances[service_id] = time.monotonic()
        etat = await self._attendre_port(service_id, ouvert=True)
        return ServiceActionResult(service_id, action, etat.active_state in {"active", "activating"}, etat)

    async def _backend_windows(self, action: ServiceAction, avant: ServiceState) -> ServiceActionResult:
        """Celui qui répond ne peut pas attendre sa propre mort : la réponse part d'abord (`planned`)."""
        if action is ServiceAction.STOP:
            minuterie = threading.Timer(self.SELF_DELAY_S, _tache, ("/end", _WINDOWS[ServiceId.BACKEND][0]))
            minuterie.daemon = True
            minuterie.start()
            return ServiceActionResult(ServiceId.BACKEND, action, True, avant, planned=True)
        from installer.systeme import RACINE
        from installer.windows import commande_powershell, script_redemarrer

        r = await asyncio.to_thread(subprocess.run, commande_powershell(script_redemarrer(RACINE)), capture_output=True, timeout=60,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        erreur = r.stderr.decode("oem", errors="replace").strip()[:300] or "redémarrage refusé"
        return ServiceActionResult(ServiceId.BACKEND, action, r.returncode == 0, avant, None if r.returncode == 0 else erreur, planned=r.returncode == 0)

    async def _tout_windows(self, action: ServiceAction) -> list[ServiceActionResult]:
        etats = {e.id: e for e in await asyncio.to_thread(self._statuts_windows, list(self.START_ORDER)) if e.load_state == "loaded"}
        rendus: list[ServiceActionResult] = []
        comfyui = etats.pop(ServiceId.COMFYUI, None)
        if comfyui is not None and (action is ServiceAction.START or comfyui.active):
            rendus.append(await self._action_windows(ServiceId.COMFYUI, action))
        if action is ServiceAction.START:
            for tache in dict.fromkeys(_WINDOWS[i][0] for i in etats if i is not ServiceId.BACKEND):
                await asyncio.to_thread(_tache, "/run", tache)
            return rendus + [ServiceActionResult(i, action, True, e) for i, e in etats.items()]
        if action is ServiceAction.RESTART:
            # La tâche de redémarrage relance le serveur, l'écran et les petits modèles ensemble.
            backend = await self._backend_windows(action, etats[ServiceId.BACKEND])
            return rendus + [ServiceActionResult(i, action, backend.ok, e, backend.error, planned=backend.planned) for i, e in etats.items()]
        await asyncio.to_thread(_tache, "/end", _PARTAGEE)
        # L'écran relaie cette réponse : il s'arrête avec le serveur, une fois qu'elle est partie.
        minuterie = threading.Timer(self.SELF_DELAY_S, lambda: [_tache("/end", t) for t in ("frontend", "backend")])
        minuterie.daemon = True
        minuterie.start()
        return rendus + [ServiceActionResult(i, action, True, e, planned=i in {ServiceId.BACKEND, ServiceId.FRONTEND}) for i, e in etats.items()]

    async def status(self, service_id: ServiceId) -> ServiceState:
        if os.name == "nt":
            return (await asyncio.to_thread(self._statuts_windows, [service_id]))[0]
        spec = self.spec(service_id)
        code, stdout, stderr = await self._exec(
            "show",
            spec.unit,
            "--property=LoadState,ActiveState,SubState,MainPID",
        )
        if code != 0:
            message = (stderr or stdout).strip() or "unit indisponible"
            lowered = message.lower()
            load_state = (
                "not-found"
                if "not found" in lowered or "could not be found" in lowered
                else "error"
            )
            return ServiceState(
                id=service_id,
                label=spec.label,
                unit=spec.unit,
                load_state=load_state,
                active_state="unknown",
                sub_state="unknown",
                main_pid=None,
                controllable=load_state != "not-found" and os.name == "posix",
                optional=spec.optional,
                error=message,
            )

        return self._etat_lu(spec, stdout)

    @staticmethod
    def _etat_lu(spec: ServiceSpec, bloc: str) -> ServiceState:
        """L'état d'une unité, lu dans le bloc `Clé=valeur` que `systemctl show` écrit pour elle."""
        fields: dict[str, str] = {}
        for line in bloc.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                fields[key] = value.strip()
        pid_raw = fields.get("MainPID", "0")
        try:
            pid = int(pid_raw)
        except ValueError:
            pid = None
        return ServiceState(
            id=spec.id,
            label=spec.label,
            unit=spec.unit,
            load_state=fields.get("LoadState", "unknown"),
            active_state=fields.get("ActiveState", "unknown"),
            sub_state=fields.get("SubState", "unknown"),
            main_pid=pid if pid and pid > 0 else None,
            controllable=fields.get("LoadState") == "loaded" and os.name == "posix",
            optional=spec.optional,
        )

    async def _statuts_groupes(self, ids: list[ServiceId]) -> list[ServiceState]:
        specs = [self.spec(i) for i in ids]
        code, stdout, _ = await self._exec(
            "show", *(spec.unit for spec in specs), "--property=LoadState,ActiveState,SubState,MainPID")
        blocs = [b for b in stdout.strip().split("\n\n") if b.strip()]
        if code == 0 and len(blocs) == len(specs):
            return [self._etat_lu(spec, bloc) for spec, bloc in zip(specs, blocs, strict=True)]
        # Une unité que systemd refuse fait échouer toute la commande : on les relit une à une pour nommer la fautive.
        return list(await asyncio.gather(*(self.status(i) for i in ids)))

    async def status_all(self) -> list[ServiceState]:
        """L'état de tous les services, par un seul `systemctl show`.

        Un écran ouvert le relit toutes les quelques secondes : un processus par service, c'était dix lancements à
        chaque lecture. `systemctl` accepte plusieurs unités et rend un bloc par unité, dans l'ordre demandé.
        """
        if os.name == "nt":
            return await asyncio.to_thread(self._statuts_windows, list(self.START_ORDER))
        return await self._statuts_groupes(list(self.START_ORDER))

    async def _wait_for_convergence(
        self, service_id: ServiceId, action: ServiceAction
    ) -> ServiceState:
        """Wait for the requested lifecycle state, bounded by the same timeout."""
        deadline = asyncio.get_running_loop().time() + self._timeout_s
        while True:
            state = await self.status(service_id)
            if action is ServiceAction.STOP and state.active_state == "inactive":
                return state
            if action in {ServiceAction.START, ServiceAction.RESTART} and state.active_state == "active":
                return state
            if asyncio.get_running_loop().time() >= deadline:
                return state
            await asyncio.sleep(0.2)

    @staticmethod
    def _publish_action(result: ServiceActionResult) -> None:
        """Publish an operator-visible lifecycle trace without becoming a gate.

        The button itself is the human authorization. The event is the durable
        control-plane observation seam used by live monitoring and audit views;
        failure to notify a dashboard must never undo the systemd action.
        """
        try:
            from backend.core.event_hub import get_event_hub
            from backend.runtime.events.event_types import RuntimeEventType

            get_event_hub().publish(
                RuntimeEventType.SERVICE_ACTION.value,
                {
                    "service_id": result.id.value,
                    "action": result.action.value,
                    "ok": result.ok,
                    "state": result.state.to_dict(),
                    "error": result.error,
                    "actor": "operator",
                },
            )
        except Exception:  # noqa: BLE001
            return

    async def _planifier_sur_soi(
        self, service_id: ServiceId, action: ServiceAction, before: ServiceState
    ) -> ServiceActionResult:
        """Arrêter ou redémarrer le backend *depuis* le backend.

        `systemctl restart` lancé ici tuait le processus pendant son propre
        `communicate()` : la requête HTTP ne revenait jamais (l'écran affichait
        une erreur alors que le redémarrage avait lieu) et, dans « Redémarrer
        tout », la boucle s'arrêtait au premier service, le backend, sans
        toucher aux autres. La commande est donc confiée à une minuterie
        transitoire de systemd, hors du cgroup du backend, qui survit à son arrêt.
        """
        spec = self.spec(service_id)
        process = await asyncio.create_subprocess_exec(
            self._systemd_run, "--user", "--quiet", "--collect",
            f"--on-active={self.SELF_DELAY_S}s",
            f"--unit=hermes-os-self-{action.value}-{time.time_ns()}",
            self._systemctl, "--user", action.value, spec.unit,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()
        if process.returncode:
            message = stderr.decode(errors="replace").strip() or "systemd-run a échoué"
            return ServiceActionResult(service_id, action, False, before, message)
        return ServiceActionResult(service_id, action, True, before, None, planned=True)

    async def action(self, service_id: ServiceId, action: ServiceAction) -> ServiceActionResult:
        async with self._verrou:
            return await self._action(service_id, action)

    async def _action(self, service_id: ServiceId, action: ServiceAction) -> ServiceActionResult:
        if os.name == "nt":
            result = await self._action_windows(service_id, action)
            self._publish_action(result)
            return result
        spec = self.spec(service_id)
        before = await self.status(service_id)
        if not before.controllable:
            result = ServiceActionResult(
                service_id, action, False, before, before.error or "service non contrôlable ou unité absente"
            )
            self._publish_action(result)
            return result

        if service_id is ServiceId.BACKEND and action is not ServiceAction.START:
            result = await self._planifier_sur_soi(service_id, action, before)
            self._publish_action(result)
            return result

        code, stdout, stderr = await self._exec(action.value, spec.unit)
        if code != 0:
            state = await self.status(service_id)
            message = (stderr or stdout).strip() or f"systemctl {action.value} a échoué"
            result = ServiceActionResult(service_id, action, False, state, message)
            self._publish_action(result)
            return result

        state = await self._wait_for_convergence(service_id, action)
        ok = (
            state.active_state == "inactive"
            if action is ServiceAction.STOP
            else state.active_state == "active"
        )
        error = None if ok else "commande acceptée mais état final non convergé avant le délai"
        result = ServiceActionResult(service_id, action, ok, state, error)
        self._publish_action(result)
        return result

    async def action_all(self, action: ServiceAction) -> list[ServiceActionResult]:
        # Le backend exécute cette boucle : tout ce qui peut le tuer passe en
        # dernier (arrêt ET redémarrage). Au redémarrage il partait en premier
        # et rien d'autre n'était redémarré.
        if os.name == "nt":
            async with self._verrou:
                rendus = await self._tout_windows(action)
            for rendu in rendus:
                self._publish_action(rendu)
            return rendus
        order = self.START_ORDER if action is ServiceAction.START else self.STOP_ORDER
        results: list[ServiceActionResult] = []
        for service_id in order:
            results.append(await self.action(service_id, action))
        return results
