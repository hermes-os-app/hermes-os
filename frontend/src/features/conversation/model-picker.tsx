"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Essaim } from "@/components/braise/essaim";
import { Check, ChevronDown, Cloud, Cpu, Eye, Search, Sparkles, Star } from "lucide-react";
import type { SystemModelDTO } from "@/services/client";
import type { ServiceCloudDTO } from "@/services/cles-client";
import { KvOverrideControl } from "@/features/runtime/model-runtime-panel";
import { nomModele } from "@/lib/noms";
import { nomRole } from "@/features/atelier/noms";
import { ecrireStockage, lireStockage } from "@/lib/stockage";
import { EffortPill, SectionLabel } from "./choix";
import { ReflexionParModele, ReglagesReflexion, libelleReflexion } from "./reasoning-picker";

/**
 * Le modèle qui répond et sa réflexion, dans un seul menu (2026-12-23).
 *
 * Deux boutons voisins portaient chacun la moitié du même choix, avec les identifiants bruts des modèles et le moteur en
 * tête. L'ordre est maintenant celui des gestes : les favoris, les autres modèles, la réflexion du modèle choisi ; ce
 * qui se règle une fois (moteur, cache, réflexion par défaut) est replié dessous. `role` porte toujours le tag exact :
 * seul l'affichage change.
 */

export interface ModelSelection {
  /** A llama.cpp tag (or a config role name), or "" for automatic routing. */
  role: string;
  /** undefined keeps the task type's own reasoning policy. */
  thinking?: boolean;
  /** One of the selected model's `reasoning_efforts`; undefined = its default. */
  reasoningEffort?: string;
  reasoningBudgetTokens?: number;
  /** true = chemin direct (hermes_prime) plutôt que Hermes Agent. Décision
   *  de l'opérateur du 2026-09-30 : le harnais par défaut, le direct à la
   *  demande. Conservé d'un modèle à l'autre : c'est un choix de moteur, pas
   *  un réglage du modèle. */
  direct?: boolean;
  /** §9.4 : `<service>:<modèle>` — un modèle cloud, servi par Hermes Agent
   *  seulement, après l'accord de l'opérateur à chaque tour. Exclusif de
   *  `role` et du chemin direct. */
  cloud?: string;
}

const AUTO: ModelSelection = { role: "" };

/** Les rôles qui ne conversent pas — même liste que `ROLES_SPECIALISES`
 *  (backend/conversation/routes.py), qui fait autorité : choisi ici, un tel
 *  modèle voit le tour routé automatiquement. Le dire avant le clic évite
 *  de le découvrir dans l'en-tête de la réponse (smoke test 2026-10-07). */
const ROLES_SPECIALISES = new Set(["ocr", "reranker", "embedding", "perception"]);

export function estSpecialise(roles: string[]): boolean {
  return roles.length > 0 && roles.every((r) => ROLES_SPECIALISES.has(r));
}

function fenetre(tokens: number): string {
  return tokens >= 1024 ? `${Math.round(tokens / 1024)}k` : String(tokens);
}

const CLE_FAVORIS = "hermes.modeles.favoris";
function useFavoris(): [string[], (tag: string) => void] {
  const [favoris, setFavoris] = useState<string[]>([]);
  useEffect(() => { setFavoris(lireStockage<string[]>(CLE_FAVORIS, [])); }, []);
  const basculer = (tag: string) => setFavoris((f) => {
    const suite = f.includes(tag) ? f.filter((t) => t !== tag) : [...f, tag];
    ecrireStockage(CLE_FAVORIS, suite);
    return suite;
  });
  return [favoris, basculer];
}

const nomDe = (m: SystemModelDTO) => m.label ?? nomModele(m.tag);

export function ModelPicker({ models, value, onChange, cloud = [], onReflexionModele }: {
  models: SystemModelDTO[];
  value: ModelSelection;
  onChange: (v: ModelSelection) => void;
  /** GET /cles/modeles-cloud — chaque service, ouvert ou non. */
  cloud?: ServiceCloudDTO[];
  /** Réglage durable par modèle : true/false, null = selon la tâche. */
  onReflexionModele?: (tag: string, active: boolean | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [cherche, setCherche] = useState("");
  const [favoris, basculerFavori] = useFavoris();
  const bouton = useRef<HTMLButtonElement>(null);
  const active = useMemo(() => models.find((m) => m.tag === value.role), [models, value.role]);

  const nom = value.cloud ? value.cloud.replace(/^[^:]+:/, "") : !value.role ? "Automatique" : active ? nomDe(active) : nomModele(value.role);
  const Icone = value.cloud ? Cloud : !value.role ? Sparkles : Cpu;
  const dite = active?.thinking_control === "none" ? "auto" : libelleReflexion(value, active);
  const reflexion = dite === "auto" ? "" : dite;

  const ranges = useMemo(() => {
    const q = cherche.trim().toLowerCase();
    return models
      .filter((m) => !q || `${nomDe(m)} ${m.tag} ${m.roles.join(" ")} ${m.roles.map(nomRole).join(" ")}`.toLowerCase().includes(q))
      .sort((a, b) => Number(favoris.includes(b.tag)) - Number(favoris.includes(a.tag))
        || Number(estSpecialise(a.roles)) - Number(estSpecialise(b.roles)));
  }, [models, cherche, favoris]);

  const fermer = () => { setOpen(false); setCherche(""); bouton.current?.focus(); };

  return (
    <div className="relative" onKeyDown={(e) => { if (e.key === "Escape" && open) { e.stopPropagation(); fermer(); } }}>
      <button ref={bouton} type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-haspopup="dialog"
        title={value.cloud ?? (value.role || "Hermes choisit le modèle selon la tâche")} className="chat-outil">
        <Essaim forme="modele" taille={19} />
        <span className="chat-modele-nom truncate">{nom}</span>
        {reflexion && <span className="hidden whitespace-nowrap text-hermes-dim sm:inline">{reflexion}</span>}
        {value.direct && !value.cloud && <span className="text-hermes-amber">· direct</span>}
        {value.cloud && <span className="whitespace-nowrap text-hermes-amber">· cloud</span>}
        <ChevronDown size={14} aria-hidden className={`transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <>
          <div className="fixed inset-0 z-10" onClick={fermer} />
          {/* Au-dessus du bouton : il vit au bas de l'écran. */}
          <div role="dialog" aria-label="Modèle et réflexion" className="chat-menu w-[min(26rem,calc(100vw-2rem))]">
            {models.length > 6 && (
              <label className="flex items-center gap-2 border-b border-hermes-border px-3">
                <Search size={14} aria-hidden className="text-hermes-dim" />
                <span className="sr-only">Chercher un modèle</span>
                <input autoFocus value={cherche} onChange={(e) => setCherche(e.target.value)} placeholder="Chercher un modèle"
                  className="h-10 min-w-0 flex-1 bg-transparent text-corps outline-none" />
              </label>
            )}
            <div className="max-h-[42vh] overflow-y-auto p-1.5">
              {!cherche && (
                <Option active={!value.role && !value.cloud} icon={<Sparkles size={15} />} label="Automatique"
                  detail="Hermes choisit le modèle selon la tâche"
                  onClick={() => { onChange({ ...AUTO, direct: value.direct }); fermer(); }} />
              )}
              {models.length === 0 && <p className="px-2.5 py-2 text-petit text-hermes-dim">Aucun modèle présent sur le disque.</p>}
              {ranges.map((m) => (
                <Option key={m.tag} active={value.role === m.tag} label={nomDe(m)} tag={m.tag}
                  icon={m.vision ? <Eye size={15} /> : <Cpu size={15} />}
                  detail={[
                    m.roles.length ? m.roles.map(nomRole).join(", ") : "sans rôle",
                    estSpecialise(m.roles) ? "spécialisé : le chat route en automatique"
                      : m.outils === true ? "outils vérifiés" : m.outils === false ? "se sert mal des outils" : "outils jamais essayés",
                    // La fenêtre que l'opérateur a fixée est celle servie, quelle que soit la demande.
                    `${fenetre(m.num_ctx_override ?? m.context_max)} ctx`,
                    m.vram_gb != null ? `${m.vram_gb.toFixed(1)} Gio` : null,
                    m.thinking_control !== "none" ? "raisonne" : null,
                  ].filter(Boolean).join(" · ")}
                  badge={m.loaded ? "chargé" : undefined}
                  favori={favoris.includes(m.tag)} onFavori={() => basculerFavori(m.tag)}
                  // Les réglages de réflexion appartiennent à un modèle : un effort du précédent peut ne pas exister ici.
                  onClick={() => onChange({ role: m.tag, direct: value.direct })} />
              ))}
              {ranges.length === 0 && models.length > 0 && <p className="px-2.5 py-2 text-petit text-hermes-dim">Aucun modèle ne correspond.</p>}
            </div>

            <div className="border-t border-hermes-border">
              <ReglagesReflexion models={models} value={value} onChange={onChange} />
            </div>

            <details className="border-t border-hermes-border">
              <summary className="chat-repli">Modèles en ligne{value.cloud ? " · un modèle choisi" : ""}</summary>
              <div className="max-h-[30vh] overflow-y-auto p-1.5">
                <p className="px-2.5 pb-1 text-petit text-hermes-muted">
                  Chaque tour demande ton accord ; refusé, il repasse en local. Partent chez le fournisseur : la conversation,
                  ton profil et la mémoire de l&apos;agent.
                </p>
                {cloud.length === 0 && <p className="px-2.5 pb-2 text-petit text-hermes-dim">Catalogue en ligne non chargé.</p>}
                {cloud.map((s) => s.ouvert ? s.modeles.map((m) => (
                  <Option key={m.id} active={value.cloud === m.id} icon={<Cloud size={15} className="text-hermes-amber" />} label={m.nom}
                    detail={[s.nom, m.contexte ? `${fenetre(m.contexte)} ctx` : null, "accord à chaque tour"].filter(Boolean).join(" · ")}
                    // Le cloud ne passe que par Hermes Agent : ni rôle local, ni chemin direct ne l'accompagnent.
                    onClick={() => { onChange({ role: "", cloud: m.id }); fermer(); }} />
                )) : (
                  <Option key={s.service} active={false} disabled icon={<Cloud size={15} />} label={s.nom} detail={s.raison} onClick={() => undefined} />
                ))}
              </div>
            </details>

            <details className="border-t border-hermes-border">
              <summary className="chat-repli">Réglages avancés</summary>
              <div className="max-h-[34vh] overflow-y-auto pb-2">
                <SectionLabel>Qui répond</SectionLabel>
                <div className="flex flex-wrap items-center gap-1.5 px-2.5 pb-1">
                  <EffortPill active={!value.direct} label="Hermes Agent" onClick={() => onChange({ ...value, direct: undefined })} />
                  <EffortPill active={!!value.direct} label="Direct" onClick={() => onChange({ ...value, cloud: undefined, direct: true })} />
                </div>
                <p className="px-2.5 pb-1 text-petit text-hermes-muted">
                  {value.direct
                    ? "Le modèle répond seul : plus rapide, sans les outils, la mémoire ni le profil de l'agent."
                    : "Hermes Agent répond : outils, mémoire et profil de l'opérateur."}
                </p>
                {active && <CacheDuModele model={active} />}
                {onReflexionModele && <ReflexionParModele models={models} onSet={onReflexionModele} />}
              </div>
            </details>
          </div>
        </>
      )}
    </div>
  );
}

function CacheDuModele({ model }: { model: SystemModelDTO }) {
  const modifie = model.kv_applied.ctk !== model.kv_default.ctk || model.kv_applied.ctv !== model.kv_default.ctv;
  return (
    <>
      <SectionLabel>Cache de contexte de {nomDe(model)}</SectionLabel>
      <div className="px-2.5 pb-2 text-petit text-hermes-muted">
        Cache KV {model.kv_applied.ctk}/{model.kv_applied.ctv}
        {modifie
          ? ` — modifié (mesuré en ${model.kv_default.ctk}/${model.kv_default.ctv} : fenêtre et VRAM non mesurées pour ce réglage)`
          : " — réglage mesuré"}
        <KvOverrideControl tag={model.tag} />
      </div>
    </>
  );
}

function Option({ active, icon, label, tag, detail, badge, disabled, favori, onFavori, onClick }: {
  active: boolean; icon: React.ReactNode; label: string; tag?: string; detail: string; badge?: string; disabled?: boolean;
  favori?: boolean; onFavori?: () => void; onClick: () => void;
}) {
  return (
    <div className={`flex items-stretch rounded-lg ${active ? "bg-hermes-cyan/10" : "hover:bg-hermes-text/[0.06]"}`}>
      <button type="button" onClick={onClick} disabled={disabled} aria-pressed={active} title={tag}
        className="flex min-w-0 flex-1 items-start gap-2.5 px-2.5 py-2 text-left disabled:cursor-not-allowed disabled:opacity-50">
        <span className="mt-0.5 shrink-0 text-hermes-muted" aria-hidden>{icon}</span>
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2">
            <span className="truncate text-corps text-hermes-text-bright">{label}</span>
            {badge && <span className="shrink-0 text-petit text-hermes-green">{badge}</span>}
            {active && <Check size={14} aria-hidden className="shrink-0 text-hermes-cyan" />}
          </span>
          {tag && <span className="sr-only">{tag}</span>}
          <span className="block text-petit leading-snug text-hermes-muted">{detail}</span>
        </span>
      </button>
      {onFavori && (
        <button type="button" onClick={onFavori} aria-pressed={favori} aria-label={favori ? `Retirer ${label} des favoris` : `Mettre ${label} en favori`}
          className={`grid w-9 shrink-0 place-items-center rounded-r-lg ${favori ? "text-hermes-amber" : "text-hermes-dim hover:text-hermes-text"}`}>
          <Star size={15} aria-hidden fill={favori ? "currentColor" : "none"} />
        </button>
      )}
    </div>
  );
}
