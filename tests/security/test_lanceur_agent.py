from backend.ral.adapters.lanceur_agent import environnement_isole


def test_environnement_isole_conserve_runtime_local() -> None:
    base = {
        "HOME": "/home/em",
        "PATH": "/usr/bin",
        "HERMES_HOME": "/home/em/.hermes",
        "HERMES_OS_WORKSPACE": "/home/em/Projects/demo",
        "HERMES_WRITE_SAFE_ROOT": "/home/em/Projects/demo",
        "HERMES_CANARY_TOKEN": "hos-canary-1234567890",
        "OLLAMA_HOST": "http://127.0.0.1:11434",
        "OLLAMA_MODELS": "/models",
        "DISPLAY": ":1",
        "WAYLAND_DISPLAY": "wayland-1",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
    }

    result = environnement_isole(base)

    assert result["HOME"] == base["HOME"]
    assert result["HERMES_OS_WORKSPACE"] == base["HERMES_OS_WORKSPACE"]
    assert result["HERMES_CANARY_TOKEN"] == base["HERMES_CANARY_TOKEN"]
    assert result["OLLAMA_HOST"] == base["OLLAMA_HOST"]
    assert result["DISPLAY"] == base["DISPLAY"]


def test_environnement_isole_refuse_les_secrets_et_injections_par_defaut() -> None:
    base = {
        "PATH": "/usr/bin",
        "OPENAI_API_KEY": "secret",
        "ANTHROPIC_API_KEY": "secret",
        "AWS_SECRET_ACCESS_KEY": "secret",
        "SSH_AUTH_SOCK": "/tmp/ssh-agent.sock",
        "PYTHONPATH": "/tmp/inject",
        "LD_PRELOAD": "/tmp/lib.so",
        "LD_LIBRARY_PATH": "/tmp/libs",
        "GIT_SSH_COMMAND": "ssh -i /tmp/key",
    }

    result = environnement_isole(base)

    assert result == {"PATH": "/usr/bin"}


def test_environnement_isole_permet_un_passage_explicitement_declare() -> None:
    base = {
        "PATH": "/usr/bin",
        "LOCAL_SERVICE_URL": "http://127.0.0.1:8080",
        "HERMES_AGENT_ENV_ALLOWLIST": "LOCAL_SERVICE_URL",
    }

    result = environnement_isole(base)

    assert result["LOCAL_SERVICE_URL"] == base["LOCAL_SERVICE_URL"]
    assert "HERMES_AGENT_ENV_ALLOWLIST" not in result
