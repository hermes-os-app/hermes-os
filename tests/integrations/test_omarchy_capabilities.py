from backend.integrations.omarchy.capabilities import (
    OMARCHY_CAPABILITIES,
    capability_ids,
    capability_manifest,
)


def test_capability_ids_are_stable_and_unique() -> None:
    ids = capability_ids()
    assert ids == (
        "omarchy.health",
        "omarchy.capabilities",
        "omarchy.config.inspect",
        "omarchy.config.read",
        "omarchy.config.backups",
        "omarchy.config.write",
        "omarchy.config.restore",
        "omarchy.plugins.inspect",
        "omarchy.plugins.install",
        "omarchy.plugins.files.list",
        "omarchy.plugins.files.read",
        "omarchy.plugins.files.write",
        "omarchy.hooks.list",
        "omarchy.hooks.read",
        "omarchy.hooks.write",
        "omarchy.shell.ping",
        "omarchy.shell.rescan_plugins",
        "omarchy.shell.reload_config",
        "omarchy.shell.apply_theme",
        "omarchy.theme.list",
        "omarchy.theme.current",
        "omarchy.theme.colors",
        "omarchy.theme.set",
    )
    assert len(ids) == len(set(ids))


def test_mutation_capabilities_are_explicitly_human_gated() -> None:
    mutations = [capability for capability in OMARCHY_CAPABILITIES if capability.kind == "mutation"]
    assert {capability.id for capability in mutations} == {
        "omarchy.config.write",
        "omarchy.config.restore",
        "omarchy.plugins.install",
        "omarchy.plugins.files.write",
        "omarchy.hooks.write",
        "omarchy.shell.rescan_plugins",
        "omarchy.shell.reload_config",
        "omarchy.shell.apply_theme",
        "omarchy.theme.set",
    }
    assert all(capability.requires_human_validation for capability in mutations)


def test_read_capabilities_are_not_human_gated() -> None:
    reads = [capability for capability in OMARCHY_CAPABILITIES if capability.kind == "read"]
    assert reads
    assert all(not capability.requires_human_validation for capability in reads)


def test_manifest_is_json_safe() -> None:
    manifest = capability_manifest()
    assert all(isinstance(entry["argv"], list) for entry in manifest)
    assert [entry["id"] for entry in manifest] == list(capability_ids())
