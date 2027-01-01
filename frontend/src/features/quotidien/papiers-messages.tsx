"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { quotidienClient as client, type JeteDTO, type LotDeMails } from "@/services/client";
import { pluriel } from "@/lib/noms";
import { lisible } from "./gestes";
import { NueePile } from "./nuees";
import { aRegler, Courriel, Papier, Papiers, useVolet } from "./relies";
import { Reunions } from "./reunions";
import { euros, expediteur } from "./semaine-logique";
import st from "./onglets.module.css";

/** Papiers et messages : quatre piles, et ce que contient celle qu'on touche. Le tri de la boîte ne bouge rien ; ce qu'on jette va à la
 *  corbeille de la messagerie, et le dernier geste se défait. */

type Pile = "reponses" | "tri" | "factures" | "expire";

export function useCourrier() {
  const mails = useVolet("courriels", () => client.courriels());
  const papiers = useVolet("papiers", () => client.papiers(""));
  const ouverts = aRegler(papiers.d?.papiers ?? []);
  return {
    mails, papiers, reponses: (mails.d?.reliee ? mails.d.messages : []).filter((m) => m.classe === "repondre"),
    factures: ouverts.filter((p) => p.montant !== null), expire: ouverts.filter((p) => p.montant === null),
  };
}
type Courrier = ReturnType<typeof useCourrier>;

/** Ce qui vient d'être rangé, et de quoi le remettre. */
function useRangement(relire: () => void) {
  const [dit, setDit] = useState<{ texte: string; defaire: boolean } | null>(null);
  const g = useMutation({
    mutationFn: (f: () => Promise<{ texte: string; defaire: boolean }>) => f(),
    onSuccess: (r) => setDit(r), onSettled: relire, onMutate: () => setDit(null),
  });
  const jete = (r: JeteDTO) => ({ texte: `${pluriel(r.fait, "mail")} à la corbeille de ta messagerie${r.reste ? `. Il en reste ${r.reste.toLocaleString("fr-FR")} : recommence pour continuer` : ""}${r.laisses ? `. Restés en place : ${r.laisses}` : ""}.`, defaire: r.fait > 0 });
  return {
    occupe: g.isPending,
    jeter: (f: () => Promise<JeteDTO>) => g.mutate(async () => jete(await f())),
    ranger: (id: string, geste: "archiver" | "suivre" | "jeter") => g.mutate(async () => {
      if (geste === "jeter") return jete(await client.jeterMails([id]));
      const r = await client.rangerMails([id], geste);
      return { texte: geste === "archiver" ? `${pluriel(r.fait, "mail archivé", "mails archivés")}.` : "Mail suivi.", defaire: geste === "archiver" };
    }),
    message: g.isPending ? <p role="status" className={st.note}>La messagerie travaille…</p>
      : g.error ? <p role="alert" className="text-[var(--alarm)]">{lisible(g.error)}</p>
      : dit ? <p role="status" className={st.fait}><span>{dit.texte}</span>{dit.defaire ? <button className={st.lien} onClick={() => g.mutate(async () => ({ texte: `${pluriel((await client.rangerMails([], "remettre")).fait, "mail remis", "mails remis")} dans la boîte de réception.`, defaire: false }))}>Annuler</button> : null}</p> : null,
  };
}
type Rangement = ReturnType<typeof useRangement>;

function Reponses({ c, r }: { c: Courrier; r: Rangement }) {
  const [tous, setTous] = useState(false);
  const [question, setQuestion] = useState("");
  const preparer = useMutation({ mutationFn: client.preparerReponses });
  const demande = useMutation({ mutationFn: () => client.demanderAuxMails(question) });
  const d = c.mails.d!, montres = tous ? d.messages : c.reponses;
  return (
    <>
      {c.reponses.length || tous ? <ul>{montres.map((m) => <Courriel key={m.id} m={m} ranger={r.ranger} occupe={r.occupe} />)}</ul> : <p className={`${st.note} pt-3`}>Aucun mail récent n&apos;attend de réponse.</p>}
      <div className={st.gestes}>
        {c.reponses.length ? <Bouton variante="p" disabled={preparer.isPending} onClick={() => preparer.mutate()}>{preparer.isPending ? "Rédaction des réponses…" : "Préparer toutes les réponses"}</Bouton> : null}
        <Bouton aria-pressed={tous} onClick={() => setTous((v) => !v)}>{tous ? "Seulement ceux qui attendent" : "Tous les mails récents"}</Bouton>
        <Bouton disabled={c.mails.occupe} onClick={() => c.mails.faire(() => client.courriels(true))}>{c.mails.occupe ? "Lecture…" : "Relire"}</Bouton>
      </div>
      {preparer.data ? (
        <div role="status"><p>{preparer.data.fait ? `${pluriel(preparer.data.fait, "brouillon")} dans ta messagerie : relis, puis envoie.` : "Tous les mails qui attendent ont déjà leur brouillon."}{preparer.data.reste ? ` Il en reste ${preparer.data.reste}.` : ""}{preparer.data.rates ? ` Sans brouillon, à refaire : ${preparer.data.rates}.` : ""}</p>
          {preparer.data.brouillons.map((b) => <details key={b.mail} className={st.lot}><summary translate="no">{b.a}, {b.objet}</summary><p className="whitespace-pre-wrap" translate="no">{b.texte}</p></details>)}
        </div>
      ) : preparer.error ? <p role="alert" className="text-[var(--alarm)]">{lisible(preparer.error)}</p> : null}
      <form className={st.gestes} onSubmit={(e) => { e.preventDefault(); if (question.trim() && !demande.isPending) demande.mutate(); }}>
        <input className="b-champ" aria-label="Question sur tes mails" placeholder="Que veut l'agence ? Quand arrive mon colis ?" value={question} onChange={(e) => setQuestion(e.target.value)} style={{ flex: "1 1 260px" }} />
        <Bouton type="submit" disabled={!question.trim() || demande.isPending}>{demande.isPending ? "Lecture des mails…" : "Demander à mes mails"}</Bouton>
      </form>
      {demande.data ? <div role="status"><p className="whitespace-pre-wrap" translate="no">{demande.data.reponse}</p><ul>{demande.data.messages.slice(0, 5).map((m) => <Courriel key={m.id} m={m} />)}</ul></div>
        : demande.error ? <p role="alert" className="text-[var(--alarm)]">{lisible(demande.error)}</p> : null}
    </>
  );
}

const LOTS: { id: Exclude<LotDeMails, "tout" | "jamais_ouverts">; nom: string; un: string; des: string }[] = [
  { id: "pubs", nom: "Publicités", un: "publicité", des: "publicités" }, { id: "reseaux", nom: "Réseaux sociaux", un: "message de réseau", des: "messages de réseaux" },
  { id: "inutiles", nom: "Notifications sans suite", un: "notification", des: "notifications" },
];

/** Des centaines de mails d'un coup : le nombre se dit et se confirme avant. */
function Jeter({ nom, combien, occupe, jeter }: { nom: string; combien: string; occupe: boolean; jeter: () => void }) {
  const [sur, setSur] = useState(false);
  return sur ? (
    <span className={st.confirmer}>{combien} à la corbeille ?
      <Bouton variante="p" disabled={occupe} onClick={() => { setSur(false); jeter(); }}>Oui, tout jeter</Bouton><Bouton onClick={() => setSur(false)}>Non</Bouton></span>
  ) : <Bouton disabled={occupe} aria-label={`Mettre à la corbeille : ${nom}`} onClick={() => setSur(true)}>Mettre à la corbeille</Bouton>;
}

const GESTES = { jeter: "À la corbeille", archiver: "Archivés", lu: "Marqués lus", papiers: "PDF rangés dans Papiers" } as const;

/** Ce qui se fait seul à l'arrivée d'un mail : posé au chat ou à Jarvis, visible et retirable ici. */
function Regles() {
  const regles = useQuery({ queryKey: ["quotidien", "regles-mails"], queryFn: () => client.reglesDesMails() });
  const retirer = useMutation({ mutationFn: (id: string) => client.retirerRegleDesMails(id), onSettled: () => void regles.refetch() });
  const d = regles.data, erreur = regles.error ?? retirer.error;
  return (
    <section className={st.lot} aria-label="Règles des mails"><h3>Règles</h3>
      {erreur ? <p role="alert" className="text-[var(--alarm)]">{lisible(erreur)}</p> : null}
      {d?.regles.map((r) => (
        <div key={r.id} className={st.ligne}><div><p translate="no">{r.expediteur}</p><small>{GESTES[r.geste]}{r.deja ? `, ${pluriel(r.deja, "mail")}` : ""}</small></div>
          <Bouton disabled={retirer.isPending} aria-label={`Retirer la règle : ${r.expediteur}`} onClick={() => retirer.mutate(r.id)}>Retirer</Bouton></div>))}
      {d && !d.regles.length ? <p className={st.note}>Aucune règle. Dis à Hermes « jette toujours les mails de cette boutique » : elle s&apos;affichera ici.</p> : null}
      {d?.desabonnements.length ? <p className={st.note}>Désabonnements demandés : <span translate="no">{d.desabonnements.map((x) => x.expediteur).join(", ")}</span></p> : null}
    </section>
  );
}

function Tri({ jours, setJours, tri, r }: { jours: number; setJours: (j: number) => void; tri: ReturnType<typeof useTri>; r: Rangement }) {
  const t = tri.data;
  return (
    <>
      <div className={st.gestes}>
        <label className={st.note}>Regarder <select className="b-champ" value={jours} onChange={(e) => setJours(Number(e.target.value))}>
          <option value={30}>les 30 derniers jours</option><option value={90}>les 3 derniers mois</option><option value={365}>la dernière année</option><option value={7300}>toute la boîte</option></select></label>
        <Bouton variante={t ? undefined : "p"} disabled={tri.isFetching} onClick={() => void tri.refetch()}>{tri.isFetching ? "Tri en cours…" : t ? "Trier de nouveau" : "Trier ma boîte"}</Bouton>
      </div>
      {tri.error ? <p role="alert" className="text-[var(--alarm)]">{lisible(tri.error)}</p> : null}
      {t ? (
        <>
          <p>{pluriel(t.total, "mail")} : {t.utiles.nombre.toLocaleString("fr-FR")} utiles, dont {pluriel(t.utiles.non_lus, "non lu", "non lus")}. Dans le doute, un mail reste utile.{t.note ? ` ${t.note}` : ""}</p>
          {LOTS.map((l) => t[l.id].nombre ? (
            <section key={l.id} className={st.lot}>
              <h3>{pluriel(t[l.id].nombre, l.un, l.des)}</h3>
              <p className={st.note} translate="no">{t[l.id].expediteurs.join(", ")}</p>
              <div className={st.gestes}><Jeter nom={l.nom} combien={pluriel(t[l.id].nombre, l.un, l.des)} occupe={r.occupe} jeter={() => r.jeter(() => client.nettoyerMails({ lot: l.id, jours: t.jours }))} /></div>
            </section>
          ) : null)}
          {t.jamais_ouverts.length ? (
            <section className={st.lot}><h3>Expéditeurs que tu n&apos;ouvres jamais</h3>
              {t.jamais_ouverts.map((x) => { const e = expediteur(x); return (
                <div key={x} className={st.ligne}><div><p translate="no">{e.nom}</p><small>{pluriel(e.nombre, "mail")}</small></div>
                  <Jeter nom={e.nom} combien={pluriel(e.nombre, "mail")} occupe={r.occupe} jeter={() => r.jeter(() => client.nettoyerMails({ lot: "jamais_ouverts", expediteur: e.nom, jours: t.jours }))} /></div>); })}
            </section>
          ) : null}
        </>
      ) : <p className={st.note}>Hermes sépare l&apos;utile des publicités et des notifications, sur ce PC. Rien ne bouge tant que tu n&apos;as pas choisi quoi jeter.</p>}
      <Regles />
    </>
  );
}
const useTri = (jours: number) => useQuery({ queryKey: ["quotidien-tri", jours], queryFn: () => client.trierMails(jours), enabled: false, retry: false, gcTime: 1_800_000, staleTime: Infinity });

export function PapiersEtMessages({ c, regler, pile: arrivee }: { c: Courrier; regler: () => void; pile?: Pile }) {
  const [choix, setPile] = useState<Pile | null>(arrivee ?? null);
  const [jours, setJours] = useState(30);
  const [depot, setDepot] = useState(false);
  const tri = useTri(jours);
  const r = useRangement(() => { void c.mails.relire(); if (tri.data) void tri.refetch(); });
  const reliee = !!c.mails.d?.reliee, jetables = tri.data ? tri.data.pubs.nombre + tri.data.reseaux.nombre + tri.data.inutiles.nombre : null;
  // On arrive sur ce qui attend, pas sur une pile vide.
  const pile = choix ?? (c.reponses.length ? "reponses" : c.factures.length ? "factures" : c.expire.length ? "expire" : "reponses");
  const piles: { id: Pile; nom: string; n: number; genre: "mail" | "papier" | "tri" }[] = [
    { id: "reponses", n: c.reponses.length, genre: "mail", nom: !reliee && c.mails.d ? "Boîte mail à relier" : c.reponses.length ? `${pluriel(c.reponses.length, "mail attend", "mails attendent")} une réponse` : "Aucune réponse à donner" },
    { id: "tri", n: jetables ?? 0, genre: "tri", nom: jetables === null ? "Boîte à trier" : `${pluriel(jetables, "mail")} à jeter` },
    { id: "factures", n: c.factures.length, genre: "papier", nom: c.factures.length ? pluriel(c.factures.length, "facture à payer", "factures à payer") : "Aucune facture à payer" },
    { id: "expire", n: c.expire.length, genre: "papier", nom: c.expire.length ? pluriel(c.expire.length, "papier à renouveler", "papiers à renouveler") : "Aucun papier à renouveler" },
  ];
  const lot = pile === "factures" ? c.factures : c.expire;
  return (
    <>
      <div className={`${st.cadre} ${st.piles}`} role="group" aria-label="Ce qui attend">
        {piles.map((p) => <button key={p.id} aria-pressed={pile === p.id} onClick={() => setPile(p.id)}><NueePile genre={p.genre} n={p.n} choisi={pile === p.id} /><span>{p.nom}</span></button>)}
      </div>
      <div className={st.papiers}>
        <section className={st.section} aria-label="Pile choisie">
          <h2>{{ reponses: "À répondre", tri: "Trier la boîte", factures: "À payer", expire: "À renouveler" }[pile]}</h2>
          {pile === "reponses" || pile === "tri" ? (
            !c.mails.d ? c.mails.alerte : !reliee ? <div className={st.gestes}><p className={st.note}>Relie ta boîte pour lire tes mails ici, les trier et préparer tes réponses.</p><Bouton variante="p" onClick={regler}>Relier ma boîte mail</Bouton></div>
              : <>{c.mails.d.erreur ? <p role="alert" className="text-[var(--alarm)]">{c.mails.d.erreur}</p> : null}{c.mails.erreur ? c.mails.alerte : null}{r.message}
                {pile === "reponses" ? <Reponses c={c} r={r} /> : <Tri jours={jours} setJours={setJours} tri={tri} r={r} />}</>
          ) : (
            <>
              {lot.length ? <p className={`${st.note} pt-2`}>{pile === "factures" && lot.length > 1 ? `En tout : ${euros(lot.reduce((n, p) => n + (p.montant ?? 0), 0))}.` : ""}</p> : <p className={`${st.note} pt-3`}>Rien dans cette pile. Dépose un papier : Hermes lit son montant et sa date.</p>}
              <ul>{lot.map((p) => <Papier key={p.id} p={p} faire={c.papiers.faire} />)}</ul>
              {c.papiers.erreur ? c.papiers.alerte : null}
              <div className={st.gestes}><Bouton aria-expanded={depot} onClick={() => setDepot((v) => !v)}>{depot ? "Fermer le classeur" : "Tous les papiers, en ajouter un"}</Bouton></div>
              {depot ? <Papiers /> : null}
            </>
          )}
        </section>
        <section className={st.section} aria-label="Réunions"><h2>Réunions</h2><div className="pt-3"><Reunions /></div></section>
      </div>
    </>
  );
}
