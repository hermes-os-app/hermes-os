"use client";

import { useQuery } from "@tanstack/react-query";
import { MotDePreuve } from "@/components/braise/preuve";
import { useCockpitStore } from "@/hooks/use-store";
import { pluriel } from "@/lib/noms";
import { ilYA } from "@/lib/temps";
import { activitesClient, type ActiviteDTO } from "@/services/client";
import { depuis } from "./a-toi";
import s from "@/components/braise/scene.module.css";

/** Ce que Hermes OS fait et vient de finir, d'où que ce soit (2026-12-31). Il fallait ouvrir quatre écrans pour le savoir.
 *  Une ligne finie dit toujours ce qui a été contrôlé : aucune réussite ne s'affiche sans son mot de preuve. */
const SOURCES: Record<ActiviteDTO["source"], string> = {
  atelier: "Atelier", mission: "Mission", dialogue: "Dialogue", studio: "Studio", automatisme: "Automatisme",
};

function Ligne({ a }: { a: ActiviteDTO }) {
  const ouvrir = useCockpitStore((x) => x.setActiveView);
  return (
    <li className={s.li} data-ton={a.preuve === "contredit" ? "mal" : undefined} data-activite={a.source}>
      <div className="min-w-0">
        <p title={a.titre} translate="no">{a.titre}</p>
        <small>
          {SOURCES[a.source]}{" · "}
          {a.etat === "en_cours" ? depuis(a.debut) || "en cours" : a.preuve ? <MotDePreuve preuve={a.preuve} /> : "Arrêté"}
          {a.etat !== "en_cours" && a.detail ? ` : ${a.detail}` : ""}
          {a.fin ? ` · ${ilYA(a.fin)}` : ""}
        </small>
      </div>
      <div className={s.rang}>
        {a.dossier ? <a className={s.lien} href={activitesClient.dossier(a)} download aria-label={`Télécharger les preuves : ${a.titre}`}>Preuves</a> : null}
        <button className={s.lien} aria-label={`Ouvrir : ${a.titre}`} onClick={() => ouvrir(a.vue || "dashboard", a.onglet || null)}>Ouvrir</button>
      </div>
    </li>
  );
}

export function Activites() {
  const { data, isError } = useQuery({ queryKey: ["activites"], queryFn: activitesClient.lire, refetchInterval: 30_000, retry: false });
  if (isError) return <p role="alert" className={`${s.note} ${s.mal} mt-2`}>Activités illisibles.</p>;
  if (!data) return null;
  const douteuses = data.finies.filter((a) => a.preuve === "contredit").length;
  return (
    <>
      {data.en_cours.length ? <ul aria-label="En cours">{data.en_cours.map((a) => <Ligne key={a.id} a={a} />)}</ul> : null}
      {data.finies.length ? (
        <details className={`${s.plus} mt-1`} open={douteuses > 0}>
          <summary>{pluriel(data.finies.length, "activité finie", "activités finies")} depuis hier</summary>
          <ul>{data.finies.map((a) => <Ligne key={a.id} a={a} />)}</ul>
        </details>
      ) : null}
      {data.illisibles.length ? <p role="alert" className={`${s.note} ${s.mal} mt-2`}>Non lu : {data.illisibles.join(", ")}.</p> : null}
    </>
  );
}
