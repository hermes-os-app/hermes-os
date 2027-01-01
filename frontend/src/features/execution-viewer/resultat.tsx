"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/card";
import { VerificationReport } from "@/components/verification-report";
import { useResourceStatus } from "@/hooks/use-api";
import { useDiffExecution, usePublication } from "@/hooks/use-executions";
import { formatGioPair, vramOccupee, vramPourcent } from "@/lib/format";
import type { MissionVerification } from "@/types/hermes";
import type { ProjectionExecution, Qualite } from "@/types/execution";
import { duree } from "./taches";

/** Les ressources de la machine — pas de l'exécution : le serveur
 *  d'inférence sert tout le monde depuis un seul processus, et aucune
 *  mesure ne dit ce qui revient à ce run. */
export function RessourcesCompactes({ projection }: { projection: ProjectionExecution }) {
  const { data } = useResourceStatus();
  const gpu = data?.gpu;
  const pct = vramPourcent(gpu);
  const jetons = (projection.plan?.taches ?? [])
    .map((t) => t.routage)
    .filter((r) => r?.jetons_mesures);
  const totalSortie = jetons.reduce((s, r) => s + (r?.jetons_sortie ?? 0), 0);
  const debits = jetons.map((r) => r?.debit_tok_s).filter((d): d is number => typeof d === "number" && d > 0);
  const b = projection.budget;
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-mini font-mono text-hermes-muted" title="Machine entière, pas seulement cette exécution">
      <span>
        VRAM {pct === null ? "non mesurée" : `${formatGioPair(vramOccupee(gpu), gpu?.vram_total_bytes)} (${pct.toFixed(0)} %)`}
      </span>
      {gpu?.utilization_pct != null && <span>GPU {gpu.utilization_pct.toFixed(0)} %</span>}
      {data?.ram && <span>RAM {data.ram.usage_pct.toFixed(0)} %</span>}
      {jetons.length > 0 && (
        <span>
          {totalSortie} jetons produits
          {debits.length > 0 && ` · ${(debits.reduce((a, d) => a + d, 0) / debits.length).toFixed(1)} tok/s moy.`}
        </span>
      )}
      {b && (
        <span>
          budget {b.consomme_s != null ? `${Math.round(b.consomme_s)} / ` : ""}{Math.round(b.budget_s)} s
        </span>
      )}
    </div>
  );
}

const QUALITE: Record<Qualite, { libelle: string; variante: "success" | "warning" | "danger" | "default" }> = {
  verifiee: { libelle: "vérifiée sur disque", variante: "success" },
  partielle: { libelle: "partiellement vérifiée", variante: "warning" },
  contredite: { libelle: "contredite par le disque", variante: "danger" },
  non_mesuree: { libelle: "non mesurée", variante: "default" },
};

export function BadgeQualite({ qualite }: { qualite: Qualite }) {
  const q = QUALITE[qualite] ?? QUALITE.non_mesuree;
  return <Badge variant={q.variante}>{q.libelle}</Badge>;
}

function Diff({ execution, chemin }: { execution: string; chemin: string }) {
  const { data, isLoading, error } = useDiffExecution(execution, chemin);
  if (isLoading) return <p className="text-mini font-mono text-hermes-muted">lecture du diff…</p>;
  if (error) return <p className="text-mini text-hermes-alarm">{String((error as Error).message)}</p>;
  if (!data?.disponible) return <p className="text-mini font-mono text-hermes-muted">diff indisponible{data?.raison ? ` — ${data.raison}` : ""}</p>;
  return (
    <pre className="text-mini font-mono whitespace-pre overflow-auto max-h-80 bg-hermes-elevated/60 p-2">
      {(data.diff ?? "").split("\n").map((l, i) => (
        <div
          key={i}
          className={l.startsWith("+") && !l.startsWith("+++") ? "text-hermes-arc" : l.startsWith("-") && !l.startsWith("---") ? "text-hermes-alarm" : "text-hermes-muted"}
        >
          {l || " "}
        </div>
      ))}
      {data.tronque && <div className="text-hermes-gold">… tronqué</div>}
    </pre>
  );
}

function ListeFichiers({ execution, titre, chemins, signe }: { execution: string; titre: string; chemins: string[]; signe: string }) {
  const [ouvert, setOuvert] = useState<string | null>(null);
  if (chemins.length === 0) return null;
  return (
    <div>
      <div className="text-mini font-mono libelle text-hermes-muted">{titre} ({chemins.length})</div>
      <ul className="space-y-0.5">
        {chemins.map((c) => (
          <li key={c}>
            <button
              type="button"
              onClick={() => setOuvert((o) => (o === c ? null : c))}
              className="text-petit font-mono text-hermes-text hover:text-hermes-sodium break-all text-left"
            >
              {signe} {c}
            </button>
            {ouvert === c && <Diff execution={execution} chemin={c} />}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** L'icône suit le constat, pas la fin du fil : un ✅ fixe s'affichait
 *  au-dessus d'une mission « contredite par le disque » (smoke test du
 *  2026-10-07) — l'œil lit l'icône avant le badge. */
const ICONE_QUALITE: Record<string, string> = {
  verifiee: "✅",
  partielle: "⚠️",
  contredite: "⚠️",
  non_mesuree: "•",
};

/** La fin du fil : ce que l'exécution a produit, et ce que le disque en
 *  dit. Le résumé du modèle n'est qu'un récit ; la qualité et les fichiers
 *  sont les constats. */
/** Le site livré, sur une URL publique éphémère — pour l'ouvrir depuis un
 *  téléphone. Seule une copie filtrée part (`backend/runs/publication.py`). */
function Publication({ execution }: { execution: string }) {
  const { etat, publier, depublier } = usePublication(execution);
  const e = etat.data;
  const erreur = (publier.error || depublier.error) as Error | null;
  return (
    <div className="flex items-center gap-2 flex-wrap text-petit" data-testid="publication">
      {e?.publiee ? (
        <>
          <span className="text-mini font-mono libelle text-hermes-sodium">Publié</span>
          <a href={e.url} target="_blank" rel="noreferrer" className="font-mono text-hermes-text underline break-all">{e.url}</a>
          {/* Mesuré le 2026-10-07 : l'URL arrive en 5 s, le DNS d'un tunnel
              neuf répond 30 à 70 s plus tard. */}
          <span className="text-mini text-hermes-muted">(répond sous une minute environ)</span>
          <button type="button" onClick={() => depublier.mutate()} disabled={depublier.isPending}
            className="px-2 py-0.5 border clip-corner-sm border-hermes-border text-hermes-muted hover:text-hermes-alarm disabled:opacity-50">
            {depublier.isPending ? "…" : "Arrêter"}
          </button>
        </>
      ) : (
        <button type="button" data-testid="publier"
          onClick={() => {
            if (window.confirm("Publier une copie du site (pages, styles, scripts, images) sur une URL publique Cloudflare ?\nQuiconque connaît l’URL pourra l’ouvrir, jusqu’à l’arrêt.")) publier.mutate();
          }}
          disabled={publier.isPending}
          className="px-2 py-0.5 border clip-corner-sm border-hermes-border text-hermes-muted hover:border-hermes-sodium/60 hover:text-hermes-sodium disabled:opacity-50">
          {publier.isPending ? "Publication…" : "Publier le site"}
        </button>
      )}
      {erreur && <span className="text-hermes-alarm">{erreur.message}</span>}
    </div>
  );
}

export function BlocResultat({ projection }: { projection: ProjectionExecution }) {
  const r = projection.resultat;
  const f = projection.fichiers;
  if (!r && !f && !projection.verification) return null;
  return (
    <div data-testid="bloc-resultat" className="border border-hermes-border bg-hermes-elevated/30 clip-corner-sm px-4 py-3 space-y-3">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-base" data-testid="icone-resultat">{ICONE_QUALITE[projection.qualite] ?? "•"}</span>
        <span className="text-petit font-semibold text-hermes-text">Résultat</span>
        <BadgeQualite qualite={projection.qualite} />
        {r?.duree_ms ? <span className="text-mini font-mono text-hermes-muted">{duree(r.duree_ms)}</span> : null}
      </div>
      {r?.resume && <p className="text-petit text-hermes-text whitespace-pre-wrap">{r.resume}</p>}
      {f && (
        <div className="space-y-2">
          <ListeFichiers execution={projection.id} titre="Créés" chemins={f.crees} signe="+" />
          <ListeFichiers execution={projection.id} titre="Modifiés" chemins={f.modifies} signe="~" />
          <ListeFichiers execution={projection.id} titre="Supprimés" chemins={f.supprimes} signe="−" />
          {f.crees.length + f.modifies.length + f.supprimes.length === 0 && (
            <p className="text-petit text-hermes-gold">Aucun fichier changé sur le disque.</p>
          )}
        </div>
      )}
      {projection.projet?.racine && !projection.vivant && <Publication execution={projection.id} />}
      {projection.verification && (
        <VerificationReport v={projection.verification as unknown as MissionVerification} />
      )}
      {r && r.erreurs.length > 0 && (
        <ul className="text-petit text-hermes-alarm space-y-0.5">
          {r.erreurs.map((e, i) => <li key={i}>⚠️ {e}</li>)}
        </ul>
      )}
      {r && (r.lecons.length > 0 || r.ameliorations.length > 0) && (
        <div className="text-petit space-y-0.5">
          <div className="text-mini font-mono libelle text-hermes-muted">Leçons</div>
          {[...r.lecons, ...r.ameliorations].map((l, i) => <p key={i} className="text-hermes-text">• {l}</p>)}
        </div>
      )}
    </div>
  );
}
