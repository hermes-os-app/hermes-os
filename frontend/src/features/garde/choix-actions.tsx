"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { confianceClient, type ChoixAction } from "@/services/api/confiance";
import { pluriel } from "@/lib/noms";
import { CLASSE_CHAMP, Chargement, Erreur, messageErreur } from "./garde-ui";

/** Toujours, demander ou jamais : une ligne par action du chat, et les dossiers où il n'entre pas. */

const CLE = ["choix-actions"];
const DOMAINES: Record<string, string> = { factory: "Atelier", chat: "Dialogue", arsenal: "Arsenal", automatismes: "Automatismes", routines: "Routines", studio: "Studio",
  amelioration: "Améliorer Hermes OS", fichiers: "Fichiers hors du projet", applications: "Applications du PC", quotidien: "Quotidien", maison: "Maison" };

const interdites = (n: number) => (n ? pluriel(n, "interdite") : "aucune interdite");

export function ChoixActions() {
  const qc = useQueryClient();
  const { data, isPending, error } = useQuery({ queryKey: CLE, queryFn: confianceClient.choix });
  const poser = { onSuccess: (d: unknown) => qc.setQueryData(CLE, d) };
  const choisir = useMutation({ mutationFn: (x: { action: string; choix: ChoixAction }) => confianceClient.choisir(x.action, x.choix), ...poser });
  const interdire = useMutation({ mutationFn: confianceClient.interdire, ...poser });
  const permettre = useMutation({ mutationFn: confianceClient.permettre, ...poser });
  const [chemin, setChemin] = useState("");
  if (isPending) return <Chargement quoi="Lecture de tes choix" />;
  if (!data) return <Erreur quoi="Choix illisibles" erreur={error} />;
  const rate = choisir.error ?? interdire.error ?? permettre.error;
  const domaines = [...new Set(data.actions.map((a) => a.action.split(".")[0]))];
  return (
    <div>
      {rate ? <p role="alert" className="mb-2 text-corps text-[var(--alarm)]">{messageErreur(rate)}</p> : null}
      {domaines.map((d) => (
        <details key={d} className="border-t border-[var(--line)] py-2">
          <summary className="min-h-[32px] cursor-pointer text-corps text-hermes-text-bright">{DOMAINES[d] ?? d}
            <span className="text-hermes-muted"> · {interdites(data.actions.filter((a) => a.action.startsWith(`${d}.`) && a.choix === "jamais").length)}</span>
          </summary>
          <ul>
            {data.actions.filter((a) => a.action.startsWith(`${d}.`)).map((a) => (
              <li key={a.action} className="flex min-h-[44px] flex-wrap items-center gap-3 py-1">
                <span className="min-w-0 flex-1 basis-[220px] text-corps text-hermes-text">{a.nom}</span>
                <select aria-label={a.nom} className={CLASSE_CHAMP} value={a.choix} disabled={choisir.isPending}
                  onChange={(e) => choisir.mutate({ action: a.action, choix: e.target.value as ChoixAction })}>
                  {!a.grave && <option value="toujours">Toujours</option>}
                  <option value="demander">Demander</option>
                  <option value="jamais">Jamais</option>
                </select>
              </li>
            ))}
          </ul>
        </details>
      ))}
      <h4 className="mb-1.5 mt-5 text-corps font-semibold text-hermes-text-bright">Dossiers interdits</h4>
      {data.dossiers.length === 0 ? <p className="text-corps text-hermes-muted">Aucun. L&apos;assistant ne lit ni n&apos;écrit rien dans un dossier de cette liste.</p> : (
        <ul>{data.dossiers.map((x) => (
          <li key={x} className="flex min-h-[44px] flex-wrap items-center gap-3 border-t border-[var(--line)] py-1">
            <span className="min-w-0 flex-1 break-all text-corps text-hermes-text">{x}</span>
            <Bouton petit variante="f" disabled={permettre.isPending} onClick={() => permettre.mutate(x)}>Retirer</Bouton>
          </li>))}
        </ul>
      )}
      <form className="mt-2.5 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (chemin.trim()) interdire.mutate(chemin.trim(), { onSuccess: () => setChemin("") }); }}>
        <input value={chemin} onChange={(e) => setChemin(e.target.value)} spellCheck={false} placeholder="Chemin complet du dossier" aria-label="Dossier à interdire" className={`${CLASSE_CHAMP} min-w-[180px] flex-1`} />
        <Bouton type="submit" disabled={!chemin.trim() || interdire.isPending}>Interdire</Bouton>
      </form>
    </div>
  );
}
