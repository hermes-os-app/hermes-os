"use client";

/** Arsenal › Agents — qui sont-ils, que font-ils, que savent-ils faire. Tout vient du registre réel (`GET /agents`), des
 *  statistiques d'exécution et des messages de collaboration : ni frise d'activité ni compteur « du jour » n'est inventé,
 *  le backend n'en porte pas. */
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bouton, Fissure, Pt } from "@/components/braise";
import { nomAgent } from "@/features/atelier/noms";
import { Deux, Repli, Tableau, styles } from "@/features/atelier/pieces";
import { useAgents, useCollaborationMessages, useExecutionStatistics } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { nomModele, pluriel } from "@/lib/noms";
import { agentsClient } from "@/services/client";
import type { Agent, CollaborationMessage } from "@/types/hermes";
import { demandesRecues, libelleEtat, nomCapacite, resume, tauxMesure, ton } from "./agents-logique";

const capacites = (a: Agent) => a.capabilities.map(nomCapacite).join(", ") || "aucune capacité déclarée";

export function AgentsView() {
  const agents = useAgents();
  const stats = useExecutionStatistics();
  const messages = useCollaborationMessages();
  const { selectedAgentId, selectAgent } = useCockpitStore();
  const liste = agents.data ?? [];
  const choisi = liste.find((a) => a.id === selectedAgentId) ?? liste[0] ?? null;
  const sched = stats.data?.executor_stats?.scheduler;

  if (agents.isError) {
    return <p role="alert" className="text-corps text-hermes-alarm">Registre illisible : {(agents.error as Error).message}. Aucun agent n&apos;est supposé présent.</p>;
  }
  if (agents.isLoading) return <p className="text-corps text-hermes-muted">Lecture des agents…</p>;
  if (!liste.length) return <p className="text-corps text-hermes-muted">Aucun agent enregistré.</p>;
  return (
    <div className="space-y-5">
      <p className="text-lu text-hermes-text">{phrase(resume(liste))}</p>
      <Deux>
        <Tableau nom="Agents">
          <thead><tr><th scope="col">Agent</th><th scope="col">État</th><th scope="col" className={styles.n}>Tâches</th><th scope="col" className={`${styles.n} ${styles.secondaire}`}>Réussite</th></tr></thead>
          <tbody>
            {liste.map((a) => {
              const taux = tauxMesure(a);
              return (
                <tr key={a.id} data-choisi={choisi?.id === a.id}>
                  <th scope="row">
                    <button type="button" onClick={() => selectAgent(a.id)} aria-pressed={choisi?.id === a.id} title={a.name} className={styles.ligneBouton}>
                      {nomAgent(a.name)}<small className="block text-petit text-hermes-muted">{capacites(a)}</small>
                    </button>
                  </th>
                  <td><EtatAgent a={a} /></td>
                  <td className={styles.n}>{a.total_tasks || "aucune"}{a.failed_tasks ? <small className="block text-petit text-hermes-alarm">{pluriel(a.failed_tasks, "échec")}</small> : null}</td>
                  <td className={`${styles.n} ${styles.secondaire}`}>{taux == null ? "non mesuré" : `${taux.toFixed(0)} %`}</td>
                </tr>
              );
            })}
          </tbody>
        </Tableau>
        {choisi && <Fiche key={choisi.id} a={choisi} messages={messages.data ?? []} />}
      </Deux>
      {sched && (
        <p className="text-corps text-hermes-muted">
          Depuis le démarrage : {pluriel(sched.completed ?? 0, "tâche terminée", "tâches terminées")}, {sched.running ?? 0} en cours, {pluriel(sched.failed ?? 0, "échec")}.
        </p>
      )}
    </div>
  );
}

/** « 11 agents, aucun au travail. » ; un échec se nomme. */
function phrase(r: ReturnType<typeof resume>): string {
  const travail = r.occupes === 0 ? "aucun au travail" : `${r.occupes} au travail`;
  const suite = [r.enPause ? `${r.enPause} en pause` : "", r.arretes ? pluriel(r.arretes, "arrêté") : "", r.enEchec ? `${r.enEchec} en échec` : ""].filter(Boolean);
  const echecs = r.echecs.length ? ` Des tâches ont échoué chez ${r.echecs.map(nomAgent).join(", ")}.` : "";
  return `${pluriel(r.total, "agent")}, ${[travail, ...suite].join(", ")}.${echecs}`;
}

function EtatAgent({ a }: { a: Agent }) {
  const t = ton(a.status);
  return <span className={`flex items-center gap-2 whitespace-nowrap ${t === "v" ? "text-hermes-sodium" : t === "a" ? "text-hermes-alarm" : "text-hermes-text"}`}><Pt etat={t} />{libelleEtat(a.status)}</span>;
}

function Fiche({ a, messages }: { a: Agent; messages: CollaborationMessage[] }) {
  const qc = useQueryClient();
  const ouvrir = useCockpitStore((s) => s.setActiveView);
  const [confirmeArret, setConfirmeArret] = useState(false);
  const geste = useMutation({
    mutationFn: (g: "pause" | "start" | "stop") => agentsClient[g](a.id),
    onSuccess: () => { setConfirmeArret(false); qc.invalidateQueries({ queryKey: ["agents"] }); },
  });
  const recues = demandesRecues(messages, a.name);
  const enPause = a.status === "PAUSED" || a.status === "STOPPED";

  return (
    <section className="relative space-y-4" aria-label={`Fiche de ${nomAgent(a.name)}`}>
      {a.status === "FAILED" ? <Fissure /> : null}
      <div>
        <h3 className="text-titre font-medium text-hermes-text-bright" title={a.name}>{nomAgent(a.name)}</h3>
        <p className="text-corps text-hermes-muted">{capacites(a)}</p>
      </div>
      <dl className="space-y-1.5 text-corps">
        {([
          ["État", libelleEtat(a.status)],
          ["Modèle", a.preferred_model ? nomModele(a.preferred_model) : "celui du rôle demandé"],
          ["Tâches", a.total_tasks ? `${a.total_tasks}, dont ${pluriel(a.successful_tasks ?? 0, "réussie")} et ${pluriel(a.failed_tasks ?? 0, "échec")}` : "aucune pour le moment"],
          ["Mission", a.current_mission_id || "aucune"],
        ] as const).map(([l, v]) => (
          <div key={l} className="flex gap-3"><dt className="w-20 flex-none text-hermes-muted">{l}</dt><dd className="min-w-0 break-words text-hermes-text">{v}</dd></div>
        ))}
      </dl>
      <div className="flex flex-wrap items-center gap-2">
        <Bouton petit disabled={geste.isPending} onClick={() => geste.mutate(enPause ? "start" : "pause")}>{enPause ? "Démarrer" : "Mettre en pause"}</Bouton>
        {confirmeArret ? (
          <>
            <Bouton petit variante="a" disabled={geste.isPending} onClick={() => geste.mutate("stop")}>Confirmer l&apos;arrêt de {nomAgent(a.name)}</Bouton>
            <Bouton petit variante="f" onClick={() => setConfirmeArret(false)}>Annuler</Bouton>
          </>
        ) : a.status !== "STOPPED" && <Bouton petit variante="f" disabled={geste.isPending} onClick={() => setConfirmeArret(true)}>Arrêter</Bouton>}
      </div>
      {geste.isError ? <p role="alert" className="text-corps text-hermes-alarm">{(geste.error as Error).message}</p> : null}
      <Repli titre="Demandes reçues des autres agents" note={recues.length ? pluriel(recues.reduce((n, r) => n + r.n, 0), "demande") : "aucune"}>
        {recues.length === 0 ? <p className="text-corps text-hermes-muted">Les agents ne se parlent pas encore entre eux pendant une mission.</p> : (
          <Tableau nom={`Demandes reçues par ${nomAgent(a.name)}`}>
            <thead><tr><th scope="col">De</th><th scope="col" className={styles.n}>Demandes</th></tr></thead>
            <tbody>{recues.map((x) => <tr key={x.de}><th scope="row" title={x.de}>{nomAgent(x.de)}</th><td className={styles.n}>{x.n}</td></tr>)}</tbody>
          </Tableau>
        )}
      </Repli>
      <Repli titre="Détails">
        <dl className="space-y-1.5 text-corps">
          {([
            ["Identifiant", a.id], ["Type", a.type || "non renseigné"], ["Moteur", a.preferred_runtime || "non renseigné"],
            ["Confiance", a.trust_score != null ? `${a.trust_score.toFixed(0)} sur 100${a.trust_level && a.trust_level !== "unknown" ? ` (${a.trust_level})` : ""}` : "non disponible"],
            ["Tâche en cours", a.current_task_id || "aucune"],
          ] as const).map(([l, v]) => (
            <div key={l} className="flex gap-3"><dt className="w-28 flex-none text-hermes-muted">{l}</dt><dd className="min-w-0 break-all text-hermes-text">{v}</dd></div>
          ))}
        </dl>
        <Bouton petit variante="f" className="mt-3" onClick={() => ouvrir("governance")}>Voir les décisions d&apos;Aegis</Bouton>
      </Repli>
    </section>
  );
}
