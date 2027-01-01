"use client";

import { useEffect, useState, type CSSProperties } from "react";
import { quotidienClient as client, type Moment, type QuotidienDTO } from "@/services/client";
import { Bouton } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { Cuisiner } from "./cuisine";
import type { Faire } from "./gestes";
import { Braises, NueeJour } from "./nuees";
import { Maison } from "./relies";
import type { useCourrier } from "./papiers-messages";
import { court, euros, heureDe, heures, jourLocal, MOMENTS } from "./semaine-logique";
import st from "./onglets.module.css";

const place = (h: number, d: number) => { const a = (h / 24) * Math.PI * 2; return { "--x": Math.sin(a), "--y": -Math.cos(a), "--d": d } as CSSProperties; };

/** Aujourd'hui : la journée en anneau, ce qui attend un geste, et le dîner. */
export function Aujourdhui({ d, c, faire, ouvrir }: {
  d: QuotidienDTO; c: ReturnType<typeof useCourrier>; faire: Faire; ouvrir: (onglet: "repas" | "agenda" | "papiers" | "reglages", vers?: { moment?: Moment; pile?: "reponses" | "factures" }) => void;
}) {
  const [maintenant, setMaintenant] = useState(() => new Date());
  const [cuisine, setCuisine] = useState(false);
  useEffect(() => { const id = setInterval(() => setMaintenant(new Date()), 20_000); return () => clearInterval(id); }, []);
  const auj = jourLocal(maintenant), j = d.jours.find((x) => x.date === auj) ?? d.jours[0];
  const h = heures(maintenant), soir = j.moments.diner;
  const rdv = j.evenements.filter((e) => !e.entier).map((e) => ({ ...e, h: heures(new Date(e.debut * 1000)) }));
  // Deux rendez-vous proches ne s'écrivent pas l'un sur l'autre : le second garde son anneau, et sa ligne dans la liste.
  const ecrits = rdv.filter((e, i) => rdv.slice(0, i).every((x) => Math.abs(x.h - e.h) > 1.4)).slice(0, 5);
  const demain = Date.now() / 1000 + 86_400, rappels = (d.rappels ?? []).filter((r) => r.echeance < demain);
  const factures = c.factures.filter((p) => new Date(`${p.echeance}T12:00`).getTime() / 1000 < demain + 6 * 86_400);
  const manque = soir ? d.courses.rayons.flatMap((r) => r.articles).filter((a) => !a.fait && a.pour.some((p) => p.id === soir.id)) : [];
  const rien = !rappels.length && !factures.length && !c.reponses.length;
  return (
    <div className={st.jour}>
      <section className={`${st.cadre} ${st.cadran}`} aria-label="La journée">
        <NueeJour heure={h} repas={MOMENTS.filter((m) => j.moments[m.id]).map((m) => m.heure)} rdv={rdv.map((e) => e.h)} />
        <div className={st.centre}><b>{maintenant.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}</b>{maintenant.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })}</div>
        {MOMENTS.map((m) => { const r = j.moments[m.id]; return (
          <button key={m.id} className={st.etiquette} style={place(m.heure, 1.36)} onClick={() => ouvrir("repas", { moment: m.id })}><b>{m.nom}</b><span className={r ? undefined : st.note} translate={r && !r.dehors ? "no" : undefined}>{r?.plat ?? "à choisir"}</span></button>); })}
        {ecrits.map((e) => <button key={e.id} data-rdv="true" className={st.etiquette} style={place(e.h, 0.62)} onClick={() => ouvrir("agenda")}><b>{heureDe(e.debut)}</b><span translate="no">{e.titre}</span></button>)}
      </section>
      <div className={st.col}>
        <section className={st.section} aria-label="Rendez-vous"><h2>Rendez-vous</h2>
          {j.anniversaires.map((n) => <div key={n} className={st.ligne}><div><p>Anniversaire de <span translate="no">{n}</span></p><small>aujourd&apos;hui</small></div></div>)}
          {j.evenements.map((e) => <div key={e.id} className={st.ligne}><div><p translate="no">{e.titre}</p><small>{e.entier ? "toute la journée" : heureDe(e.debut)}{e.agenda ? `, agenda ${e.agenda}` : ""}</small></div></div>)}
          {j.evenements.length || j.anniversaires.length ? null : <p className={`${st.note} pt-3`}>Aucun aujourd&apos;hui.</p>}
        </section>
        <section className={st.section} aria-label="À faire aujourd'hui"><h2>À faire aujourd&apos;hui</h2>
          {factures.slice(0, 3).map((p) => <div key={p.id} className={st.ligne} data-ton={p.echeance < auj ? "mal" : undefined}><div><p translate="no">{p.nom}</p><small>{p.montant === null ? "" : `${euros(p.montant)}, `}{p.echeance < auj ? "en retard depuis le" : "avant le"} {court(p.echeance)}</small></div><button className={st.lien} onClick={() => ouvrir("papiers", { pile: "factures" })}>Voir</button></div>)}
          {c.reponses.length ? <div className={st.ligne}><div><p>{pluriel(c.reponses.length, "mail attend", "mails attendent")} ta réponse</p><small translate="no">{c.reponses.slice(0, 3).map((m) => m.de).join(", ")}</small></div><button className={st.lien} onClick={() => ouvrir("papiers", { pile: "reponses" })}>Répondre</button></div> : null}
          {rappels.map((r) => <div key={r.id} className={st.ligne}><div><p translate="no">{r.texte}</p><small>Rappel à {heureDe(r.echeance)}</small></div><button className={st.lien} aria-label={`Fait : ${r.texte}`} onClick={() => void faire(() => client.retirer(r.id))}>Fait</button></div>)}
          {[["Mails", c.mails.erreur || c.mails.d?.erreur], ["Papiers", c.papiers.erreur]].filter(([, e]) => e).map(([nom, e]) => <p key={nom} role="alert" className="pt-3 text-[var(--alarm)]">{nom} : {e}</p>)}
          {rien ? <p className={`${st.note} pt-3`}>Rien n&apos;attend.</p> : null}
        </section>
        <section className={st.section} aria-label="Ce soir"><h2>Ce soir</h2>
          <div className={st.ligne}>
            {soir && !soir.dehors ? <Braises texte={soir.plat} /> : null}
            <div><p translate={soir && !soir.dehors ? "no" : undefined}>{soir?.plat ?? "Rien de choisi"}</p>
              <small>{!soir ? "Choisis un plat ou demande une idée" : soir.dehors ? "Rien à préparer" : [soir.minutes ? `${soir.minutes} min` : "", manque.length ? `il manque ${manque.slice(0, 3).map((a) => a.texte.toLowerCase()).join(", ")}${manque.length > 3 ? "…" : ""}` : ""].filter(Boolean).join(", ")}</small></div>
            {soir && !soir.dehors ? <Bouton onClick={() => setCuisine(true)}>Cuisiner</Bouton> : <Bouton onClick={() => ouvrir("repas", { moment: "diner" })}>Choisir</Bouton>}
          </div>
        </section>
        <section className={st.section} aria-label="La maison"><h2>La maison</h2><MaisonDuJour regler={() => ouvrir("reglages")} /></section>
      </div>
      {cuisine && soir ? <Cuisiner d={d} r={soir} jour={j.date} moment="diner" faire={faire} fermer={() => setCuisine(false)} /> : null}
    </div>
  );
}

function MaisonDuJour({ regler }: { regler: () => void }) {
  return <Maison court={<div className={st.ligne}><div><p>Pas encore reliée</p><small>Lumières, volets, chauffage</small></div><button className={st.lien} onClick={regler}>Relier</button></div>} />;
}
