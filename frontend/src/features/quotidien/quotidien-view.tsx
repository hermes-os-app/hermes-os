"use client";

import { useEffect, useRef, useState } from "react";
import scene from "@/components/braise/scene.module.css";
import { quotidienClient, type Moment } from "@/services/client";
import { pluriel } from "@/lib/noms";
import { useTelephone } from "@/hooks/use-telephone";
import { Agenda } from "./agenda";
import { Aujourdhui } from "./aujourdhui";
import { lisible, useGestes, useSemaine } from "./gestes";
import { PapiersEtMessages, useCourrier } from "./papiers-messages";
import { Reglages } from "./reglages";
import { RepasEtCourses } from "./repas";
import { jourLocal, phraseAgenda, phraseAujourdhui, phrasePapiers, phraseRepas, type Fragment } from "./semaine-logique";
import st from "./onglets.module.css";

/** Quotidien — la vie du foyer en quatre onglets (2026-12-30) : le jour, les repas et leurs courses, l'agenda, les papiers et les mails. L'écran
 *  d'avant les empilait sur une seule page, et cachait la moitié dans des volets. Ce qui se relie et se règle une fois est derrière « Réglages ».
 *
 *  La barre du haut comprend une phrase, comme Jarvis et le chat : les trois passent par le même code, et tout changement se défait. */

type Onglet = "auj" | "repas" | "agenda" | "papiers" | "reglages";
const ONGLETS: { id: Onglet; nom: string; tel: string }[] = [
  { id: "auj", nom: "Aujourd'hui", tel: "Aujourd'hui" }, { id: "repas", nom: "Repas et courses", tel: "Repas" }, { id: "agenda", nom: "Agenda", tel: "Agenda" },
  { id: "papiers", nom: "Papiers et messages", tel: "Papiers" }, { id: "reglages", nom: "Réglages", tel: "Réglages" },
];
const CLE = "hermes.quotidien.onglet";
const dernier = (): Onglet => { try { const o = sessionStorage.getItem(CLE); return ONGLETS.some((x) => x.id === o) ? (o as Onglet) : "auj"; } catch { return "auj"; } };

export function QuotidienView() {
  const [onglet, setOnglet] = useState<Onglet>(dernier);
  const [vers, setVers] = useState<{ moment?: Moment; pile?: "reponses" | "factures"; n: number }>({ n: 0 });
  const [semaine, setSemaine] = useState("");
  const [phrase, setPhrase] = useState("");
  const telephone = useTelephone();
  const vue = useSemaine(onglet === "auj" || onglet === "papiers" ? "" : semaine);
  const c = useCourrier();
  const g = useGestes();
  const aller = (o: Onglet, v: { moment?: Moment; pile?: "reponses" | "factures" } = {}) => {
    try { sessionStorage.setItem(CLE, o); } catch { /* l'onglet ne se retient pas */ }
    if (v.moment) setSemaine("");
    setVers((x) => ({ ...v, n: x.n + 1 })); setOnglet(o);
  };
  const d = vue.data, t = d?.travail, menu = t?.genre === "menu" ? t : null;
  // Le menu se pose pendant qu'on regarde ailleurs : sa fin s'annonce, avec de quoi l'annuler.
  const encours = useRef(false), { annoncer } = g;
  useEffect(() => {
    if (menu?.etat === "pret" && encours.current) {
      const n = menu.poses?.length ?? 0;
      void annoncer(`${n ? `${pluriel(n, "repas posé", "repas posés")}, les courses suivent` : "Aucun repas posé"}${menu.manquants ? `. ${pluriel(menu.manquants, "case reste vide", "cases restent vides")}` : ""}.`);
    }
    encours.current = menu?.etat === "en_cours";
  }, [menu?.etat, menu?.poses, menu?.manquants, annoncer]);
  if (!d || !t) {
    return <p role={vue.isError ? "alert" : "status"} className={vue.isError ? "text-[var(--alarm)]" : "text-hermes-muted"}>{vue.isError ? `Semaine illisible : ${lisible(vue.error)}` : "Lecture de la semaine…"}</p>;
  }
  const dit: Fragment[] = { auj: () => phraseAujourdhui(d), repas: () => phraseRepas(d), agenda: () => phraseAgenda(d), papiers: () => phrasePapiers({ mails: c.reponses.length, factures: c.factures }), reglages: () => [{ t: "Réglages du Quotidien." }] }[onglet]();
  return (
    <div className={`${scene.page} ${st.page}`}>
      <nav className={st.onglets} role="tablist" aria-label="Quotidien">
        {ONGLETS.map((o) => <button key={o.id} role="tab" aria-selected={onglet === o.id} className={o.id === "reglages" ? st.reglages : undefined} onClick={() => aller(o.id)}>{telephone ? o.tel : o.nom}</button>)}
      </nav>
      <header className={scene.tete}>
        <h1>{dit.map((f, i) => <span key={i} className={f.vif ? scene.vif : undefined}>{f.t}</span>)}</h1>
        <form className={scene.dire} onSubmit={(e) => { e.preventDefault(); if (phrase.trim() && !g.occupe) void g.faire(() => quotidienClient.dire(phrase)).then((ok) => { if (ok) setPhrase(""); }); }}>
          <input aria-label="Demander un changement" placeholder="« Ajoute du beurre », « jeudi soir on mange dehors »" value={phrase} onChange={(e) => setPhrase(e.target.value)} />
          <button type="submit" disabled={!phrase.trim() || g.occupe}>Demander</button>
        </form>
      </header>
      <div className={st.fait} role="status">{g.fait ? <><span>{g.fait.texte}</span>{g.fait.ids.length ? <button className={st.lien} onClick={() => void g.annuler()}>Annuler</button> : null}</> : null}</div>
      {g.erreur ? <p role="alert" className="mb-3 text-[var(--alarm)]">{g.erreur}</p> : null}
      {t.etat === "echec" ? <p role="alert" className="mb-3 text-[var(--alarm)]">{t.genre === "menu" ? "Le menu" : t.genre === "recette" ? "La recette" : "La recherche de recettes"} n&apos;a pas abouti : {t.erreur}</p> : null}
      <div role="tabpanel" aria-label={ONGLETS.find((o) => o.id === onglet)!.nom}>
        {onglet === "auj" ? <Aujourdhui d={d} c={c} faire={g.faire} ouvrir={aller} />
          : onglet === "repas" ? <RepasEtCourses key={vers.n} d={d} aller={setSemaine} faire={g.faire} arrivee={vers.moment ? { jour: jourLocal(), moment: vers.moment } : undefined} />
          : onglet === "agenda" ? <Agenda d={d} aller={setSemaine} faire={g.faire} />
          : onglet === "papiers" ? <PapiersEtMessages key={vers.n} c={c} regler={() => aller("reglages")} pile={vers.pile} />
          : <Reglages r={d.reglages} faire={g.faire} />}
      </div>
    </div>
  );
}
