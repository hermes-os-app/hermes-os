"""Le journal plein du 2026-12-23 : trois jours de succès ordinaires y avaient chassé l'échec du 21."""
import logging

from backend.logging.bruit import SansSucces, taire


def _acces(statut: int) -> logging.LogRecord:
    return logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                             ("127.0.0.1", "GET", "/api/v1/health", "1.1", statut), None)


def test_un_succes_se_tait_un_echec_reste():
    f = SansSucces()
    assert not f.filter(_acces(200))
    assert f.filter(_acces(404)) and f.filter(_acces(500))


def test_taire_deux_fois_ne_pose_qu_un_filtre():
    taire(); taire()
    assert sum(isinstance(f, SansSucces) for f in logging.getLogger("uvicorn.access").filters) == 1
    assert logging.getLogger("httpx").getEffectiveLevel() == logging.WARNING
