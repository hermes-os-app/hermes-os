"use client";

import { useQuery } from "@tanstack/react-query";
import { Card, Badge } from "@/components/ui/card";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

/** Une route (agent, modèle) — §9.3 A-6, `backend/runs/analyse_routes.py`.
 *  `taux_reussite` est `null` quand rien n'est terminé : jamais 100 % sur rien. */
export interface Route {
  source: "runs" | "audit";
  agent: string;
  modele: string;
  executions: number;
  terminees: number;
  reussies: number;
  taux_reussite: number | null;
  causes?: Record<string, number>;
  duree_p50_s: number | null;
  duree_p95_s: number | null;
  ttft_p50_s?: number | null;
  debit_moyen_tps?: number | null;
}

interface Bloc<T> {
  disponible: boolean;
  raison?: string;
  donnees: T | null;
}

export interface Economies {
  jetons_locaux: { entree: number; sortie: number; dont_conversation_sortie: number };
  runs: { local: number; cloud: number; non_attribue: number };
  cout_cloud_reel_usd: number;
  equivalent_cloud_usd: Record<string, number | null>;
  note: string;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null;
}

async function lire<T>(chemin: string): Promise<T> {
  const r = await fetch(`${API_BASE}${chemin}`);
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  const v: unknown = await r.json();
  if (!isRecord(v)) throw new Error("Réponse invalide");
  return v as T;
}

/** « 12,3 ¢ » sous le dollar, « 4,56 $ » au-dessus ; « — » sans tarif. */
export function montant(usd: number | null | undefined): string {
  if (usd === null || usd === undefined) return "—";
  if (usd < 1) return `${(usd * 100).toFixed(2)} ¢`;
  return `${usd.toFixed(2)} $`;
}

export function libelleTaux(route: Route): string {
  return route.taux_reussite === null ? "non mesuré" : `${route.taux_reussite.toFixed(1)} %`;
}

function LigneRoute({ r }: { r: Route }) {
  const causes = Object.entries(r.causes ?? {});
  return (
    <div className="grid grid-cols-[1fr_auto] items-center gap-3 border border-hermes-border/50 p-2.5 clip-corner-sm">
      <div className="min-w-0">
        <div className="truncate font-mono text-xs text-hermes-text">
          {r.modele || "modèle non constaté"}
          <span className="ml-2 text-mini text-hermes-sodium">{r.agent}</span>
        </div>
        <div className="mt-1 text-mini font-mono text-hermes-muted">
          {r.executions} exécution(s) · {r.reussies}/{r.terminees} abouties
          {r.duree_p50_s != null && ` · p50 ${r.duree_p50_s} s`}
          {r.duree_p95_s != null && ` · p95 ${r.duree_p95_s} s`}
          {r.ttft_p50_s != null && ` · TTFT ${r.ttft_p50_s} s`}
          {r.debit_moyen_tps != null && ` · ${r.debit_moyen_tps} tok/s`}
          {causes.length > 0 && ` · échecs : ${causes.map(([c, n]) => `${c} (${n})`).join(", ")}`}
        </div>
      </div>
      <Badge variant={r.taux_reussite === null ? "warning" : r.taux_reussite >= 80 ? "success" : "warning"}>
        {libelleTaux(r)}
      </Badge>
    </div>
  );
}

/** §9.3 A-5/A-6 — quelles routes (agent, modèle) aboutissent, et ce que le
 *  travail local aurait coûté au cloud. Deux sources, dites : le registre
 *  des runs pour les missions, l'audit pour la conversation. */
export function RoutesEconomiesPanel() {
  const routes = useQuery({
    queryKey: ["operations", "routes"],
    queryFn: () => lire<{ missions: Bloc<Route[]>; conversation: Bloc<Route[]> }>("/operations/routes"),
    staleTime: 30_000,
    refetchInterval: 60_000,
    retry: false,
  });
  const eco = useQuery({
    queryKey: ["operations", "economies"],
    queryFn: () => lire<Bloc<Economies>>("/operations/economies"),
    staleTime: 300_000,
    retry: false,
  });
  const e = eco.data?.donnees;

  return (
    <Card title="Routes et économies" subtitle="Par couple agent + modèle, et l'équivalent cloud du travail fait ici" className="mb-4">
      {routes.isError && <div className="py-2 text-xs font-mono text-hermes-alarm">Routes indisponibles</div>}
      {routes.data && (
        <div className="space-y-3">
          {([["Missions", routes.data.missions], ["Conversation", routes.data.conversation]] as const).map(([titre, bloc]) => (
            <div key={titre}>
              <div className="mb-2 tech-label">{titre}</div>
              {!bloc.disponible && <div className="text-xs font-mono text-hermes-amber">{bloc.raison}</div>}
              {bloc.disponible && (bloc.donnees ?? []).length === 0 && (
                <div className="text-xs font-mono text-hermes-muted">Aucune exécution enregistrée.</div>
              )}
              <div className="space-y-2">
                {(bloc.donnees ?? []).slice(0, 8).map((r, i) => <LigneRoute key={`${titre}|${i}|${r.agent}|${r.modele}`} r={r} />)}
              </div>
            </div>
          ))}
        </div>
      )}
      {e && (
        <div className="mt-4 border-t border-hermes-border/50 pt-3 text-xs font-mono">
          <div className="mb-1 tech-label">Équivalent cloud (plancher)</div>
          <div className="text-hermes-text">
            {Object.entries(e.equivalent_cloud_usd).map(([ref, usd]) => (
              <span key={ref} className="mr-4">{ref.replace(/^~/, "")} : {montant(usd)}</span>
            ))}
          </div>
          <div className="mt-1 text-mini text-hermes-muted">
            {e.jetons_locaux.entree.toLocaleString("fr-FR")} jetons d&apos;entrée,{" "}
            {e.jetons_locaux.sortie.toLocaleString("fr-FR")} de sortie traités localement
            {e.runs.non_attribue > 0 && ` · ${e.runs.non_attribue} run(s) au fournisseur inconnu, non comptés`}
            {e.cout_cloud_reel_usd > 0 && ` · dépensé réellement au cloud : ${montant(e.cout_cloud_reel_usd)}`}
            {" · "}{e.note}
          </div>
        </div>
      )}
      {eco.data && !eco.data.disponible && (
        <div className="mt-2 text-xs font-mono text-hermes-amber">Économies indisponibles : {eco.data.raison}</div>
      )}
    </Card>
  );
}
