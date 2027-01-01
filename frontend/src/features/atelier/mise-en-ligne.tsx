"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { CLE_APPROBATIONS_AEGIS } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { pluriel } from "@/lib/noms";
import type { TravailFactory } from "@/services/client";
import { sitesClient, type PorteeSite, type SiteDTO } from "@/services/api/sites";
import { Repli } from "./pieces";

const CLE_SITES = ["sites"] as const;
const useSites = () => useQuery({ queryKey: CLE_SITES, queryFn: sitesClient.lire, retry: false });
const QUI: Record<PorteeSite, string> = { appareils: "Mes appareils", internet: "Tout Internet" };
/** `2026-12-23_12h4530` → « 23 déc., 12 h 45 ». */
const quand = (version: string) => {
  const m = /^(\d+)-(\d+)-(\d+)_(\d+)h(\d\d)/.exec(version);
  if (!m) return version;
  const d = new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
  return `${d.toLocaleDateString("fr-FR", { day: "numeric", month: "short" })}, ${d.getHours()} h ${m[5]}`;
};

/** D'un travail livré à une adresse https (audit E9). Deux temps : ce qui partirait, puis ton accord dans la Garde. */
export function MettreEnLigne({ travail }: { travail: TravailFactory }) {
  return <Repli key={travail.id} titre="Mettre en ligne" note="une adresse à ouvrir ou à partager"><Formulaire travail={travail} /></Repli>;
}

function Formulaire({ travail }: { travail: TravailFactory }) {
  const qc = useQueryClient();
  const { setActiveView } = useCockpitStore();
  const [nom, setNom] = useState(travail.titre.slice(0, 40));
  const [portee, setPortee] = useState<PorteeSite>("appareils");
  const examen = useQuery({ queryKey: [...CLE_SITES, "examen", travail.id], queryFn: () => sitesClient.examiner(travail.id), retry: false });
  const publier = useMutation({
    mutationFn: () => sitesClient.publier({ travail: travail.id, nom, portee }),
    onSuccess: (r) => {
      if (r.sites) qc.setQueryData(CLE_SITES, { sites: r.sites });
      void qc.invalidateQueries({ queryKey: CLE_APPROBATIONS_AEGIS });
    },
  });
  const e = examen.data;
  if (examen.isError) return <p role="alert" className="text-corps text-hermes-alarm">Lecture impossible : {(examen.error as Error).message}</p>;
  if (!e) return <p role="status" className="text-corps text-hermes-muted">Lecture du site…</p>;
  if (e.raison) return <p className="text-corps text-hermes-muted">{e.raison}.</p>;
  const r = publier.data;
  return (
    <form className="max-w-xl space-y-3 py-2" onSubmit={(x) => { x.preventDefault(); publier.mutate(); }}>
      <label className="block text-corps text-hermes-muted">Nom du site, repris dans l&apos;adresse
        <input className="b-champ mt-1 w-full" value={nom} maxLength={40} onChange={(x) => { setNom(x.target.value); publier.reset(); }} /></label>
      <div>
        <Segment<PorteeSite> label="Qui peut l'ouvrir" valeur={portee} onChange={(p) => { setPortee(p); publier.reset(); }}
          options={(["appareils", "internet"] as const).map((id) => ({ id, label: QUI[id] }))} />
        <p className="mt-1 text-petit text-hermes-muted">{portee === "appareils" ? "Ton PC et ton téléphone, par Tailscale. Personne d'autre." : "N'importe qui avec l'adresse, tant que ton PC est allumé."}</p>
      </div>
      <p className="text-corps text-hermes-text">{pluriel(e.fichiers ?? 0, "fichier")}, {((e.octets ?? 0) / 1e6).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Mo.</p>
      {[...(e.bloquants ?? []), ...(e.alertes ?? [])].map((x) => <p key={x} className={`text-corps ${e.bloquants?.includes(x) ? "text-hermes-alarm" : "text-hermes-gold"}`}>{x}.</p>)}
      <Bouton type="submit" variante="p" disabled={!e.possible || !nom.trim() || publier.isPending}>
        {publier.isPending ? "Envoi…" : r?.statut === "accord" ? "J'ai accepté, mettre en ligne" : "Demander la mise en ligne"}</Bouton>
      {publier.isError ? <p role="alert" className="text-corps text-hermes-alarm">{(publier.error as Error).message}</p> : null}
      {r?.statut === "accord" ? <p role="status" className="text-corps text-hermes-text">Rien n&apos;est en ligne : ta réponse est attendue dans la{" "}
        <button type="button" className="text-hermes-sodium underline underline-offset-4" onClick={() => setActiveView("garde")}>Garde</button>.</p> : null}
      {r?.statut === "refuse" ? <p role="alert" className="text-corps text-hermes-alarm">Refusé : {r.raison}</p> : null}
      {r?.statut === "en_ligne" ? <p role="status" className="text-corps text-hermes-text">En ligne : <Adresse url={r.adresse ?? ""} /></p> : null}
    </form>
  );
}

const Adresse = ({ url }: { url: string }) => <a className="break-all text-hermes-sodium underline-offset-4 hover:underline" href={url} target="_blank" rel="noreferrer">{url.replace(/^https:\/\//, "")}</a>;

/** Tout ce qui est en ligne en ce moment. Absent tant que rien ne l'est : un écran vide n'apprend rien. */
export function SitesEnLigne() {
  const sites = useSites().data?.sites ?? [];
  if (!sites.length) return null;
  return (
    <Repli titre="Sites en ligne" note={sites.some((s) => s.portee === "internet") ? `${sites.length}, dont ${sites.filter((s) => s.portee === "internet").length} public` : String(sites.length)}>
      <ul className="space-y-3 py-2">{sites.map((s) => <Site key={s.site} s={s} />)}</ul>
    </Repli>
  );
}

function Site({ s }: { s: SiteDTO }) {
  const qc = useQueryClient();
  const poser = { onSuccess: (d: { sites: SiteDTO[] }) => qc.setQueryData(CLE_SITES, d) };
  const revenir = useMutation({ mutationFn: (v: string) => sitesClient.revenir(s.site, v), ...poser });
  const retirer = useMutation({ mutationFn: () => sitesClient.retirer(s.site), ...poser });
  const [sur, setSur] = useState(false);
  const erreur = (revenir.error ?? retirer.error) as Error | null;
  return (
    <li className="space-y-1.5 border-b border-hermes-border pb-3">
      <p className="text-corps text-hermes-text"><b className="font-medium">{s.site}</b> · {QUI[s.portee]}</p>
      <Adresse url={s.adresse} />
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label={`Version servie de ${s.site}`} className="b-champ" value={s.servie ?? ""} disabled={revenir.isPending || s.versions.length < 2} onChange={(e) => revenir.mutate(e.target.value)}>
          {s.versions.map((v, i) => <option key={v} value={v}>{i ? "Revenir au " : "Dernière version, "}{quand(v)}</option>)}
        </select>
        {sur ? <><Bouton petit variante="a" disabled={retirer.isPending} onClick={() => retirer.mutate()}>Confirmer le retrait</Bouton><Bouton petit variante="f" onClick={() => setSur(false)}>Garder</Bouton></>
          : <Bouton petit variante="f" onClick={() => setSur(true)}>Retirer</Bouton>}
      </div>
      {erreur ? <p role="alert" className="text-corps text-hermes-alarm">{erreur.message}</p> : null}
    </li>
  );
}
