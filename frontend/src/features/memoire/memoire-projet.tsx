"use client";

import { useEffect, useState } from "react";
import { useMemoireProjet, useProjects } from "@/hooks/use-api";
import { Etiquette } from "@/components/braise";
import { ActionsMemoire } from "./actions-memoire";

const NATURES: Record<string, string> = {
  architecture: "Architecture", roadmap: "Roadmap", decision: "Décisions", documentation: "Documentation",
};

/** La mémoire du workspace lié à l'Assistant (2026-09-27) : ce que l'agent
 *  lit avant d'y travailler, par nature (§12). `/memory/project/{id}`
 *  n'avait pas d'interface. Rend la phrase de pied d'écran et, repliée
 *  dessous, la mémoire elle-même. */
export function MemoireProjet() {
  const [lie, setLie] = useState<string | null>(null);
  const [ouvert, setOuvert] = useState(false);
  useEffect(() => setLie(window.localStorage?.getItem("hermes.assistant.project") ?? null), []);
  const { data: projets } = useProjects();
  const projet = projets?.find((p) => p.id === lie);
  const memoire = useMemoireProjet(lie);
  const groupes = Object.entries(memoire.data?.by_type ?? {});
  const total = memoire.data?.total ?? 0;

  return (
    <div className="min-w-0">
      <p className="text-petit text-hermes-dim">
        Mémoire du projet :{" "}
        <b className="font-medium text-hermes-text-bright">{lie ? (projet?.name ?? lie) : "aucun dossier lié"}</b>
        {" · "}ce que l&apos;agent relit avant de travailler
        {lie && !memoire.isLoading && !memoire.isError && (
          <>
            {" · "}
            <button type="button" className="underline decoration-dotted hover:text-[var(--ember)]"
              aria-expanded={ouvert} onClick={() => setOuvert((v) => !v)}>
              {total === 0 ? "rien de mémorisé" : `${total} entrée(s), ${ouvert ? "replier" : "voir"}`}
            </button>
          </>
        )}
        {lie && memoire.isError && <span className="text-[var(--alarm)]"> · illisible ({String(memoire.error?.message ?? memoire.error)})</span>}
      </p>
      {lie && ouvert && (
        total === 0 ? (
          <p className="mt-2 text-petit text-hermes-muted">
            Rien n&apos;est encore mémorisé pour ce projet : architecture, roadmap, décisions et documentation s&apos;y
            accumulent au fil des missions.
          </p>
        ) : (
          <div className="mt-3 grid max-h-[260px] grid-cols-1 gap-x-8 gap-y-4 overflow-y-auto xl:grid-cols-2">
            {groupes.map(([nature, entrees]) => (
              <div key={nature}>
                <Etiquette>{NATURES[nature] ?? nature} · {entrees.length}</Etiquette>
                {entrees.slice(0, 6).map((e) => (
                  <div key={e.id} className="mt-1.5 flex items-start justify-between gap-3 border-t border-[var(--line)] pt-1.5">
                    <p translate="no" className={`text-petit ${e.etat && e.etat !== "actif" ? "text-hermes-dim line-through" : "text-hermes-muted"}`}>
                      {e.content.slice(0, 180)}
                    </p>
                    <ActionsMemoire entree={e} />
                  </div>
                ))}
              </div>
            ))}
          </div>
        )
      )}
    </div>
  );
}
