"""La première mise à jour du téléphone n'aboutissait pas, la seconde oui (2026-12-31).

Une coupure pendant les 137 Mo faisait tout perdre, et le PC ne savait pas reprendre : il renvoyait le fichier entier, lu d'un bloc
en mémoire.
"""
import asyncio
import hashlib

import pytest

from backend.mobile import porte


async def _demander(racine, chemin, entetes=(), couper_apres=None):
    recus, tete = [], {}

    async def envoyer(m):
        if m["type"] == "http.response.start":
            tete.update(statut=m["status"], entetes=dict(m["headers"]))
            return
        recus.append(m["body"])
        if couper_apres and sum(map(len, recus)) >= couper_apres:
            raise OSError("le téléphone est parti")

    p = porte.PorteMobile(None, racine_client=racine)
    try:
        await p._statique({"method": "GET", "headers": list(entetes)}, envoyer, chemin)
    except OSError:
        pass
    return tete, recus


@pytest.fixture
def racine(tmp_path):
    (tmp_path / "jarvis.apk").write_bytes(bytes(range(256)) * 4096 * 3 + b"fin")
    (tmp_path / "petit.js").write_text("1")
    return tmp_path


def test_un_telechargement_coupe_reprend_ou_il_s_etait_arrete(racine):
    entier = (racine / "jarvis.apk").read_bytes()
    _, debut = asyncio.run(_demander(racine, "/mobile/jarvis.apk", couper_apres=1_000_000))
    debut = b"".join(debut)
    assert 0 < len(debut) < len(entier)
    tete, suite = asyncio.run(_demander(racine, "/mobile/jarvis.apk", [(b"range", f"bytes={len(debut)}-".encode())]))
    assert tete["statut"] == 206
    assert tete["entetes"][b"content-range"] == f"bytes {len(debut)}-{len(entier) - 1}/{len(entier)}".encode()
    assert int(tete["entetes"][b"content-length"]) == len(entier) - len(debut)
    assert hashlib.sha256(debut + b"".join(suite)).digest() == hashlib.sha256(entier).digest()


def test_l_application_part_par_morceaux_et_non_d_un_bloc(racine):
    tete, recus = asyncio.run(_demander(racine, "/mobile/jarvis.apk"))
    assert tete["statut"] == 200 and max(map(len, recus)) <= porte.MORCEAU
    assert b"".join(recus) == (racine / "jarvis.apk").read_bytes()


@pytest.mark.parametrize("plage", [b"bytes=0-", b"bytes=-5", b"bytes=5-9", b"bytes=99999999999-", "bytes=²-".encode("latin-1"), b"n'importe"])
def test_une_plage_qu_on_ne_sait_pas_servir_rend_tout(racine, plage):
    tete, recus = asyncio.run(_demander(racine, "/mobile/jarvis.apk", [(b"range", plage)]))
    assert tete["statut"] == 200 and sum(map(len, recus)) == (racine / "jarvis.apk").stat().st_size


def test_un_petit_fichier_garde_son_chemin_simple(racine):
    tete, recus = asyncio.run(_demander(racine, "/mobile/petit.js"))
    assert tete["statut"] == 200 and recus == [b"1"]
