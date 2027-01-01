"""Relier un téléphone sans compte ni réglage de réseau (2026-12-31).

Tailscale demande un compte et une installation : trop pour quelqu'un qui n'est pas du métier. iroh relie deux machines par leur
clé publique, en direct quand le réseau le permet, sinon par un relais qui ne voit que des octets chiffrés. Essayé le 2026-12-31 sur
un vrai téléphone, sans Tailscale : 46 ms aller-retour en 4G, aucun paquet perdu.

## Ce que cette porte ouvre, et à qui

* Coupée tant que l'opérateur ne l'a pas demandée : c'est une connexion sortante vers les relais publics d'iroh.
* Chaque flux mène à la porte mobile ou à la porte complète, jamais ailleurs : son premier octet choisit entre ces deux-là. Ce sont
  elles qui jugent le jeton, comme par Tailscale.
* Une clé inconnue n'est écoutée que pendant qu'un code d'appariement est valable. Ensuite, seules les clés des téléphones appariés
  passent, et retirer un téléphone coupe sa liaison tout de suite.

## Le code tapé à la main

La clé du PC fait 64 caractères : personne ne la recopie. Le code à usage unique en donne donc une seconde, provisoire, que le téléphone
calcule de son côté. Le PC l'écoute tant que le code vaut, et n'y répond qu'une chose : sa vraie clé, qui est publique.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import secrets
import time
from typing import Any, Optional
from urllib.parse import urlsplit

from backend.mobile.appareils import registre

logger = logging.getLogger(__name__)

ALPN = b"hermes-os/mobile/1"
#: Les adresses que l'application donne à ces deux portes. `*.localhost` est un contexte sûr : micro et service worker compris.
HOTE_MOBILE = "hermes.localhost"
HOTE_COCKPIT = "cockpit.hermes.localhost"
ALPN_CODE = b"hermes-os/code/1"
#: Assez lent pour qu'essayer tous les codes (31^8) pendant les quelques minutes où l'un d'eux vaut soit hors de portée.
TOURS_DU_CODE = 600_000
ANNONCES_MAX = 4
FLUX_MAX = 96
INCONNUES_MAX = 4
VERIFICATION_S = 10.0
CLE_VALIDE = re.compile(r"[0-9a-f]{64}")


def _fichier(nom: str):
    from backend.core import etat

    return etat.chemin("mobile", nom)


def active() -> bool:
    try:
        return bool(json.loads(_fichier("liaison.json").read_text(encoding="utf-8")).get("active"))
    except (OSError, ValueError):
        return False


def _cle() -> bytes:
    """L'identité du PC : la changer délierait tous les téléphones."""
    f = _fichier("liaison.cle")
    with contextlib.suppress(FileNotFoundError):
        if len(brut := f.read_bytes()) == 32:
            return brut
    brut = secrets.token_bytes(32)
    provisoire = f.with_suffix(".tmp")
    provisoire.unlink(missing_ok=True)
    with os.fdopen(os.open(provisoire, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as sortie:
        sortie.write(brut)
    provisoire.replace(f)
    return brut


def cle_du_code(code: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", code.encode("ascii"), ALPN_CODE, TOURS_DU_CODE, 32)


def _porte(choix: bytes) -> Optional[int]:
    from backend.mobile import porte, porte_complete

    if choix == b"m":
        return porte.configuration()[1] or None
    if choix == b"c":
        return porte_complete.configuration()[1] or None
    return None


async def _relais_proche(adresses: list[str]) -> list[str]:
    """iroh a gardé un relais américain depuis la France (89 ms) alors que l'allemand répondait en 38 ms."""
    async def delai(url: str) -> tuple[float, str]:
        t = time.monotonic()
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection((urlsplit(url).hostname or "").rstrip("."), 443), 3)
            w.close()
            return time.monotonic() - t, url
        except (OSError, asyncio.TimeoutError):
            return 99.0, url

    mesures = sorted(await asyncio.gather(*(delai(u) for u in adresses)))
    return [mesures[0][1]] if mesures and mesures[0][0] < 99 else []


class Liaison:
    def __init__(self) -> None:
        self.etat, self.erreur, self.identifiant = "arret", "", ""
        self._tache: Optional[asyncio.Task] = None
        self._point: Any = None
        self._connexions: dict[str, set[Any]] = {}
        self._taches: set[asyncio.Task] = set()
        self._annonces: dict[str, asyncio.Task] = {}

    def as_dict(self) -> dict[str, Any]:
        return {"active": active(), "etat": self.etat, "erreur": self.erreur, "identifiant": self.identifiant,
                "relies": sum(1 for k, v in self._connexions.items() if v and registre().liaison_connue(k))}

    def _lancer(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._taches.add(t)
        t.add_done_callback(self._taches.discard)

    async def demarrer(self) -> None:
        if self._tache is None or self._tache.done():
            self.etat, self.erreur = "demarre", ""
            self._tache = asyncio.create_task(self._tenir(), name="liaison-mobile")

    async def arreter(self) -> None:
        tache, self._tache = self._tache, None
        for t in [tache, *self._taches, *self._annonces.values()]:
            if t is not None:
                t.cancel()
        if tache is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(tache, 5)
        self._connexions.clear()
        self.etat = "arret"

    async def _ouvrir(self):
        import iroh.iroh_ffi as iroh

        proche = await _relais_proche(iroh.RelayMode.default_mode().relay_map().urls())
        for relais in ([proche] if proche else []) + [None]:
            options: dict[str, Any] = {"preset": iroh.preset_n0(), "secret_key": _cle(), "alpns": [ALPN]}
            if relais:
                options["relay_mode"] = iroh.RelayMode.custom_from_urls(relais)
            point = await iroh.Endpoint.bind(iroh.EndpointOptions(**options))
            try:
                await asyncio.wait_for(point.online(), 15)
                return point, True
            except asyncio.TimeoutError:
                if relais is None:
                    return point, False  # sans Internet, un téléphone du même réseau peut encore arriver
                await point.close()
        raise RuntimeError("liaison impossible")

    async def _point_du_code(self, code: str):
        import iroh.iroh_ffi as iroh

        cle = await asyncio.to_thread(cle_du_code, code)
        return await iroh.Endpoint.bind(iroh.EndpointOptions(preset=iroh.preset_n0(), secret_key=cle, alpns=[ALPN_CODE]))

    def annoncer(self, code: str) -> None:
        """Le PC devient trouvable par ce code, jusqu'à ce qu'il serve ou expire."""
        self._annonces = {c: t for c, t in self._annonces.items() if not t.done()}
        while len(self._annonces) >= ANNONCES_MAX:
            self._annonces.pop(next(iter(self._annonces))).cancel()
        self._annonces[code] = asyncio.create_task(self._tenir_le_code(code), name="code-mobile")

    async def _tenir_le_code(self, code: str) -> None:
        point = None

        async def repondre(arrivee) -> None:
            with contextlib.suppress(Exception):
                c = await asyncio.wait_for((await arrivee.accept()).connect(), 10)
                flux = await asyncio.wait_for(c.accept_bi(), 10)
                await flux.send().write_all(self.identifiant.encode())
                await flux.send().finish()
                await asyncio.wait_for(c.closed(), 10)

        async def ecouter() -> None:
            while (arrivee := await point.accept_next()) is not None:
                self._lancer(repondre(arrivee))

        try:
            point = await self._point_du_code(code)
            ecoute = asyncio.create_task(ecouter())
            try:
                while registre().code_valable(code) and not ecoute.done():
                    await asyncio.sleep(1)
            finally:
                ecoute.cancel()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — sans lui, le QR marche encore
            logger.warning("code non annoncé : %r", exc)
        finally:
            if point is not None:
                with contextlib.suppress(Exception):
                    await point.close()

    async def _tenir(self) -> None:
        attente = 2.0
        while True:
            try:
                self._point, en_ligne = await self._ouvrir()
                self.identifiant, self.erreur = str(self._point.id()), ""
                self.etat, attente = "pret" if en_ligne else "hors_ligne", 2.0
                logger.info("liaison mobile %s", self.etat)
                while (arrivee := await self._point.accept_next()) is not None:
                    self._lancer(self._accueillir(arrivee))
            except asyncio.CancelledError:
                raise
            except ImportError:
                self.etat, self.erreur = "erreur", "le composant de liaison n'est pas installé"
                logger.warning("liaison mobile : iroh absent")
                return
            except Exception as exc:  # noqa: BLE001 — la liaison se rouvre, le reste de Hermes OS ne s'arrête pas pour elle
                self.etat, self.erreur = "erreur", str(exc)[:200] or type(exc).__name__
                logger.warning("liaison mobile à rouvrir : %r", exc)
            finally:
                point, self._point = self._point, None
                if point is not None:
                    with contextlib.suppress(Exception):
                        await point.close()
            await asyncio.sleep(attente)
            attente = min(attente * 2, 300.0)

    def _admise(self, cle: str) -> bool:
        return registre().liaison_connue(cle) or registre().code_en_cours()

    async def _accueillir(self, arrivee) -> None:
        try:
            c = await asyncio.wait_for((await arrivee.accept()).connect(), 15)
        except Exception as exc:  # noqa: BLE001 — une arrivée ratée ne concerne qu'elle
            logger.debug("liaison : arrivée abandonnée (%r)", exc)
            return
        cle = str(c.remote_id())
        inconnues = sum(len(v) for k, v in self._connexions.items() if not registre().liaison_connue(k))
        if not self._admise(cle) or (not registre().liaison_connue(cle) and inconnues >= INCONNUES_MAX):
            logger.warning("liaison refusée : clé %s inconnue", cle[:10])
            with contextlib.suppress(Exception):
                c.close(1, b"inconnu")
            return
        self._connexions.setdefault(cle, set()).add(c)
        veille = asyncio.create_task(self._veiller(c, cle))
        places = asyncio.Semaphore(FLUX_MAX)
        try:
            while True:
                await places.acquire()
                flux = await c.accept_bi()
                if not self._admise(cle):
                    break
                self._lancer(self._relayer(flux, places))
        except Exception as exc:  # noqa: BLE001 — la fin normale d'une connexion arrive aussi par là
            logger.debug("liaison %s fermée : %r", cle[:10], exc)
        finally:
            veille.cancel()
            with contextlib.suppress(Exception):
                c.close(0, b"")
            self._connexions.get(cle, set()).discard(c)
            if not self._connexions.get(cle):
                self._connexions.pop(cle, None)

    async def _veiller(self, c, cle: str) -> None:
        """Un code expiré ou un téléphone retiré ferme aussi ce qui est déjà ouvert."""
        while True:
            await asyncio.sleep(VERIFICATION_S)
            if not self._admise(cle):
                with contextlib.suppress(Exception):
                    c.close(1, b"retire")
                return

    def couper(self, cle: str) -> None:
        for c in list(self._connexions.get(cle, ())):
            with contextlib.suppress(Exception):
                c.close(1, b"retire")

    async def _relayer(self, flux, places: asyncio.Semaphore) -> None:
        sortie, entree = flux.send(), flux.recv()
        w = None
        try:
            port = _porte(bytes(await asyncio.wait_for(entree.read(1), 10)))
            if port is None:
                return
            r, w = await asyncio.open_connection("127.0.0.1", port)

            async def vers_la_porte() -> None:
                while b := await entree.read(65536):
                    w.write(b)
                    await w.drain()

            async def vers_le_telephone() -> None:
                while b := await r.read(65536):
                    await sortie.write_all(b)

            # Le premier qui finit ferme les deux : une page fermée ne laisse pas une génération tourner pour personne.
            sens = {asyncio.ensure_future(vers_la_porte()), asyncio.ensure_future(vers_le_telephone())}
            try:
                await asyncio.wait(sens, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in sens:
                    t.cancel()
                await asyncio.gather(*sens, return_exceptions=True)
        except Exception as exc:  # noqa: BLE001 — un flux perdu ne coupe pas les autres
            logger.debug("liaison : flux perdu (%r)", exc)
        finally:
            places.release()
            if w is not None:
                w.close()
            with contextlib.suppress(Exception):
                await sortie.finish()


_liaison = Liaison()


def liaison() -> Liaison:
    return _liaison


async def demarrer() -> None:
    if active():
        await _liaison.demarrer()


async def arreter() -> None:
    await _liaison.arreter()


async def regler(voulue: bool) -> dict[str, Any]:
    f = _fichier("liaison.json")
    provisoire = f.with_suffix(".tmp")
    provisoire.write_text(json.dumps({"active": bool(voulue)}), encoding="utf-8")
    provisoire.replace(f)
    await (_liaison.demarrer() if voulue else _liaison.arreter())
    return _liaison.as_dict()


def adresse_de_liaison(code: str) -> str:
    """Ce que porte le QR : la clé publique du PC et le code à usage unique, rien d'autre. Vide si la liaison n'est pas prête."""
    if _liaison.etat not in ("pret", "hors_ligne") or not _liaison.identifiant:
        return ""
    return f"hermes-os://relier?pc={_liaison.identifiant}&code={code}"
