from __future__ import annotations

import asyncio

import pytest

from backend.runtime.service_control import (
    ServiceAction,
    ServiceActionResult,
    ServiceController,
    ServiceId,
)


def _show_output(active: str = "inactive") -> bytes:
    return (
        "LoadState=loaded\n"
        f"ActiveState={active}\n"
        "SubState=running\n"
        "MainPID=1234\n"
    ).encode()


@pytest.mark.asyncio
async def test_status_uses_fixed_user_unit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []

    async def fake_exec(self: ServiceController, *args: str) -> tuple[int, str, str]:
        calls.append(args)
        return 0, _show_output().decode(), ""

    monkeypatch.setattr(ServiceController, "_exec", fake_exec)
    controller = ServiceController()

    state = await controller.status(ServiceId.BACKEND)

    assert state.id is ServiceId.BACKEND
    assert state.unit == "hermes-os-backend.service"
    assert state.active is False
    assert calls == [("show", "hermes-os-backend.service", "--property=LoadState,ActiveState,SubState,MainPID")]


@pytest.mark.asyncio
async def test_unit_environment_overrides_are_resolved_per_controller(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HERMES_OS_BACKEND_UNIT", "custom-backend.service")
    first = ServiceController()
    assert first.spec(ServiceId.BACKEND).unit == "custom-backend.service"

    monkeypatch.setenv("HERMES_OS_BACKEND_UNIT", "other-backend.service")
    second = ServiceController()
    assert second.spec(ServiceId.BACKEND).unit == "other-backend.service"
    assert first.spec(ServiceId.BACKEND).unit == "custom-backend.service"


@pytest.mark.asyncio
async def test_action_cannot_accept_arbitrary_unit() -> None:
    controller = ServiceController()
    assert set(controller.SPECS) == set(ServiceId)
    assert all(spec.unit.endswith((".service", ".socket")) for spec in controller.SPECS.values())


@pytest.mark.asyncio
async def test_action_reports_converged_post_action_state(monkeypatch: pytest.MonkeyPatch) -> None:
    action_calls: list[tuple[str, ...]] = []

    async def fake_exec(self: ServiceController, *args: str) -> tuple[int, str, str]:
        action_calls.append(args)
        if args[0] == "show":
            return 0, _show_output("active").decode(), ""
        return 0, "", ""

    monkeypatch.setattr(ServiceController, "_exec", fake_exec)
    controller = ServiceController()

    result = await controller.action(ServiceId.FRONTEND, ServiceAction.RESTART)

    assert result.ok is True
    assert result.state.active is True
    assert action_calls[1] == ("restart", "hermes-os-frontend.service")


@pytest.mark.asyncio
async def test_stop_does_not_treat_failed_as_success(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_exec(self: ServiceController, *args: str) -> tuple[int, str, str]:
        if args[0] == "show":
            return 0, _show_output("failed").decode(), ""
        return 0, "", ""

    monkeypatch.setattr(ServiceController, "_exec", fake_exec)
    controller = ServiceController(timeout_s=0)

    result = await controller.action(ServiceId.COMFYUI, ServiceAction.STOP)

    assert result.ok is False
    assert result.state.active_state == "failed"


def test_bulk_route_precedes_parameterized_route() -> None:
    from backend.api.routes.system import router

    paths = [route.path for route in router.routes]
    bulk = "/system/runtime-services/all/{action}"
    parameterized = "/system/runtime-services/{service_id}/{action}"
    assert paths.index(bulk) < paths.index(parameterized)


def test_every_declared_service_is_listed_and_driven() -> None:
    """Incident du 2026-09-28 : Laya et Embedding avaient une ServiceSpec
    mais manquaient à START_ORDER — invisibles dans Runtime & ressources,
    ignorés par « Démarrer tout », alors qu'ils tournaient."""
    controller = ServiceController()
    assert set(controller.START_ORDER) == set(controller.SPECS)


def test_stop_all_ends_with_the_backend_that_runs_the_loop() -> None:
    controller = ServiceController()
    assert controller.STOP_ORDER[-1] is ServiceId.BACKEND


# ── Incident 2026-10-23 : redémarrages de services depuis l'écran ─────────────


@pytest.mark.asyncio
async def test_restart_all_touches_every_service_before_the_backend_that_runs_the_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Le backend était premier de START_ORDER : « Redémarrer tout » le tuait
    avant de toucher le frontend, l'embedding ou le résumé (boucle morte avec lui)."""
    ordre: list[ServiceId] = []

    async def fausse_action(self: ServiceController, service_id: ServiceId, action: ServiceAction):
        ordre.append(service_id)
        etat = await self.status(service_id)
        return ServiceActionResult(service_id, action, True, etat)

    async def faux_exec(self: ServiceController, *args: str):
        return 0, _show_output("active").decode(), ""

    monkeypatch.setattr(ServiceController, "_exec", faux_exec)
    monkeypatch.setattr(ServiceController, "_action", fausse_action)
    await ServiceController().action_all(ServiceAction.RESTART)

    assert ordre[-1] is ServiceId.BACKEND
    assert set(ordre) == set(ServiceId)


@pytest.mark.asyncio
@pytest.mark.parametrize("action", [ServiceAction.RESTART, ServiceAction.STOP])
async def test_backend_acts_on_itself_through_a_systemd_timer_not_a_direct_systemctl(
    monkeypatch: pytest.MonkeyPatch, action: ServiceAction
) -> None:
    """`systemctl restart hermes-os-backend` lancé depuis le backend le tuait
    pendant son propre `communicate()` : la requête ne revenait jamais."""
    directs: list[tuple[str, ...]] = []
    minuteries: list[tuple[str, ...]] = []

    async def faux_exec(self: ServiceController, *args: str):
        directs.append(args)
        return 0, _show_output("active").decode(), ""

    class FauxProcessus:
        returncode = 0

        async def communicate(self):
            return b"", b""

    async def faux_spawn(*args, **kwargs):
        minuteries.append(args)
        return FauxProcessus()

    monkeypatch.setattr(ServiceController, "_exec", faux_exec)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", faux_spawn)
    resultat = await ServiceController().action(ServiceId.BACKEND, action)

    assert resultat.ok and resultat.planned
    assert not [a for a in directs if a[0] == action.value], "systemctl direct sur soi-même"
    assert len(minuteries) == 1
    assert any(str(x).startswith("--on-active=") for x in minuteries[0])
    assert minuteries[0][-3:] == ("--user", action.value, "hermes-os-backend.service")


@pytest.mark.asyncio
async def test_backend_start_stays_a_plain_systemctl_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Démarrer le backend qui répond déjà est inoffensif : pas de minuterie."""
    appels: list[tuple[str, ...]] = []

    async def faux_exec(self: ServiceController, *args: str):
        appels.append(args)
        return 0, _show_output("active").decode(), ""

    monkeypatch.setattr(ServiceController, "_exec", faux_exec)
    resultat = await ServiceController().action(ServiceId.BACKEND, ServiceAction.START)
    assert not resultat.planned
    assert ("start", "hermes-os-backend.service") in appels


def test_the_decide_classifier_service_is_driven_like_the_others() -> None:
    """hermes-os-decide.service tourne (activé en session) mais n'était dans
    aucun écran : seul Laya, arrêté et désactivé, était proposé."""
    controller = ServiceController()
    # Sa socket depuis le 2026-11-12 : le service seul, démarré sans elle, serait arrêté aussitôt (StopWhenUnneeded).
    assert controller.spec(ServiceId.DECIDE).unit == "hermes-os-decide.socket"
    assert controller.spec(ServiceId.EMBEDDING).unit == "hermes-os-embedding.socket"
    assert ServiceId.DECIDE in controller.START_ORDER


@pytest.mark.asyncio
async def test_status_all_lit_toutes_les_unites_en_une_commande(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un `systemctl` par service, c'était dix processus lancés à chaque lecture d'un écran qui se relit seul
    (mesuré le 2026-12-23 : 35 ms de processeur par lecture, 24 en une commande)."""
    appels: list[tuple[str, ...]] = []

    async def faux_exec(self: ServiceController, *args: str):
        appels.append(args)
        unites = [a for a in args[1:] if not a.startswith("--")]
        return 0, "\n\n".join(_show_output("active" if i else "failed").decode().strip() for i in range(len(unites))) + "\n", ""

    monkeypatch.setattr(ServiceController, "_exec", faux_exec)
    controller = ServiceController()

    etats = await controller.status_all()

    assert len(appels) == 1
    assert [e.id for e in etats] == list(controller.START_ORDER)
    assert etats[0].active_state == "failed" and etats[1].active_state == "active", "chaque bloc va à son unité"


@pytest.mark.asyncio
async def test_status_all_relit_une_a_une_quand_la_lecture_groupee_echoue(monkeypatch: pytest.MonkeyPatch) -> None:
    async def faux_exec(self: ServiceController, *args: str):
        unites = [a for a in args[1:] if not a.startswith("--")]
        if len(unites) > 1:
            return 1, "", "Unit introuvable could not be found."
        if unites == ["hermes-os-frontend.service"]:
            return 1, "", "Unit hermes-os-frontend.service could not be found."
        return 0, _show_output("active").decode(), ""

    monkeypatch.setattr(ServiceController, "_exec", faux_exec)

    etats = {e.id: e for e in await ServiceController().status_all()}

    assert etats[ServiceId.FRONTEND].load_state == "not-found"
    assert etats[ServiceId.BACKEND].active_state == "active"
