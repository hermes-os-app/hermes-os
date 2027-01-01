"""Tests for ModelRouter (backend/core/router.py), focused on num_ctx
(HOS-065C) — no dedicated test file existed for this module before.

Every RoutingDecision used to report num_ctx=8192 unconditionally: the
constructor default was never overridden, so every chat_events() call this
router informed used one global context window regardless of which model
actually answered. See config/models.yaml's roles.*.num_ctx and CHANGELOG.
"""

from __future__ import annotations

from backend.core.config import load_models_config
from backend.core.router import ModelRouter, RoutingDecision, UnknownTaskTypeError

import pytest


@pytest.fixture
def router() -> ModelRouter:
    return ModelRouter(load_models_config())


class TestNumCtx:
    # Ces tests lisent la valeur attendue dans la configuration au lieu de
    # l'ecrire en dur. HOS-108 a rattache chaque role a un modele mesure et
    # a donc change tous les num_ctx ; les trois assertions litterales qui
    # se trouvaient ici sont tombees sur du code inchange, et personne ne
    # l'a vu parce que pytest.ini n'executait pas ce repertoire. Ce qui est
    # verifie est le comportement — la decision porte le num_ctx du role —
    # pas le catalogue du jour.
    #
    # PR #3 a ajoute les budgets de contexte par forme de tache
    # (backend/runtime/context_policy.py) : la decision ne porte plus le
    # num_ctx brut du role, mais ce role plafonne au profil du task_type
    # (effective_context). Les assertions lisent donc ce calcul plutot que
    # le num_ctx du role seul, pour la meme raison qu'elles lisaient deja
    # la config plutot qu'un chiffre ecrit en dur.
    #
    # 2026-09-26 (decision utilisateur, d16d163) : ce plafond par tache est
    # retire. llama-server alloue le cache KV de tout son -c au demarrage :
    # le plafond n'economisait rien sur un modele charge, il ne faisait que
    # recharger le serveur a chaque changement de task_type sur le meme
    # modele, et servait le chat a 8192. La decision porte de nouveau le
    # num_ctx du role — desormais la fenetre maximale mesuree de son modele.

    def test_select_model_reports_the_role_specific_num_ctx(self, router):
        decision = router.select_model("planning")  # -> orchestrator role
        assert decision.role == "orchestrator"
        assert decision.num_ctx == router._roles["orchestrator"]["num_ctx"]  # noqa: SLF001
        # Et surtout : pas le defaut global que toute decision rapportait.
        assert decision.num_ctx != RoutingDecision.__dataclass_fields__["num_ctx"].default

    def test_different_roles_report_different_num_ctx(self, router):
        """Chaque role rapportait 8192 quel que soit le modele choisi :
        deux roles configures differemment doivent reellement differer.

        `swift` et `standard` partagent le meme modele depuis le 2026-12-23,
        donc la meme fenetre : on compare `conversation` et `planning`, dont
        les roles servent deux modeles differents.
        """
        standard_decision = router.select_model("conversation")
        orchestrator_decision = router.select_model("planning")

        assert standard_decision.role == "standard"
        assert orchestrator_decision.role == "orchestrator"
        assert standard_decision.num_ctx == router._roles["standard"]["num_ctx"]  # noqa: SLF001
        assert orchestrator_decision.num_ctx == router._roles["orchestrator"]["num_ctx"]  # noqa: SLF001
        assert standard_decision.num_ctx != orchestrator_decision.num_ctx

    def test_same_model_same_window_whatever_the_task(self, router):
        """Le defaut que le plafond par tache produisait : Ornith servi a
        8192 pour `conversation` puis 32768 pour `research` — deux -c
        differents, donc un redemarrage de llama-server entre deux messages
        d'une meme conversation, sur le meme modele.

        2026-09-28 : conversation (Ornith) et recherche/redaction
        (standard_qualite, 27B) ne partagent plus de modele — la regle se
        verifie sur trois taches qui partagent le leur."""
        decisions = [router.select_model(t) for t in ("research", "writing", "summary_long")]
        assert len({d.model for d in decisions}) == 1
        assert len({d.num_ctx for d in decisions}) == 1

    def test_embedding_role_stays_within_its_real_model_limit(self, router):
        """The embedding role's num_ctx must stay well below its real
        model's serving path so a global default context can never
        override it — the old global default (8192) exceeded
        nomic-embed-text's real max (2048) for every embedding call this
        deployment ever made. The role's model changed 2026-09-17
        (qwen3-embedding-8b-4k, see docs/MODELES.md) and its
        num_ctx with it — real chunk usage is at most ~1 200 tokens
        (backend/memory/decoupage.py, 3 000 characters, §9.3 Lot B), so 4096 is still a
        deliberate margin, not the model's native ceiling (40960)."""
        decision = router.select_model("embedding")
        assert decision.role == "embedding"
        assert decision.num_ctx == 4096

    def test_reasoning_escalation_tient_sans_debordement(self, router):
        """La prémisse de ce test a changé, et c'est le résultat d'une mesure.

        Il affirmait que `reasoning_escalation` devait rester à 8192 : son
        modèle d'alors, deepseek-r1:32b, mesurait 95,8 s de latence, 6,6
        tok/s et 9,5 Go de débordement RAM à seulement 16384, donc augmenter
        son contexte aggravait une situation déjà marginale.

        HOS-108 a rattaché ce rôle à muse-glimmer-64k, mesuré à **0 % de
        débordement** sur ses 64k servis. La contrainte ne s'applique plus —
        elle décrivait un modèle qui n'est plus là. Ce qui reste vrai, et ce
        que ce test garde désormais, c'est la règle qui la motivait : le
        contexte d'un rôle ne doit jamais dépasser ce que son modèle sert
        sans partir sur le CPU.

        2026-09-26 : muse-glimmer n'étant plus sur le disque, le rôle pointe
        sur gpt-oss-20b. La fenêtre servie ne se lit plus dans le suffixe du
        tag (convention Ollama de HOS-107 — `gpt-oss-20b-128k` sert 131072
        sous llama.cpp) mais dans le `context_max` mesuré du catalogue, à
        0 % de déport. La règle vaut désormais pour **tous** les rôles.
        """
        catalogue = load_models_config()["llamacpp"]
        for nom, role in router._roles.items():  # noqa: SLF001
            entree = catalogue.get(role["model"]) or {}
            if entree.get("available") is False or "context_max" not in entree:
                continue
            assert role["num_ctx"] <= entree["context_max"], (
                f"{nom} demande {role['num_ctx']} à {role['model']}, mesuré "
                f"sans déport jusqu'à {entree['context_max']} seulement")


class TestForcedRole:
    """HOS-075 — manual model choice / reasoning-effort presets from the
    Assistant: the role *is* the decision, bypassing candidate ranking."""

    def test_decision_for_role_returns_the_roles_real_config(self, router):
        decision = router.decision_for_role("orchestrator", "conversation")
        assert decision.role == "orchestrator"
        assert decision.model == router.model_for_role("orchestrator")
        # Un choix manuel sert le modele a la fenetre de son role, pas au
        # plafond de la tache en cours (retire le 2026-09-26).
        assert decision.num_ctx == router._roles["orchestrator"]["num_ctx"]  # noqa: SLF001

    def test_thinking_none_keeps_the_task_types_own_policy(self, router):
        auto = router.select_model("planning")
        forced = router.decision_for_role("orchestrator", "planning", thinking=None)
        assert forced.thinking == auto.thinking

    def test_thinking_true_overrides_a_task_type_that_would_be_false(self, router):
        auto = router.select_model("conversation")
        assert auto.thinking is False  # conversation doesn't normally reason
        forced = router.decision_for_role("standard", "conversation", thinking=True)
        assert forced.thinking is True

    def test_thinking_false_overrides_a_task_type_that_would_be_true(self, router):
        auto = router.select_model("planning")
        assert auto.thinking is True  # planning normally reasons
        forced = router.decision_for_role("orchestrator", "planning", thinking=False)
        assert forced.thinking is False

    def test_unknown_role_is_a_literal_model_tag_not_a_silent_fallback(self, router):
        """The invariant survives a contract change (2026-09-12): the
        ModelPicker now also offers Ollama models with no role in the
        catalogue, so a name outside it is taken as a literal model tag —
        Ollama, not this router, judges whether it really exists — rather
        than raising. What must still never happen is silently answering
        with a *different* role than the one requested."""
        decision = router.decision_for_role("not-a-real-role", "conversation")

        assert decision.model == "not-a-real-role"
        assert decision.role == ""
        assert decision.tier == ""

    def test_known_roles_lists_every_configured_role(self, router):
        roles = router.known_roles()
        assert "swift" in roles
        assert "reasoning_escalation" in roles
        assert roles == sorted(roles)


class TestNumCtxDefaults:
    def test_num_ctx_defaults_to_8192_for_a_role_missing_the_field(self):
        """A role that predates this pass (or a test config without
        num_ctx) must not crash — it degrades to the old global default,
        not an exception."""
        router = ModelRouter({
            "roles": {"bare": {"model": "some-model", "tier": "standard", "vram_gb": 1}},
            "routing": {"chat": ["bare"]},
        })
        decision = router.select_model("chat")
        assert decision.num_ctx == 8192


class TestSelectModel:
    """Minimal sanity coverage for select_model() itself, since no test
    file previously existed for this module at all."""

    def test_unknown_task_type_raises(self, router):
        with pytest.raises(UnknownTaskTypeError):
            router.select_model("not_a_real_task_type")

    def test_prefers_already_loaded_model(self, router):
        candidates = router._routing["conversation"]  # noqa: SLF001
        loaded_tag = router._roles[candidates[-1]]["model"]  # noqa: SLF001
        decision = router.select_model("conversation", loaded_models=[loaded_tag])
        assert decision.model == loaded_tag
        assert "already loaded" in decision.reason

    def test_downgrades_when_nothing_fits_available_vram(self, router):
        decision = router.select_model("code_generation", available_vram_gb=0.01)
        assert "downgraded" in decision.reason

    def test_model_for_role_bypasses_task_type_routing(self, router):
        assert router.model_for_role("security") == router._roles["security"]["model"]  # noqa: SLF001

    def test_returns_a_real_routing_decision(self, router):
        decision = router.select_model("code_generation", available_vram_gb=100)
        assert isinstance(decision, RoutingDecision)
        assert decision.model  # a real, non-empty tag from config/models.yaml
