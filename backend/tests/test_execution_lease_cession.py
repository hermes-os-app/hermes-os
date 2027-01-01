"""Un tour prête llama-server le temps d'un outil, et ne perd jamais son bail en silence."""
from types import SimpleNamespace

from backend.runtime.execution_lease import CanonicalExecutionScheduler


def _ordo():
    o = CanonicalExecutionScheduler.__new__(CanonicalExecutionScheduler)
    import threading
    o._cond = threading.Condition(); o._actifs = {}; o._cedes = {}
    o._conflit = lambda cle: None
    return o


def test_ceder_puis_reprendre_rend_le_bail():
    o = _ordo(); b = SimpleNamespace(lease_id="a", cle=("llamacpp", "m", None))
    o._actifs["a"] = b
    o.ceder(b)
    assert "a" not in o._actifs
    assert o.reprendre(b) is True and o._actifs["a"] is b


def test_un_bail_libere_pendant_la_cession_ne_renait_pas():
    """Stop pendant que le modèle d'image travaille : le tour est fini."""
    o = _ordo(); b = SimpleNamespace(lease_id="a", cle=("llamacpp", "m", None))
    o._actifs["a"] = b
    o.ceder(b)
    o._cedes.pop("a")
    assert o.reprendre(b) is False and "a" not in o._actifs
