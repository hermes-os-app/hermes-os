"use client";

import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { quotidienClient as client, type JourDTO, type QuotidienDTO } from "@/services/client";
import type { Faire } from "./gestes";
import { NueeAgenda } from "./nuees";
import { quand } from "./relies";
import { Semaines } from "./repas";
import { lireSaisie } from "./saisie-agenda";
import { court, heureDe, heures, jourInitial, jourLocal, placer } from "./semaine-logique";
import st from "./onglets.module.css";

const PAR_HEURE = 40;

function Ajouter({ jours, defaut, faire, fermer }: { jours: JourDTO[]; defaut: string; faire: Faire; fermer: () => void }) {
  const [titre, setTitre] = useState("");
  const [jour, setJour] = useState("");
  const [heure, setHeure] = useState("");
  const [genre, setGenre] = useState<"rdv" | "rappel">("rdv");
  const lu = lireSaisie(titre, jours, jourLocal());
  // Ce que la phrase dit l'emporte sur les champs, qui le montrent avant l'envoi.
  const choisi = lu.jour ?? (jour || defaut), a = lu.heure ?? (heure || "09:00");
  const envoyer = (e: FormEvent) => {
    e.preventDefault();
    if (lu.titre) void faire(() => (genre === "rdv" ? client.evenement(lu.titre, `${choisi}T${a}`) : client.rappel({ texte: lu.titre, echeance: new Date(`${choisi}T${a}`).getTime() / 1000 }))).then((ok) => { if (ok) fermer(); });
  };
  return (
    <form className={`${st.gestes} px-4`} onSubmit={envoyer} aria-label="Ajouter à l'agenda">
      <input className="b-champ" autoFocus aria-label="Ce qui est prévu" placeholder="Dentiste mardi à 15h30" value={titre} onChange={(e) => setTitre(e.target.value)} style={{ flex: "1 1 220px" }} />
      <input className="b-champ" type="date" aria-label="Jour" value={choisi} onChange={(e) => setJour(e.target.value)} />
      <input className="b-champ" type="time" aria-label="Heure" value={a} onChange={(e) => setHeure(e.target.value)} />
      <select className="b-champ" aria-label="Genre" value={genre} onChange={(e) => setGenre(e.target.value as "rdv" | "rappel")}><option value="rdv">Rendez-vous</option><option value="rappel">Rappel sur le téléphone</option></select>
      <Bouton type="submit" variante="p" disabled={!lu.titre}>Ajouter</Bouton><Bouton onClick={fermer}>Fermer</Bouton>
    </form>
  );
}

/** Le mois autour de la semaine montrée : un trait sous les jours pleins, un toucher y mène. */
function Mois({ d, plein, aller }: { d: QuotidienDTO; plein: Set<string>; aller: (jour: string) => void }) {
  const milieu = new Date(`${d.jours[3].date}T12:00`), auj = jourLocal(), premier = new Date(milieu.getFullYear(), milieu.getMonth(), 1, 12);
  const debut = new Date(premier); debut.setDate(1 - ((premier.getDay() + 6) % 7));
  const nom = milieu.toLocaleDateString("fr-FR", { month: "long", year: "numeric" });
  return (
    <section className={st.section} aria-label="Mois"><h2>{nom.charAt(0).toUpperCase()}{nom.slice(1)}</h2>
      <div className={st.mois}>
        {["L", "M", "M", "J", "V", "S", "D"].map((x, i) => <small key={i} aria-hidden="true">{x}</small>)}
        {Array.from({ length: 42 }, (_, i) => {
          const j = new Date(debut); j.setDate(debut.getDate() + i);
          const iso = jourLocal(j);
          return <button key={iso} data-hors={j.getMonth() !== milieu.getMonth()} data-plein={plein.has(iso)} aria-current={iso === auj ? "date" : undefined} aria-label={`${court(iso)}${plein.has(iso) ? ", occupé" : ""}`} onClick={() => aller(iso)}>{j.getDate()}</button>;
        })}
      </div>
    </section>
  );
}

/** Le numéro ISO de la semaine d'un jour, tel que l'API le lit : le jeudi décide de l'année. */
export function semaineDe(iso: string): string {
  const d = new Date(`${iso}T12:00Z`); d.setUTCDate(d.getUTCDate() + 4 - (d.getUTCDay() || 7));
  const an = d.getUTCFullYear();
  return `${an}-W${String(1 + Math.floor((d.getTime() - Date.UTC(an, 0, 1)) / 604_800_000)).padStart(2, "0")}`;
}

export function Agenda({ d, aller, faire }: { d: QuotidienDTO; aller: (s: string) => void; faire: Faire }) {
  const [ajout, setAjout] = useState(false);
  const [jour, setJour] = useState("");
  const [ouvert, setOuvert] = useState("");
  const auj = jourLocal(), choisi = d.jours.some((j) => j.date === jour) ? jour : jourInitial(d.jours);
  const m = new Date(`${d.jours[3].date}T12:00`), du = jourLocal(new Date(m.getFullYear(), m.getMonth(), -6, 12)), au = jourLocal(new Date(m.getFullYear(), m.getMonth() + 1, 7, 12));
  const mois = useQuery({ queryKey: ["quotidien", "rendez-vous", du, au], queryFn: () => client.rendezVous(du, au), staleTime: 60_000 });
  const dans = new Date(); dans.setDate(dans.getDate() + 45);
  const suite = useQuery({ queryKey: ["quotidien", "rendez-vous", auj, jourLocal(dans)], queryFn: () => client.rendezVous(auj, jourLocal(dans)), staleTime: 60_000 });
  const dates = d.jours.flatMap((j) => j.evenements).filter((e) => !e.entier).map((e) => heures(new Date(e.debut * 1000)));
  const premiere = Math.floor(Math.min(8, ...dates)), derniere = Math.ceil(Math.max(20, ...dates.map((h) => h + 1)));
  const places = d.jours.map((j) => placer(j.evenements.filter((e) => !e.entier), premiere, PAR_HEURE));
  const entiers = Math.max(0, ...d.jours.map((j) => j.anniversaires.length + j.evenements.filter((e) => e.entier).length));
  const y0 = 62 + entiers * 28, bas = Math.max(0, ...places.flatMap((p) => Object.values(p))) + 60, h = y0 + Math.max((derniere - premiere) * PAR_HEURE, bas) + 14;
  const vu = d.jours.flatMap((j) => j.evenements).find((e) => e.id === ouvert);
  const bientot = (suite.data?.rendez_vous ?? []).filter((e) => new Date(e.debut) > new Date() && !d.jours.some((j) => j.date === e.debut.slice(0, 10))).slice(0, 5);
  return (
    <div className={st.agenda}>
      <section className={st.cadre} aria-label="Agenda de la semaine">
        <div className={st.barre}><Semaines d={d} aller={aller} titre="Semaine" /><Bouton variante="p" aria-expanded={ajout} onClick={() => setAjout((v) => !v)}>Ajouter</Bouton></div>
        {ajout ? <Ajouter jours={d.jours} defaut={choisi} faire={faire} fermer={() => setAjout(false)} /> : null}
        {vu ? (
          <div className={`${st.gestes} px-4`} role="status"><span><b translate="no">{vu.titre}</b> <small className={st.note}>{vu.entier ? "toute la journée" : quand(vu.debut)}{vu.agenda ? `, agenda ${vu.agenda}` : ""}</small></span>
            {vu.agenda ? <small className={st.note}>Pour le déplacer ou l&apos;annuler, demande-le à Hermes.</small> : <Bouton onClick={() => void faire(() => client.retirer(vu.id)).then(() => setOuvert(""))}>Retirer</Bouton>}
            <Bouton onClick={() => setOuvert("")}>Fermer</Bouton></div>
        ) : null}
        <div className={st.grille}>
          <div className={st.heures} aria-hidden="true">{Array.from({ length: Math.floor((derniere - premiere) / 2) + 1 }, (_, i) => <span key={i} style={{ top: y0 + i * 2 * PAR_HEURE }}>{premiere + i * 2} h</span>)}</div>
          <div className={st.journees}>
            <NueeAgenda y0={y0} jours={d.jours.map((j, i) => ({ passe: j.date < auj, aujourdhui: j.date === auj, y: Object.values(places[i]) }))} />
            {d.jours.map((j, i) => (
              <div key={j.date} className={st.journee} data-aujourdhui={j.date === auj} style={{ minHeight: h }}>
                <button aria-label={`Ajouter le ${court(j.date)}`} onClick={() => { setJour(j.date); setAjout(true); }}><b>{j.nom}</b><small>{j.date === auj ? "aujourd'hui" : court(j.date, "short")}</small></button>
                {j.anniversaires.map((n) => <span key={n} className={st.entier} title={`Anniversaire de ${n}`}>Anniv. <span translate="no">{n}</span></span>)}
                {j.evenements.filter((e) => e.entier).map((e) => <button key={e.id} className={st.entier} translate="no" onClick={() => setOuvert(e.id)}>{e.titre}</button>)}
                {j.evenements.filter((e) => !e.entier).map((e) => (
                  <button key={e.id} className={st.evenement} aria-pressed={ouvert === e.id} style={{ top: y0 + places[i][e.id] }} onClick={() => setOuvert((o) => (o === e.id ? "" : e.id))}><span translate="no">{e.titre}</span><small>{heureDe(e.debut)}</small></button>
                ))}
              </div>
            ))}
          </div>
        </div>
      </section>
      <div className={st.col}>
        <Mois d={d} plein={new Set((mois.data?.rendez_vous ?? []).map((e) => e.debut.slice(0, 10)))} aller={(j) => { setJour(j); aller(semaineDe(j)); }} />
        <section className={st.section} aria-label="Bientôt"><h2>Bientôt</h2>
          {bientot.map((e) => <div key={e.id} className={st.ligne}><div><p translate="no">{e.titre}</p><small>{new Date(e.debut).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })}{e.journee ? "" : ` à ${e.debut.slice(11, 16)}`}</small></div><button className={st.lien} onClick={() => aller(semaineDe(e.debut.slice(0, 10)))}>Voir</button></div>)}
          {bientot.length ? null : <p className={`${st.note} pt-3`}>{suite.isPending ? "Lecture…" : "Rien d'autre dans les 45 jours."}</p>}
        </section>
        <section className={st.section} aria-label="Rappels"><h2>Rappels</h2>
          {(d.rappels ?? []).map((r) => <div key={r.id} className={st.ligne}><div><p translate="no">{r.texte}</p><small>{r.repete ? `${r.repete}, le prochain ` : ""}{quand(r.echeance)}</small></div><button className={st.lien} aria-label={`Retirer le rappel ${r.texte}`} onClick={() => void faire(() => client.retirer(r.id))}>Retirer</button></div>)}
          {d.rappels?.length ? null : <p className={`${st.note} pt-3`}>Aucun rappel. « Ajouter » en pose un, Hermes aussi.</p>}
        </section>
      </div>
    </div>
  );
}
