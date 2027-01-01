"use client";

import { useMemo, useState } from "react";
import { Bouton } from "@/components/braise";

/** Les étapes numérotées du plus long bloc : un plan cite souvent une courte liste de risques après la sienne. */
export function etapesDuPlan(texte: string): string[] {
  const listes: string[][] = [];
  let attendu = 1;
  for (const ligne of texte.split("\n")) {
    const m = /^(?:#{1,4}\s*)?(?:\*\*)?(?:[ÉE]tape\s+)?(\d{1,2})\s*[.):–-]\s*(.+)$/.exec(ligne);
    if (!m) continue;
    const n = Number(m[1]);
    if (n === 1) { listes.push([]); attendu = 1; }
    if (!listes.length || n !== attendu) continue;
    listes[listes.length - 1].push(m[2].replace(/\*\*|`/g, "").trim());
    attendu += 1;
  }
  return listes.reduce((a, b) => (b.length > a.length ? b : a), []);
}

export interface Remarque { note: string; sans: boolean }

/** Ce qui part à l'agent : seulement ce que l'opérateur a changé, chaque étape citée par son début pour qu'aucun numéro ne se perde. */
export function consigneDuPlan(etapes: string[], remarques: Record<number, Remarque>, lancer: boolean): string {
  const lignes = etapes.flatMap((e, i) => {
    const r = remarques[i];
    if (!r || (!r.sans && !r.note.trim())) return [];
    const debut = `- Étape ${i + 1} (« ${e.length > 60 ? `${e.slice(0, 60)}…` : e} ») : `;
    return [debut + [r.sans ? "ne la fais pas" : "", r.note.trim()].filter(Boolean).join(". ")];
  });
  const fin = lignes.length ? `\n${lignes.join("\n")}` : "";
  if (!lancer) return `Revois ton plan avec mes remarques, sans rien exécuter :${fin}`;
  return lignes.length ? `Exécute le plan que tu viens de proposer, avec ces changements :${fin}` : "Exécute le plan que tu viens de proposer.";
}

/** Le plan de l'agent, une étape par ligne : la retirer ou la commenter avant de lancer (2026-12-27).
 *  Un seul bouton « Exécuter » obligeait à réécrire en phrases ce qu'on voulait changer dans l'étape 3. */
export function PlanAAnnoter({ plan, onLancer, onRevoir }: { plan: string; onLancer: (t: string) => void; onRevoir: (t: string) => void }) {
  const etapes = useMemo(() => etapesDuPlan(plan), [plan]);
  const [remarques, setRemarques] = useState<Record<number, Remarque>>({});
  const [ouverte, setOuverte] = useState<number | null>(null);
  const changer = (i: number, r: Partial<Remarque>) => setRemarques((l) => ({ ...l, [i]: { ...(l[i] ?? { note: "", sans: false }), ...r } }));
  const touche = Object.values(remarques).some((r) => r.sans || r.note.trim());
  const reste = etapes.length - Object.values(remarques).filter((r) => r.sans).length;
  return (
    <section aria-label="Plan proposé" className="mb-2 rounded-lg border border-hermes-border px-3 py-2.5">
      {etapes.length > 1 && (
        <>
          <p className="text-petit text-hermes-muted">Retire ou commente une étape avant de lancer.</p>
          <ol className="my-1 max-h-[38vh] overflow-y-auto">
            {etapes.map((e, i) => {
              const r = remarques[i];
              return (
                <li key={i} className="border-t border-hermes-border/60 py-1.5 first:border-t-0">
                  <div className="flex items-start gap-2">
                    <span className={`min-w-0 flex-1 pt-2 text-corps ${r?.sans ? "text-hermes-dim line-through" : "text-hermes-text"}`}><span className="num">{i + 1}.</span> {e}</span>
                    <button type="button" aria-expanded={ouverte === i} aria-label={`Commenter l'étape ${i + 1}`} onClick={() => setOuverte(ouverte === i ? null : i)}
                      className="min-h-10 shrink-0 px-1.5 text-petit text-hermes-muted underline underline-offset-4 hover:text-hermes-text-bright">Commenter</button>
                    <button type="button" aria-pressed={!!r?.sans} aria-label={`${r?.sans ? "Remettre" : "Retirer"} l'étape ${i + 1}`} onClick={() => changer(i, { sans: !r?.sans })}
                      className="min-h-10 shrink-0 px-1.5 text-petit text-hermes-muted underline underline-offset-4 hover:text-hermes-text-bright">{r?.sans ? "Remettre" : "Retirer"}</button>
                  </div>
                  {ouverte === i
                    ? <textarea autoFocus aria-label={`Remarque sur l'étape ${i + 1}`} rows={2} maxLength={600} value={r?.note ?? ""} onChange={(ev) => changer(i, { note: ev.target.value })} className="b-champ mt-1 w-full" />
                    : r?.note.trim() ? <p className="border-l-2 border-hermes-gold/50 pl-2 text-petit text-hermes-text-bright">{r.note}</p> : null}
                </li>
              );
            })}
          </ol>
        </>
      )}
      <div className="flex flex-wrap gap-2">
        <Bouton petit variante="p" disabled={etapes.length > 1 && reste === 0} onClick={() => onLancer(consigneDuPlan(etapes, remarques, true))}>Exécuter le plan</Bouton>
        {touche && <Bouton petit variante="f" onClick={() => onRevoir(consigneDuPlan(etapes, remarques, false))}>Revoir le plan d&apos;abord</Bouton>}
      </div>
    </section>
  );
}
