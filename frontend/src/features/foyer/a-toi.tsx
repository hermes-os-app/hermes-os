"use client";

import type { ReactNode } from "react";
import { useApproveAction, useRejectAction } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import type { AttenteDTO, LigneAttenteDTO } from "@/services/api/attente";
import { pluriel } from "@/lib/noms";
import s from "@/components/braise/scene.module.css";

/** Tout ce qui t'attend, en une liste (E4, 2026-12-23). Les demandes vivaient à cinq endroits ; le Foyer en comptait un
 *  et affichait « 0 à décider » pendant que l'Atelier en gardait dix-huit. Même liste que le téléphone
 *  (`backend/mobile/attente.py`).
 *
 *  Seule une demande d'Aegis se tranche ici, pour une action et une fois : la carte complète reste dans Garde. */
const SOURCES: Record<string, string> = {
  aegis: "Accord", atelier: "Atelier", arsenal: "Arsenal", memoire: "Mémoire", maj: "Mises à jour", studio: "Studio", panne: "Hermes OS",
};

export function depuis(s: number | null): string {
  if (!s) return "";
  const min = Math.max(0, Math.round((Date.now() / 1000 - s) / 60));
  if (min < 60) return `depuis ${Math.max(1, min)} min`;
  return min < 48 * 60 ? `depuis ${Math.round(min / 60)} h` : `depuis ${Math.round(min / 1440)} jours`;
}

/** Les gestes d'une demande : les mêmes dans la liste et dans le panneau de la journée. */
export function Gestes({ l }: { l: LigneAttenteDTO }) {
  const ouvrir = useCockpitStore((x) => x.setActiveView);
  const autoriser = useApproveAction();
  const refuser = useRejectAction();
  const occupe = autoriser.isPending || refuser.isPending;
  const erreur = (autoriser.error ?? refuser.error) as Error | null;
  return (
    <>
      <div className={s.rang}>
        {l.decision ? (
          <>
            <button className="b-bouton p" disabled={occupe} onClick={() => autoriser.mutate({ id: l.cible })}>Autoriser une fois</button>
            <button className="b-bouton" disabled={occupe} onClick={() => refuser.mutate({ id: l.cible })}>Refuser</button>
          </>
        ) : null}
        <button className={s.lien} aria-label={`${l.decision ? "Voir le détail" : "Ouvrir"} : ${l.titre}`} onClick={() => ouvrir(l.vue || "dashboard", l.onglet || null)}>{l.decision ? "Voir le détail" : "Ouvrir"}</button>
      </div>
      {erreur ? <p role="alert" className={`${s.note} ${s.mal}`}>{erreur.message}</p> : null}
    </>
  );
}

function Ligne({ l }: { l: LigneAttenteDTO }) {
  return (
    <li className={s.li} data-ton={l.urgence === "maintenant" ? "vif" : undefined} data-attente={l.source} style={l.decision ? { gridTemplateColumns: "minmax(0, 1fr)" } : undefined}>
      <div className="min-w-0"><p title={l.titre}>{l.titre}</p><small>{[SOURCES[l.source] ?? l.source, l.detail, depuis(l.depuis)].filter(Boolean).join(" · ")}</small></div>
      <div><Gestes l={l} /></div>
    </li>
  );
}

export function AToi({ liste, erreur, children }: { liste: AttenteDTO | undefined; erreur: boolean; children?: ReactNode }) {
  const lignes = liste?.lignes ?? [];
  const presse = lignes.filter((l) => l.urgence !== "plus_tard");
  const plusTard = lignes.filter((l) => l.urgence === "plus_tard");
  return (
    <section aria-label="Ce qui t'attend">
      <h2>À toi</h2>
      {erreur ? <p role="alert" className={`${s.note} ${s.mal} mt-3`}>Liste illisible. Garde, Atelier et Arsenal gardent chacun la leur.</p>
        : !liste ? <p className={`${s.note} mt-3`}>Lecture…</p>
        : presse.length === 0 ? <p className="mt-3 text-corps text-hermes-text">Rien de pressé.</p>
        : <ul>{presse.map((l) => <Ligne key={l.id} l={l} />)}</ul>}
      {liste?.illisibles.length ? (
        <p role="alert" className={`${s.note} ${s.mal} mt-2`}>Non lu : {liste.illisibles.join(", ")}. Il peut y manquer une demande.</p>
      ) : null}
      {plusTard.length ? (
        <details className={`${s.plus} mt-1`} open={!presse.length}>
          <summary>Quand tu veux · {pluriel(plusTard.length, "sujet")}</summary>
          <ul>{plusTard.map((l) => <Ligne key={l.id} l={l} />)}</ul>
        </details>
      ) : null}
      {children}
    </section>
  );
}
