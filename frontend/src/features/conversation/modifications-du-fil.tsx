"use client";

import { useEffect } from "react";
import { Undo2 } from "lucide-react";
import { useGesteAutorisation, useModifications } from "@/hooks/use-autorisations";
import { securityClient } from "@/services/api/securite";

/** Ce que l'assistant vient de changer dans cette conversation, chaque fichier avec son « Annuler » (2026-12-24).
 *  Muet tant qu'il n'a rien changé. */
export function ModificationsDuFil({ sessionId, streaming }: { sessionId: string; streaming: boolean }) {
  const { data, refetch } = useModifications(sessionId, true);
  const annuler = useGesteAutorisation(securityClient.annulerModification);
  useEffect(() => { if (!streaming && sessionId) void refetch(); }, [streaming, sessionId, refetch]);

  // La plus ancienne copie de chaque fichier rend l'état d'avant la conversation ; la plus récente, le dernier geste.
  const vues = new Set<string>();
  const dernieres = (data?.modifications ?? []).filter((c) => !c.annulee && !vues.has(c.chemin) && vues.add(c.chemin)).slice(0, 8);
  if (!dernieres.length) return null;

  return (
    <section aria-label="Modifications à annuler" className="flex flex-col gap-1.5">
      <h3 className="flex items-center gap-2 text-petit font-semibold text-hermes-muted"><Undo2 size={14} aria-hidden /> Dernières modifications</h3>
      <ul className="flex flex-col">
        {dernieres.map((c) => (
          <li key={c.id} className="flex min-h-[36px] items-center gap-2">
            <span className="min-w-0 flex-1 truncate font-mono text-petit" title={c.chemin}>{c.chemin.split(/[\\/]/).pop()}</span>
            <button type="button" disabled={annuler.isPending || streaming} onClick={() => annuler.mutate(c.id)}
              title={c.existait ? "Remettre le fichier comme il était avant ce changement" : "Retirer ce fichier, qui n'existait pas"}
              className="rounded-md px-2 py-1 text-petit text-hermes-amber hover:bg-hermes-amber/10 disabled:opacity-50">Annuler</button>
          </li>
        ))}
      </ul>
      {annuler.isError && <p role="alert" className="text-petit text-hermes-red">{(annuler.error as Error).message}</p>}
    </section>
  );
}
