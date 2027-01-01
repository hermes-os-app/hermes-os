"""Model router with explicit quality, context and switching policy."""

from __future__ import annotations

from dataclasses import dataclass

from backend.core.config import load_models_config
from backend.runtime.context_policy import profile_for


def _catalog_context(tag: str) -> int:
    """Measured window of a llama.cpp model picked by tag rather than by
    role (Model Picker, "Modèle spécifique"): its `context_max` in
    config/models.yaml's `llamacpp:` catalogue, 8192 only for a tag that
    has no measurement at all."""
    from backend.runtime.llamacpp_catalog import context_ceiling

    # `context_ceiling` plutôt que le champ brut : il porte la fenêtre que
    # l'opérateur a fixée, celle que `resolve_profile` servira réellement.
    return context_ceiling(tag) or 8192

_TIERS = {"turbo": 0, "standard": 1, "quality": 2, "powerful": 3}

#: Caractères par jeton pour estimer la taille d'une requête. Mesuré le
#: 2026-09-28 au tokenizer Qwen3 (`/tokenize`) : 3,01 sur le CHANGELOG,
#: 3,19 sur CLAUDE.md, 3,20 sur le README, 4,47 sur du Python. Le « 4 » de
#: `context_engineering` sous-estime le français d'un quart — et une
#: sous-estimation route un document vers une fenêtre qui ne le tient pas.
CARACTERES_PAR_JETON = 3.0

#: Jetons laissés à la réponse, raisonnement compris : une requête qui
#: remplit toute la fenêtre ne laisse au modèle aucune place pour répondre
#: (`finish: length`, la réponse tronquée que le catalogue a déjà payée).
RESERVE_REPONSE = 8192


def contexte_requis(messages: list[dict] | None) -> int:
    """La fenêtre qu'une requête exige : son texte estimé plus la réserve de
    réponse. `0` sans message — rien à exiger, le routage est inchangé."""
    if not messages:
        return 0
    caracteres = sum(len(str(m.get("content") or "")) for m in messages)
    return int(caracteres / CARACTERES_PAR_JETON) + RESERVE_REPONSE


@dataclass(frozen=True)
class RoutingDecision:
    task_type: str
    role: str
    model: str
    tier: str
    reason: str
    thinking: bool = False
    num_ctx: int = 8192
    switch_cost_s: float = 0.0
    context_profile: str = "interactive"
    # 2026-09-26 llama.cpp chantier, section 6 : `thinking` seul ne suffit
    # plus pour Qwen3.8, dont le template Jinja n'accepte que
    # {low, medium, xhigh} et dont le raisonnement peut sinon consommer
    # tout `max_tokens` sans laisser de place au contenu (voir
    # backend/benchmark_suite/profiles.py, sweep mesuré). `None` signifie
    # "aucun réglage" (le serveur garde son propre défaut), jamais un choix
    # implicite — seuls les rôles dont `config/models.yaml` déclare
    # `reasoning_effort`/`reasoning_budget_tokens` en portent un.
    reasoning_effort: str | None = None
    reasoning_budget_tokens: int | None = None


class UnknownTaskTypeError(ValueError):
    pass


class ModelRouter:
    """Choose a local model without silently paying for unnecessary context."""

    def __init__(self, models_config: dict | None = None) -> None:
        config = models_config or load_models_config()
        self._config = config
        self._routing: dict[str, list[str]] = config["routing"]
        thinking = config.get("thinking") or {}
        self._thinking_default = bool(thinking.get("default", False))
        self._thinking_by_task = dict(thinking.get("by_task_type") or {})
        self._bascule_s = dict(config.get("bascule_s") or {})
        self._catalogue_llamacpp = dict(config.get("llamacpp") or {})

    @property
    def _roles(self) -> dict[str, dict]:
        # Relu à chaque décision, pas figé au constructeur : les routeurs
        # du planificateur de missions et du registre d'agents sont créés au
        # démarrage, et un rôle réassigné depuis l'onglet Personnalisation
        # doit valoir tout de suite (voir `_ConfigModeles`).
        return self._config["roles"]

    def _candidats(self, task_type: str) -> list[str] | None:
        """Les rôles candidats, dans l'ordre qu'une proposition approuvée a
        pu poser (§9.3 Lot D, item 21, `backend/learning/reglages.py`) —
        relu à chaque décision, pour qu'un rétablissement vaille tout de
        suite. Un type absent du catalogue reste absent : la surcouche ne
        crée rien."""
        defaut = self._routing.get(task_type)
        if defaut is None:
            return None
        from backend.learning import reglages

        return reglages.routage(task_type, defaut, set(self._roles), self._routing)

    def select_model(
        self,
        task_type: str,
        *,
        loaded_models: list[str] | None = None,
        available_vram_gb: float | None = None,
        required_ctx: int = 0,
    ) -> RoutingDecision:
        """`required_ctx` (2026-09-28) écarte les candidats dont la fenêtre
        ne tient pas la requête : `writing` place le 27B IQ2_S (128k) avant
        Ornith (192k), et un document de 150k partait vers celui qui ne
        pouvait pas le lire. Si aucun ne la tient, le plus grand reste —
        la troncature sera alors celle du plus grand, et la raison le dit."""
        candidates = self._candidats(task_type)
        if candidates is None:
            raise UnknownTaskTypeError(
                f"No routing entry for task_type={task_type!r}. Known types: {sorted(self._routing)}"
            )

        trop_long = ""
        if required_ctx > 0:
            tiennent = [c for c in candidates if self._window(c) >= required_ctx]
            if not tiennent:
                tiennent = [max(candidates, key=self._window)]
                trop_long = (f"; request needs ~{required_ctx} tokens, larger than "
                             f"every candidate window — largest kept")
            elif len(tiennent) < len(candidates):
                trop_long = f"; request needs ~{required_ctx} tokens, smaller windows skipped"
            candidates = tiennent

        decision = self._select(task_type, candidates, loaded_models, available_vram_gb)
        if trop_long:
            from dataclasses import replace

            decision = replace(decision, reason=decision.reason + trop_long)
        return decision

    def _window(self, role_name: str) -> int:
        role = self._roles[role_name]
        voulu = int(role.get("num_ctx", 8192))
        # Une fenêtre réduite depuis l'onglet Personnalisation est celle que
        # `resolve_profile` servira : un document qui ne la tient pas doit
        # partir ailleurs, pas être tronqué en silence.
        from backend.runtime.llamacpp_catalog import context_ceiling

        try:
            plafond = context_ceiling(role.get("model", ""))
        except Exception:
            plafond = None
        return min(voulu, plafond) if plafond else voulu

    def _select(
        self,
        task_type: str,
        candidates: list[str],
        loaded_models: list[str] | None,
        available_vram_gb: float | None,
    ) -> RoutingDecision:
        loaded = set(loaded_models or [])
        preferred = self._preferred(candidates, available_vram_gb)
        floor = self._rank(preferred) if preferred else None

        for role_name in candidates:
            role = self._roles[role_name]
            if role["model"] not in loaded:
                continue
            if floor is None or self._rank(role_name) >= floor:
                return self._decide(
                    task_type,
                    role_name,
                    role,
                    "model already loaded in VRAM, reused without quality downgrade",
                    loaded=loaded,
                )

        if preferred is not None:
            return self._decide(
                task_type,
                preferred,
                self._roles[preferred],
                f"fits available VRAM ({available_vram_gb} GB)" if available_vram_gb is not None else "default priority; no VRAM constraint",
                loaded=loaded,
            )

        smallest = min(candidates, key=lambda r: self._roles[r].get("vram_gb", 0))
        return self._decide(
            task_type,
            smallest,
            self._roles[smallest],
            f"no candidate fits available VRAM ({available_vram_gb} GB); downgraded to smallest candidate",
            loaded=loaded,
        )

    def candidats(
        self,
        task_type: str,
        retenu: str,
        *,
        loaded_models: list[str] | None = None,
        available_vram_gb: float | None = None,
        required_ctx: int = 0,
    ) -> list[dict]:
        """Chaque rôle candidat du type de tâche, et pourquoi il a été
        retenu ou écarté — « pourquoi ce modèle ? » (2026-09-27).

        Relit exactement les critères de `select_model` (ordre de la table
        de routage, fenêtre, modèle déjà chargé, VRAM disponible) ; ne
        décide rien.
        """
        loaded = set(loaded_models or [])
        out = []
        for rang, role_name in enumerate(self._candidats(task_type) or []):
            role = self._roles[role_name]
            vram = role.get("vram_gb")
            tient = available_vram_gb is None or (vram or 0) <= available_vram_gb
            charge = role["model"] in loaded
            fenetre = self._window(role_name)
            if role_name == retenu:
                raison = "retenu"
            elif required_ctx > fenetre:
                raison = (f"fenêtre trop petite pour la requête "
                          f"({fenetre} < ~{required_ctx} jetons)")
            elif not tient:
                raison = f"ne tient pas dans la VRAM disponible ({vram} Gio > {available_vram_gb} Gio)"
            elif rang == 0:
                raison = "premier de la table, mais un autre modèle déjà chargé évitait un rechargement"
            else:
                raison = f"rang {rang + 1} dans la table de routage de « {task_type} »"
            out.append({
                "role": role_name, "model": role["model"], "tier": role.get("tier"),
                "vram_gb": vram, "charge": charge, "tient": tient,
                "retenu": role_name == retenu, "raison": raison,
                "bascule_s": 0.0 if charge else float(self._bascule_s.get(role["model"], 0.0)),
            })
        return out

    def _preferred(self, candidates: list[str], available_vram_gb: float | None) -> str | None:
        if available_vram_gb is None:
            return candidates[0]
        return next(
            (r for r in candidates if self._roles[r].get("vram_gb", 0) <= available_vram_gb),
            None,
        )

    def _rank(self, role_name: str) -> int:
        return _TIERS.get(self._roles[role_name].get("tier", ""), -1)

    def _decide(
        self,
        task_type: str,
        role_name: str,
        role: dict,
        reason: str,
        *,
        loaded: set[str],
    ) -> RoutingDecision:
        model = role["model"]
        role_ctx = int(role.get("num_ctx", 8192))
        profile = profile_for(task_type)
        thinking, reason = self._reflexion(model, task_type, reason)
        return RoutingDecision(
            task_type=task_type,
            role=role_name,
            model=model,
            tier=role["tier"],
            reason=reason,
            thinking=thinking,
            # 2026-09-26, user decision: serve the model at its measured
            # window, not a per-task cap. llama-server allocates the KV
            # cache for its whole -c at start, so a cap saved nothing on a
            # model already loaded — it only forced a reload each time the
            # task type changed on the *same* model (Ornith: 8192 for chat,
            # 16384 for summary_long, 32768 for research), and served chat
            # at 8192, below where tool schemas stop being truncated.
            num_ctx=role_ctx,
            switch_cost_s=0.0 if model in loaded else float(self._bascule_s.get(model, 0.0)),
            context_profile=profile.name,
            reasoning_effort=role.get("reasoning_effort"),
            reasoning_budget_tokens=role.get("reasoning_budget_tokens"),
        )

    def thinking_for(self, task_type: str) -> bool:
        return self._thinking_by_task.get(task_type, self._thinking_default)

    def _reflexion(self, model: str, task_type: str, reason: str) -> tuple[bool, str]:
        """La réflexion d'un modèle : le réglage durable de l'opérateur pour
        ce modèle s'il y en a un (`reflexion_par_modele`), sinon la
        politique du type de tâche. Dit dans la raison, pour que « Pourquoi
        ce modèle ? » explique un modèle qui ne réfléchit pas."""
        from backend.runtime.reflexion_par_modele import reflexion_de

        choix = reflexion_de(model)
        if choix is None:
            return self.thinking_for(task_type), reason
        etat = "activée" if choix else "coupée"
        return choix, f"{reason} ; réflexion {etat} pour ce modèle (réglage de l'opérateur)"

    def running_model_tags(self, running_models: list[dict]) -> list[str]:
        return [m["name"] for m in running_models if "name" in m]

    def model_for_role(self, role_name: str) -> str:
        return self._roles[role_name]["model"]

    def known_roles(self) -> list[str]:
        return sorted(self._roles)

    def avec_reflexion_choisie(
        self, decision: RoutingDecision, *, thinking: bool | None = None,
        reasoning_budget_tokens: int | None = None,
    ) -> RoutingDecision:
        """Le réglage de réflexion de l'opérateur, en routage automatique
        (2026-10-01). Avant, il n'avait d'effet qu'avec un modèle choisi à
        la main : en « Auto », le bouton de réflexion n'aurait rien fait.

        Appliqué seulement là où le gabarit du modèle retenu l'accepte
        (`thinking_control` du catalogue, vérifié par
        `test_capacites_des_gabarits.py`) : l'interrupteur s'il y en a un,
        la limite de jetons s'il a un canal de raisonnement. Sinon la
        décision le dit, au lieu d'ignorer en silence. L'effort, lui, n'a
        pas de sens hors d'un modèle choisi : ses niveaux varient d'un
        gabarit à l'autre.
        """
        if thinking is None and reasoning_budget_tokens is None:
            return decision
        from dataclasses import replace

        controle = (self._catalogue_llamacpp.get(decision.model) or {}).get(
            "thinking_control") or "none"
        changes: dict = {}
        if thinking is not None and controle == "switch":
            changes["thinking"] = thinking
        if reasoning_budget_tokens is not None and controle != "none" and thinking is not False:
            changes["reasoning_budget_tokens"] = reasoning_budget_tokens
        if changes:
            raison = f"{decision.reason} ; réflexion réglée par l'opérateur"
        else:
            raison = (f"{decision.reason} ; réglage de réflexion sans effet : "
                      f"{decision.model} n'a pas ce contrôle")
        return replace(decision, reason=raison, **changes)

    def decision_for_role(
        self,
        role_name: str,
        task_type: str,
        *,
        thinking: bool | None = None,
        reasoning_effort: str | None = None,
        reasoning_budget_tokens: int | None = None,
    ) -> RoutingDecision:
        """`reasoning_effort`/`reasoning_budget_tokens`, when given, override
        the role's own config/models.yaml value rather than replace the
        model (2026-09-26, Model Picker §12: "le modèle et le niveau de
        raisonnement sont deux dimensions distinctes") — the same model
        stays selected, only the reasoning request changes. `None` (the
        default) keeps the role's own configured value exactly as before
        this parameter existed."""
        role = self._roles.get(role_name)
        if role is None:
            return RoutingDecision(
                task_type=task_type,
                role="",
                model=role_name,
                tier="",
                reason="modèle choisi manuellement" if thinking is None else "effort de réflexion choisi manuellement",
                thinking=self._reflexion(role_name, task_type, "")[0] if thinking is None else thinking,
                num_ctx=_catalog_context(role_name),
                context_profile=profile_for(task_type).name,
                reasoning_effort=reasoning_effort,
                reasoning_budget_tokens=reasoning_budget_tokens,
            )
        role_ctx = int(role.get("num_ctx", 8192))
        return RoutingDecision(
            task_type=task_type,
            role=role_name,
            model=role["model"],
            tier=role["tier"],
            reason="modèle choisi manuellement" if thinking is None else "effort de réflexion choisi manuellement",
            thinking=self._reflexion(role["model"], task_type, "")[0] if thinking is None else thinking,
            num_ctx=role_ctx,
            switch_cost_s=float(self._bascule_s.get(role["model"], 0.0)),
            context_profile=profile_for(task_type).name,
            reasoning_effort=(
                reasoning_effort if reasoning_effort is not None
                else role.get("reasoning_effort")
            ),
            reasoning_budget_tokens=(
                reasoning_budget_tokens if reasoning_budget_tokens is not None
                else role.get("reasoning_budget_tokens")
            ),
        )
