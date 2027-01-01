"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { snapshotsClient, type ApercuRestaurationDTO, type RestaurationDTO } from "@/services/client";

/** Instantanés de l'état de Hermes OS (2026-09-27).
 *
 *  Les routes `/snapshots` existaient, testées, sans aucune interface.
 *  Un instantané fige les tâches et les runs ; le restaurer écrase l'état
 *  courant, et Aegis classe cela `data_migration` : validation humaine
 *  obligatoire. L'aperçu vient donc toujours avant, et un refus d'Aegis
 *  s'affiche comme la réponse normale qu'il est. */
export function Instantanes() {
  const qc = useQueryClient();
  const liste = useQuery({ queryKey: ["snapshots"], queryFn: snapshotsClient.list });
  const [raison, setRaison] = useState("");
  const creer = useMutation({
    mutationFn: () => snapshotsClient.create(raison.trim() || "instantané manuel"),
    onSuccess: () => { setRaison(""); qc.invalidateQueries({ queryKey: ["snapshots"] }); },
  });
  const [apercus, setApercus] = useState<Record<string, ApercuRestaurationDTO>>({});
  const [resultats, setResultats] = useState<Record<string, RestaurationDTO>>({});
  const apercu = useMutation({
    mutationFn: snapshotsClient.preview,
    onSuccess: (a) => setApercus((s) => ({ ...s, [a.snapshot_id]: a })),
  });
  const restaurer = useMutation({
    mutationFn: snapshotsClient.restore,
    onSuccess: (r) => setResultats((s) => ({ ...s, [r.snapshot_id]: r })),
  });

  const instantanes = [...(liste.data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at));

  return (
    <div>
      <p className="text-corps text-hermes-muted">Une copie des tâches et des exécutions, à prendre avant une opération risquée. Revenir en arrière passe par Aegis.</p>
      <form onSubmit={(e) => { e.preventDefault(); creer.mutate(); }} className="mt-3 flex flex-wrap items-end gap-2">
        <label className="min-w-[220px] flex-1 text-corps text-hermes-text-bright">
          Pourquoi cette copie
          <input value={raison} onChange={(e) => setRaison(e.target.value)} placeholder="Avant la mission de refonte"
            className="mt-1.5 h-9 w-full border border-[var(--line-2)] bg-hermes-bg-deep px-2.5 text-corps text-hermes-text placeholder:text-hermes-muted" />
        </label>
        <Bouton type="submit" variante="p" disabled={creer.isPending}>{creer.isPending ? "Copie en cours…" : "Prendre une copie"}</Bouton>
      </form>
      {creer.isError && <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{(creer.error as Error).message}</p>}

      {liste.isLoading ? <p className="mt-4 text-corps text-hermes-muted">Lecture…</p>
        : liste.isError ? <p role="alert" className="mt-4 text-corps text-[var(--alarm)]">Copies illisibles : {(liste.error as Error).message}</p>
        : instantanes.length === 0 ? <p className="mt-4 text-corps text-hermes-muted">Aucune copie pour l&apos;instant.</p>
        : (
          <ul className="mt-4">
            {instantanes.map((s) => {
              const a = apercus[s.id];
              const r = resultats[s.id];
              return (
                <li key={s.id} className="border-t border-[var(--line)] py-3">
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                    <div className="min-w-[200px] flex-1">
                      <p className="text-lu text-hermes-text-bright">{s.reason || "Sans raison notée"}</p>
                      <p className="text-corps text-hermes-muted">
                        {new Date(s.created_at).toLocaleString("fr-FR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })}, {pluriel(s.task_count, "tâche")}, {pluriel(s.run_count, "exécution")}
                      </p>
                    </div>
                    {!a ? <Bouton petit onClick={() => apercu.mutate(s.id)} disabled={apercu.isPending}>Voir ce que ça changerait</Bouton>
                      : !r?.restored ? <Bouton petit variante="a" onClick={() => restaurer.mutate(s.id)} disabled={restaurer.isPending}>{r ? "Réessayer" : "Revenir à cette copie"}</Bouton> : null}
                  </div>
                  {a && (
                    <p className="mt-2 text-corps text-hermes-text">
                      {pluriel(a.tasks_overwritten.length, "tâche serait remplacée", "tâches seraient remplacées")}, {pluriel(a.tasks_created.length, "recréée")}, {pluriel(a.tasks_absent_from_snapshot.length, "plus récente gardée", "plus récentes gardées")}, et {pluriel(a.runs_restored, "exécution rétablie", "exécutions rétablies")}.
                    </p>
                  )}
                  {r && (
                    <p role="status" className={`mt-2 text-corps ${r.restored ? "text-[var(--ok)]" : "text-[var(--hot)]"}`}>
                      {r.restored ? `C'est fait : ${pluriel(r.tasks_restored, "tâche")} et ${pluriel(r.runs_restored, "exécution")} rétablies.`
                        : r.verdict === "require_human_validation" ? `${r.reason} Accorde la demande dans la Garde, puis réessaie. L'accord ne vaut que pour cette copie.`
                        : `Refusé : ${r.reason}`}
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        )}
    </div>
  );
}
