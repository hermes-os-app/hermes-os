"use client";

import React from "react";
import type { SystemModelDTO } from "@/services/client";
import { EffortPill, SectionLabel } from "./choix";
import type { ModelSelection } from "./model-picker";

/**
 * La réflexion du modèle (2026-10-01, demande de l'opérateur : « pouvoir
 * les modifier directement depuis l'interface chat … en fonction des
 * possibilités des modèles »). Un bouton à part jusqu'au 2026-12-23 ; elle
 * vit depuis dans le menu du modèle, sous la liste, toujours visible.
 *
 * Ne montre que ce que le gabarit du modèle accepte
 * (`backend/tests/test_capacites_des_gabarits.py`) : l'interrupteur où
 * `enable_thinking` est honoré, l'effort où des niveaux sont validés, une
 * limite de jetons partout où existe un canal de raisonnement.
 *
 * En « Auto », le modèle n'est connu qu'au routage : la réflexion et sa
 * limite s'appliquent au modèle retenu s'il les accepte
 * (`ModelRouter.avec_reflexion_choisie`, qui le dit dans « Pourquoi ce
 * modèle ? » sinon) ; l'effort, dont les niveaux varient d'un gabarit à
 * l'autre, demande un modèle choisi.
 */

/** Limites proposées d'un clic. Le rôle garde son réglage mesuré tant
 *  qu'aucune n'est choisie (Qwen3.8-27B : 900 en raisonnement, 1800 en code). */
const LIMITES = [256, 512, 1024, 2048, 4096, 8192];

export function libelleReflexion(value: ModelSelection, modele?: SystemModelDTO): string {
  if (value.thinking === false) return "sans réflexion";
  // Le réglage durable du modèle, quand le tour n'en impose pas.
  if (value.thinking === undefined && modele?.reflexion === false) return "sans réflexion (modèle)";
  if (value.thinking === undefined && modele?.reflexion === true && !value.reasoningEffort
      && value.reasoningBudgetTokens === undefined) return "activée (modèle)";
  const morceaux = [
    value.thinking === true ? "activée" : null,
    value.reasoningEffort ?? null,
    value.reasoningBudgetTokens !== undefined ? `≤ ${value.reasoningBudgetTokens.toLocaleString()} jetons` : null,
  ].filter(Boolean);
  return morceaux.length ? morceaux.join(" · ") : "auto";
}

export function ReglagesReflexion({ models, value, onChange }: {
  models: SystemModelDTO[];
  value: ModelSelection;
  onChange: (v: ModelSelection) => void;
}) {
  const modele = value.role ? models.find((m) => m.tag === value.role) : undefined;
  const auto = !value.role;
  // Choisi à la main mais hors du catalogue llama.cpp (rôle nommé) : on ne
  // sait rien de son gabarit, on le traite comme en Auto.
  const controle = modele?.thinking_control ?? (auto ? "auto" : "inconnu");
  const sansCanal = controle === "none";
  const interrupteur = controle === "switch" || controle === "auto" || controle === "inconnu";
  const efforts = modele?.reasoning_efforts ?? [];
  const max = modele?.reasoning_budget_max ?? null;

  return (
    <div data-testid="reasoning-menu" className="p-1.5">
        <SectionLabel>Réflexion · {modele?.tag ?? (auto ? "modèle choisi par le routage" : value.role)}</SectionLabel>

        {sansCanal && (
          <div className="px-2.5 pb-2 text-mini text-hermes-muted">
            Ce modèle ne raisonne pas : aucun réglage de réflexion.
          </div>
        )}

        {!sansCanal && interrupteur && (
          <div className="flex flex-wrap items-center gap-1.5 px-2.5 pb-2">
            <span className="w-16 font-mono text-mini text-hermes-muted">Réflexion</span>
            <EffortPill active={value.thinking === undefined} label="Auto"
              onClick={() => onChange({ ...value, thinking: undefined })} />
            <EffortPill active={value.thinking === true} label="Activée"
              onClick={() => onChange({ ...value, thinking: true })} />
            <EffortPill active={value.thinking === false} label="Désactivée"
              onClick={() => onChange({ ...value, thinking: false, reasoningEffort: undefined, reasoningBudgetTokens: undefined })} />
          </div>
        )}
        {controle === "model" && (
          <div className="px-2.5 pb-2 text-mini text-hermes-muted">
            Ce modèle décide lui-même de raisonner — son gabarit n&apos;a pas d&apos;interrupteur ; la limite ci-dessous le borne.
          </div>
        )}

        {!sansCanal && efforts.length > 0 && value.thinking !== false && (
          <div className="flex flex-wrap items-center gap-1.5 px-2.5 pb-2">
            <span className="w-16 font-mono text-mini text-hermes-muted">Effort</span>
            <EffortPill active={value.reasoningEffort === undefined} label="Défaut"
              onClick={() => onChange({ ...value, reasoningEffort: undefined })} />
            {efforts.map((niveau) => (
              <EffortPill key={niveau} active={value.reasoningEffort === niveau} label={niveau}
                onClick={() => onChange({ ...value, reasoningEffort: niveau })} />
            ))}
          </div>
        )}
        {auto && (
          <div className="px-2.5 pb-2 text-mini text-hermes-dim">
            L&apos;effort se règle sur un modèle choisi : ses niveaux varient d&apos;un modèle à l&apos;autre.
            Réflexion et limite s&apos;appliquent au modèle retenu s&apos;il les accepte.
          </div>
        )}

        {!sansCanal && value.thinking !== false && (
          <LimiteDeJetons
            max={max}
            value={value.reasoningBudgetTokens}
            onChange={(budget) => onChange({ ...value, reasoningBudgetTokens: budget })}
          />
        )}
    </div>
  );
}

/** La limite de jetons de réflexion. `undefined` = le réglage du rôle
 *  (« Auto ») ; une valeur est envoyée telle quelle à llama-server
 *  (`reasoning_budget_tokens`), qui coupe la réflexion à ce compte. La
 *  borne vient du backend (`reasoning_budget_max`, la fenêtre du modèle). */
function LimiteDeJetons({
  max, value, onChange,
}: {
  max: number | null;
  value: number | undefined;
  onChange: (budget: number | undefined) => void;
}) {
  const borne = (n: number) => Math.min(Math.max(1, Math.round(n)), max ?? Number.MAX_SAFE_INTEGER);
  const proposees = LIMITES.filter((n) => max == null || n <= max);
  return (
    <div className="px-2.5 pb-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="w-16 font-mono text-mini text-hermes-muted">Limite</span>
        <EffortPill active={value === undefined} label="Auto" onClick={() => onChange(undefined)} />
        {proposees.map((n) => (
          <EffortPill key={n} active={value === n} label={n >= 1024 ? `${n / 1024}k` : String(n)}
            onClick={() => onChange(n)} />
        ))}
      </div>
      <div className="mt-1.5 flex items-center gap-2 pl-[4.4rem]">
        <input
          type="number"
          aria-label="Limite de jetons de réflexion"
          min={1}
          max={max ?? undefined}
          step={1}
          placeholder="autre…"
          value={value !== undefined && !proposees.includes(value) ? value : ""}
          onChange={(e) => {
            const brut = Number(e.target.value);
            onChange(e.target.value === "" || !Number.isFinite(brut) ? undefined : borne(brut));
          }}
          className="w-24 rounded-md border border-hermes-border/60 bg-hermes-elevated/50
            px-2 py-1 font-mono text-petit text-hermes-text-bright
            focus:border-hermes-cyan/60 focus:outline-none"
        />
        <span className="font-mono text-mini text-hermes-dim">
          jetons{max != null ? ` (max ${max.toLocaleString()})` : ""}
        </span>
      </div>
    </div>
  );
}

/** La réflexion de chaque modèle, une fois pour toutes (2026-10-01,
 *  « activer ou désactiver le raisonnement d'un modèle facilement, sans
 *  passer par le code »). Vaut partout — chat direct, Hermes Agent,
 *  missions — tant que le tour n'impose rien (réglages ci-dessus). Seuls
 *  les modèles à interrupteur sont listés : sur les autres, rien à régler. */
export function ReflexionParModele({
  models, onSet,
}: {
  models: SystemModelDTO[];
  onSet: (tag: string, active: boolean | null) => void;
}) {
  const reglables = models.filter((m) => m.thinking_control === "switch");
  if (!reglables.length) return null;
  return (
    <div className="mt-1 border-t border-hermes-border/60 pt-1" data-testid="reflexion-par-modele">
      <SectionLabel>Par défaut, pour chaque modèle</SectionLabel>
      {reglables.map((m) => (
        <div key={m.tag} className="flex items-center justify-between gap-2 px-2.5 pb-1.5">
          <span className="min-w-0 truncate font-mono text-mini text-hermes-text" title={m.tag}>{m.tag}</span>
          <span className="flex shrink-0 gap-1" role="group" aria-label={`Réflexion de ${m.tag}`}>
            <EffortPill active={m.reflexion == null} label="Tâche" onClick={() => onSet(m.tag, null)} />
            <EffortPill active={m.reflexion === true} label="Oui" onClick={() => onSet(m.tag, true)} />
            <EffortPill active={m.reflexion === false} label="Non" onClick={() => onSet(m.tag, false)} />
          </span>
        </div>
      ))}
      <div className="px-2.5 pb-2 text-mini text-hermes-dim">
        « Tâche » : selon le type de demande. Vaut aussi pour Hermes Agent et les missions.
      </div>
    </div>
  );
}
