"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { studioClient, type NuitResumeeDTO } from "@/services/api/studio";
import { nomLisible } from "./assistant";
import { Erreur } from "./champs";
import { Dialogue } from "./dialogue";

const VU = "hermes.studio.nuit-vue";
const lu = () => { try { return window.localStorage.getItem(VU) ?? ""; } catch { return ""; } };
const heure = (t: number) => new Date(t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
const s = (n: number) => (n > 1 ? "s" : "");

function Detail({ r, onProjet, onFermer }: { r: NuitResumeeDTO; onProjet: (p: string) => void; onFermer: () => void }) {
  const qc = useQueryClient();
  const relancer = useMutation({ mutationFn: (i: string) => studioClient.relancerPlan(i), onSettled: () => void qc.invalidateQueries({ queryKey: ["studio", "night"] }) });
  const envoyer = useMutation({
    mutationFn: async () => { const p = await studioClient.plancheDeNuit(); if (!p.success || !p.planche) throw new Error(p.error || "pas de planche"); return studioClient.telegram(p.planche); },
  });
  const projets = [...new Set(r.finis.map((f) => f.projet))];
  return (
    <Dialogue titre={`Depuis ${heure(r.depuis)}, hier soir`} large onFermer={onFermer} pied={r.finis.length ? <Bouton disabled={envoyer.isPending} onClick={() => envoyer.mutate()}>{envoyer.isPending ? "Envoi…" : "Envoyer la planche sur mon téléphone"}</Bouton> : undefined}>
      <p>{r.finis.length} rendu{s(r.finis.length)} fini{s(r.finis.length)} en {r.minutes} min de carte, {r.echecs.length} échec{s(r.echecs.length)}.</p>
      {envoyer.data && <p role="status" className="st-note">{envoyer.data.envoye ? "La planche est sur ton téléphone." : `Pas envoyée : ${envoyer.data.raison}`}</p>}
      <Erreur texte={envoyer.error?.message ?? relancer.error?.message ?? (relancer.data && !relancer.data.success ? relancer.data.error : null)} />
      {r.echecs.length > 0 && <section className="st-echecs"><h3>À reprendre</h3>
        <ul>{r.echecs.map((e) => <li key={e.identifiant}><div><b>{nomLisible(e.identifiant)}</b>{e.projet ? ` · ${e.projet}` : ""}<small>{e.raison}</small></div>
          <Bouton petit aria-label={`Relancer ${e.identifiant}`} disabled={relancer.isPending} onClick={() => relancer.mutate(e.identifiant)}>Relancer</Bouton></li>)}</ul>
        {relancer.data?.success && <p role="status" className="text-hermes-arc">Relancé : {relancer.data.identifiants?.join(", ")}</p>}</section>}
      {projets.map((p) => (
        <section key={p || "-"}>
          <h3 className="st-titre-projet">{p || "Sans projet"} <Bouton petit onClick={() => onProjet(p)}>Ouvrir ce projet</Bouton></h3>
          <ul className="st-vignettes">
            {r.finis.filter((f) => f.projet === p).map((f) => (
              <li key={f.fichier}><a href={studioClient.fichierUrl(f.fichier)} target="_blank" rel="noreferrer" aria-label={`Ouvrir ${nomLisible(f.identifiant)}`}>
                <img src={studioClient.vignetteUrl(f.fichier)} alt="" loading="lazy" /><b>{nomLisible(f.identifiant)}</b>
                <small>{f.titre || "Rendu"} · {heure(f.le)}</small>
                {f.a_regarder ? <small className="text-hermes-gold">{f.a_regarder} point{s(f.a_regarder)} à regarder</small> : f.verdict !== "absent" ? <small>jugé</small> : null}</a></li>
            ))}
          </ul>
        </section>
      ))}
    </Dialogue>
  );
}

/** Une ligne en haut du Studio quand la nuit a donné quelque chose, jusqu'à ce qu'on l'ait lue (audit D9, 2026-12-23). */
export function ResumeDeNuit({ onProjet }: { onProjet: (p: string) => void }) {
  const { data: r } = useQuery({ queryKey: ["studio", "nuit-resumee"], queryFn: () => studioClient.nuitResumee(), staleTime: 300000, retry: false });
  const [ouvert, setOuvert] = useState(false);
  const [vu, setVu] = useState(lu);
  if (!r?.success || (!r.finis.length && !r.echecs.length)) return null;
  // Un rendu de plus dans la journée ne ramène pas la ligne : elle parle de la nuit.
  const marque = String(r.depuis);
  const lire = () => { try { window.localStorage.setItem(VU, marque); } catch { /* navigation privée : la ligne reviendra */ } setVu(marque); };
  return <>
    {vu !== marque && (
      <div className="st-avis st-nuit" role="status">
        <p>{r.texte}</p>
        <Bouton petit variante="p" onClick={() => setOuvert(true)}>Voir</Bouton>
        <Bouton petit onClick={lire}>J&apos;ai vu</Bouton>
      </div>
    )}
    {ouvert && <Detail r={r} onFermer={() => { setOuvert(false); lire(); }} onProjet={(p) => { setOuvert(false); lire(); onProjet(p); }} />}
  </>;
}
