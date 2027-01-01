"use client";

import { useState } from "react";
import { Bouton } from "@/components/braise";
import { useAllerAuTableau } from "@/features/atelier/canevas";
import { useBancArreter, useBancNuit } from "@/hooks/use-banc";
import { nomModele, pluriel } from "@/lib/noms";
import type { BancPasseDTO, BancVueDTO } from "@/services/client";
import { messageDe } from "./choisir-role";
import { AXES, NOM_AXE } from "./nuee-logique";
import { RubanDeNuit } from "./nuee-modeles";
import nuees from "./nuee-modeles.module.css";

const heure = (h: number) => { const m = Math.round((h % 1) * 60); return m ? `${Math.floor(h)} h ${String(m).padStart(2, "0")}` : `${Math.floor(h)} h`; };
const deNuit = (p: BancPasseDTO) => p.genre === "profil" && !!p.options.jusqu_a;

/** Ce qu'il reste à mesurer d'un modèle, en mots. */
export function resteDe(v: BancVueDTO, tag: string): string {
  const r = v.reste?.[tag] ?? [], images = r.length === 1 && r[0] === "vision";
  const l = AXES.filter((a) => r.includes(a)).map((a) => NOM_AXE[a].toLowerCase());
  const agent = v.agent?.[tag] == null && !images;
  return [l.length === AXES.length || l.length === AXES.length - 1 && !r.includes("vision") ? "toutes les notes" : l.join(", "), agent ? "essai des outils de l'agent" : ""].filter(Boolean).join(", ") || "tout est mesuré";
}

/** Les bancs de cette nuit : on choisit, on lance. L'opérateur décide de chaque nuit, rien ne repart seul le lendemain. */
export function BancsDeNuit({ v }: { v: BancVueDTO }) {
  const lancer = useBancNuit();
  const arreter = useBancArreter();
  const tags = Object.keys(v.reste ?? {});
  const aFaire = tags.filter((t) => resteDe(v, t) !== "tout est mesuré");
  const [choix, setChoix] = useState<Record<string, boolean>>({});
  const choisis = tags.filter((t) => choix[t] ?? aFaire.includes(t));
  const enFile = v.passes.filter((p) => deNuit(p) && (p.statut === "en_attente" || p.statut === "en_cours"));
  const fin = heure(v.nuit[1]);
  return (
    <section id="bancs-de-nuit" className={`${nuees.carte} ${nuees.nuit} space-y-3`} aria-label="Les bancs de cette nuit">
      <h2 className="text-titre font-semibold text-hermes-text-bright">Les bancs de cette nuit</h2>
      {enFile.length ? (
        <>
          <p className="text-corps text-hermes-text" role="status">
            {(enFile[0].options.des ?? 0) * 1000 > Date.now() ? `Prévus à minuit, arrêt à ${fin}` : `Lancés, arrêt à ${fin}`} : {enFile.slice().reverse().map((p) => nomModele(p.modeles[0])).join(", ")}.
          </p>
          <RubanDeNuit parts={enFile.length} />
          <p className="text-corps text-hermes-muted">Le chat et le briefing passent devant. Ce qui est mesuré est gardé.</p>
          <Bouton disabled={arreter.isPending} onClick={() => { for (const p of enFile) arreter.mutate(p.id); }}>Tout arrêter</Bouton>
        </>
      ) : (
        <>
          <p className="text-corps text-hermes-muted">Lancés le soir, ils partent tout de suite ; en journée, ils attendent minuit. Arrêt à {fin} pour laisser la carte au briefing. Ce qui est déjà mesuré est gardé.</p>
          <RubanDeNuit parts={choisis.length} />
          <div>
            {tags.map((t) => (
              <label key={t} className="text-corps text-hermes-text" title={t}>
                <input type="checkbox" checked={choisis.includes(t)} onChange={(e) => { const coche = e.target.checked; setChoix((c) => ({ ...c, [t]: coche })); }} />
                <span>{nomModele(t)}</span><small>{resteDe(v, t)}</small>
              </label>
            ))}
          </div>
          <Bouton variante="p" disabled={!choisis.length || lancer.isPending} onClick={() => lancer.mutate(choisis)}>Lancer {pluriel(choisis.length, "modèle")} cette nuit</Bouton>
        </>
      )}
      {lancer.isError ? <p role="alert" className="text-corps text-hermes-alarm">Pas lancé : {messageDe(lancer.error)}</p> : null}
    </section>
  );
}

/** Ce que la dernière nuit a donné. */
export function AuMatin({ v }: { v: BancVueDTO }) {
  const aller = useAllerAuTableau();
  const finies = v.passes.filter((p) => deNuit(p) && p.fini_le && p.commence_le);
  const derniere = Math.max(0, ...finies.map((p) => p.options.jusqu_a ?? 0));
  const cette = finies.filter((p) => p.options.jusqu_a === derniere).reverse();
  const mieux = v.roles.filter((r) => r.conseil?.etat === "mieux").length;
  return (
    <section className={`${nuees.carte} space-y-3`} aria-label="Au matin">
      <h2 className="text-titre font-semibold text-hermes-text-bright">Au matin</h2>
      {cette.length ? (
        <>
          <p className="text-corps text-hermes-muted">Nuit du {new Date(derniere * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}</p>
          <ul className={`${nuees.usages} text-corps text-hermes-text`}>
            {cette.map((p) => {
              const r = resteDe(v, p.modeles[0]);
              return <li key={p.id} data-moins={p.statut !== "terminee"}>{nomModele(p.modeles[0])} : {p.statut === "echouee" ? `panne, ${p.message}` : r === "tout est mesuré" ? "mesures finies" : `il reste ${r}`}</li>;
            })}
          </ul>
        </>
      ) : <p className="text-corps text-hermes-muted">Rien encore. Après une nuit de bancs, le résultat de chaque modèle s&apos;écrit ici.</p>}
      <p className="text-corps text-hermes-text">{mieux ? `${pluriel(mieux, "rôle a", "rôles ont")} un meilleur modèle au banc.` : "Aucun rôle n'a de modèle nettement meilleur."}</p>
      {aller && <Bouton petit onClick={() => aller("roles")}>Voir les conseils</Bouton>}
    </section>
  );
}
