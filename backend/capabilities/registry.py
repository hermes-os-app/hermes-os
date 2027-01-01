"""Registre des modèles spécialisés (STT/TTS/vision/embedding/OCR/reranker/
VAD/wakeword) — HOS-2026-09-26, méga-prompt §4.

Chaque entrée est **mesurée**, jamais supposée : un ``is_available()`` réel
pour STT/TTS (déjà écrit dans ``backend/voice/locale.py``, HOS-175), une
lecture réelle de ``config/models.yaml`` pour vision/embedding, et une
absence honnête — avec ce qui compense ou pas — pour OCR/reranker/VAD/
wakeword, qui n'existent nulle part dans ce dépôt à cette date.

Trois découvertes ont changé le statut initialement attendu :

* **embedding** — amendé le 2026-09-27 (G-46). Ce module avait d'abord
  rapporté DECLARED_NOT_WIRED en ne regardant que
  ``backend/memory/embedding_index.py`` (hash SHA256, sans appelant de
  production) sans voir le second circuit, déjà réel : ``EchoAgent`` →
  ``DocumentStore`` → une fonction d'embedding ChromaDB, servie par
  ``/memory/index``/``/memory/search`` et tous les outils MCP
  ``memory_index``/``memory_recall``. Ce circuit appelait Ollama, absent
  de cette machine (« llamacpp » primaire) : chaque appel réel échouait
  avec une 500, jamais silencieusement. La moitié « faux succès » du
  défaut était vue ; la moitié « faux échec » ne l'était pas — les deux
  symétriques que CLAUDE.md nomme. Corrigé : ``EchoAgent`` appelle
  désormais ``backend/embeddings/client.py``, vers un service CPU
  résident réel (``hermes-os-embedding.service``).
* **reranker** n'a pas de compensation honnête par similarité cosinus sur
  ``EmbeddingIndex`` (toujours à vecteurs de hachage, sans rapport avec le
  circuit ci-dessus). Le rapporter comme « compensé » serait un succès cru
  sur parole.

**OCR**, en revanche, a une compensation réelle et déjà décidée dans le
code : ``backend/documents/extractor.py::_extract_image`` redirige
explicitement vers le rôle vision (Hermes Eyes) plutôt que d'ajouter une
dépendance OCR pour un gain plus étroit.

**Amendé le 2026-09-27 (G-46 2/2)** : reranker et OCR sont désormais
réels, ce qui remplace les deux paragraphes ci-dessus, laissés en place
pour la trace. LightOnOCR-2-1B et Qwen3-Reranker-0.6B tournent sur la
même rotation GPU à la demande que ``vision`` (``LlamaServerManager``,
port 8090) — outils MCP ``extract_text_from_image`` et
``rerank_passages``. Qwen3-Reranker-**4B**, essayé en premier sur
l'hypothèse (2026-09-27) que le swap étant de toute façon payé, autant
garder la meilleure qualité, a été mesuré non fonctionnel avant d'être
catalogué : ``/v1/rerank`` répond 200 mais ``relevance_score`` reste
0,0 pour tout document, y compris le passage manifestement pertinent —
une conversion GGUF tierce défectueuse, pas un jugement de qualité. Le
0.6B, testé dans les mêmes conditions, note correctement. OCR reste
``COMPENSATED`` (repli vision) uniquement si le rôle disparaît de
``config/models.yaml`` ou si son GGUF disparaît du disque ; le reranker
reste ``NOT_AVAILABLE`` (jamais compensé par la similarité hash) dans
les mêmes conditions.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from enum import Enum


class CapabilityStatus(str, Enum):
    #: Mesuré présent et exercé par un chemin d'appel réel.
    REAL = "real"
    #: Un rôle/une config existe mais aucun chemin d'appel réel ne
    #: produit le résultat attendu — décrit une lacune, pas une capacité.
    DECLARED_NOT_WIRED = "declared_not_wired"
    #: Pas de modèle dédié, mais une autre capacité réelle du dépôt en
    #: tient lieu, par décision documentée.
    COMPENSATED = "compensated"
    #: Le modèle est sur le disque, mais aucun chemin d'appel ne l'utilise
    #: encore — une lacune de câblage, pas une absence (2026-09-26 : la
    #: première version de ce registre rapportait « absents » des modèles
    #: téléchargés, faute d'avoir regardé ~/AI/Models).
    ON_DISK_NOT_WIRED = "on_disk_not_wired"
    #: Ni modèle dédié, ni compensation réelle.
    NOT_AVAILABLE = "not_available"


@dataclass(frozen=True)
class Capability:
    category: str
    provider: str
    status: CapabilityStatus
    detail: str
    compensated_by: str | None = None

    def to_dict(self) -> dict:
        return {
            "category": self.category, "provider": self.provider,
            "status": self.status.value, "detail": self.detail,
            "compensated_by": self.compensated_by,
        }


def _dossier_modeles() -> Path:
    return Path(os.environ.get("HERMES_MODELS_DIR", os.path.expanduser("~/AI/Models")))


def _sur_disque(*relatifs: str) -> list[str]:
    """Those of these paths (relative to the models dir, globs allowed)
    that exist — the evidence behind ON_DISK_NOT_WIRED, never a name
    taken from config."""
    racine = _dossier_modeles()
    trouves = []
    for rel in relatifs:
        trouves += sorted(str(p.relative_to(racine)) for p in racine.glob(rel))
    return trouves


#: Le moteur du classifieur → (nom affiché, service, fichier du modèle).
#: Suit `integrations/laya/client.moteur()` : la capacité décrit le moteur
#: que le routage interroge réellement, pas celui d'avant (2026-10-02).
_CLASSIFIEURS = {
    "decide": ("GLiNER2.5-Decide (System 1)", "hermes-os-decide",
               "GLiNER2.5-Decide/model.safetensors"),
    "laya": ("Laya multilingual (System 1)", "hermes-os-laya", "Laya/model.safetensors"),
}


def _classification() -> Capability:
    from backend.integrations.laya.client import moteur, sante

    nom, service, fichier = _CLASSIFIEURS[moteur()]
    etat = sante()
    if etat and etat.get("status") == "ready":
        return Capability(
            "classification", nom, CapabilityStatus.REAL,
            (f"Service {service} en veille derrière sa socket, réveillé par la prochaine requête. "
             if etat.get("en_veille") else f"Service {service} prêt (chargé en {etat.get('load_s')} s, CPU). ")
            + "Filet de sécurité du routage derrière les règles explicites — "
            "backend/core/task_type_resolver.py.",
        )
    fichiers = _sur_disque(fichier)
    return Capability(
        "classification", nom,
        CapabilityStatus.ON_DISK_NOT_WIRED if fichiers else CapabilityStatus.NOT_AVAILABLE,
        f"Service {service} injoignable — le routage retombe sur ses règles "
        "déterministes." + (f" Modèle présent : {fichiers[0]}." if fichiers else ""),
        compensated_by="règles de backend/core/task_type_resolver.py",
    )


def _stt() -> Capability:
    from backend.voice.locale import WhisperLocal

    provider = WhisperLocal()
    if provider.is_available():
        return Capability(
            "stt", provider.get_name(), CapabilityStatus.REAL,
            "faster-whisper small/int8, CPU uniquement — mesuré "
            "2026-08-26 (backend/voice/locale.py), 1,5 s de transcription.",
        )
    return Capability(
        "stt", "faster-whisper", CapabilityStatus.NOT_AVAILABLE,
        "paquet faster-whisper absent de .venv.",
    )


def _tts() -> Capability:
    from backend.voice.locale import synthese_choisie

    provider = synthese_choisie()
    if provider.is_available():
        return Capability(
            "tts", provider.get_name(), CapabilityStatus.REAL,
            "Voix serveur retenue (réglage `voix_serveur`), CPU uniquement — "
            "Pocket TTS (backend/voice/pocket_tts.py).",
        )
    return Capability(
        "tts", "pocket_tts", CapabilityStatus.NOT_AVAILABLE,
        "Pocket TTS sans aucune voix prête.",
    )


def _vision() -> Capability:
    from backend.core.config import load_models_config

    roles = (load_models_config() or {}).get("roles", {})
    if "vision" in roles:
        return Capability(
            "vision", f"HermesEyesAgent (rôle: {roles['vision'].get('model', 'vision')})",
            CapabilityStatus.REAL,
            "Modèle multimodal servi par le chemin de routage réel — "
            "backend/agents/hermes_eyes.py, mêmes garanties que tout "
            "autre rôle de config/models.yaml.",
        )
    return Capability(
        "vision", "-", CapabilityStatus.NOT_AVAILABLE,
        "Aucun rôle 'vision' dans config/models.yaml.",
    )


def _embedding() -> Capability:
    """Corrigé le 2026-09-27 (G-46) : le vrai chemin d'appel est
    `EchoAgent` → `DocumentStore` → `LlamaCppEmbeddingFunction`
    (backend/embeddings/client.py) — `index_document()`/`recall()`, servis
    par `/memory/index` et `/memory/search`, pas `EmbeddingIndex`
    (backend/memory/embedding_index.py — à l'époque de cette correction,
    vecteurs de hachage sans appelant de production ; réel depuis, voir
    son propre module docstring). Rapporter DECLARED_NOT_WIRED ici était
    le miroir exact de l'autre défaut que CLAUDE.md nomme : ce chemin ne
    ment pas, il échouait avec une 500 (`Connection refused` vers Ollama,
    absent de cette machine) — un faux échec, pas un faux succès."""
    from backend.core.config import get_settings, load_models_config
    from backend.embeddings.client import EmbeddingClient

    roles = (load_models_config() or {}).get("roles", {})
    if "embedding" not in roles:
        return Capability(
            "embedding", "-", CapabilityStatus.NOT_AVAILABLE,
            "Aucun rôle 'embedding' dans config/models.yaml.",
        )
    settings = get_settings()
    url = f"http://{settings.embedding_service_host}:{settings.embedding_service_port}"
    if EmbeddingClient(url).disponible():
        return Capability(
            "embedding", roles["embedding"].get("model", "?"), CapabilityStatus.REAL,
            f"hermes-os-embedding.service répond sur {url} — chemin réel "
            "EchoAgent → DocumentStore → LlamaCppEmbeddingFunction "
            "(backend/embeddings/client.py), servi par /memory/index et "
            "/memory/search.",
        )
    return Capability(
        "embedding", roles["embedding"].get("model", "?"), CapabilityStatus.ON_DISK_NOT_WIRED,
        f"Rôle déclaré, chemin d'appel réel écrit, mais "
        f"hermes-os-embedding.service ne répond pas sur {url} — "
        "/memory/index et /memory/search échoueront avec une 500 "
        "jusqu'à son démarrage (systemctl --user start hermes-os-embedding).",
    )


def _ocr() -> Capability:
    """Corrigé le 2026-09-27 (G-46 2/2) : LightOnOCR-2-1B est réellement
    câblé (backend/agents/ocr.py, outil MCP extract_text_from_image),
    servi par la même rotation GPU à la demande que 'vision'
    (LlamaServerManager, port 8090) — mesuré sur une page réelle du dépôt,
    texte exact. Reste COMPENSATED (repli vision) uniquement si le rôle
    est absent de config/models.yaml ou si son GGUF a disparu du disque —
    plus jamais "présent mais pas câblé"."""
    from backend.core.config import load_models_config
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile

    roles = (load_models_config() or {}).get("roles", {})
    role = roles.get("ocr")
    if role is None:
        return Capability(
            "ocr", "-", CapabilityStatus.COMPENSATED,
            "Aucun rôle 'ocr' dans config/models.yaml — le rôle vision "
            "(Hermes Eyes) lit le texte des images à sa place "
            "(backend/documents/extractor.py::_extract_image).",
            compensated_by="vision",
        )
    try:
        resolve_profile(role["model"], None)
    except LlamaCppCatalogError as exc:
        return Capability(
            "ocr", role["model"], CapabilityStatus.COMPENSATED,
            f"Rôle 'ocr' déclaré mais injoignable ({exc}) — repli sur vision.",
            compensated_by="vision",
        )
    return Capability(
        "ocr", role["model"], CapabilityStatus.REAL,
        "OCR dédié réel — outil MCP extract_text_from_image "
        "(backend/agents/ocr.py), rotation GPU à la demande (port 8090, "
        "LlamaServerManager), mesuré 2026-09-27 sur une page réelle du "
        "dépôt (texte exact). Pas encore câblé dans "
        "backend/documents/extractor.py::_extract_image, qui refuse "
        "toujours les images en ligne par conception (extraction "
        "synchrone, sans effet de bord) — appelé explicitement, jamais "
        "automatiquement pendant l'indexation.",
    )


def _reranker() -> Capability:
    """Corrigé le 2026-09-27 (G-46 2/2) : Qwen3-Reranker-0.6B est réellement
    câblé (backend/memory/reranker.py, outil MCP rerank_passages), même
    rotation à la demande que 'vision'/'ocr'. Qwen3-Reranker-4B, essayé
    d'abord, a été mesuré non fonctionnel (relevance_score à 0,0 pour
    tout document, conversion GGUF tierce défectueuse — voir CHANGELOG) ;
    ce n'est donc pas une compensation cosinus sur EmbeddingIndex (qui
    resterait un succès cru sur parole, comme le disait la version
    précédente de ce module) mais un cross-encoder réel, mesuré."""
    from backend.core.config import load_models_config
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile

    roles = (load_models_config() or {}).get("roles", {})
    role = roles.get("reranker")
    if role is None:
        return Capability(
            "reranker", "-", CapabilityStatus.NOT_AVAILABLE,
            "Aucun rôle 'reranker' dans config/models.yaml. Une similarité "
            "cosinus sur EmbeddingIndex n'est pas une compensation d'un "
            "cross-encoder, même depuis qu'EmbeddingIndex sert des "
            "embeddings réels (G-46) — les deux mesurent une chose "
            "différente, la rapporter comme compensée serait un succès "
            "cru sur parole.",
        )
    try:
        resolve_profile(role["model"], None)
    except LlamaCppCatalogError as exc:
        return Capability(
            "reranker", role["model"], CapabilityStatus.NOT_AVAILABLE,
            f"Rôle 'reranker' déclaré mais injoignable : {exc}",
        )
    return Capability(
        "reranker", role["model"], CapabilityStatus.REAL,
        "Cross-encoder réel — outil MCP rerank_passages "
        "(backend/memory/reranker.py), rotation GPU à la demande "
        "(port 8090, LlamaServerManager). Jamais appelé automatiquement "
        "par memory_search : évince le modèle de mission en place, un "
        "coût payé seulement sur demande explicite.",
    )


def _vad() -> Capability:
    from backend.voice.ecoute import vad_disponible

    if vad_disponible():
        return Capability(
            "vad", "silero_vad.onnx", CapabilityStatus.REAL,
            "Silero VAD câblé à l'écoute continue de l'Assistant "
            "(WS /voice/ecoute, backend/voice/ecoute.py) : bornes d'énoncé, "
            "mains libres, interruption en parlant. 0,063 ms/trame mesuré.",
        )
    return Capability(
        "vad", "-", CapabilityStatus.NOT_AVAILABLE,
        "Silero VAD absent (`VAD/silero_vad.onnx`) — seul l'appui maintenu "
        "borne un énoncé ; pas de mains libres ni d'interruption en parlant.",
    )


def _wakeword() -> Capability:
    from backend.voice.ecoute import eveil_disponible

    if eveil_disponible():
        return Capability(
            "wakeword", "openwakeword/hey_mycroft", CapabilityStatus.REAL,
            "Mot d'éveil « hey Mycroft » câblé au mode `eveil` de l'écoute "
            "(backend/voice/ecoute.py) — 1,0 sur la phrase, 0,0 sur du "
            "français mesuré. Seul modèle installé.",
        )
    fichiers = _sur_disque("WakeWord/*.onnx")
    return Capability(
        "wakeword", ", ".join(fichiers) or "-", CapabilityStatus.NOT_AVAILABLE,
        "Pipeline openWakeWord incomplet (mel, embedding et hey_mycroft "
        "requis) — déclenchement par bouton ou détection de parole seulement.",
    )


def capability_report() -> dict[str, Capability]:
    """Une entrée par catégorie de modèle spécialisé, mesurée à l'appel —
    jamais mise en cache : `is_available()` est peu coûteux (import +
    stat sur un fichier), et une dépendance installée/désinstallée entre
    deux appels doit se refléter immédiatement plutôt que de rendre un
    résultat périmé."""
    return {c.category: c for c in (
        _classification(), _stt(), _tts(), _vision(), _embedding(), _ocr(), _reranker(),
        _vad(), _wakeword(),
    )}
