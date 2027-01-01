"use client";

import type { ReactNode } from "react";
import { studioClient, type EntreeBibliothequeDTO, type FicheRendueDTO, type TableauDTO } from "@/services/api/studio";
import type { EtatDuPlan } from "./film-logique";
import type { Etat } from "./tableau";

const mot = (p: EtatDuPlan) => (p.cours ? { t: `${Math.round((p.cours.etat.part ?? 0) * 100)} %`, c: "vif" } : p.echec ? { t: "échec", c: "mal" } : p.plan.ecarte ? { t: "de côté", c: "" }
  : p.video ? { t: "prêt", c: "" } : p.apercu ? { t: "sans vidéo", c: "" } : { t: "à faire", c: "" });
const image = (f: string) => (f ? <img src={studioClient.vignetteUrl(f)} alt="" loading="lazy" decoding="async" /> : <i aria-hidden />);

/** Tout ce que contient le film, en une colonne : ses plans, ses planches, ses rushes. Un clic l'ouvre au centre, ses réglages à droite. */
export function Liste({ plans, bibliotheque, ouvert, etatDe, onPlan, onFiche, onTout, onRushes, onAjouter, gardes }: {
  plans: EtatDuPlan[]; bibliotheque: TableauDTO["bibliotheque"]; /** `plan:<id>`, `fiche:<id>`, `biblio` ou `rushes`. */ ouvert: string; etatDe: (b: FicheRendueDTO) => Etat;
  onPlan: (id: string) => void; onFiche: (id: string) => void; onTout: () => void; onRushes: () => void; onAjouter: (genre: "plan" | EntreeBibliothequeDTO["genre"]) => void; gardes: number;
}) {
  const groupe = (titre: string, n: number, ajouter: string, plus: () => void, lignes: ReactNode, voir?: () => void) => (
    <section aria-label={titre}>
      <h3>{voir ? <button type="button" title="Les voir en grand" onClick={voir}>{titre}</button> : titre}<small>{n || ""}</small><button type="button" className="plus" aria-label={ajouter} title={ajouter} onClick={plus}>+</button></h3>
      {lignes}
    </section>
  );
  const planches = (genre: EntreeBibliothequeDTO["genre"], titre: string, ajouter: string) => {
    const miens = bibliotheque.filter((e) => e.genre === genre);
    return groupe(titre, miens.length, ajouter, () => onAjouter(genre), miens.map((e) => { const x = etatDe(e); return (
      <button key={e.id} type="button" className="ligne" aria-current={ouvert === `fiche:${e.id}` || undefined} onClick={() => onFiche(e.id)}>{image(e.choisi)}<span translate="no">{e.nom || "Sans nom"}</span>{!e.choisi && <small>{x.libelle.toLowerCase()}</small>}</button>); }), onTout);
  };
  return (
    <nav className="st-liste" aria-label="Contenu du film">
      {groupe("Plans", plans.length, "Ajouter un plan", () => onAjouter("plan"), plans.map((p) => { const m = mot(p); return (
        <button key={p.plan.id} type="button" className="ligne" aria-current={ouvert === `plan:${p.plan.id}` || undefined} onClick={() => onPlan(p.plan.id)}>{image(p.apercu)}<span translate="no">{p.plan.nom === `Plan ${p.numero}` ? p.plan.nom : `${p.numero}. ${p.plan.nom}`}</span><small className={m.c}>{m.t}</small></button>); }))}
      {planches("personnage", "Personnages", "Ajouter un personnage")}
      {planches("decor", "Décors", "Ajouter un décor")}
      {planches("accessoire", "Accessoires", "Ajouter un accessoire")}
      <section aria-label="Tous les fichiers"><h3>Rushes{gardes ? <small>{gardes} gardé{gardes > 1 ? "s" : ""}</small> : null}</h3>
        <button type="button" className="ligne" aria-current={ouvert === "rushes" || undefined} onClick={onRushes}><span>Tous les rushes du film</span></button></section>
    </nav>
  );
}
