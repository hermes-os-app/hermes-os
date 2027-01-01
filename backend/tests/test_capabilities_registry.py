"""Capability registry — HOS-2026-09-26 (mega-prompt §4). Every entry must
be measured, never assumed: this pins the facts the module exists to
report honestly (embedding's real call path, and whether the service
behind it answers; OCR is compensated by vision, not missing outright),
plus the real STT/TTS detection that already existed in
backend/voice/locale.py.
"""
from __future__ import annotations

from backend.capabilities.registry import CapabilityStatus, capability_report


class TestCapabilityReport:
    def test_every_category_is_reported(self):
        report = capability_report()
        assert set(report.keys()) == {
            "classification", "stt", "tts", "vision", "embedding", "ocr", "reranker",
            "vad", "wakeword",
        }

    def test_stt_reflects_real_whisper_local_detection(self):
        """Delegates to WhisperLocal.is_available() rather than
        re-implementing detection — must never diverge from the provider
        backend/voice/routes.py itself trusts."""
        from backend.voice.locale import WhisperLocal

        report = capability_report()
        expected_status = (
            CapabilityStatus.REAL if WhisperLocal().is_available()
            else CapabilityStatus.NOT_AVAILABLE
        )
        assert report["stt"].status == expected_status

    def test_tts_reflects_the_real_chosen_voice(self):
        from backend.voice.locale import synthese_choisie

        report = capability_report()
        expected_status = (
            CapabilityStatus.REAL if synthese_choisie().is_available()
            else CapabilityStatus.NOT_AVAILABLE
        )
        assert report["tts"].status == expected_status

    def test_embedding_reflects_the_real_service_not_emdeddingindex(self, monkeypatch):
        """Rewrites the contract named in HOS-2026-09-26: this used to assert
        DECLARED_NOT_WIRED by looking only at EmbeddingIndex (hash vectors,
        no production caller) and missing the second, already-real circuit —
        EchoAgent -> DocumentStore -> LlamaCppEmbeddingFunction, served by
        /memory/index and /memory/search (G-46, 2026-09-27). That circuit
        does not lie; it depends on hermes-os-embedding.service actually
        answering, so the status now follows a live health check exactly
        like STT/TTS/classification do above."""
        from backend.embeddings.client import EmbeddingClient

        monkeypatch.setattr(EmbeddingClient, "disponible", lambda self: True)
        assert capability_report()["embedding"].status == CapabilityStatus.REAL

        monkeypatch.setattr(EmbeddingClient, "disponible", lambda self: False)
        assert capability_report()["embedding"].status == CapabilityStatus.ON_DISK_NOT_WIRED

    def test_on_disk_models_are_never_reported_absent(self, tmp_path, monkeypatch):
        """2026-09-26: the first version of this registry reported VAD and
        wake word "not available" while their files sat in ~/AI/Models —
        it never looked. Present means ON_DISK_NOT_WIRED (a wiring gap),
        absent means NOT_AVAILABLE.

        2026-09-27 (Voice 2.0): VAD and wake word are wired
        (backend/voice/ecoute.py), so for them present now means REAL —
        and the wake word needs its whole pipeline (mel, embedding,
        classifier): one file alone is not a working capability.

        Reranker/OCR moved off this disk-glob check entirely in G-46
        (2/2, 2026-09-27): both are config/models.yaml roles resolved
        through the same llama.cpp catalog as every other role, not a
        `~/AI/Models` glob — see TestRerankerAndOcrOnDemandGpu below."""
        monkeypatch.setenv("HERMES_MODELS_DIR", str(tmp_path))
        report = capability_report()
        for cat in ("vad", "wakeword"):
            assert report[cat].status == CapabilityStatus.NOT_AVAILABLE, cat
        (tmp_path / "VAD").mkdir()
        (tmp_path / "VAD" / "silero_vad.onnx").write_bytes(b"x")
        (tmp_path / "WakeWord").mkdir()
        (tmp_path / "WakeWord" / "hey_mycroft.onnx").write_bytes(b"x")
        report = capability_report()
        assert report["vad"].status == CapabilityStatus.REAL
        assert report["wakeword"].status == CapabilityStatus.NOT_AVAILABLE, \
            "un classifieur sans mel ni embedding ne détecte rien"
        for f in ("melspectrogram.onnx", "embedding_model.onnx"):
            (tmp_path / "WakeWord" / f).write_bytes(b"x")
        report = capability_report()
        assert report["wakeword"].status == CapabilityStatus.REAL
        for cat in ("vad", "wakeword"):
            assert report[cat].compensated_by is None, cat


def _les_gguf_sont_sur_le_disque(monkeypatch) -> None:
    """« Le rôle se résout », posé au lieu d'être lu sur la machine.

    `resolve_profile` vérifie la présence du GGUF : ces tests passaient sur
    la machine de dev, qui a les modèles, et échouaient sur le runner CI,
    qui n'en a aucun (sonde du 2026-10-07). Le cas inverse a son propre
    test, `test_reranker_is_not_available_when_the_gguf_is_missing`, qui
    garde le vrai `resolve_profile`.
    """
    from backend.runtime import llamacpp_catalog

    monkeypatch.setattr(llamacpp_catalog, "resolve_profile", lambda *a, **k: object())


class TestRerankerAndOcrOnDemandGpu:
    """G-46 (2/2), 2026-09-27: rewrites the contract named in HOS-2026-09-26
    (both categories used to report ON_DISK_NOT_WIRED/COMPENSATED off a
    `~/AI/Models` glob). Qwen3-Reranker-0.6B and LightOnOCR-2-1B are now
    real config/models.yaml roles, resolved through the shared llama.cpp
    catalog exactly like `vision` — see backend/capabilities/registry.py's
    amended module docstring for why the 4B reranker was rejected first."""

    def test_reranker_is_real_when_the_role_resolves(self, monkeypatch):
        _les_gguf_sont_sur_le_disque(monkeypatch)
        report = capability_report()
        assert report["reranker"].status == CapabilityStatus.REAL
        assert report["reranker"].provider == "qwen3-reranker-0.6b"
        assert report["reranker"].compensated_by is None

    def test_ocr_is_real_when_the_role_resolves(self, monkeypatch):
        _les_gguf_sont_sur_le_disque(monkeypatch)
        report = capability_report()
        assert report["ocr"].status == CapabilityStatus.REAL
        assert report["ocr"].provider == "lightonocr-2-1b"
        assert report["ocr"].compensated_by is None

    def test_reranker_is_not_available_without_the_role_or_a_hash_compensation(self, monkeypatch):
        """No role at all: NOT_AVAILABLE, never a cosine-similarity
        "compensation" over EmbeddingIndex — that index runs on hash
        vectors, not semantics, and reporting it as compensating would be
        a success taken on faith."""
        import backend.core.config as config_module

        monkeypatch.setattr(config_module, "load_models_config", lambda: {"roles": {}})
        report = capability_report()
        assert report["reranker"].status == CapabilityStatus.NOT_AVAILABLE
        assert report["reranker"].compensated_by is None

    def test_ocr_falls_back_to_vision_without_the_role(self, monkeypatch):
        import backend.core.config as config_module

        monkeypatch.setattr(config_module, "load_models_config", lambda: {"roles": {}})
        report = capability_report()
        assert report["ocr"].status == CapabilityStatus.COMPENSATED
        assert report["ocr"].compensated_by == "vision"

    def test_reranker_is_not_available_when_the_gguf_is_missing(self, monkeypatch):
        """The role can exist in config/models.yaml while its GGUF is
        absent from disk (moved, never downloaded) — a real, checked
        failure mode, not a theoretical one: resolve_profile is the same
        function every other llama.cpp role is admitted through."""
        import backend.core.config as config_module

        monkeypatch.setattr(
            config_module, "load_models_config",
            lambda: {"roles": {"reranker": {"model": "no-such-tag-on-disk"}}},
        )
        report = capability_report()
        assert report["reranker"].status == CapabilityStatus.NOT_AVAILABLE

    def test_classification_follows_the_laya_service(self, monkeypatch):
        from backend.integrations.laya import client

        monkeypatch.setattr(client, "sante", lambda: {"status": "ready", "load_s": 3.3})
        assert capability_report()["classification"].status == CapabilityStatus.REAL
        monkeypatch.setattr(client, "sante", lambda: None)
        assert capability_report()["classification"].status != CapabilityStatus.REAL

    def test_to_dict_is_json_shaped(self):
        d = capability_report()["stt"].to_dict()
        assert set(d.keys()) == {"category", "provider", "status", "detail", "compensated_by"}
        assert isinstance(d["status"], str)  # enum serialized to its value, not the Enum member


class TestSpecializedModelCapabilitiesRoute:
    def test_route_returns_all_categories(self, client, monkeypatch):
        # Pinned rather than left to whatever's actually listening on 8095:
        # this machine happens to run hermes-os-embedding.service, but the
        # test must be honest about which of the two live outcomes (G-46)
        # it is checking, not accidentally pass depending on local state.
        from backend.embeddings.client import EmbeddingClient

        monkeypatch.setattr(EmbeddingClient, "disponible", lambda self: False)
        _les_gguf_sont_sur_le_disque(monkeypatch)

        resp = client.get("/system/specialized-model-capabilities")
        assert resp.status_code == 200
        body = resp.json()["capabilities"]
        assert set(body.keys()) == {
            "classification", "stt", "tts", "vision", "embedding", "ocr", "reranker",
            "vad", "wakeword",
        }
        assert body["embedding"]["status"] == "on_disk_not_wired"
        # G-46 (2/2), 2026-09-27: LightOnOCR-2-1B is real and wired now —
        # no longer compensated by vision (see TestRerankerAndOcrOnDemandGpu).
        assert body["ocr"]["status"] == "real"
        assert body["ocr"]["compensated_by"] is None
