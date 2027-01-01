"""Une route statique déclarée après une route à paramètre du même routeur est masquée par elle.

`/runtime/intelligence/recommendations` était déclarée après `/{runtime_id}` : FastAPI prend la première route qui
correspond, le paramètre capturait « recommendations », et la route répondait « No data » depuis sa création (relevé le
2026-10-29, avec `/runtime/simulation/history`, même défaut ; le sous-système de simulation a été retiré depuis).
"""


def test_recommendations_n_est_pas_capturee_par_runtime_id():
    from backend.runtime.intelligence import routes as intel

    chemins = [r.path for r in intel.router.routes]
    assert chemins.index(next(c for c in chemins if c.endswith("/recommendations"))) < chemins.index(
        next(c for c in chemins if c.endswith("{runtime_id}")))
