"use client";

import { useQuery } from "@tanstack/react-query";
import { Card } from "@/components/ui/card";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

/** `ModelLease.to_dict()` (backend/runtime/model_runtime_broker.py) : la
 *  décision de routage **à plat**, complétée du réglage servi. Ce panneau
 *  attendait un objet `decision` imbriqué que le backend n'a jamais
 *  envoyé — il affichait « Planification indisponible : Invalid runtime
 *  plan payload » en permanence (relevé au navigateur le 2026-09-30). */
interface RuntimePlan {
  request_source: string;
  runtime_id: string;
  allocation_id: string | null;
  admitted: boolean;
  requested_context: number | null;
  model: string;
  context_profile: string;
  num_ctx: number;
  served_context?: number | null;
  reason: string;
  ctk?: string | null;
  ctv?: string | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isRuntimePlan(value: unknown): value is RuntimePlan {
  if (!isRecord(value)) return false;
  return typeof value.request_source === "string"
    && typeof value.runtime_id === "string"
    && (value.allocation_id === null || typeof value.allocation_id === "string")
    && typeof value.admitted === "boolean"
    && (value.requested_context === null || typeof value.requested_context === "number")
    && typeof value.model === "string"
    && typeof value.context_profile === "string"
    && typeof value.num_ctx === "number"
    && typeof value.reason === "string";
}

async function loadRuntimePlan(): Promise<RuntimePlan> {
  const response = await fetch(`${API_BASE}/system/model-runtime/plan?task_type=conversation&request_source=runtime-center`);
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  const value: unknown = await response.json();
  if (!isRuntimePlan(value)) throw new Error("Invalid runtime plan payload");
  return value;
}

export function ModelRuntimePlan() {
  const query = useQuery({
    queryKey: ["system", "model-runtime", "plan", "conversation"],
    queryFn: loadRuntimePlan,
    staleTime: 5_000,
    refetchInterval: 15_000,
    retry: false,
  });

  return (
    <Card title="Planification actuelle" subtitle="Décision observée pour une conversation">
      {query.isPending && <div className="py-3 text-mini font-mono text-hermes-muted">Lecture du plan du moteur…</div>}
      {query.isError && <div className="py-3 text-mini font-mono text-hermes-alarm">Planification indisponible : {query.error instanceof Error ? query.error.message : "erreur inconnue"}</div>}
      {query.data && (
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4 text-mini font-mono">
          <div className="border border-hermes-border/50 p-2.5 clip-corner-sm"><div className="tech-label">Modèle</div><div className="mt-1 truncate text-hermes-text">{query.data.model}</div></div>
          <div className="border border-hermes-border/50 p-2.5 clip-corner-sm"><div className="tech-label">Profil</div><div className="mt-1 text-hermes-sodium">{query.data.context_profile}</div></div>
          <div className="border border-hermes-border/50 p-2.5 clip-corner-sm">
            <div className="tech-label">Contexte servi</div>
            <div className="mt-1 text-hermes-text">
              {(query.data.served_context ?? query.data.num_ctx).toLocaleString("fr-FR")}
              {query.data.ctk && query.data.ctv ? ` · KV ${query.data.ctk}/${query.data.ctv}` : ""}
            </div>
          </div>
          {/* Un plan ne réserve rien (`allocation_id` nul) : `admitted` y
              est toujours faux. L'afficher « REFUSÉ » en rouge faisait lire
              un refus d'admission là où aucune admission n'a été demandée. */}
          <div className="border border-hermes-border/50 p-2.5 clip-corner-sm">
            <div className="tech-label">Réservation</div>
            <div className={query.data.admitted ? "mt-1 text-hermes-glacier" : "mt-1 text-hermes-muted"}>
              {query.data.admitted ? "RÉSERVÉE" : "aucune (plan seul)"}
            </div>
          </div>
          <div className="sm:col-span-2 lg:col-span-4 text-hermes-muted">{query.data.reason}</div>
        </div>
      )}
    </Card>
  );
}
