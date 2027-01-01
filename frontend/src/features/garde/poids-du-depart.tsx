"use client";

/** Ce que le modèle lit avant le premier mot de l'opérateur. Une compétence se range pour le chat seulement : elle reste
 *  installée et les missions la voient toujours. Une ligne du tableau est une taille, jamais le texte des consignes. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { assistantClient } from "@/services/api/assistant";
import { outilsAgentClient, type Depart } from "@/services/outils-agent-client";
import { Chargement, Erreur, Replie, quand } from "./garde-ui";

const nombre = (n: number) => n.toLocaleString("fr-FR");

/** Jamais ouvertes, et on le sait : une base illisible (`null`) ne vaut pas « jamais ». */
export const jamaisOuvertes = (d?: Depart) =>
  (d?.pesee?.competences ?? []).filter((c) => c.ouvertures === 0 && !d?.rangees.includes(c.nom)).map((c) => c.nom);

export function PoidsDuDepart() {
  const cache = useQueryClient();
  const q = useQuery({ queryKey: ["garde", "depart"], queryFn: outilsAgentClient.depart, staleTime: 60_000, retry: false });
  const ranger = useMutation({
    mutationFn: ({ noms, rangee }: { noms: string[]; rangee: boolean }) => outilsAgentClient.rangerCompetences(noms, rangee),
    onSuccess: () => cache.invalidateQueries({ queryKey: ["garde", "depart"] }),
  });
  const p = q.data?.pesee;
  const oubliees = jamaisOuvertes(q.data);
  return (
    <Replie titre="Ce que pèse le départ" resume={p ? `${nombre(p.total)} jetons` : ""}>
      {q.isLoading ? <Chargement quoi="lecture de la dernière pesée" /> : q.error ? <Erreur quoi="Le poids du départ" erreur={q.error} /> : null}
      {q.data && !p ? <p className="text-corps text-hermes-muted">Pas encore pesé : ouvre une conversation et envoie un message.</p> : null}
      {p ? (
        <>
          <p className="mb-3 text-corps text-hermes-muted">Lu par {p.modele} avant ton premier mot. Pesé {quand(p.a * 1000)}, à quelques pour cent près.</p>
          <Bloc titre="Les outils" total={p.jetons_outils} lignes={p.outils.map((o) => [o.nom.replace("mcp__hermes_ollama__", ""), o.jetons])} />
          <Bloc titre="La consigne de Hermes Agent" total={p.jetons_consigne_agent} lignes={p.consigne_agent.map((m) => [m.titre, m.jetons])} />
          <Bloc titre="La consigne de Hermes OS" total={p.jetons_consigne_hermes_os} lignes={p.consigne_hermes_os.map((m) => [m.titre, m.jetons])} />
          <details className="border-t border-[var(--line)] py-1">
            <summary className="flex min-h-10 cursor-pointer items-center justify-between gap-3 text-corps text-hermes-text-bright">
              <span>Les compétences annoncées ({p.competences.length})</span><span className="num">{nombre(p.jetons_competences)}</span>
            </summary>
            {oubliees.length ? (
              <button type="button" disabled={ranger.isPending} onClick={() => ranger.mutate({ noms: oubliees, rangee: true })}
                className="my-2 min-h-10 text-left text-corps text-hermes-text-bright underline underline-offset-4">
                Ranger les {oubliees.length} jamais ouvertes en {q.data?.jours} jours
              </button>
            ) : null}
            <ul>
              {p.competences.map((c) => {
                const rangee = !!q.data?.rangees.includes(c.nom);
                return (
                  <li key={c.nom} className="flex min-h-10 items-center justify-between gap-3 text-corps">
                    <span className={`min-w-0 break-words ${rangee ? "text-hermes-muted line-through" : "text-hermes-text"}`}>
                      {c.nom} <span className="text-petit text-hermes-muted">{c.ouvertures === null ? "" : c.ouvertures ? `ouverte ${c.ouvertures} fois` : "jamais ouverte"}</span>
                    </span>
                    <button type="button" disabled={ranger.isPending} aria-label={`${rangee ? "Remettre" : "Ranger"} ${c.nom}`}
                      onClick={() => ranger.mutate({ noms: [c.nom], rangee: !rangee })} className="min-h-10 shrink-0 text-hermes-text underline underline-offset-4">
                      {rangee ? "Remettre" : "Ranger"}
                    </button>
                  </li>
                );
              })}
            </ul>
          </details>
          <ConsignesRetenues />
          <RangeesAbsentes d={q.data!} onRemettre={(nom) => ranger.mutate({ noms: [nom], rangee: false })} />
          {ranger.error ? <Erreur quoi="Le rangement" erreur={ranger.error} /> : null}
          <p className="mt-2 text-petit text-hermes-muted">Ranger une compétence vaut pour le chat, à la prochaine conversation. Elle reste installée.</p>
        </>
      ) : null}
    </Replie>
  );
}

/** Les consignes retenues : lues à chaque conversation, elles s'accumulent. Deux qui se ressemblent se voient côte à côte. */
function ConsignesRetenues() {
  const cache = useQueryClient();
  const q = useQuery({ queryKey: ["assistant", "corrections", ""], queryFn: () => assistantClient.corrections(""), staleTime: 60_000, retry: false });
  const oublier = useMutation({ mutationFn: assistantClient.oublier, onSuccess: () => cache.invalidateQueries({ queryKey: ["assistant", "corrections"] }) });
  const [sur, setSur] = useState("");
  const liste = [...(q.data?.corrections ?? [])].sort((a, b) => a.texte.localeCompare(b.texte, "fr"));
  if (!liste.length) return null;
  return (
    <details className="border-t border-[var(--line)] py-1">
      <summary className="flex min-h-10 cursor-pointer items-center justify-between gap-3 text-corps text-hermes-text-bright">
        <span>Tes consignes retenues ({liste.length})</span><span className="num">{nombre(Math.round(liste.reduce((n, c) => n + c.texte.length, 0) / 3))}</span>
      </summary>
      <ul>{liste.map((c) => (
        <li key={c.id} className="flex items-start justify-between gap-3 py-1 text-corps text-hermes-text">
          <span className="min-w-0 break-words pt-2">{c.texte}{c.projet_id ? <span className="text-petit text-hermes-muted"> (un projet)</span> : null}</span>
          <button type="button" disabled={oublier.isPending} aria-label={`${sur === c.id ? "Confirmer : oublier" : "Oublier"} ${c.texte}`}
            onClick={() => { if (sur === c.id) oublier.mutate(c.id); else setSur(c.id); }} className="min-h-10 shrink-0 underline underline-offset-4">{sur === c.id ? "Oublier pour de bon" : "Oublier"}</button>
        </li>
      ))}</ul>
      {oublier.error ? <Erreur quoi="L'oubli" erreur={oublier.error} /> : null}
    </details>
  );
}

/** Rangées avant la dernière pesée : elles n'y figurent plus, il faut pouvoir les retrouver. */
function RangeesAbsentes({ d, onRemettre }: { d: Depart; onRemettre: (nom: string) => void }) {
  const absentes = d.rangees.filter((n) => !d.pesee?.competences.some((c) => c.nom === n));
  if (!absentes.length) return null;
  return (
    <details className="border-t border-[var(--line)] py-1">
      <summary className="flex min-h-10 cursor-pointer items-center text-corps text-hermes-text-bright">Rangées ({absentes.length})</summary>
      <ul>{absentes.map((n) => (
        <li key={n} className="flex min-h-10 items-center justify-between gap-3 text-corps text-hermes-muted">
          <span className="min-w-0 break-words">{n}</span>
          <button type="button" aria-label={`Remettre ${n}`} onClick={() => onRemettre(n)} className="min-h-10 text-hermes-text underline underline-offset-4">Remettre</button>
        </li>
      ))}</ul>
    </details>
  );
}

function Bloc({ titre, total, lignes }: { titre: string; total: number; lignes: [string, number][] }) {
  return (
    <details className="border-t border-[var(--line)] py-1">
      <summary className="flex min-h-10 cursor-pointer items-center justify-between gap-3 text-corps text-hermes-text-bright">
        <span>{titre}</span><span className="num">{nombre(total)}</span>
      </summary>
      <ul>{lignes.map(([nom, n], i) => (
        <li key={`${nom}${i}`} className="flex justify-between gap-3 py-1 text-corps text-hermes-text"><span className="min-w-0 break-words">{nom}</span><span className="num shrink-0 text-hermes-muted">{nombre(n)}</span></li>
      ))}</ul>
    </details>
  );
}
