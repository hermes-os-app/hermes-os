"""Owns the one llama-server process Hermes OS's local backend talks to.

Migration cahier des charges §5/§17: "ne crée pas un processus llama-server
différent pour chaque requête", and reload only on an actual KV/model/
context change, never on every call. `LlamaServerManager.ensure()` is the
single choke point: it compares the requested `LlamaCppProfile` against
the one the running process was started with, and only stops/restarts
when they differ.

`get_llamacpp_server_manager()` is a process-wide singleton (mirrors
`get_settings()`'s `@lru_cache`) so the many short-lived `LlamaCppClient`
instances `task_executor.py` constructs per call all share one real
subprocess instead of racing to start their own.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

import httpx

from backend.core.plateforme import DETACHE, SIGKILL, WINDOWS, tuer_arbre
from backend.runtime.llamacpp_catalog import LlamaCppProfile
from backend.runtime.moteur import placement

logger = logging.getLogger(__name__)

#: Sans mémoire épinglée, le GPU ne lit plus de pages de l'hôte. Cinq arrêts du runtime ROCm entre
#: le 4 et le 5 novembre, deux modèles, deux versions : `GCVM_L2_PROTECTION_FAULT` en lecture sur
#: une adresse qu'aucune zone du processus ne couvrait dans le vidage.
#: *Amendé le 2026-11-06* : ce n'était pas la seule cause. Deux fautes en deux heures sur m4, mémoire non épinglée, venues
#: du moteur de copie (`Faulty UTCL2 client ID: SDMA0`), sur Tiel comme sur les autres modèles. `HSA_ENABLE_SDMA=0` fait
#: copier par des noyaux de calcul. Hypothèse à son tour : seules plusieurs heures sans faute la trancheront.
ENV_SERVEUR = {"GGML_CUDA_NO_PINNED": "1", "HSA_ENABLE_SDMA": "0",
               # ROCm vide toute la carte sur le disque quand un moteur tombe : 15,3 Go par plantage, sans un mot (2026-12-29).
               "HSA_DISABLE_COREDUMP_ON_EXCEPTION": "1"}

#: Un `llama-server` chargé et muet occupait la carte à 99 % et doublait le temps de calcul de ses voisins : Jarvis lisait une
#: phrase en 1,18 s au lieu de 0,66 avec Omni et LFM3 au repos à côté. Une seule file matérielle par processus supprime ce
#: coût (carte à 13 %), sans rien prendre au modèle lui-même : LFM3, Bonsai et Muse Glimmer gardent leur débit (2026-12-25).
#: Strata n'y gagne rien, sa carte est déjà libre au repos : ses lanceurs ne le reçoivent pas.
ENV_LLAMACPP = {"GPU_MAX_HW_QUEUES": "1"}


def _charge(response: httpx.Response) -> bool:
    """Vrai sauf si `/health` dit explicitement que le modèle n'est pas encore chargé."""
    try:
        return response.json().get("loaded") is not False
    except (ValueError, AttributeError):
        return True


class LlamaServerStartError(RuntimeError):
    """llama-server exited, or never answered /health, before the deadline."""


#: Grâce laissée à llama-server après SIGTERM avant SIGKILL — voir `_stop_locked`.
DELAI_ARRET_S = 4.0


#: Le cache de prompts de llama-server, hors serveurs voix (`--no-cache-idle-slots`).
CACHE_RAM_MIO = 2048
#: Quand la RAM le permet : deux conversations moyennes n'entrent pas dans 2 048 Mio, et chaque retour à l'une relit tout.
#: Trois conversations de 23k jetons en alternance : 17,3 s au retour avec 2 048, 0,4 s avec 4 096 (experiments/relecture-2026-12).
CACHE_RAM_LARGE_MIO = 4096
#: Ce qui doit rester au PC une fois le modèle chargé et la réserve pleine.
RAM_POUR_LE_PC_GIO = 5.0


def reserve_de_contexte(ram_du_modele_gio: float | None, disponible_gio: float | None) -> int:
    """La réserve où attendent les conversations qu'un autre tour a sorties de l'unique place. Sans mesure de la RAM, la petite."""
    if disponible_gio is None:
        return CACHE_RAM_MIO
    reste = disponible_gio - float(ram_du_modele_gio or 0) - CACHE_RAM_LARGE_MIO / 1024
    return CACHE_RAM_LARGE_MIO if reste >= RAM_POUR_LE_PC_GIO else CACHE_RAM_MIO


def _ram_du_modele_gio(tag: str) -> float | None:
    """Ce que ses poids prendront en RAM (`ram_gb`, experts d'un MoE), que le profil ne porte pas."""
    from backend.core.config import load_models_config

    try:
        return (load_models_config().get("llamacpp") or {}).get(tag, {}).get("ram_gb")
    except Exception:  # noqa: BLE001 — inconnu vaut zéro : le modèle vit sur la carte
        return None


def _vram_du_modele_gio(tag: str) -> float:
    from backend.core.config import load_models_config

    try:
        return float((load_models_config().get("llamacpp") or {}).get(tag, {}).get("vram_gb") or 0)
    except Exception:  # noqa: BLE001 — inconnu : `placement` répartit
        return 0.0


def _ram_disponible_gio() -> float | None:
    from backend.runtime.resources.materiel import _ram_linux, _ram_windows

    try:
        libre = (_ram_windows() if os.name == "nt" else _ram_linux(Path("/")))[1]
    except Exception:  # noqa: BLE001 — sans mesure, la petite réserve
        return None
    return None if libre is None else libre / 2**30

#: Le slot d'un profil sauvegardé sur le disque à son arrêt, restauré à son prochain chargement (proposition 6 de la Factory,
#: mesuré le 2026-11-12 avec le binaire servi, build 12110, `experiments/slot-restauration/`) : 13 043 jetons sur Tiel (KV q8_0,
#: tête MTP) recalculés en 24,2 s à froid, servis en 1,46 s après restauration (0,22 s, fichier de 401 Mio) ; 12 869 sur le
#: 27B du cadrage (KV q4_0) : 30,8 s contre 1,56 s (fichier de 841 Mio). Réponse gloutonne identique, acceptation MTP
#: identique. Une bascule de modèle ne coûte plus le préremplissage du préfixe commun (instructions, schémas d'outils).
#: Au-delà de cette place, les fichiers les plus anciens partent : 65 000 jetons du 27B pèsent ~4 Gio.
SLOTS_PLACE_MAX = 8 * 2**30
DELAI_SLOT_S = 60.0
#: Ce qui suit le nom du modèle dans `nom_du_slot` : l'empreinte du profil, puis `.bin`, `.session` ou `-base…`.
_EMPREINTE_DE_SLOT = re.compile(r"[0-9a-f]{12}[.-]")


class LlamaServerManager:
    def __init__(
        self,
        *,
        binary: str,
        host: str = "127.0.0.1",
        port: int = 8090,
        startup_timeout: float = 180.0,
        dossier_slots: Optional[Path] = None,
    ) -> None:
        self._binary = binary
        self._dossier_slots = dossier_slots
        self._host = host
        self._port = port
        self._startup_timeout = startup_timeout
        self._process: Optional[subprocess.Popen] = None
        self._profile: Optional[LlamaCppProfile] = None
        self._chargements: set["asyncio.Future[bool]"] = set()  # une tâche que personne ne tient peut disparaître en route
        self._sans_attente: dict["asyncio.Future[bool]", LlamaCppProfile] = {}
        # Real, timed measurement (time.monotonic() start-to-health), not
        # an estimate — Runtime Center's "load time" (2026-09-26 llama.cpp
        # chantier §10/§11) reads this rather than fabricating one. `None`
        # until a load has actually happened this process's lifetime.
        self._last_load_time_s: Optional[float] = None
        self._version: Optional[str] = None
        from backend.core.verrou_partage import VerrouPartage
        from backend.runtime.contexte_de_base import ContexteDeBase

        self._lock = VerrouPartage()  # le Dialogue et l'Atelier chargent le modèle chacun depuis sa boucle

        self.base = ContexteDeBase(self)
        # A real file, not PIPE: reading a subprocess's PIPE while it is
        # still alive but stuck can deadlock once the OS pipe buffer fills.
        # A file has no such ceiling, and gives Runtime Center something
        # to tail later (§19 "voir logs").
        log_dir = Path(tempfile.gettempdir()) / "hermes_os_llamacpp"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / ("server.log" if port == 8090 else f"server-{port}.log")

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    @property
    def current_profile(self) -> Optional[LlamaCppProfile]:
        return self._profile if self._alive() else None

    @property
    def last_load_time_s(self) -> Optional[float]:
        """How long the most recent successful (re)load actually took —
        `None` before any load has happened. Not reset on a later failed
        load attempt: the last real number stays visible rather than
        disappearing just because the next attempt didn't produce one."""
        return self._last_load_time_s

    @property
    def version(self) -> Optional[str]:
        """`llama-server --version`'s own output, real and cached after
        the first successful call — `None` (not a guessed string) if the
        binary cannot even be invoked, which Runtime Center must be able
        to tell apart from "never asked" (2026-09-26 llama.cpp chantier
        §11: "afficher — quand une donnée n'existe pas")."""
        if self._version is None:
            try:
                result = subprocess.run(
                    [self._binary, "--version"], capture_output=True,
                    text=True, timeout=3, encoding="utf-8", errors="replace",
                )
                self._version = (result.stdout or result.stderr).strip() or None
            except (OSError, subprocess.TimeoutExpired):
                return None
        return self._version

    def _alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    async def ensure(self, profile: LlamaCppProfile) -> bool:
        """Make the running server match `profile`. Returns True if a
        (re)load actually happened, False if it already matched.

        Annuler une demande n'arrête pas le chargement en route : la suivante le trouve fait. Coupé à mi-chemin, il repartait de zéro,
        une minute de plus sur une carte de 8 Go pour qui reposait sa question par impatience (2026-12-29)."""
        self._abandonner(sauf=profile)
        chargement = asyncio.ensure_future(self._mettre_en_service(profile))
        self._chargements.add(chargement)
        chargement.add_done_callback(self._chargement_fini)
        try:
            return await asyncio.shield(chargement)
        except asyncio.CancelledError:
            if not chargement.done():
                self._sans_attente[chargement] = profile
            raise

    def _abandonner(self, sauf: Optional[LlamaCppProfile] = None) -> None:
        """Un chargement que plus personne n'attend ne retient ni un arrêt, ni un autre modèle."""
        for chargement, profile in list(self._sans_attente.items()):
            if profile != sauf:
                try:
                    chargement.get_loop().call_soon_threadsafe(chargement.cancel)
                except RuntimeError:  # sa boucle est fermée : il n'existe plus
                    self._sans_attente.pop(chargement, None)

    def _chargement_fini(self, chargement: "asyncio.Future[bool]") -> None:
        self._chargements.discard(chargement)
        if self._sans_attente.pop(chargement, None) and not chargement.cancelled() and chargement.exception():
            logger.warning("chargement en échec, plus personne ne l'attendait : %r", chargement.exception())

    async def _mettre_en_service(self, profile: LlamaCppProfile) -> bool:
        async with self._lock:
            if self._alive() and self._profile == profile:
                return False
            await self._stop_locked()
            await self._start_locked(profile)
            return True

    def _pid_on_port(self) -> Optional[int]:
        """PID of whatever process (if any) is currently listening on
        `self._port`, via `ss -tlnp` — best-effort, never raises."""
        if WINDOWS:  # `ss` n'existe pas ici : la table des ports du système
            try:
                import psutil

                return next((c.pid for c in psutil.net_connections(kind="tcp")
                             if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == self._port and c.pid), None)
            except Exception:  # noqa: BLE001
                return None
        try:
            result = subprocess.run(
                ["ss", "-tlnp", f"sport = :{self._port}"],
                capture_output=True, text=True, timeout=3, encoding="utf-8", errors="replace",
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        match = re.search(r"pid=(\d+)", result.stdout)
        return int(match.group(1)) if match else None

    async def _kill_foreign_squatter(self) -> None:
        """Bug found live (2026-09-24): a backend restart while llama-server
        was running orphaned it (`start_new_session=True` detaches it from
        the parent's process group, so it outlives a killed backend). The
        next `ensure()` call then spawned a *new* llama-server that failed
        to bind the already-occupied port and crashed near-instantly, but
        `_start_locked`'s health-check loop kept hitting the surviving
        orphan and concluded the new profile had loaded — silently serving
        a completely different model under the requested one's name. At
        this point `self._process` is always None (a fresh manager, or
        `_stop_locked` just ran), so anything answering on `self._port` is
        by definition not ours and must be cleared before we spawn.
        """
        pid = self._pid_on_port()
        if pid is None:
            return
        logger.warning(
            "llama-server port %d already held by unmanaged pid %d — "
            "killing it before starting a fresh server", self._port, pid,
        )
        if WINDOWS:
            # Le moteur est un enfant de celui qui tient le port (Strata) : tuer le second seul laisserait la carte pleine.
            await asyncio.to_thread(tuer_arbre, pid)
        else:
            try:
                os.kill(pid, SIGKILL)
            except OSError:
                pass
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and self._pid_on_port() == pid:
            await asyncio.sleep(0.2)

    async def _start_locked(self, profile: LlamaCppProfile) -> None:
        await self._kill_foreign_squatter()
        argv = [
            self._binary,
            "-m", profile.model_path,
            # Le réglage automatique de llama.cpp ne touche que ce qui n'est pas donné : `-ngl` absent, il mesure la place libre,
            # laisse 1 Gio au bureau et met le reste en RAM, sans rogner la fenêtre.
            *(["-fit", "on", "-fitt", "1024", "-fitc", str(profile.context)] if profile.gpu_layers < 0
              else ["-ngl", str(profile.gpu_layers)]),
            *await asyncio.to_thread(placement, self._binary, profile.device, _vram_du_modele_gio(profile.tag)),
            "-fa", profile.flash_attn,
            "-ctk", profile.ctk,
            "-ctv", profile.ctv,
            "-c", str(profile.pool or profile.context * profile.slots),
            "--host", self._host,
            "--port", str(self._port),
        ]
        if profile.mmproj_path:
            argv += ["--mmproj", profile.mmproj_path]
        if profile.brouillon_path:
            argv += ["-md", profile.brouillon_path, "-ngld", "999"]
        if profile.slots > 1:
            # Le pool vaut `slots × fenêtre` : `-c` seul laisserait les slots se partager une seule fenêtre. Mesuré
            # le 2026-11-04 : quatre prompts de 62 000 jetons simultanés, 3/3 partout, aucune fuite entre slots.
            argv += ["-np", str(profile.slots), "--kv-unified",
                     "--kv-unified-per-slot", str(profile.context)]
        argv += list(profile.extra_args)
        if self._slot_persistant(profile):
            argv += ["--slot-save-path", str(self._dossier_slots)]
        if profile.lanceur:
            # Un autre moteur que llama-server (Strata pour les fichiers Gyro) : aucun de ses drapeaux ne lui parle. Le
            # lanceur porte ses propres réglages, mesurés ; il ne reçoit que ce que Hermes OS décide, le port et la fenêtre.
            argv = [profile.lanceur, str(self._port), str(profile.context)]
            if profile.lanceur.endswith(".py"):  # Windows n'exécute pas un script par son nom
                argv.insert(0, sys.executable)
        elif "--cache-ram" not in argv and "--no-cache-idle-slots" not in argv:
            # 8 Gio par défaut : 9 à 13 Go de RAM anonyme relevés le 2026-10-15, et autant de moins pour les experts d'un MoE,
            # refusé le 2026-11-06 pour 0,3 Gio. Le préfixe du slot en cours n'en dépend pas, seule la reprise d'une autre session.
            argv += ["--cache-ram", str(reserve_de_contexte(_ram_du_modele_gio(profile.tag), _ram_disponible_gio()))]

        if profile.ctk != profile.ctv:
            # Mesuré le 2026-09-28 : le paquet système (build 10809) est
            # compilé sans GGML_CUDA_FA_ALL_QUANTS ; une paire mixte y fait
            # retomber l'attention sur le CPU, sans erreur — 53,8 pp /
            # 4,9 tok/s sur un prompt de 9,5k contre 372 / 23,5 avec le
            # même commit compilé avec l'option. Amendé le même jour : la
            # table de symboles de libggml-hip le dit (llamacpp_binary) ;
            # on ne se tait que sur un « complet » lu, jamais supposé.
            from backend.runtime.llamacpp_binary import verifier_binaire

            verdict = verifier_binaire(self._binary)
            if not verdict.kv_mixte_sur_gpu:
                logger.warning(
                    "%s: KV mixte %s/%s — exige un llama-server compilé avec "
                    "GGML_CUDA_FA_ALL_QUANTS=ON (%s : %s, %s), sinon l'attention "
                    "tourne sur le CPU, 5x plus lente", profile.tag, profile.ctk,
                    profile.ctv, self._binary, verdict.verdict, verdict.raison,
                )
        logger.info("starting llama-server for %s: %s", profile.tag, " ".join(argv))
        # Le journal d'un serveur qui vient de planter ne survivait pas à sa relance.
        try:
            if self.log_path.exists():
                self.log_path.replace(self.log_path.with_suffix(".precedent.log"))
        except OSError:  # sous Windows, un journal encore ouvert ne se renomme pas : ce n'est pas une raison de ne pas démarrer
            logger.info("journal précédent encore ouvert, il est remplacé")
        log_fh = self.log_path.open("w", encoding="utf-8")
        load_started = time.monotonic()
        self._process = subprocess.Popen(
            argv, stdout=log_fh, stderr=subprocess.STDOUT, **DETACHE,
            env={**os.environ, **ENV_SERVEUR, **({} if profile.lanceur else ENV_LLAMACPP),
                 **({"HERMES_MODELE": profile.tag} if profile.lanceur else {}),
                 **({"HERMES_LECTURE_GEMM": str(profile.lecture_gemm)} if profile.lecture_gemm else {}),
                 **({"HERMES_SLOTS_DISQUE": str(self._dossier_slots)} if profile.lanceur and self._slot_persistant(profile) else {})},
        )
        log_fh.close()  # le moteur a sa propre poignée ; la nôtre, gardée par une demande annulée, bloquait le démarrage suivant
        self._profile = None

        deadline = load_started + self._startup_timeout
        async with httpx.AsyncClient(timeout=3.0) as client:
            while time.monotonic() < deadline:
                if self._process.poll() is not None:
                    raise LlamaServerStartError(
                        f"llama-server exited (code {self._process.returncode}) "
                        f"before becoming healthy for {profile.tag} — see {self.log_path}:\n"
                        f"{self._tail()}"
                    )
                try:
                    response = await client.get(f"{self.base_url}/health")
                    # llama-server répond 503 tant qu'il charge. Le serveur de Strata répond 200 dès que son port
                    # écoute, avec `loaded: false` : sans ce champ lu, le premier tour partait sur un moteur absent.
                    if response.status_code == 200 and _charge(response):
                        self._profile = profile
                        self._last_load_time_s = time.monotonic() - load_started
                        await self._restaurer_le_slot(profile)
                        return
                except httpx.HTTPError:
                    pass
                # 0,25 s, pas 1 : un modèle déjà en mémoire vive est prêt en 3 à 5 s, et l'attente en ajoutait jusqu'à une.
                await asyncio.sleep(0.25)

        tail = self._tail()
        await self._stop_locked()
        raise LlamaServerStartError(
            f"llama-server did not become healthy within {self._startup_timeout}s "
            f"for {profile.tag} — see {self.log_path}:\n{tail}"
        )

    def _tail(self, n: int = 60) -> str:
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return ""
        return "\n".join(lines[-n:])

    # ── slot sur le disque (voir SLOTS_PLACE_MAX) ─────────────────────

    def _slot_persistant(self, profile: LlamaCppProfile) -> bool:
        """Seul un serveur à un slot, de llama-server, hors voix : Jarvis garde ses slots chauds autrement.

        Jamais avec un projecteur de vision. m5 et m11 du 2026-11-13 : Saluki (`--mmproj`), son slot restauré, ne rendait
        plus que « //// », même à « Dis bonjour » ; effacer le slot ne le guérissait pas, seul un redémarrage sans
        restauration. Le 27B-bs et Tiel, sans projecteur, ont répondu juste après la restauration de leur slot.

        Un lanceur seulement s'il le déclare (`slots_disque`) : Qwen4 sous Strata, 17,4 s de consignes rendues en 0,5."""
        return (self._dossier_slots is not None and (not profile.lanceur or profile.slots_disque) and profile.slots <= 1 and not profile.mmproj_path
                and "--no-cache-idle-slots" not in profile.extra_args and "--slot-save-path" not in profile.extra_args)

    @staticmethod
    def nom_du_slot(profile: LlamaCppProfile) -> str:
        """Un fichier par profil **exact** : un slot ne se restaure que dans le modèle, la fenêtre et le KV qui l'ont écrit.

        Et sous Strata, dans la version qui l'a écrit (2026-12-29) : son format est à lui, et rien ne promet que la suivante le relise."""
        import hashlib

        from backend.runtime.llamacpp_catalog import moteur_strata

        try:
            mtime = str(os.stat(profile.model_path).st_mtime_ns)
        except OSError:
            mtime = ""
        empreinte = hashlib.sha256("|".join((profile.model_path, mtime, profile.ctk, profile.ctv, str(profile.context),
                                             str(profile.pool), " ".join(profile.extra_args),
                                             *([moteur_strata(profile.lanceur)] if profile.lanceur else ()))).encode()).hexdigest()[:12]
        tag = "".join(c if c.isalnum() or c in "-._" else "_" for c in profile.tag)
        return f"{tag}-{empreinte}.bin"

    async def _action_slot(self, action: str, nom: str) -> Optional[dict]:
        try:
            async with httpx.AsyncClient(timeout=DELAI_SLOT_S) as client:
                r = await client.post(f"{self.base_url}/slots/0?action={action}", json={"filename": nom})
            if r.status_code != 200:
                logger.warning("slot %s de %s refusé (%s) : %s", action, nom, r.status_code, r.text[:300])
                return None
            return r.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("slot %s de %s impossible : %s", action, nom, exc)
            return None

    async def _restaurer_le_slot(self, profile: LlamaCppProfile) -> None:
        if not self._slot_persistant(profile):
            return
        fichier = self._dossier_slots / self.nom_du_slot(profile)
        self.base.contenu = ""
        if not fichier.is_file():
            return
        reponse = await self._action_slot("restore", fichier.name)
        if reponse is None:
            fichier.unlink(missing_ok=True)  # illisible pour ce binaire : ne pas le reproposer à chaque chargement
            return
        self.base.relire_sauvegarde(fichier)
        logger.info("slot de %s restauré : %s jetons en %s ms", profile.tag, reponse.get("n_restored"),
                    (reponse.get("timings") or {}).get("restore_ms"))

    async def _sauver_le_slot(self) -> None:
        profile = self._profile
        if profile is None or not self._slot_persistant(profile) or not self._alive():
            return
        nom = self.nom_du_slot(profile)
        reponse = await self._action_slot("save", nom)
        if reponse is None or not reponse.get("n_saved"):
            (self._dossier_slots / nom).unlink(missing_ok=True)
            return
        self.base.noter_sauvegarde(self._dossier_slots / nom)
        # Les autres réglages de ce modèle, jamais ses contextes de base (`<nom>-base-*.bin`) ni un autre modèle.
        prefixe, actuel = nom.rsplit("-", 1)[0] + "-", nom.removesuffix(".bin")
        for ancien in self._dossier_slots.glob(prefixe + "*"):
            if not ancien.name.startswith(actuel) and _EMPREINTE_DE_SLOT.match(ancien.name[len(prefixe):]):
                ancien.unlink(missing_ok=True)
        fichiers = sorted(self._dossier_slots.glob("*.bin"), key=lambda f: f.stat().st_mtime, reverse=True)
        total = 0
        for f in fichiers:
            total += f.stat().st_size
            if total > SLOTS_PLACE_MAX and f.name != nom:
                f.unlink(missing_ok=True)
        logger.info("slot de %s sauvegardé : %s jetons en %s ms", profile.tag, reponse.get("n_saved"),
                    (reponse.get("timings") or {}).get("save_ms"))

    def _oublier_le_slot(self) -> None:
        if self._profile is not None and self._dossier_slots is not None:
            (self._dossier_slots / self.nom_du_slot(self._profile)).unlink(missing_ok=True)
            self.base.oublier(self._profile)

    async def _stop_locked(self, oublier_le_slot: bool = False) -> None:
        if self._process is None:
            return
        if oublier_le_slot:
            # Boucle de Tiel du 2026-11-15 : un slot empoisonné, sauvé à chaque arrêt et restauré à chaque chargement,
            # faisait boucler sur « //// » toutes les instances suivantes. Un serveur qu'on arrête parce qu'il a
            # dégénéré ne doit rien léguer à la suivante.
            self._oublier_le_slot()
        else:
            await self._sauver_le_slot()
        if self._process.poll() is None:
            if WINDOWS:
                # `terminate` n'arrête ici que le lanceur : le moteur de Strata survivait, orphelin, avec toute la carte et 20 Go
                # de mémoire, et plus aucun modèle ne se chargeait (2026-12-28). L'arbre d'abord, tant que le parent le relie.
                await asyncio.to_thread(tuer_arbre, self._process.pid)
            self._process.terminate()
            try:
                # 4 s, pas 15 (mesuré le 2026-10-01) : au repos, llama-server
                # s'arrête en 2,2 s ; juste après un tour de Hermes Agent, il
                # attend que la connexion keep-alive de l'agent se ferme, et
                # chaque bascule de modèle payait les 15 s entières avant le
                # SIGKILL. Le tuer ne perd rien : aucun état sur disque.
                await asyncio.wait_for(
                    asyncio.get_event_loop().run_in_executor(None, self._process.wait),
                    timeout=DELAI_ARRET_S,
                )
            except asyncio.TimeoutError:
                self._process.kill()
                await asyncio.get_event_loop().run_in_executor(None, self._process.wait)
        self._process = None
        self._profile = None

    async def stop(self, oublier_le_slot: bool = False) -> None:
        self._abandonner()
        async with self._lock:
            await self._stop_locked(oublier_le_slot)


_manager: Optional[LlamaServerManager] = None


_manager_voix: Optional[LlamaServerManager] = None
_manager_cerveau: Optional[LlamaServerManager] = None


def get_llamacpp_server_manager() -> LlamaServerManager:
    global _manager
    if _manager is None:
        from backend.core.config import get_settings

        from backend.core import etat

        settings = get_settings()
        dossier = etat.chemin("llamacpp", "slots", "x").parent
        dossier.mkdir(parents=True, exist_ok=True)
        _manager = LlamaServerManager(
            binary=settings.llamacpp_binary,
            host=settings.llamacpp_host,
            port=settings.llamacpp_port,
            dossier_slots=dossier,
        )
    return _manager


def get_llamacpp_voix_manager() -> LlamaServerManager:
    """Le second processus : Omni, pour Jarvis mobile, sur son propre port.

    Hors de la rotation du port 8090 : `ensure` sur un autre profil y arrête le serveur, et la voix ne doit jamais
    dépendre du modèle qu'une mission a demandé. Son droit sur la carte passe par `backend/voice/omni.py`."""
    global _manager_voix
    if _manager_voix is None:
        from backend.core.config import get_settings

        settings = get_settings()
        _manager_voix = LlamaServerManager(
            binary=settings.llamacpp_binary,
            host=settings.llamacpp_host,
            port=settings.llamacpp_voix_port,
        )
    return _manager_voix


def get_llamacpp_cerveau_manager() -> LlamaServerManager:
    """Le rédacteur de Jarvis : à côté du 8090, pour qu'une tâche ne lui prenne pas sa place. Droit sur la carte : `omni.py`."""
    global _manager_cerveau
    if _manager_cerveau is None:
        from backend.core.config import get_settings

        settings = get_settings()
        _manager_cerveau = LlamaServerManager(
            binary=settings.llamacpp_binary,
            host=settings.llamacpp_host,
            port=settings.llamacpp_cerveau_port,
        )
    return _manager_cerveau


def reset_llamacpp_server_manager_for_tests() -> None:
    """Test-only: drop the singleton so a test can inject its own manager
    (e.g. one pointed at a fake binary) without a real subprocess."""
    global _manager, _manager_voix
    _manager = None
    _manager_voix = None
