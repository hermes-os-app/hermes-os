"use client";

import { useState } from "react";
import { useMemoryCycle } from "@/hooks/use-api";
import { memoryClient } from "@/services/client";
import { Bouton } from "@/components/braise";
import type { GroupeQuarantaine } from "@/services/api/memoire";

/* 45 souvenirs attendaient depuis dix semaines parce qu'ils se présentaient un par un (2026-12-23). Ceux qui ne
   décrivent qu'un instant de conversation s'écartent ici ensemble. Écarter périme, ne supprime rien : le geste
   s'annule. Promouvoir reste un geste par souvenir, jamais en lot. */

function Groupe({ g }: { g: GroupeQuarantaine }) {
  const [gardes, setGardes] = useState<Set<string>>(new Set());
  const [ecartes, setEcartes] = useState<string[]>([]);
  const [erreur, setErreur] = useState<string | null>(null);
  const cycle = useMemoryCycle();
  const vises = g.souvenirs.filter((s) => !gardes.has(s.id)).map((s) => s.id);

  const passer = (ids: string[], etat: "actif" | "obsolete") => {
    setErreur(null);
    const projets = new Map(g.souvenirs.map((s) => [s.id, s.project_id ?? null]));
    cycle.mutate(async () => {
      const faits: string[] = [];
      try {
        for (const id of ids) { await memoryClient.etat(id, etat, projets.get(id) ?? null); faits.push(id); }
      } finally {
        // Une coupure au milieu laisse une partie faite : l'annulation doit porter sur elle, pas sur tout le lot.
        setEcartes(etat === "obsolete" ? faits : ids.filter((i) => !faits.includes(i)));
      }
    }, { onError: (e) => setErreur(e instanceof Error ? e.message : "Changement refusé") });
  };
  const basculer = (id: string) => setGardes((v) => {
    const s = new Set(v);
    if (s.has(id)) s.delete(id); else s.add(id);
    return s;
  });

  return (
    <section aria-label={g.titre} className="border-t border-[var(--line)] py-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1">
          <h3 className="text-lu text-hermes-text-bright">{g.titre} <span className="num text-hermes-dim">· {g.souvenirs.length}</span></h3>
          <p className="text-petit text-hermes-muted">{g.raison}</p>
        </div>
        {ecartes.length > 0 ? (
          <Bouton disabled={cycle.isPending} onClick={() => passer(ecartes, "actif")}>Annuler ({ecartes.length} écarté{ecartes.length > 1 ? "s" : ""})</Bouton>
        ) : (
          <Bouton disabled={cycle.isPending || vises.length === 0} onClick={() => passer(vises, "obsolete")}>
            {cycle.isPending ? "En cours…" : `Écarter ${vises.length === g.souvenirs.length ? "les" : ""} ${vises.length}`.replace("  ", " ")}
          </Bouton>
        )}
      </div>
      {erreur && <p role="alert" className="mt-2 text-petit text-[var(--alarm)]">{erreur}</p>}
      <details className="mt-2">
        <summary className="surface-lien cursor-pointer text-petit">Voir la liste, décocher ceux à garder</summary>
        <ul className="mt-2 max-h-[320px] overflow-y-auto">
          {g.souvenirs.map((s) => (
            <li key={s.id}>
              <label className="flex min-h-9 max-[900px]:min-h-11 cursor-pointer items-start gap-3 py-1.5 text-corps text-hermes-text">
                <input type="checkbox" className="mt-1 h-4 w-4 shrink-0" checked={!gardes.has(s.id)} onChange={() => basculer(s.id)} />
                <span translate="no" className={gardes.has(s.id) ? "text-hermes-text-bright" : ""}>{s.content}</span>
              </label>
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}

export function TriGroupes({ groupes }: { groupes: GroupeQuarantaine[] }) {
  // Les groupes vus restent affichés après l'écart : sans cela, la liste relue les retirait avec leur bouton « Annuler ».
  const [vus, setVus] = useState<GroupeQuarantaine[]>([]);
  const proposes = groupes.filter((g) => g.ecarter);
  const nouveaux = proposes.filter((g) => !vus.some((v) => v.groupe === g.groupe));
  if (nouveaux.length > 0) setVus([...vus, ...nouveaux]);
  if (vus.length === 0) return null;
  return (
    <div className="mb-6">
      <p className="text-corps text-hermes-muted">À écarter d&apos;un geste. Rien n&apos;est supprimé.</p>
      {vus.map((g) => <Groupe key={g.groupe} g={g} />)}
    </div>
  );
}
