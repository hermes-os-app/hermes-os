"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import "@/app/garde.css";
import { Tiroir } from "@/features/garde/garde-ui";
import { applicationsClient } from "@/services/api/applications";
import { MiniApplication } from "./mini-application";

/** Les mini-pages que le chat a faites, à rouvrir sans retrouver la conversation (2026-12-27). */
export function GaleriePages({ onFermer, onTexte }: { onFermer: () => void; onTexte: (t: string) => void }) {
  const cache = useQueryClient();
  const [ouverte, setOuverte] = useState<{ id: string; titre: string } | null>(null);
  const { data, error } = useQuery({ queryKey: ["mini-pages"], queryFn: applicationsClient.minis, retry: false });
  const retirer = useMutation({ mutationFn: applicationsClient.retirerMini, onSuccess: () => cache.invalidateQueries({ queryKey: ["mini-pages"] }) });
  return (
    <Tiroir titre={ouverte ? ouverte.titre : "Tes mini-pages"} onFermer={onFermer} testid="galerie-pages">
      {ouverte ? (
        <>
          <button type="button" onClick={() => setOuverte(null)} className="mb-2 min-h-10 text-corps text-hermes-text underline underline-offset-4">Toutes les pages</button>
          <MiniApplication id={ouverte.id} titre={ouverte.titre} onTexte={(t) => { onTexte(t); onFermer(); }} />
        </>
      ) : (
        <>
          {(error || retirer.error) && <p role="alert" className="text-corps text-hermes-red">La galerie n&apos;a pas répondu. Réessaie dans un instant.</p>}
          {data && !data.pages.length && <p className="text-corps text-hermes-muted">Aucune page encore. Demande au chat « fais-moi une petite page pour… » : un minuteur, un calcul, une liste à cocher.</p>}
          <ul>
            {data?.pages.map((p) => (
              <li key={p.id} className="flex items-center gap-3 border-t border-[var(--line)] py-1.5 first:border-t-0">
                <button type="button" onClick={() => setOuverte(p)} className="min-h-11 min-w-0 flex-1 text-left">
                  <span className="block break-words text-corps text-hermes-text-bright" translate="no">{p.titre}</span>
                  <span className="block text-petit text-hermes-muted">{new Date(p.quand * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}</span>
                </button>
                <button type="button" aria-label={`Retirer ${p.titre} de la galerie`} disabled={retirer.isPending} onClick={() => retirer.mutate(p.id)}
                  className="min-h-11 text-petit text-hermes-muted underline underline-offset-4 hover:text-hermes-text">Retirer</button>
              </li>
            ))}
          </ul>
          {!!data?.pages.length && <p className="mt-2 text-petit text-hermes-muted">Une page retirée reste visible dans la conversation qui l&apos;a faite.</p>}
        </>
      )}
    </Tiroir>
  );
}
