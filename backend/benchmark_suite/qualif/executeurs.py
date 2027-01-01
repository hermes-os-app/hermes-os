"""Les chemins d'inférence de la qualification — un par mode, jamais
mélangés.

`ExecuteurDirect` parle au llama-server de production par `LlamaCppClient`,
et à lui seul : pas `build_inference_client`, dont le repli vers Ollama
ferait passer une mesure Ollama pour une mesure llama.cpp. Un tag absent
du catalogue llama.cpp n'est pas « servi autrement » : l'exécution est
bloquée, avec sa raison.

`ExecuteurAgent` passe par le vrai Hermes Agent des missions — la session
ACP (`sessions_de_mission.registre().tour`), ou, sur demande explicite, le
mode jetable de l'adaptateur CLI. Jamais l'un à la place de l'autre sans
le dire : le chemin emprunté est enregistré avec chaque item.

`ExecuteurClassifieur` interroge un classifieur GLiNER2 par son runtime
natif, dans son propre interpréteur (règle d'isolation HOS-103), jamais
sous le `.venv` de Hermes OS.

Le modèle réellement exécuté est vérifié à chaque appel : profil servi par
`LlamaServerManager` et `model_path` de `/props` en direct, modèles vus par
le relais d'inférence en mode agent. Une réponse d'un autre modèle n'est
jamais notée au nom du candidat.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from backend.benchmark_suite.qualif.modele import ModeExecution, ModeleCible, TypeModele

logger = logging.getLogger("hermes_os.benchmark_suite.qualif.executeurs")


class ExecuteurIndisponible(RuntimeError):
    """Le chemin d'inférence ne peut pas être ouvert — un prérequis, pas
    une incompétence du modèle."""


@dataclass
class Reglage:
    """Paramètres de génération — enregistrés avec chaque exécution pour
    qu'une campagne soit reproductible."""

    #: `None` : rien n'est envoyé, le serveur garde son réglage.
    temperature: Optional[float] = 0.0
    top_p: Optional[float] = None
    think: Optional[bool] = None
    max_tokens: int = 4096
    reasoning_effort: Optional[str] = None
    reasoning_budget_tokens: Optional[int] = None

    def as_dict(self) -> dict[str, Any]:
        return {"temperature": self.temperature, "top_p": self.top_p, "think": self.think,
                "max_tokens": self.max_tokens, "reasoning_effort": self.reasoning_effort,
                "reasoning_budget_tokens": self.reasoning_budget_tokens}


@dataclass
class Reponse:
    texte: str
    finish_reason: Optional[str]
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    mesures: dict[str, Any] = field(default_factory=dict)
    modele_execute: Optional[str] = None
    duree_s: float = 0.0

    @property
    def tronquee(self) -> bool:
        return self.finish_reason == "length"


@dataclass
class TourAgent:
    texte: str
    abouti: bool
    stop: str = ""
    erreur: str = ""
    outils: list[dict[str, Any]] = field(default_factory=list)
    #: Les tags vus par le relais pour cette session — le modèle réellement
    #: appelé par l'agent, pas celui qu'on lui a demandé.
    modeles_vus: list[str] = field(default_factory=list)
    chemin: str = ""
    jetons_entree: int = 0
    jetons_sortie: int = 0
    duree_s: float = 0.0


def sha256_fichier(chemin: str) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with open(chemin, "rb") as f:
            for bloc in iter(lambda: f.read(1 << 20), b""):
                h.update(bloc)
        return h.hexdigest()
    except OSError:
        return None


# ── Mode A : direct llama.cpp ─────────────────────────────────────────

class ExecuteurDirect:
    mode = ModeExecution.DIRECT_LLAMA_CPP

    def __init__(self, cible: ModeleCible, num_ctx: int, reglage: Reglage, *,
                 client: Any = None, manager: Any = None,
                 resolveur: Optional[Callable[[str, Optional[int]], Any]] = None) -> None:
        self.cible = cible
        self.num_ctx = num_ctx
        self.reglage = reglage
        self._client = client
        self._manager = manager
        self._resolveur = resolveur
        self._profil_attendu: Any = None
        self.runtime: dict[str, Any] = {}

    def _manager_(self) -> Any:
        if self._manager is None:
            from backend.runtime.llamacpp_server import get_llamacpp_server_manager

            self._manager = get_llamacpp_server_manager()
        return self._manager

    def _resoudre(self) -> Any:
        if self._resolveur is not None:
            return self._resolveur(self.cible.tag, self.num_ctx)
        from backend.runtime.llamacpp_catalog import list_catalog_tags, resolve_profile

        if self.cible.tag not in list_catalog_tags():
            raise ExecuteurIndisponible(
                f"{self.cible.tag!r} n'est pas au catalogue llama.cpp : aucune mesure "
                "directe llama.cpp n'est possible (et aucune autre ne sera présentée comme telle)")
        return resolve_profile(self.cible.tag, self.num_ctx, fenetre_de_banc=True)

    async def preparer(self) -> dict[str, Any]:
        """Met le modèle en service (sous le bail porté par la campagne) et
        relève ce qui est réellement servi."""
        profil = self._resoudre()
        manager = self._manager_()
        debut = time.perf_counter()
        await manager.ensure(profil)
        chargement = time.perf_counter() - debut
        self._profil_attendu = profil
        if self._client is None:
            from backend.connectors.llamacpp_client import LlamaCppClient

            self._client = LlamaCppClient(timeout=900.0, default_num_ctx=self.num_ctx,
                                          manager=manager)
        props = await self.props()
        binaire = _binaire_serveur()
        self.runtime = {
            "moteur": "llama.cpp", "binaire": binaire,
            "binaire_sha256": sha256_fichier(binaire) if binaire else None,
            "version": getattr(manager, "version", None),
            "gguf": getattr(profil, "model_path", None),
            "mmproj": getattr(profil, "mmproj_path", None),
            "ctk": getattr(profil, "ctk", None), "ctv": getattr(profil, "ctv", None),
            "flash_attn": getattr(profil, "flash_attn", None),
            "gpu_layers": getattr(profil, "gpu_layers", None),
            "extra_args": list(getattr(profil, "extra_args", ()) or ()),
            "contexte_configure": getattr(profil, "context", None),
            "contexte_demande": self.num_ctx,
            "contexte_servi": _n_ctx(props),
            "contexte_annonce": _n_ctx_train(props),
            "chargement_s": round(chargement, 2),
            "reglage": self.reglage.as_dict(),
        }
        verifie = self.modele_servi(props)
        if verifie != self.cible.tag:
            raise ExecuteurIndisponible(
                f"llama-server sert {verifie!r} au lieu de {self.cible.tag!r} après ensure()")
        return self.runtime

    @property
    def profil(self) -> Any:
        """Le profil llama.cpp mis en service par `preparer`."""
        return self._profil_attendu

    def manager(self) -> Any:
        return self._manager_()

    async def props(self) -> dict[str, Any]:
        """`/props` du serveur, ou `{}` — absent plutôt qu'inventé."""
        client = getattr(self._client, "_client", None)
        base = getattr(self._manager_(), "base_url", "")
        if client is None or not base:
            return {}
        try:
            r = await client.get(f"{base}/props", timeout=10.0)
            return r.json() if r.status_code == 200 else {}
        except Exception:  # noqa: BLE001 - une sonde ne fait pas échouer la mesure
            return {}

    def modele_servi(self, props: Optional[dict[str, Any]] = None) -> Optional[str]:
        """Le tag réellement servi : le profil vivant du gestionnaire, et —
        quand `/props` le dit — le GGUF chargé par le processus."""
        courant = getattr(self._manager_(), "current_profile", None)
        if courant is None:
            return None
        if self._profil_attendu is not None and courant != self._profil_attendu:
            return getattr(courant, "tag", None) or "profil_different"
        chemin = (props or {}).get("model_path")
        attendu = getattr(courant, "model_path", None)
        # Un lanceur peut servir une copie convertie du modèle, rangée dans le dossier du modèle (Strata, `main/compact/Compact.gguf`) :
        # Qwen4 était refusé pour son nom de fichier, et n'avait jamais été mesuré par ce banc (2026-12-26).
        converti = chemin and attendu and getattr(courant, "lanceur", None) and Path(attendu).parent in Path(chemin).parents
        if chemin and attendu and not converti and Path(chemin).name != Path(attendu).name:
            return f"gguf:{Path(chemin).name}"
        return getattr(courant, "tag", None)

    async def completer(self, messages: list[dict[str, Any]], *,
                        max_tokens: Optional[int] = None,
                        tools: Optional[list[dict[str, Any]]] = None,
                        think: Optional[bool] = None,
                        reasoning_budget_tokens: Optional[int] = None) -> Reponse:
        from backend.benchmark_suite.telemetry import measured_call

        r = self.reglage
        debut = time.perf_counter()
        texte, appels, tele = await measured_call(
            self._client, self.cible.tag, messages, num_ctx=self.num_ctx,
            temperature=r.temperature, top_p=r.top_p,
            think=r.think if think is None else think, tools=tools,
            max_tokens=max_tokens or r.max_tokens, reasoning_effort=r.reasoning_effort,
            reasoning_budget_tokens=(r.reasoning_budget_tokens if reasoning_budget_tokens is None
                                     else reasoning_budget_tokens))
        from dataclasses import asdict

        mesures = {k: v for k, v in asdict(tele).items() if v is not None}
        return Reponse(texte=texte, finish_reason=tele.finish_reason, tool_calls=appels,
                       mesures=mesures, modele_execute=self.modele_servi(),
                       duree_s=time.perf_counter() - debut)

    async def compter_jetons(self, texte: str) -> Optional[int]:
        """Jetons au sens du tokenizer **du modèle servi** (`/tokenize`)."""
        client = getattr(self._client, "_client", None)
        base = getattr(self._manager_(), "base_url", "")
        if client is None or not base:
            return None
        try:
            r = await client.post(f"{base}/tokenize", json={"content": texte}, timeout=120.0)
            if r.status_code != 200:
                return None
            return len(r.json().get("tokens") or [])
        except Exception:  # noqa: BLE001
            return None

    async def fermer(self) -> None:
        if self._client is not None and hasattr(self._client, "aclose"):
            try:
                await self._client.aclose()
            except Exception:  # noqa: BLE001
                pass


def _binaire_serveur() -> Optional[str]:
    try:
        from backend.core.config import get_settings

        return str(get_settings().llamacpp_binary)
    except Exception:  # noqa: BLE001
        return None


def _n_ctx(props: dict[str, Any]) -> Optional[int]:
    gen = props.get("default_generation_settings") or {}
    v = gen.get("n_ctx") or props.get("n_ctx")
    return int(v) if v else None


def _n_ctx_train(props: dict[str, Any]) -> Optional[int]:
    meta = props.get("model_meta") or {}
    v = meta.get("n_ctx_train") or props.get("n_ctx_train")
    return int(v) if v else None


# ── Mode B : Hermes Agent ─────────────────────────────────────────────

CHEMINS_AGENT = ("acp", "cli")


class ExecuteurAgent:
    """Un tour du vrai Hermes Agent par item, dans un workspace jetable.

    Une session neuve par item : l'item N ne doit rien hériter de l'item
    N-1, sans quoi on mesurerait l'ordre des items autant que le modèle.
    """

    mode = ModeExecution.HERMES_AGENT

    def __init__(self, cible: ModeleCible, num_ctx: int, *, chemin: str = "acp",
                 sessions: Any = None, relais: Any = None,
                 servir: Optional[Callable[[str, int], Any]] = None,
                 cli: Optional[Callable[..., Any]] = None,
                 prerequis: Optional[Callable[[], Any]] = None,
                 manager: Any = None) -> None:
        self._manager = manager
        if chemin not in CHEMINS_AGENT:
            raise ValueError(f"chemin d'agent inconnu {chemin!r} — {CHEMINS_AGENT}")
        self.cible = cible
        self.num_ctx = num_ctx
        self.chemin = chemin
        self._sessions = sessions
        self._relais = relais
        self._servir = servir
        self._cli = cli
        self._prerequis = prerequis
        self.runtime: dict[str, Any] = {}

    async def preparer(self) -> dict[str, Any]:
        if self.chemin == "acp":
            etat = (self._prerequis or _prerequis_harnais)()
            if not getattr(etat, "pret", False):
                explication = getattr(etat, "explication", lambda: str(etat))()
                raise ExecuteurIndisponible(
                    f"harnais ACP de Hermes Agent indisponible : {explication} — "
                    "aucun repli silencieux vers le mode jetable (choisir chemin_agent=cli "
                    "explicitement pour le qualifier)")
        base = await self._servir_modele()
        self.runtime = {"moteur": "hermes-agent", "chemin_agent": self.chemin,
                        "version_agent": _version_agent(), "point_d_acces": base,
                        "contexte_demande": self.num_ctx}
        return self.runtime

    async def _servir_modele(self) -> str:
        if self._servir is not None:
            return await self._servir(self.cible.tag, self.num_ctx)
        from backend.connectors.llamacpp_client import LlamaCppClient

        client = LlamaCppClient(timeout=600.0)
        try:
            return await client.servir(self.cible.tag, self.num_ctx)
        finally:
            await client.aclose()

    async def tour(self, texte: str, workspace: str, *, delai: float,
                   reglage: Optional[dict[str, Any]] = None) -> TourAgent:
        """`reglage` (think / reasoning_budget_tokens…) passe par le relais
        d'inférence, sur chaque requête de l'agent pendant le tour. Le mode
        jetable n'a pas de relais : il ne l'applique pas, et le dit."""
        await self._servir_modele()
        if self.chemin == "acp":
            return await self._tour_acp(texte, workspace, delai, reglage)
        if reglage:
            logger.warning("chemin_agent=cli : réglage de raisonnement %s non appliqué", reglage)
        return await self._tour_cli(texte, workspace, delai)

    async def _tour_acp(self, texte: str, workspace: str, delai: float,
                        reglage: Optional[dict[str, Any]] = None) -> TourAgent:
        sessions = self._sessions
        if sessions is None:
            from backend.ral.adapters.sessions_de_mission import registre

            sessions = registre()
        relais = self._relais
        if relais is None:
            from backend.runtime import relais_agent as relais
        # `mission:` : une clé propre à un seul item, que la fermeture
        # emporte — jamais une session de projet qui survivrait.
        cle = f"mission:qualif-{uuid.uuid4().hex[:12]}"
        outils: list[dict[str, Any]] = []
        en_cours: dict[str, dict[str, Any]] = {}

        def observer(genre: str, fragment: str, appels: Any = None) -> None:
            if genre == "outil_debut":
                for a in appels or []:
                    fn = a.get("function") or {}
                    en_cours[a.get("id", "")] = {"name": fn.get("name"),
                                                 "arguments": fn.get("arguments"),
                                                 "debut": time.monotonic()}
            elif genre == "outil_fin":
                for a in appels or []:
                    outils.append({"name": a.get("name"), "arguments": a.get("arguments"),
                                   "result": _tronquer(str(a.get("result") or ""), 4000)})

        debut = time.perf_counter()
        try:
            tour = await sessions.tour(cle, workspace, texte, modele=self.cible.tag,
                                       delai=delai, au_fil_de_l_eau=observer,
                                       **({"reglage": reglage} if reglage else {}))
        finally:
            try:
                await sessions.fermer(cle)
            except Exception:  # noqa: BLE001
                logger.debug("fermeture de session de qualification", exc_info=True)
        vus = [str(e.get("modele")) for e in (relais.etat().get("recents") or [])
               if e.get("cle") == cle and e.get("modele")]
        return TourAgent(texte=getattr(tour, "texte", ""), abouti=bool(getattr(tour, "abouti", False)),
                         stop=getattr(tour, "stop", ""), erreur=getattr(tour, "erreur", ""),
                         outils=outils, modeles_vus=sorted(set(vus)), chemin="acp",
                         jetons_entree=int(getattr(tour, "jetons_entree", 0) or 0),
                         jetons_sortie=int(getattr(tour, "jetons_sortie", 0) or 0),
                         duree_s=time.perf_counter() - debut)

    async def _tour_cli(self, texte: str, workspace: str, delai: float) -> TourAgent:
        """Le mode jetable des missions (`HermesAgentCliChatCapability`),
        terminal désactivé comme en production."""
        debut = time.perf_counter()
        if self._cli is not None:
            return await self._cli(texte, workspace, delai)
        from backend.ral.adapters.hermes_agent_cli import (
            HermesAgentCliConfig, HermesAgentCliError, HermesAgentCliRuntime)

        runtime = HermesAgentCliRuntime(HermesAgentCliConfig(
            model=self.cible.tag, timeout_seconds=delai))
        await runtime.start()
        cap = runtime.get("chat")
        base = self.runtime.get("point_d_acces") or await self._servir_modele()
        try:
            rep = await cap.chat([{"role": "user", "content": texte}], runtime_ctx={
                "workspace": workspace, "model": self.cible.tag, "provider": "custom",
                "base_url": base, "toolsets": ["coding"]})
        except HermesAgentCliError as exc:
            return TourAgent(texte="", abouti=False, erreur=str(exc), chemin="cli",
                             duree_s=time.perf_counter() - debut)
        meta = rep.metadata or {}
        # L'usage de l'agent ne dit le modèle que s'il l'a écrit : sinon le
        # champ retombe sur le modèle demandé, ce qui ne prouve rien.
        return TourAgent(texte=rep.content, abouti=True, chemin="cli",
                         modeles_vus=[], jetons_entree=int(meta.get("prompt_tokens") or 0),
                         jetons_sortie=int(meta.get("completion_tokens") or 0),
                         duree_s=time.perf_counter() - debut)

    async def compter_jetons(self, texte: str) -> Optional[int]:
        """Le tokenizer du modèle servi, interrogé directement : l'agent ne
        dit pas combien de jetons il a envoyés avant de les envoyer."""
        manager = self._manager
        if manager is None:
            from backend.runtime.llamacpp_server import get_llamacpp_server_manager

            manager = get_llamacpp_server_manager()
        base = getattr(manager, "base_url", "")
        if not base:
            return None
        import httpx

        try:
            async with httpx.AsyncClient(timeout=120.0) as c:
                r = await c.post(f"{base}/tokenize", json={"content": texte})
            return len(r.json().get("tokens") or []) if r.status_code == 200 else None
        except Exception:  # noqa: BLE001
            return None

    def modele_servi(self) -> Optional[str]:
        """Le tag que llama-server sert maintenant — sous le bail exclusif de
        la campagne, le seul modèle que l'agent a pu atteindre."""
        manager = self._manager
        if manager is None:
            from backend.runtime.llamacpp_server import get_llamacpp_server_manager

            manager = get_llamacpp_server_manager()
        return getattr(getattr(manager, "current_profile", None), "tag", None)

    async def fermer(self) -> None:
        return None


def _prerequis_harnais() -> Any:
    from backend.ral.adapters.prerequis_harnais import verifier

    return verifier()


def _version_agent() -> Optional[str]:
    racine = Path.home() / ".hermes" / "hermes-agent"
    try:
        r = subprocess.run(["git", "-C", str(racine), "log", "-1", "--format=%h %s"],
                           capture_output=True, text=True, timeout=5, encoding="utf-8", errors="replace")
        return r.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def _tronquer(texte: str, n: int) -> str:
    return texte if len(texte) <= n else texte[:n] + f"… [{len(texte) - n} car. coupés]"


# ── Classifieur natif ─────────────────────────────────────────────────

#: L'interpréteur qui porte `gliner2` (service hermes-os-decide).
GLINER_PYTHON = Path.home() / ".local/share/hermes-os/gliner-venv/bin/python"
RACINE_MODELES = Path.home() / "AI" / "Models"
_PILOTE_GLINER = Path(__file__).parent / "pilotes" / "gliner_classer.py"


def classifieurs_installes(racine: Path = RACINE_MODELES) -> list[dict[str, Any]]:
    """Les classifieurs GLiNER2 présents sur le disque. Reconnus par leur
    configuration (`model_type: extractor`, `encoder_config/`), jamais par
    leur nom."""
    trouves = []
    if not racine.is_dir():
        return trouves
    for d in sorted(p for p in racine.iterdir() if p.is_dir()):
        cfg = d / "config.json"
        try:
            brut = json.loads(cfg.read_text(encoding="utf-8")) if cfg.is_file() else {}
        except (OSError, ValueError):
            continue
        if brut.get("model_type") == "extractor" and (d / "encoder_config").exists():
            trouves.append({"model": f"gliner:{d.name}", "chemin": str(d),
                            "type": TypeModele.CLASSIFIEUR.value})
    return trouves


class ExecuteurClassifieur:
    mode = ModeExecution.CLASSIFIEUR_NATIF

    def __init__(self, cible: ModeleCible, *, python: Path = GLINER_PYTHON,
                 executer: Optional[Callable[..., Any]] = None) -> None:
        self.cible = cible
        self._python = python
        self._executer = executer
        self.runtime: dict[str, Any] = {}

    async def preparer(self) -> dict[str, Any]:
        chemin = self.cible.runtime.get("chemin")
        if not chemin or not Path(chemin).is_dir():
            raise ExecuteurIndisponible(f"classifieur {self.cible.tag!r} introuvable sur le disque")
        if self._executer is None and not self._python.is_file():
            raise ExecuteurIndisponible(f"interpréteur GLiNER2 absent ({self._python})")
        self.runtime = {"moteur": "gliner2", "interpreteur": str(self._python),
                        "modele": chemin, "poids_sha256": sha256_fichier(
                            str(Path(chemin) / "model.safetensors"))}
        return self.runtime

    async def classer(self, items: list[dict[str, Any]], profils: dict[str, Any],
                      *, delai: float) -> dict[str, Any]:
        """Un seul processus pour tout le lot : charger le modèle coûte des
        secondes, une prédiction des centaines de millisecondes."""
        entree = {"modele": self.cible.runtime["chemin"], "profils": profils, "items": items}
        if self._executer is not None:
            return await self._executer(entree)
        from backend.security.sous_processus import environnement_minimal

        with tempfile.TemporaryDirectory(prefix="qualif_gliner_") as tmp:
            f_in, f_out = Path(tmp) / "entree.json", Path(tmp) / "sortie.json"
            f_in.write_text(json.dumps(entree, ensure_ascii=False), encoding="utf-8")
            env = environnement_minimal({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                                         "OMP_NUM_THREADS": os.environ.get("DECIDE_THREADS", "12")})
            proc = await asyncio.create_subprocess_exec(
                str(self._python), str(_PILOTE_GLINER), str(f_in), str(f_out), env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                _, err = await asyncio.wait_for(proc.communicate(), delai)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                raise ExecuteurIndisponible(f"classifieur : délai de {delai:.0f} s dépassé")
            if proc.returncode != 0 or not f_out.is_file():
                raise ExecuteurIndisponible(
                    "classifieur en échec : " + (err or b"").decode(errors="replace")[-600:])
            return json.loads(f_out.read_text(encoding="utf-8"))

    async def fermer(self) -> None:
        return None
