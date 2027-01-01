"use client";

import { useState } from "react";
import { FolderLock, FolderOpen } from "lucide-react";
import { Bouton } from "@/components/braise";
import { useOuvrirDossier } from "@/hooks/use-dossiers-lecture";

export interface DossierDemande { chemin: string; nom: string; refus?: string; ecriture?: boolean }

/** Un dossier cité que l'assistant ne voit pas (2026-12-23). Sans cette carte, il répondait que le projet n'existait pas
 *  sur la machine. L'ouvrir ne donne que la lecture, sauf quand l'assistant vient d'essayer d'y écrire (2026-12-24) ; la
 *  question repart d'elle-même : rien à retaper. */
export function CarteAccesDossier({ dossiers, onOuvert }: { dossiers: DossierDemande[]; onOuvert: () => void }) {
  const ouvrir = useOuvrirDossier();
  const [fait, setFait] = useState(false);
  const possibles = dossiers.filter((d) => !d.refus);
  const ecriture = possibles.some((d) => d.ecriture);
  const refuses = dossiers.filter((d) => d.refus);

  const autoriser = async () => {
    for (const d of possibles) await ouvrir.mutateAsync(d);
    setFait(true);
    onOuvert();
  };

  return (
    <div role="group" aria-label="Accès à un dossier" className="mb-2 rounded-lg border border-hermes-amber/45 bg-hermes-amber/[0.07] px-3 py-3">
      {possibles.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <FolderOpen size={18} aria-hidden className="shrink-0 text-hermes-amber" />
          <div className="min-w-0 flex-1">
            <p className="text-corps text-hermes-text-bright">
              {fait ? `Dossier ouvert en ${ecriture ? "écriture" : "lecture"}. La question est repartie.`
                : ecriture ? "L'assistant veut écrire dans ce dossier." : "L'assistant n'a pas accès à ce dossier."}
            </p>
            {possibles.map((d) => <p key={d.chemin} className="truncate font-mono text-petit text-hermes-muted" title={d.chemin}>{d.chemin}</p>)}
            {!fait && <p className="text-petit text-hermes-dim">{ecriture
              ? "Il pourra modifier ses fichiers ; chaque état précédent est gardé et s'annule. À refermer dans la Garde, Sécurité."
              : "Il pourra lire ses fichiers, jamais les modifier. À retirer quand tu veux dans Réglages."}</p>}
            {ouvrir.isError && <p role="alert" className="text-petit text-hermes-red">{(ouvrir.error as Error).message}</p>}
          </div>
          {!fait && (
            <Bouton variante="p" disabled={ouvrir.isPending} onClick={() => void autoriser().catch(() => {})}>
              {ouvrir.isPending ? "Ouverture…" : "Autoriser et reposer la question"}
            </Bouton>
          )}
        </div>
      )}
      {refuses.map((d) => (
        <p key={d.chemin} className="mt-1 flex items-start gap-2 text-petit text-hermes-muted">
          <FolderLock size={14} aria-hidden className="mt-0.5 shrink-0" />
          <span><span className="font-mono">{d.chemin}</span> : {d.refus}</span>
        </p>
      ))}
    </div>
  );
}
