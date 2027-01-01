"use client";

/** Les outils que l'agent rate, par modèle. Un appel mal écrit est la faute du modèle, une erreur celle de l'outil ou de la demande,
 *  un refus celle de personne : les trois ne se réparent pas au même endroit, ils ne s'additionnent donc pas en silence. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { outilsAgentClient, type EchecOutil } from "@/services/outils-agent-client";
import { Chargement, Erreur, Replie, quand } from "./garde-ui";

const PERIODES = [1, 7, 30] as const;

export function resumeEchecs(d?: { appels: number; rates: number; absent?: boolean }): string {
  if (!d) return "";
  if (d.absent || !d.appels) return "aucun appel";
  return `${d.rates} sur ${d.appels}`;
}

export function EchecsOutils() {
  const [jours, setJours] = useState<number>(7);
  const q = useQuery({ queryKey: ["garde", "echecs-outils", jours], queryFn: () => outilsAgentClient.echecsOutils(jours), staleTime: 60_000, retry: false });
  return (
    <Replie titre="Outils en échec" resume={resumeEchecs(q.data)}>
      <div role="group" aria-label="Période" className="mb-3 flex gap-4">
        {PERIODES.map((n) => (
          <button key={n} type="button" aria-pressed={jours === n} onClick={() => setJours(n)}
            className={`min-h-10 text-corps ${jours === n ? "text-hermes-text-bright underline underline-offset-4" : "text-hermes-muted"}`}>
            {n === 1 ? "Un jour" : `${n} jours`}
          </button>
        ))}
      </div>
      {q.isLoading ? <Chargement quoi="lecture des appels" /> : q.error ? <Erreur quoi="Les échecs d'outils" erreur={q.error} /> : null}
      {q.data && !q.data.lignes.length ? <p className="text-corps text-hermes-muted">Aucun outil en échec sur la période.</p> : null}
      <ul>{q.data?.lignes.map((l) => <Ligne key={`${l.outil} ${l.modele}`} l={l} />)}</ul>
    </Replie>
  );
}

function Ligne({ l }: { l: EchecOutil }) {
  const rates = l.mal_ecrit + l.erreur;
  const details = [l.mal_ecrit ? `${l.mal_ecrit} mal écrits` : "", l.erreur ? `${l.erreur} en erreur` : "", l.refuse ? `${l.refuse} refusés` : ""].filter(Boolean);
  return (
    <li className="border-t border-[var(--line)] py-2.5 first:border-t-0">
      <p className="flex flex-wrap items-baseline justify-between gap-x-3">
        <b className="break-all font-semibold text-hermes-text-bright">{l.outil}</b>
        <span className="num text-corps text-hermes-text">{rates} / {l.appels}</span>
      </p>
      <p className="text-petit text-hermes-muted">{l.modele}{" · "}{details.join(", ")}{l.dernier ? ` · ${quand(l.dernier * 1000)}` : ""}</p>
      {l.raison ? <p className="mt-0.5 break-words text-petit text-hermes-text">{l.raison}</p> : null}
    </li>
  );
}
