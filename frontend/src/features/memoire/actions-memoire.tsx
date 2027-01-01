"use client";

import { useState } from "react";
import { useMemoryCycle } from "@/hooks/use-api";
import { memoryClient } from "@/services/client";
import type { EpisodicMemoryRecord } from "@/types/hermes";

/** Lot F — les quatre gestes que la politique mémoire de l'opérateur
 *  demande sur une mémoire : la modifier en voyant l'ancienne et la
 *  nouvelle valeur (§11), la confirmer (§5), la rendre obsolète sans la
 *  perdre (§5, §8), l'oublier avec ses versions (§12). Mêmes boîtes de
 *  dialogue que la promotion, pour ne pas inventer un second idiome. */
export function ActionsMemoire({ entree }: { entree: EpisodicMemoryRecord }) {
  const cycle = useMemoryCycle();
  const [erreur, setErreur] = useState<string | null>(null);
  const agir = (action: () => Promise<unknown>) => {
    setErreur(null);
    cycle.mutate(action, { onError: (e) => setErreur(e instanceof Error ? e.message : "Action refusée") });
  };
  const projet = entree.project_id ?? null;
  const active = !entree.etat || entree.etat === "actif";

  const modifier = async () => {
    const texte = window.prompt("Nouvelle valeur de cette mémoire :", entree.content);
    if (texte === null || texte.trim() === entree.content.trim()) return;
    const apercu = await memoryClient.modifier(entree.id, texte, true, projet);
    const ok = window.confirm(
      `Ancienne valeur :\n${apercu.ancienne.content}\n\nNouvelle valeur :\n${apercu.nouvelle.content}` +
      "\n\nL'ancienne est conservée en historique. Confirmer ?");
    if (ok) agir(() => memoryClient.modifier(entree.id, texte, false, projet));
  };

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex flex-wrap justify-end gap-x-3 gap-y-1">
        {active && <Geste disabled={cycle.isPending} onClick={() => { void modifier().catch((e) => setErreur(String(e))); }}>Modifier</Geste>}
        {active && !entree.en_quarantaine && (
          <Geste disabled={cycle.isPending} onClick={() => {
            const par = window.prompt("Qui confirme que cette mémoire est toujours vraie ?", "");
            if (par && par.trim()) agir(() => memoryClient.verifier(entree.id, par.trim(), projet));
          }}>Confirmer</Geste>
        )}
        {entree.etat !== "historique" && (
          <Geste disabled={cycle.isPending} onClick={() => agir(() => memoryClient.etat(entree.id, active ? "obsolete" : "actif", projet))}>
            {active ? "Obsolète" : "Réactiver"}
          </Geste>
        )}
        <Geste danger disabled={cycle.isPending} onClick={() => {
          if (window.confirm("Oublier cette mémoire et toutes ses versions précédentes ? Une trace sans contenu reste dans l'audit."))
            agir(() => memoryClient.oublier(entree.id, projet));
        }}>Oublier</Geste>
      </div>
      {erreur && <span role="alert" className="b-mono text-mini text-[var(--alarm)]">{erreur}</span>}
    </div>
  );
}

export function Geste({ danger, children, ...rest }: React.ButtonHTMLAttributes<HTMLButtonElement> & { danger?: boolean }) {
  return (
    <button type="button" {...rest}
      className={`b-etiquette !text-mini hover:!text-[var(--ember)] disabled:opacity-50 ${danger ? "hover:!text-[var(--alarm)]" : ""}`}>
      {children}
    </button>
  );
}
