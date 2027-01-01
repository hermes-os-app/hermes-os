"use client";

import { useQuery } from "@tanstack/react-query";
import { useCockpitStore } from "@/hooks/use-store";
import { bilanClient, type BilanSemaineDTO } from "@/services/api/bilan";
import { pluriel } from "@/lib/noms";
import s from "@/components/braise/scene.module.css";

const jour = (x: number) => new Date(x * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" });

export const useBilan = (actif: boolean) =>
  useQuery({ queryKey: ["bilan", "semaine"], queryFn: bilanClient.semaine, staleTime: 600_000, retry: false, enabled: actif });

/** Le jour le plus chargé, s'il y en a un : la phrase dit ce que les essaims montrent. */
function jourCharge(b: BilanSemaineDTO): string {
  const comptes = (b.jours ?? []).map((j) => ({ j: j.jour, n: (j.conversations ?? 0) + (j.rendus ?? 0) + (j.travaux ?? 0) }));
  const max = comptes.reduce((p, c) => (c.n > p.n ? c : p), { j: "", n: 0 });
  if (!max.n || comptes.filter((c) => c.n === max.n).length > 1) return "";
  const nom = new Date(`${max.j}T12:00`).toLocaleDateString("fr-FR", { weekday: "long" });
  return `Jour le plus chargé : ${nom}.`;
}

/** Ta semaine (E10, 2026-12-23) : tout était mesuré, rien ne disait ce qui sert. Le panneau de la vue « Semaine ». */
export function BilanSemaine({ b, erreur }: { b: BilanSemaineDTO | undefined; erreur?: boolean }) {
  const aller = useCockpitStore((x) => x.setActiveView);
  if (!b) return <p role={erreur ? "alert" : "status"} className={s.note}>{erreur ? "La semaine ne se lit pas pour le moment." : "Lecture de la semaine…"}</p>;
  const charge = jourCharge(b);
  return (
    <>
      <div><p className={s.note}>Du {jour(b.du)} au {jour(b.au)}</p><h3>Ta semaine</h3></div>
      {b.faits.length ? <ul className="space-y-1">{b.faits.map((f) => <li key={f}>{f}</li>)}</ul> : <p>Rien de terminé cette semaine.</p>}
      {charge ? <p>{charge}</p> : null}
      {b.echecs.length ? <div><p className={s.note}>À reprendre</p><ul className="space-y-1">{b.echecs.map((f) => <li key={f}>{f}</li>)}</ul></div> : null}
      {b.ecrans_non_ouverts.length ? <p className={s.note}>Pas ouvert depuis deux semaines : {b.ecrans_non_ouverts.join(", ")}.</p> : null}
      {b.proposition ? (
        <div className={s.suite}><p>{b.proposition.texte}</p>
          <div className={`${s.rang} mt-2`}><button className="b-bouton p" onClick={() => aller(b.proposition!.vue)}>Y aller</button></div></div>
      ) : null}
      {b.illisibles.length ? <p className={s.note}>{pluriel(b.illisibles.length, "source illisible", "sources illisibles")} : {b.illisibles.join(", ")}.</p> : null}
    </>
  );
}
