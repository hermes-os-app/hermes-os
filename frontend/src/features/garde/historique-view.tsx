"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { confianceClient, type LigneHistorique } from "@/services/api/confiance";
import { Chargement, Erreur, Puce, messageErreur, quand } from "./garde-ui";

/** Tout ce que Hermes a changé, au même endroit, avec « Annuler » quand c'est possible (`backend/historique.py`). */

const CLE = ["historique"];
const SOURCES: Record<LigneHistorique["source"], string> = { chat: "Actions", carnet: "Agenda, courses, notes", fichier: "Fichiers" };

export function Historique() {
  const qc = useQueryClient();
  const { data, isPending, error } = useQuery({ queryKey: CLE, queryFn: confianceClient.historique, refetchInterval: 30_000 });
  const annuler = useMutation({ mutationFn: confianceClient.annuler, onSuccess: (d) => { qc.setQueryData(CLE, d); void qc.invalidateQueries({ queryKey: ["autorisations"] }); } });
  const [source, setSource] = useState<LigneHistorique["source"] | "">("");
  const [tout, setTout] = useState(false);
  if (isPending) return <Chargement quoi="Lecture de l'historique" />;
  if (!data) return <Erreur quoi="Historique illisible" erreur={error} />;
  const lignes = data.lignes.filter((l) => !source || l.source === source);
  return (
    <div>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Ce qui est montré">
        <Bouton petit variante={source ? "f" : undefined} aria-pressed={!source} onClick={() => setSource("")}>Tout</Bouton>
        {(Object.keys(SOURCES) as LigneHistorique["source"][]).map((s) => (
          <Bouton key={s} petit variante={source === s ? undefined : "f"} aria-pressed={source === s} onClick={() => setSource(s)}>{SOURCES[s]}</Bouton>
        ))}
      </div>
      {annuler.error ? <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(annuler.error)}</p> : null}
      {lignes.length === 0 ? <p className="mt-3 text-corps text-hermes-muted">Rien n&apos;a encore été changé.</p> : (
        <ul className="mt-2">
          {lignes.slice(0, tout ? undefined : 10).map((l) => (
            <li key={l.id} className="flex min-h-[48px] flex-wrap items-center gap-x-3 gap-y-1 border-t border-[var(--line)] py-2">
              <span className="min-w-0 flex-1 basis-[220px] break-words text-corps text-hermes-text-bright">{l.quoi}</span>
              <span className="text-petit text-hermes-muted">{quand(l.le)}</span>
              {l.annulee ? <Puce>annulé</Puce> : l.annulable
                ? <Bouton petit variante="f" disabled={annuler.isPending} aria-label={`Annuler : ${l.quoi}`} onClick={() => annuler.mutate(l.id)}>Annuler</Bouton>
                : <span className="text-petit text-hermes-muted" title={l.raison}>sans retour</span>}
            </li>
          ))}
        </ul>
      )}
      {lignes.length > 10 && <div className="mt-2"><Bouton petit variante="f" onClick={() => setTout((x) => !x)}>{tout ? "Réduire" : `Voir les ${lignes.length}`}</Bouton></div>}
    </div>
  );
}
