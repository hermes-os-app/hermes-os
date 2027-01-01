"use client";

import type { ReactNode } from "react";
import { Repli } from "@/features/atelier/pieces";
import { quotidienClient as client, type ReglagesFoyerDTO } from "@/services/client";
import type { Faire } from "./gestes";
import { Agendas, Boite, Maison } from "./relies";
import { Dossiers } from "./reunions";
import q from "./quotidien.module.css";
import st from "./onglets.module.css";

type Cle = Exclude<keyof ReglagesFoyerDTO, "prix_en_ligne">;
const CHAMPS: { cle: Cle; nom: string; nombre?: boolean; exemple?: string }[] = [
  { cle: "personnes", nom: "Personnes à table", nombre: true },
  { cle: "budget_min", nom: "Budget minimum par semaine (€)", nombre: true },
  { cle: "budget_max", nom: "Plafond par semaine (€)", nombre: true },
  { cle: "minutes_semaine", nom: "Temps de cuisine en semaine (min)", nombre: true },
  { cle: "minutes_weekend", nom: "Temps de cuisine le week-end (min)", nombre: true },
  { cle: "magasin", nom: "Ton magasin", exemple: "Intermarché" },
  { cle: "gouts", nom: "Ce que vous aimez" },
  { cle: "a_eviter", nom: "À éviter (allergies, refus)" },
  { cle: "habitude_matin", nom: "Le petit-déjeuner habituel", exemple: "tartines et fruit" },
  { cle: "habitude_gouter", nom: "Le goûter habituel", exemple: "yaourt" },
];

export function Reglages({ r, faire }: { r: ReglagesFoyerDTO; faire: Faire }) {
  const replis: [string, string, ReactNode][] = [
    ["Boîte mail", "tri et réponses, sur ce PC", <Boite key="b" />], ["Agendas", "Google, iCloud, Nextcloud", <Agendas key="a" />],
    ["Maison connectée", "lumières, volets, chauffage", <Maison key="m" />], ["Dossiers surveillés", "ce qui y arrive est lu", <Dossiers key="d" />],
  ];
  return (
    <div className={st.col}>
      <section className={st.section} aria-label="Réglages du foyer"><h2>Le foyer et la cuisine</h2>
        <div className={q.reglages}>
          {CHAMPS.map(({ cle, nom, nombre, exemple }) => (
            <label key={cle}>{nom}
              <input key={`${cle}-${r[cle]}`} className="b-champ" type={nombre ? "number" : "text"} min={nombre ? 1 : undefined} defaultValue={r[cle]} placeholder={exemple}
                onBlur={(e) => { const v = nombre ? Number(e.target.value) : e.target.value.trim(); if (v !== r[cle]) void faire(() => client.regler({ [cle]: v })); }} />
            </label>
          ))}
        </div>
        <label className={`${q.article} mt-4`}><input type="checkbox" checked={r.prix_en_ligne} onChange={(e) => void faire(() => client.regler({ prix_en_ligne: e.target.checked }))} />
          <span>Chercher les prix et les photos sur internet (Open Prices, FranceAgriMer). Seuls des noms d&apos;aliments partent.</span></label>
      </section>
      <section aria-label="Ce qui est relié"><h2>Ce qui est relié</h2>{replis.map(([titre, note, contenu]) => <Repli key={titre} titre={titre} note={note}>{contenu}</Repli>)}</section>
    </div>
  );
}
