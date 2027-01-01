"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton, Etiquette } from "@/components/braise";
import { useApercuCheckpoint, useRestaurerCheckpoint } from "@/hooks/use-api";
import { operationsClient, type CheckpointWire } from "@/services/client";
import { motifClair } from "./noms";

/** Les points de reprise d'un workspace, et le seul chemin pour y revenir (A-3, HOS-291).
 *
 *  Deux gestes, pas un : déplier calcule un **aperçu** (ce que la restauration réécrirait, recréerait et
 *  **supprimerait**), sans rien muter ; « Restaurer » vient après. Les trois listes restent séparées : « à supprimer »
 *  est la seule qui détruise du travail.
 *
 *  Un refus n'est pas une panne : `data_migration` est en validation obligatoire à tous les niveaux d'autonomie, donc
 *  le premier appel dépose un accord dans la file d'Aegis et le dit — « allez décider », pas « échec ». */
export function PointsDeReprise({ workspace }: { workspace: string }) {
  const q = useQuery({
    queryKey: ["operations", "checkpoints", workspace],
    queryFn: () => operationsClient.checkpoints(workspace),
    enabled: !!workspace,
    staleTime: 15_000,
  });
  const [ouvert, setOuvert] = useState<string | null>(null);
  const bloc = q.data;
  const points = bloc?.donnees ?? [];
  return (
    <section className="space-y-2" aria-label="Points de reprise">
      <Etiquette>Points de reprise · {bloc?.disponible ? points.length : "non mesuré"}</Etiquette>
      {q.isLoading && <p className="text-corps text-hermes-muted">Lecture des points de reprise…</p>}
      {q.isError && <p role="alert" className="text-petit text-hermes-alarm">Points de reprise illisibles : {(q.error as Error).message}</p>}
      {bloc && !bloc.disponible && <p className="text-corps text-hermes-muted">Non disponible : {bloc.raison ?? "aucune réponse"}</p>}
      {bloc?.disponible && !points.length && <p className="text-corps text-hermes-muted">Aucun point de reprise pour ce dossier.</p>}
      <ul className="b-liste">
        {points.map((p) => (
          <Point key={p.identifiant} point={p} ouvert={ouvert === p.identifiant} onOuvrir={() => setOuvert(ouvert === p.identifiant ? null : p.identifiant)} />
        ))}
      </ul>
    </section>
  );
}

function Point({ point, ouvert, onOuvrir }: { point: CheckpointWire; ouvert: boolean; onOuvrir: () => void }) {
  const apercu = useApercuCheckpoint(ouvert ? point.identifiant : null);
  const restauration = useRestaurerCheckpoint();
  const r = restauration.data;
  const a = apercu.data;
  return (
    <li className="py-2.5">
      <button type="button" onClick={onOuvrir} aria-expanded={ouvert} className="w-full space-y-1 text-left">
        <span className="flex items-center gap-2">
          <span className="border border-hermes-border px-1.5 py-0.5 b-etiquette !text-petit">{point.mecanisme}</span>
          <span className="b-mono text-petit text-hermes-text">{point.identifiant.slice(0, 8)}</span>
          {!point.avec_etat && <span className="b-etiquette !text-petit !text-hermes-gold">fichiers seuls</span>}
          <span className="ml-auto b-mono text-petit text-hermes-muted">{new Date(point.cree_le).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}</span>
        </span>
        <span className="block truncate text-corps text-hermes-text" title={point.motif}>{motifClair(point.motif)}</span>
        {!point.avec_etat && <span className="block text-petit text-hermes-muted">Il ramène les fichiers, pas l&apos;avancement de la mission.</span>}
      </button>
      {ouvert && (
        <div className="mt-2 space-y-2 border-l border-hermes-border pl-3">
          {apercu.isLoading && <p className="text-corps text-hermes-muted">Aperçu en cours…</p>}
          {apercu.isError && <p role="alert" className="text-petit text-hermes-alarm">Aperçu impossible : {(apercu.error as Error).message}</p>}
          {a && (
            <>
              <div className="grid grid-cols-3 border border-hermes-border text-center">
                <Compte n={a.a_restaurer.length} label="réécrits" />
                <Compte n={a.a_recreer.length} label="recréés" />
                <Compte n={a.a_supprimer.length} label="à supprimer" alarme />
              </div>
              <p className="text-petit text-hermes-muted">{a.resume}</p>
              {a.a_supprimer.length > 0 && (
                <p className="truncate text-corps text-hermes-muted" title={a.a_supprimer.join("\n")}>{a.a_supprimer.slice(0, 5).join(", ")}</p>
              )}
              <div className="flex items-center gap-3">
                <Bouton variante="a" petit disabled={restauration.isPending} onClick={() => restauration.mutate({ identifiant: point.identifiant })}>
                  {restauration.isPending ? "…" : "Restaurer"}
                </Bouton>
                <span className="text-petit text-hermes-muted">Demande ton accord dans la Garde avant de toucher aux fichiers.</span>
              </div>
            </>
          )}
          {r && !r.restaure && (
            <p className="text-petit text-hermes-gold">
              {r.accord_a_decider ? "Il faut ton accord : la demande est dans la Garde. Décide, puis recommence." : `Refusé : ${r.motif}`}
            </p>
          )}
          {r?.restaure && (
            <p className="text-petit text-hermes-arc">
              Restauré : {r.resume}
              {!r.etat_repris && r.etat_non_repris && <span className="text-hermes-gold"> · état non repris : {r.etat_non_repris}</span>}
            </p>
          )}
          {restauration.isError && <p role="alert" className="text-petit text-hermes-alarm">{(restauration.error as Error).message}</p>}
        </div>
      )}
    </li>
  );
}

function Compte({ n, label, alarme }: { n: number; label: string; alarme?: boolean }) {
  return (
    <div className="border-r border-hermes-border px-2 py-2 last:border-r-0">
      <b className={`block b-mono text-[16px] ${alarme && n > 0 ? "text-hermes-alarm" : "text-hermes-text-bright"}`}>{n}</b>
      <span className="b-mono text-petit text-hermes-muted">{label}</span>
    </div>
  );
}
