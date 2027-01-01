"use client";

import { useEffect, useMemo, useState } from "react";
import { Bouton } from "@/components/braise";
import { useTelephone } from "@/hooks/use-telephone";
import { quotidienClient as client, type JourDTO, type Moment, type QuotidienDTO, type RecetteRestesDTO } from "@/services/client";
import { pluriel } from "@/lib/noms";
import { Courses } from "./courses";
import { Cuisiner } from "./cuisine";
import type { Faire } from "./gestes";
import { Braises, NueeMenu } from "./nuees";
import { casesVides, court, coutDuRepas, euros, jourInitial, jourLocal, limiteDe, MOMENTS } from "./semaine-logique";
import st from "./onglets.module.css";

/** Repas et courses : la semaine en quatre repas par jour, la fiche du repas choisi, le placard, et la liste qui suit le menu. */

export function EnCours({ depuis, children }: { depuis?: number; children: React.ReactNode }) {
  const [t, setT] = useState(() => Date.now());
  useEffect(() => { const id = setInterval(() => setT(Date.now()), 1000); return () => clearInterval(id); }, []);
  return <p role="status" className={st.note}>{children} Depuis {depuis ? Math.max(0, Math.round(t / 1000 - depuis)) : 0} s, compte environ deux minutes.</p>;
}

function Semaines({ d, aller, titre }: { d: QuotidienDTO; aller: (s: string) => void; titre: string }) {
  const ici = d.jours.some((j) => j.date === jourLocal());
  return (
    <>
      <h2>{titre} du {court(d.jours[0].date)}</h2>
      {ici ? null : <Bouton onClick={() => aller("")}>Cette semaine</Bouton>}
      <Bouton aria-label="Semaine précédente" onClick={() => aller(d.precedente)}>←</Bouton>
      <Bouton aria-label="Semaine suivante" onClick={() => aller(d.suivante)}>→</Bouton>
    </>
  );
}
export { Semaines };

function Menu({ d, choix, choisir, aller, faire }: { d: QuotidienDTO; choix: { jour: string; moment: Moment }; choisir: (jour: string, moment: Moment) => void; aller: (s: string) => void; faire: Faire }) {
  const [envies, setEnvies] = useState<string | null>(null);
  const telephone = useTelephone();
  const auj = jourLocal(), t = d.travail, occupe = t.etat === "en_cours", vides = casesVides(d.jours).length;
  const nuee = useMemo(() => {
    const neufs = new Set(t.genre === "menu" && t.etat === "pret" ? t.poses : []);
    return d.jours.map((j) => ({ quarts: MOMENTS.map((m) => !!j.moments[m.id]), neufs: MOMENTS.map((m) => neufs.has(`${j.date}:${m.id}`)), passe: j.date < auj, choisi: j.date === choix.jour }));
  }, [d.jours, t.genre, t.etat, t.poses, auj, choix.jour]);
  const remplir = () => void faire(() => client.remplir(d.semaine, envies ?? ""), true).then((ok) => { if (ok) setEnvies(null); });
  return (
    <section className={`${st.cadre} ${st.cadreMenu}`} aria-label="Menu de la semaine">
      <div className={st.barre}>
        <Semaines d={d} aller={aller} titre="Semaine" />
        <Bouton variante="p" disabled={occupe || !vides} onClick={() => (envies === null ? setEnvies("") : remplir())}>{vides ? "Remplir les cases vides" : "Menu complet"}</Bouton>
      </div>
      {envies !== null ? (
        <form className={`${st.gestes} px-4`} onSubmit={(e) => { e.preventDefault(); remplir(); }}>
          <input className="b-champ" autoFocus aria-label="Une envie pour ces repas" placeholder="Une envie ? soupes, italien, rapide (facultatif)" value={envies} onChange={(e) => setEnvies(e.target.value)} style={{ flex: "1 1 240px" }} />
          <Bouton type="submit" variante="p" disabled={occupe}>Choisir {pluriel(vides, "repas", "repas")}</Bouton>
          <Bouton onClick={() => setEnvies(null)}>Laisser tomber</Bouton>
        </form>
      ) : null}
      {occupe && t.genre === "menu" ? <div className="px-4 pb-2"><EnCours depuis={t.depuis}>Le modèle choisit les repas.</EnCours></div> : null}
      <div className={st.semaine}>
        <div className={st.jours}>
          <NueeMenu jours={nuee} y={telephone ? 70 : 103} rayon={telephone ? 15 : 36} />
          {d.jours.map((j) => (
            <button key={j.date} aria-pressed={j.date === choix.jour} data-aujourdhui={j.date === auj} aria-label={`${j.nom} ${court(j.date)}`} onClick={() => choisir(j.date, choix.moment)}>
              <b>{telephone ? j.nom.slice(0, 3) : j.nom}</b><small>{j.date === auj ? (telephone ? "auj." : "aujourd'hui") : court(j.date, "short")}</small>
            </button>
          ))}
        </div>
        {MOMENTS.map((m) => (
          <Rangee key={m.id} nom={m.nom} moment={m.id} jours={d.jours} choix={choix} choisir={choisir} />
        ))}
      </div>
    </section>
  );
}

function Rangee({ nom, moment, jours, choix, choisir }: { nom: string; moment: Moment; jours: JourDTO[]; choix: { jour: string; moment: Moment }; choisir: (jour: string, moment: Moment) => void }) {
  const auj = jourLocal();
  return (
    <>
      <div className={st.moment} aria-hidden="true">{nom}</div>
      {jours.map((j) => {
        const r = j.moments[moment];
        return (
          <button key={j.date} className={st.case} data-moment={nom} data-jour={j.date === choix.jour ? "oui" : "non"} data-vide={!r} data-passe={j.date < auj || !!r?.dehors}
            aria-pressed={j.date === choix.jour && moment === choix.moment} aria-label={`${j.nom}, ${nom.toLowerCase()} : ${r?.plat ?? "à choisir"}`} onClick={() => choisir(j.date, moment)}>
            <span translate={r && !r.dehors ? "no" : undefined}>{r?.plat ?? "À choisir"}</span>{r?.verrou ? <small>verrouillé</small> : null}
          </button>
        );
      })}
    </>
  );
}

function Fiche({ d, choix, faire }: { d: QuotidienDTO; choix: { jour: string; moment: Moment }; faire: Faire }) {
  const j = d.jours.find((x) => x.date === choix.jour) ?? d.jours[0], r = j.moments[choix.moment];
  const pose = r?.plat ?? "";
  const [texte, setTexte] = useState(pose);
  const [cuisine, setCuisine] = useState(false);
  useEffect(() => setTexte(pose), [pose, choix.jour, choix.moment]);
  const nom = MOMENTS.find((m) => m.id === choix.moment)!.nom, occupe = d.travail.etat === "en_cours", passe = j.date < jourLocal();
  const personnes = r?.personnes ?? d.reglages.personnes, vrai = !!r && !r.dehors && !r.habitude, articles = d.courses.rayons.flatMap((x) => x.articles);
  const cout = vrai ? coutDuRepas(r, articles, d.courses.enseignes[0]?.nom ?? "") : null;
  const favori = vrai && d.favoris.some((f) => f.plat.toLowerCase() === r.plat.toLowerCase());
  const changer = (v: Parameters<typeof client.changerRepas>[2]) => void faire(() => client.changerRepas(j.date, choix.moment, v));
  const poser = (plat: string) => void faire(() => client.repas(j.date, choix.moment, plat));
  return (
    <section className={st.zoneFiche} aria-label="Repas choisi">
      <input className={st.plat} aria-label={`${nom} de ${j.nom.toLowerCase()}`} placeholder="Écris un plat" value={r?.verrou || r?.dehors ? pose : texte} readOnly={!!r?.verrou || !!r?.dehors} translate="no"
        onChange={(e) => setTexte(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") setTexte(pose); }}
        onBlur={() => { if (!r?.verrou && !r?.dehors && texte.trim() !== pose) poser(texte); }} />
      <p className={`${st.note} mt-1`}>{j.nom}, {nom.toLowerCase()}. {vrai
        ? [pluriel(personnes, "personne"), r.minutes ? `${r.minutes} min` : "", cout ? `environ ${euros(cout / personnes)} par personne` : ""].filter(Boolean).join(", ")
        : r?.dehors ? "Rien à préparer, rien à acheter." : r?.habitude ? "La même chose chaque jour, sauf si tu écris autre chose ici." : "Écris un plat ou demande une idée."}</p>
      <div className={st.gestes}>
        {passe || r?.verrou ? null : <Bouton disabled={occupe} onClick={() => void faire(() => client.remplir(d.semaine, "", [`${j.date}:${choix.moment}`]), true)}>{vrai ? "Une autre idée" : "Donne-moi une idée"}</Bouton>}
        {vrai ? <Bouton onClick={() => changer({ verrou: !r.verrou })}>{r.verrou ? "Déverrouiller" : "Verrouiller"}</Bouton> : null}
        {r?.dehors || r?.verrou ? null : <Bouton onClick={() => poser("dehors")}>Pas à la maison</Bouton>}
        {vrai && j.nom !== "Dimanche" ? <Bouton title="Les cases vides des jours suivants, jusqu'à dimanche" onClick={() => changer({ repeter: true })}>Répéter jusqu&apos;à dimanche</Bouton> : null}
        {r && !r.habitude && !r.verrou ? <Bouton onClick={() => poser("")}>Vider</Bouton> : null}
      </div>
      {occupe && d.travail.genre === "menu" ? <EnCours depuis={d.travail.depuis}>Le modèle cherche.</EnCours> : null}
      {vrai ? (
        <>
          {r.ingredients?.length ? <p>Ingrédients : <span translate="no">{r.ingredients.map((i) => [i.nom.toLowerCase(), i.quantite].filter(Boolean).join(" ")).join(", ")}</span>.</p>
            : <p className={st.note}>Sans ingrédients, rien n&apos;est ajouté aux courses. « Cuisiner pas à pas » les écrit avec la recette.</p>}
          {r.conseil ? <p className={`${st.note} mt-1`} translate="no">{r.conseil}</p> : null}
          {r.au_placard?.length ? <p className={`${st.note} mt-1`}>Déjà au placard : <span translate="no">{r.au_placard.join(", ").toLowerCase()}</span>. Le reste est dans les courses.</p> : null}
          <div className={st.gestes}>
            <Bouton variante="p" onClick={() => setCuisine(true)}>Cuisiner pas à pas</Bouton>
            <button className={st.cran} aria-label="Une personne de moins" disabled={personnes < 2} onClick={() => changer({ personnes: personnes - 1 })}>−</button>
            <span>{pluriel(personnes, "personne")}</span>
            <button className={st.cran} aria-label="Une personne de plus" onClick={() => changer({ personnes: personnes + 1 })}>+</button>
            <Bouton aria-pressed={favori} onClick={() => changer({ favori: !favori })}>{favori ? "Retirer des favoris" : "Garder en favori"}</Bouton>
          </div>
        </>
      ) : null}
      {!vrai && !passe && d.favoris.length ? (
        <div className={st.gestes}><small className={`${st.note} basis-full`}>Tes plats favoris</small>
          {d.favoris.map((f) => <button key={f.id} className={st.puce} translate="no" onClick={() => poser(f.plat)}>{f.plat}</button>)}
        </div>
      ) : null}
      {cuisine && r ? <Cuisiner d={d} r={r} jour={j.date} moment={choix.moment} faire={faire} fermer={() => setCuisine(false)} /> : null}
    </section>
  );
}

function Recette({ r, choix, d, faire }: { r: RecetteRestesDTO; choix: { jour: string; moment: Moment }; d: QuotidienDTO; faire: Faire }) {
  const j = d.jours.find((x) => x.date === choix.jour), nom = MOMENTS.find((m) => m.id === choix.moment)!.nom.toLowerCase();
  return (
    <details className={st.lot}>
      <summary><b translate="no">{r.nom}</b> <small className={st.note}>{[r.minutes ? `${r.minutes} min` : "", r.a_acheter.length ? `à acheter : ${r.a_acheter.join(", ")}` : "rien à acheter"].filter(Boolean).join(", ")}</small></summary>
      <ol className="ml-5 list-decimal" translate="no">{r.etapes.map((e, i) => <li key={i}>{e}</li>)}</ol>
      {j ? <Bouton onClick={() => void faire(() => client.repas(j.date, choix.moment, r.nom, { ingredients: r.a_acheter.map((n) => ({ nom: n })), etapes: r.etapes }))}>Prévoir {j.nom.toLowerCase()}, {nom}</Bouton> : null}
    </details>
  );
}

function Placard({ d, choix, faire }: { d: QuotidienDTO; choix: { jour: string; moment: Moment }; faire: Faire }) {
  const [f, setF] = useState<{ texte: string; limite: string } | null>(null);
  const [restes, setRestes] = useState<string | null>(null);
  const t = d.travail, occupe = t.etat === "en_cours";
  const presses = d.placard.filter((p) => p.vite);
  const cuisiner = () => setRestes((presses.length ? presses : d.placard).map((p) => [p.quantite, p.texte.toLowerCase()].filter(Boolean).join(" ")).join(", "));
  return (
    <section className={st.zonePlacard} aria-label="Au placard et au frigo">
      <div className={st.section}><h2>Au placard et au frigo</h2></div>
      {d.placard.length ? null : <p className={`${st.note} pt-3`}>Note ici ce que tu as déjà : le menu s&apos;en sert, et les courses ne le rachètent pas.</p>}
      {d.placard.map((p) => (
        <div key={p.id} className={st.stock} data-vite={p.vite}>
          <Braises texte={p.texte} taille={38} /><div><span translate="no">{p.texte}</span><small>{limiteDe(p) || "sans date"}</small></div>
          <Bouton aria-label={`Fini, racheter : ${p.texte}`} onClick={() => void faire(() => client.plusAuPlacard(p.id, true))}>Racheter</Bouton>
          <button className={st.croix} aria-label={`Retirer du placard : ${p.texte}`} onClick={() => void faire(() => client.plusAuPlacard(p.id))}>×</button>
        </div>
      ))}
      <div className={st.gestes}>
        <Bouton disabled={occupe} onClick={cuisiner}>Cuisiner ces restes</Bouton>
        <Bouton onClick={() => setF({ texte: "", limite: "" })}>Ajouter</Bouton>
      </div>
      {f ? (
        <form className={st.gestes} onSubmit={(e) => { e.preventDefault(); if (f.texte.trim()) void faire(() => client.placard(f.texte, f.limite)).then((ok) => { if (ok) setF(null); }); }}>
          <input className="b-champ" autoFocus aria-label="Ce que tu as déjà" placeholder="riz 500 g, un demi-chou" value={f.texte} onChange={(e) => setF({ ...f, texte: e.target.value })} style={{ flex: "1 1 160px" }} />
          <label className={st.note}>À manger avant <input className="b-champ" type="date" value={f.limite} onChange={(e) => setF({ ...f, limite: e.target.value })} /></label>
          <Bouton type="submit" disabled={!f.texte.trim()}>Noter</Bouton>
        </form>
      ) : null}
      {restes !== null ? (
        <form className={st.gestes} onSubmit={(e) => { e.preventDefault(); if (restes.trim()) void faire(() => client.restes(restes), true).then((ok) => { if (ok) setRestes(null); }); }}>
          <input className="b-champ" autoFocus aria-label="Ce qu'il te reste" placeholder="un demi-chou, du riz cuit, deux œufs" value={restes} onChange={(e) => setRestes(e.target.value)} style={{ flex: "1 1 200px" }} />
          <Bouton type="submit" variante="p" disabled={!restes.trim() || occupe}>Trouver trois recettes</Bouton>
        </form>
      ) : null}
      {t.genre === "restes" && occupe ? <EnCours depuis={t.depuis}>Le modèle cherche des recettes.</EnCours> : null}
      {t.genre === "restes" && t.etat === "pret" ? (
        <><p className={st.note}>Avec <span translate="no">{t.restes}</span>.{t.prudence ? <span translate="no"> {t.prudence}</span> : null}</p>{t.recettes?.map((r) => <Recette key={r.nom} r={r} choix={choix} d={d} faire={faire} />)}</>
      ) : null}
    </section>
  );
}

export function RepasEtCourses({ d, aller, faire, arrivee }: { d: QuotidienDTO; aller: (s: string) => void; faire: Faire; arrivee?: { jour: string; moment: Moment } }) {
  const [vue, setVue] = useState<"menu" | "courses" | "placard">("menu");
  const [c, setC] = useState<{ jour: string; moment: Moment }>(arrivee ?? { jour: "", moment: "diner" });
  const choix = { ...c, jour: d.jours.some((j) => j.date === c.jour) ? c.jour : jourInitial(d.jours) };
  return (
    <>
      <div className={st.vues} role="group" aria-label="Montrer">
        {([["menu", "Menu"], ["courses", "Courses"], ["placard", "Placard"]] as const).map(([id, nom]) => <button key={id} aria-pressed={vue === id} onClick={() => setVue(id)}>{nom}</button>)}
      </div>
      <div className={st.cuisine} data-vue={vue}>
        <div className={st.zoneMenu}>
          <Menu d={d} choix={choix} choisir={(jour, moment) => setC({ jour, moment })} aller={aller} faire={faire} />
          <div className={st.dessous}><Fiche d={d} choix={choix} faire={faire} /><Placard d={d} choix={choix} faire={faire} /></div>
        </div>
        <Courses d={d} faire={faire} />
      </div>
    </>
  );
}
