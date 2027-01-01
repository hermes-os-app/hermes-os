"use client";

import { useQuery } from "@tanstack/react-query";
import { Card, Badge } from "@/components/ui/card";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

/** Un bail d'exécution (§9.1) tel que `/system/execution-leases` le rend.
 *  `reservation` dit pourquoi `allocation_id` est vide quand il l'est —
 *  résident, partagé, hors carte… — plutôt qu'un vide à interpréter. */
interface Bail {
  lease_id: string;
  source: string;
  model: string;
  runtime_id: string;
  task_type: string;
  decideur: string;
  raison: string;
  reservation: string;
  resource_bytes: number | null;
  served_context: number | null;
  implicite: boolean;
  attente_s: number;
}

interface Refus {
  source: string;
  model: string;
  raison: string;
  a: number;
  servi_quand_meme?: boolean;
}

interface EtatDesBaux {
  actifs: Bail[];
  recents: Bail[];
  refus: Refus[];
  implicites: Record<string, number>;
  evictions: number;
  gestionnaire: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isBail(value: unknown): value is Bail {
  return isRecord(value)
    && typeof value.lease_id === "string"
    && typeof value.source === "string"
    && typeof value.model === "string"
    && typeof value.runtime_id === "string"
    && typeof value.reservation === "string";
}

function isEtat(value: unknown): value is EtatDesBaux {
  return isRecord(value)
    && Array.isArray(value.actifs) && value.actifs.every(isBail)
    && Array.isArray(value.recents) && value.recents.every(isBail)
    && Array.isArray(value.refus)
    && isRecord(value.implicites)
    && typeof value.evictions === "number";
}

async function chargerLesBaux(): Promise<EtatDesBaux> {
  const response = await fetch(`${API_BASE}/system/execution-leases`);
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  const value: unknown = await response.json();
  if (!isEtat(value)) throw new Error("Réponse de baux invalide");
  return value;
}

function LigneDeBail({ bail }: { bail: Bail }) {
  return (
    <div className="grid grid-cols-[1fr_auto] items-center gap-3 border border-hermes-border/50 p-2.5 clip-corner-sm">
      <div className="min-w-0">
        <div className="truncate font-mono text-xs text-hermes-text">
          {bail.model}
          <span className="ml-2 text-mini text-hermes-sodium">{bail.runtime_id}</span>
        </div>
        <div className="mt-1 text-mini font-mono text-hermes-muted">
          {bail.source} · {bail.decideur}
          {bail.served_context != null && ` · fenêtre ${bail.served_context}`}
          {bail.resource_bytes != null && ` · ${(bail.resource_bytes / 1024 ** 3).toFixed(2)} Gio`}
          {bail.attente_s > 0.05 && ` · attente ${bail.attente_s.toFixed(1)} s`}
        </div>
      </div>
      <Badge variant={bail.implicite ? "warning" : "success"}>{bail.reservation.toUpperCase()}</Badge>
    </div>
  );
}

/** Qui a le droit d'occuper la carte, maintenant, et pourquoi (§9.1).
 *  Les baux implicites sont le filet : ils disent quels chemins
 *  n'ont pas encore déclaré leur décision de modèle. */
export function ExecutionLeasesPanel() {
  const query = useQuery({
    queryKey: ["system", "execution-leases"],
    queryFn: chargerLesBaux,
    staleTime: 2_000,
    refetchInterval: 5_000,
    retry: false,
  });
  const data = query.data;
  const implicites = data ? Object.entries(data.implicites) : [];

  return (
    <Card
      title="Baux d'exécution"
      subtitle="Qui tient la carte et llama-server — aucune inférence ne démarre sans bail"
      className="mb-4"
    >
      {query.isPending && <div className="py-4 text-xs font-mono text-hermes-muted">Lecture des baux…</div>}
      {query.isError && <div className="py-4 text-xs font-mono text-hermes-alarm">Baux indisponibles : {query.error instanceof Error ? query.error.message : "erreur inconnue"}</div>}
      {data && (
        <div className="space-y-3">
          <div>
            <div className="mb-2 tech-label">Actifs</div>
            {data.actifs.length === 0
              ? <div className="text-xs font-mono text-hermes-muted">Aucune exécution ne tient la carte.</div>
              : <div className="space-y-2">{data.actifs.map((b) => <LigneDeBail key={b.lease_id} bail={b} />)}</div>}
          </div>
          {data.refus.length > 0 && (
            <div>
              <div className="mb-2 tech-label">Refus récents</div>
              {data.refus.slice(0, 5).map((r, i) => (
                <div key={i} className="font-mono text-mini text-hermes-amber">
                  {r.source} · {r.model} — {r.raison}
                  {r.servi_quand_meme && " (servi sans réservation)"}
                </div>
              ))}
            </div>
          )}
          <div className="text-mini font-mono text-hermes-muted">
            {data.recents.length} baux récents · {data.evictions} arrêt(s) de llama-server avant bascule
            {implicites.length > 0
              ? ` · sans décision déclarée : ${implicites.map(([s, n]) => `${s.replace("implicite:", "")} (${n})`).join(", ")}`
              : " · tous les chemins ont déclaré leur décision"}
          </div>
        </div>
      )}
    </Card>
  );
}
