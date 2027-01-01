"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import {
  quotidienClient as client, type AppareilDTO, type CourrielDTO, type PapierDTO,
} from "@/services/client";
import { lisible } from "./gestes";
import st from "./quotidien.module.css";

/** Ce que Quotidien relie à la vie dehors (2026-12-26) : agendas, papiers, maison, e-mails. Chaque volet ne lit rien avant d'être ouvert,
 *  et dit d'où viennent les accès qu'il demande. Un mot de passe enregistré ne revient jamais à l'écran. */

export const quand = (s: number) => new Date(s * 1000).toLocaleString("fr-FR", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const jour = (iso: string) => new Date(`${iso}T12:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
const euros = (n: number) => n.toLocaleString("fr-FR", { style: "currency", currency: "EUR" });

/** Une lecture, et des gestes qui la relisent. Une lecture ratée se dit, au lieu d'un volet vide. */
export function useVolet<T>(cle: string, lire: () => Promise<T>, filtre = "", relire: (d: T | undefined) => number | false = () => false) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["quotidien-relie", cle, filtre], queryFn: lire, placeholderData: (avant) => avant, refetchInterval: (x) => relire(x.state.data) });
  const geste = useMutation({
    mutationFn: (f: () => Promise<unknown>) => f(),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["quotidien-relie", cle] });
      void qc.invalidateQueries({ queryKey: ["quotidien"] });
    },
  });
  const probleme = geste.error ?? q.error;
  return {
    d: q.data, erreur: probleme ? lisible(probleme) : "", occupe: geste.isPending, faire: geste.mutate, faireAsync: geste.mutateAsync,
    relire: () => qc.invalidateQueries({ queryKey: ["quotidien-relie", cle] }),
    alerte: probleme ? <p role="alert" className="mt-2 text-sm" style={{ color: "var(--alarm)" }}>{lisible(probleme)}</p>
      : q.isPending ? <p className={st.note}>Lecture…</p> : null,
  };
}

function Champ({ nom, valeur, poser, type = "text", exemple }: { nom: string; valeur: string; poser: (v: string) => void; type?: string; exemple?: string }) {
  return (
    <label className={st.champ}>
      <span>{nom}</span>
      <input className="b-champ" type={type} autoComplete={type === "password" ? "new-password" : "off"} placeholder={exemple} value={valeur} onChange={(e) => poser(e.target.value)} />
    </label>
  );
}

function Formulaire({ nom, aide, envoyer, pret, occupe, bouton, children }: {
  nom: string; aide: ReactNode; envoyer: () => void; pret: boolean; occupe: boolean; bouton: string; children: ReactNode;
}) {
  return (
    <form aria-label={nom} className={st.relier} onSubmit={(e: FormEvent) => { e.preventDefault(); if (pret && !occupe) envoyer(); }}>
      <p className={st.note}>{aide}</p>
      {children}
      <Bouton type="submit" disabled={!pret || occupe}>{occupe ? "Essai de la connexion…" : bouton}</Bouton>
    </form>
  );
}

/** Les papiers qui demandent un geste : non réglés, avec une date limite, la plus proche d'abord. */
export const aRegler = (papiers: PapierDTO[]) => papiers.filter((p) => !p.regle && p.echeance).sort((a, b) => a.echeance.localeCompare(b.echeance));

// ── Agendas ─────────────────────────────────────────────────────────

export function Agendas() {
  const { d, faire, faireAsync, occupe, alerte } = useVolet("agendas", client.agendas);
  const vide = { nom: "", genre: "ics", url: "", identifiant: "", secret: "", ecrire: false, foyer: false };
  const [f, setF] = useState(vide);
  const caldav = f.genre === "caldav";
  return (
    <div className={st.relie}>
      {d?.agendas.map((a) => (
        <div key={a.id} className={st.evenement}>
          <span className="min-w-0 flex-1">
            {a.nom}
            <small className={st.note}> · {a.rendez_vous} rendez-vous{a.ecrire ? " · reçoit ceux de Hermes" : ""}{a.foyer ? " · visible par le foyer" : ""}{a.le ? ` · lu ${quand(a.le)}` : ""}</small>
            {a.erreur ? <small style={{ color: "var(--alarm)", display: "block" }}>{a.erreur}</small> : null}
          </span>
          {a.genre === "caldav" ? (
            <Bouton disabled={occupe} onClick={() => faire(() => client.ecrireDansAgenda(a.id, !a.ecrire))}>
              {a.ecrire ? "Lire seulement" : "Permettre d'y écrire"}</Bouton>) : null}
          <button className={st.croix} aria-label={`Délier ${a.nom}`} onClick={() => faire(() => client.delierAgenda(a.id))}>×</button>
        </div>
      ))}
      {d?.agendas.length ? <Bouton disabled={occupe} onClick={() => faire(client.relireAgendas)}>Relire maintenant</Bouton> : null}
      {alerte}
      <Formulaire nom="Relier un agenda" bouton="Relier cet agenda" occupe={occupe} pret={Boolean(f.nom.trim() && f.url.trim() && (!caldav || (f.identifiant && f.secret)))}
        envoyer={() => void faireAsync(() => client.relierAgenda({ ...f, ecrire: caldav && f.ecrire })).then(() => setF(vide)).catch(() => undefined)}
        aide={caldav
          ? "Il faut un mot de passe d'application, à créer dans ton compte iCloud ou Nextcloud. Hermes y dépose tes rendez-vous, et n'y change les autres que si tu le demandes."
          : "Google Agenda : Paramètres, ton agenda, « Adresse secrète au format iCal ». Hermes lit cet agenda toutes les 15 minutes, sans pouvoir le modifier."}>
        <label className={st.champ}>
          <span>Accès</span>
          <select className="b-champ" value={f.genre} onChange={(e) => setF({ ...f, genre: e.target.value })}>
            <option value="ics">Lire seulement (adresse iCal)</option>
            <option value="caldav">Lire et écrire (CalDAV)</option>
          </select>
        </label>
        <Champ nom="Nom" valeur={f.nom} poser={(nom) => setF({ ...f, nom })} exemple="Famille" />
        <Champ nom="Adresse" valeur={f.url} poser={(url) => setF({ ...f, url })} exemple="https://…" type={caldav ? "text" : "password"} />
        {caldav ? (
          <>
            <Champ nom="Identifiant" valeur={f.identifiant} poser={(identifiant) => setF({ ...f, identifiant })} />
            <Champ nom="Mot de passe d'application" type="password" valeur={f.secret} poser={(secret) => setF({ ...f, secret })} />
            <label className={st.article}>
              <input type="checkbox" checked={f.ecrire} onChange={(e) => setF({ ...f, ecrire: e.target.checked })} />
              <span>Y déposer les rendez-vous donnés à Hermes</span>
            </label>
          </>
        ) : null}
        <label className={st.article}>
          <input type="checkbox" checked={f.foyer} onChange={(e) => setF({ ...f, foyer: e.target.checked })} />
          <span>Visible sur les téléphones du foyer</span>
        </label>
      </Formulaire>
    </div>
  );
}

// ── Papiers ─────────────────────────────────────────────────────────

export const enBase64 = (f: File) => new Promise<string>((ok, ko) => {
  const l = new FileReader();
  l.onload = () => ok(String(l.result).split(",")[1] ?? "");
  l.onerror = () => ko(new Error(`${f.name} ne se lit pas`));
  l.readAsDataURL(f);
});

export function Papier({ p, faire }: { p: PapierDTO; faire: (f: () => Promise<unknown>) => void }) {
  const corriger = (v: Partial<PapierDTO>) => faire(() => client.corrigerPapier(p.id, v));
  const retard = !p.regle && p.echeance && new Date(`${p.echeance}T23:59`) < new Date();
  return (
    <li className={`${st.papier} ${p.regle ? st.passe : ""}`}>
      <div className={st.evenement}>
        <a className="min-w-0 flex-1 underline-offset-4 hover:underline" href={client.fichierPapier(p.id)} target="_blank" rel="noreferrer">{p.nom}</a>
        <span>{p.montant === null ? "" : euros(p.montant)}</span>
        <button className={st.croix} aria-label={`Supprimer ${p.nom}`} onClick={() => {
          if (window.confirm(`Supprimer « ${p.nom} » et son fichier ? C'est définitif.`)) faire(() => client.retirerPapier(p.id));
        }}>×</button>
      </div>
      <p className={st.note} style={retard ? { color: "var(--alarm)" } : undefined}>
        {p.erreur || (p.regle ? "Réglé" : p.echeance ? `${retard ? "En retard, c'était" : "À régler avant"} le ${jour(p.echeance)}` : "Aucune date limite trouvée")}
        {p.rappel ? " · rappel posé" : ""}
      </p>
      <div className={st.ajout}>
        <input className="b-champ" type="number" step="0.01" min="0" aria-label={`Montant de ${p.nom}`} placeholder="Montant" defaultValue={p.montant ?? ""} key={`m${p.montant}`}
          onBlur={(e) => { const v = e.target.value === "" ? null : Number(e.target.value); if (v !== p.montant) corriger({ montant: v }); }} style={{ width: 110 }} />
        <input className="b-champ" type="date" aria-label={`Date limite de ${p.nom}`} defaultValue={p.echeance} key={`d${p.echeance}`}
          onBlur={(e) => { if (e.target.value !== p.echeance) corriger({ echeance: e.target.value }); }} />
        {!p.regle && p.echeance && !p.rappel ? <Bouton onClick={() => faire(() => client.rappelerPapier(p.id))}>Me le rappeler</Bouton> : null}
        <Bouton onClick={() => corriger({ regle: !p.regle })}>{p.regle ? "Pas encore réglé" : "C'est réglé"}</Bouton>
      </div>
    </li>
  );
}

export function Papiers() {
  const [cherche, setCherche] = useState("");
  const { d, faire, occupe, alerte } = useVolet("papiers", () => client.papiers(cherche), cherche);
  const deposer = (fichiers: FileList | null) => {
    const liste = Array.from(fichiers ?? []);
    if (liste.length) faire(async () => { for (const f of liste) await client.deposerPapier(f.name, await enBase64(f)); });
  };
  return (
    <div className={st.relie}>
      <p className={st.note}>Dépose un PDF ou une photo : Hermes lit le montant et la date limite, sur cet ordinateur. Vérifie-les, une photo floue se lit mal.</p>
      <div className={st.ajout}>
        <label className="b-bouton" style={{ cursor: "pointer" }}>
          {occupe ? "Lecture du papier…" : "Ajouter un papier"}
          <input type="file" multiple accept=".pdf,.png,.jpg,.jpeg,.webp" className="sr-only" disabled={occupe} onChange={(e) => { deposer(e.target.files); e.target.value = ""; }} />
        </label>
        <input className="b-champ" type="search" aria-label="Chercher un papier" placeholder="Chercher dans les papiers" value={cherche} onChange={(e) => setCherche(e.target.value)} style={{ flex: "1 1 180px" }} />
      </div>
      {alerte}
      {d && !d.papiers.length ? <p className={st.note}>{cherche ? "Aucun papier ne contient ces mots." : "Aucun papier pour le moment."}</p> : null}
      <ul>{d?.papiers.map((p) => <Papier key={p.id} p={p} faire={faire} />)}</ul>
    </div>
  );
}

// ── Maison ──────────────────────────────────────────────────────────

const GESTES: Record<string, string> = { allumer: "Allumer", eteindre: "Éteindre", ouvrir: "Ouvrir", fermer: "Fermer" };
const ETATS: Record<string, string> = { on: "allumé", off: "éteint", open: "ouvert", closed: "fermé", unavailable: "injoignable", unknown: "inconnu", heat: "chauffe" };

function Appareil({ a, faire }: { a: AppareilDTO; faire: (f: () => Promise<unknown>) => void }) {
  const chauffage = a.domaine === "climate";
  return (
    <li className={st.appareil}>
      <span>{a.nom}
        <small className={st.note}> · {a.mesure !== null ? `${a.mesure} °C` : `${ETATS[a.etat] ?? a.etat}${a.unite ? ` ${a.unite}` : ""}`}</small>
      </span>
      {a.gestes.includes("regler") ? (
        <input className="b-champ" type="number" aria-label={`Régler ${a.nom}`} min={chauffage ? 5 : 0} max={chauffage ? 28 : 100} step={chauffage ? 0.5 : 5}
          defaultValue={a.valeur ?? ""} key={String(a.valeur)} style={{ width: 84 }}
          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
          onBlur={(e) => { const v = e.target.valueAsNumber; if (Number.isFinite(v) && v !== a.valeur) faire(() => client.agirMaison(a.id, "regler", v)); }} />
      ) : null}
      {a.gestes.filter((g) => GESTES[g]).map((g) => (
        <Bouton key={g} aria-label={`${GESTES[g]} ${a.nom}`} onClick={() => faire(() => client.agirMaison(a.id, g))}>{GESTES[g]}</Bouton>
      ))}
    </li>
  );
}

/** `court` : à la place du formulaire quand la maison n'est pas reliée (l'onglet du jour renvoie aux réglages). */
export function Maison({ court }: { court?: ReactNode } = {}) {
  const { d, faire, faireAsync, occupe, alerte } = useVolet("maison", client.maison);
  const [url, setUrl] = useState("");
  const [secret, setSecret] = useState("");
  if (!d?.reliee && court) return <>{court}</>;
  if (!d?.reliee) {
    return (
      <div className={st.relie}>
        {alerte}
        <Formulaire nom="Relier la maison" bouton="Relier la maison" occupe={occupe} pret={Boolean(url.trim() && secret.trim())}
          envoyer={() => void faireAsync(() => client.relierMaison(url, secret)).then(() => setSecret("")).catch(() => undefined)}
          aide="Il faut Home Assistant. Dans ton profil Home Assistant, onglet Sécurité, crée un « jeton d'accès longue durée ». Serrures, alarmes et portails restent hors de portée de Hermes.">
          <Champ nom="Adresse" valeur={url} poser={setUrl} exemple="http://homeassistant.local:8123" />
          <Champ nom="Jeton" type="password" valeur={secret} poser={setSecret} />
        </Formulaire>
      </div>
    );
  }
  return (
    <div className={st.relie}>
      {d.erreur ? <p role="alert" className="text-sm" style={{ color: "var(--alarm)" }}>{d.erreur}</p> : null}
      {alerte}
      {!d.erreur && !d.appareils.length ? <p className={st.note}>Home Assistant ne montre aucun appareil que Hermes sache piloter.</p> : null}
      <ul>{d.appareils.map((a) => <Appareil key={a.id} a={a} faire={faire} />)}</ul>
      <p className={st.note}>À la voix, dis à Hermes « allume » puis le nom de l&apos;appareil.</p>
      {court ? null : <Bouton onClick={() => faire(client.delierMaison)}>Délier la maison</Bouton>}
    </div>
  );
}

// ── E-mails ─────────────────────────────────────────────────────────

type GesteMail = "archiver" | "suivre" | "jeter";

/** Un mail : le lire, préparer une réponse qui va dans les brouillons, ou le ranger. Hermes n'envoie rien. */
export function Courriel({ m, ranger, occupe }: { m: Pick<CourrielDTO, "id" | "de" | "objet"> & Partial<CourrielDTO>; ranger?: (id: string, geste: GesteMail) => void; occupe?: boolean }) {
  const [ouvert, setOuvert] = useState(false);
  const [intention, setIntention] = useState("");
  const [texte, setTexte] = useState("");
  const corps = useQuery({ queryKey: ["courriel", m.id], queryFn: () => client.ouvrirCourriel(m.id), enabled: ouvert, staleTime: Infinity });
  const b = useMutation({ mutationFn: () => client.brouillonCourriel(m.id, intention), onSuccess: (r) => { setTexte(r.texte); depot.reset(); } });
  const depot = useMutation({ mutationFn: () => client.deposerReponse(m.id, texte) });
  const probleme = b.error ?? depot.error;
  return (
    <li className={st.papier}>
      <button type="button" className="w-full text-left" aria-expanded={ouvert} onClick={() => setOuvert((o) => !o)}>
        <span className="text-hermes-text-bright" style={{ fontWeight: m.lu === false ? 600 : 500 }} translate="no">{m.de}</span>
        <small className={`${st.note} block`}><span translate={m.objet ? "no" : undefined}>{m.objet || "Sans objet"}</span>{m.le ? ` · ${quand(m.le)}` : ""}</small>
      </button>
      {ouvert ? (
        <div className={st.relie}>
          <p className={st.corps} translate={corps.error ? undefined : "no"}>{corps.error ? lisible(corps.error) : corps.data?.corps ?? m.extrait ?? "Lecture…"}</p>
          <form className={st.ajout} onSubmit={(e) => { e.preventDefault(); if (!b.isPending) b.mutate(); }}>
            <input className="b-champ" aria-label="Ce que tu veux répondre" placeholder="D'accord pour jeudi (facultatif)" value={intention} onChange={(e) => setIntention(e.target.value)} style={{ flex: "1 1 200px" }} />
            <Bouton type="submit" disabled={b.isPending}>{b.isPending ? "Rédaction…" : "Préparer une réponse"}</Bouton>
          </form>
          {b.data ? (
            <>
              <textarea className="b-champ" aria-label="Brouillon de réponse" rows={8} value={texte} translate="no" onChange={(e) => { setTexte(e.target.value); depot.reset(); }} />
              <Bouton variante="p" disabled={depot.isPending || !texte.trim() || depot.isSuccess} onClick={() => depot.mutate()}>{depot.isPending ? "Dépôt…" : depot.isSuccess ? "Dans tes brouillons" : "Mettre dans mes brouillons"}</Bouton>
              <p className={st.note}>{depot.isSuccess ? "Ouvre ta messagerie pour la relire et l'envoyer." : "Rien ne part : tu l'envoies toi-même depuis ta messagerie."}</p>
            </>
          ) : null}
          {probleme ? <p role="alert" className="text-sm" style={{ color: "var(--alarm)" }}>{lisible(probleme)}</p> : null}
          {ranger ? (
            <div className={st.ajout}>
              <Bouton disabled={occupe} onClick={() => ranger(m.id, "archiver")}>Archiver</Bouton>
              <Bouton disabled={occupe} onClick={() => ranger(m.id, "suivre")}>Suivre</Bouton>
              <Bouton disabled={occupe} onClick={() => ranger(m.id, "jeter")}>Mettre à la corbeille</Bouton>
            </div>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

/** Relier la boîte, ou la délier. Les mails eux-mêmes sont dans « Papiers et messages ». */
export function Boite() {
  const { d, faire, faireAsync, occupe, alerte } = useVolet("courriels", () => client.courriels());
  const [f, setF] = useState({ identifiant: "", secret: "", serveur: "" });
  if (d?.reliee) {
    return (
      <div className={st.relie}>
        <div className={st.ajout}>
          <span className={`${st.note} min-w-0 flex-1`}><span translate="no">{d.adresse}</span>{d.le ? `, lue ${quand(d.le)}` : ""}</span>
          <Bouton disabled={occupe} onClick={() => faire(client.delierCourriels)}>Délier</Bouton>
        </div>
        {d.erreur ? <p role="alert" className="text-sm" style={{ color: "var(--alarm)" }}>{d.erreur}</p> : null}
        {alerte}
      </div>
    );
  }
  return (
    <div className={st.relie}>
      {alerte}
      <Formulaire nom="Relier une boîte" bouton="Relier ma boîte" occupe={occupe} pret={Boolean(f.identifiant.trim() && f.secret)}
        envoyer={() => void faireAsync(() => client.relierCourriels(f)).then(() => setF({ ...f, secret: "" })).catch(() => undefined)}
        aide="Le tri et les réponses se font sur cet ordinateur. Hermes n'envoie jamais rien, et ne met à la corbeille que ce que tu désignes. Il faut un mot de passe d'application, à créer dans ton compte (Gmail : Sécurité, « Mots de passe des applications »).">
        <Champ nom="Adresse e-mail" valeur={f.identifiant} poser={(identifiant) => setF({ ...f, identifiant })} />
        <Champ nom="Mot de passe d'application" type="password" valeur={f.secret} poser={(secret) => setF({ ...f, secret })} />
        <Champ nom="Serveur IMAP" valeur={f.serveur} poser={(serveur) => setF({ ...f, serveur })} exemple="trouvé tout seul le plus souvent" />
      </Formulaire>
    </div>
  );
}
