"use client";

import { useState } from "react";
import { useKnowledgeAction, useKnowledgeEtat, useMemoryStatistics } from "@/hooks/use-api";
import { knowledgeClient } from "@/services/client";
import { Bouton, Constat } from "@/components/braise";
import type { JobKnowledge, VaultKnowledge } from "@/types/hermes";
import { indexRecherche, nb } from "./outils";

/* Sources — les vaults, l'index et les jobs.

   **Simulation d'abord** : le backfill réel ne se propose qu'après une
   simulation terminée, qui dit combien de notes seraient écrites sans rien
   toucher. Aucune barre de progression : les compteurs du job, lus dans le
   journal, sont la seule progression qui existe.

   Règle du coffre : l'interface n'écrit que dans le vault Hermes OS (par le
   job d'export) ; un vault personnel n'est que lu, et ici on ne peut que
   l'activer ou le désactiver dans le registre. */

function compteurs(j: JobKnowledge): string {
  const parts = Object.entries(j.compteurs ?? {})
    .filter(([, v]) => typeof v === "number" && v > 0)
    .map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`);
  return parts.join(" · ") || "aucun compteur";
}

const STATUT: Record<JobKnowledge["statut"], string> = {
  en_cours: "en cours", termine: "terminé", echoue: "échoué", interrompu: "interrompu", annule: "annulé",
};
const horodate = (iso: string) => iso.replace("T", " ").slice(5, 19).replace("-", "/");
const chemin = (c: string) => c.replace(/^\/home\/[^/]+/, "~");

export function SourcesView() {
  const etat = useKnowledgeEtat();
  const stats = useMemoryStatistics();
  const action = useKnowledgeAction();
  const [erreur, setErreur] = useState<string | null>(null);
  const e = etat.data;
  const index = indexRecherche(stats.data);
  const occupe = !!e?.job_courant || action.isPending;
  const simulationFaite = !!e?.jobs.find((j) => j.genre === "backfill" && j.simulation && j.statut === "termine");
  const agir = (f: () => Promise<unknown>) => {
    setErreur(null);
    action.mutate(f, { onError: (err) => setErreur(err instanceof Error ? err.message : "Action refusée") });
  };

  if (etat.isLoading) return <p className="text-corps text-hermes-muted">Lecture du registre des vaults…</p>;
  if (etat.isError || !e) {
    return <p role="alert" className="text-corps text-[var(--alarm)]">Registre des vaults illisible : {String(etat.error?.message ?? etat.error ?? "aucune réponse")}</p>;
  }

  const hermes = e.vaults.filter((v) => v.genre === "hermes");
  const perso = e.vaults.filter((v) => v.genre === "personnel");
  const exports = e.jobs.filter((j) => j.genre === "export" && !j.simulation);
  const echecs = exports.filter((j) => j.statut === "echoue" || j.erreur).length;
  const lues = exports.map((j) => j.compteurs?.fiches_lues).find((v): v is number => typeof v === "number");

  return (
    <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-[minmax(0,1fr)_clamp(320px,24vw,460px)]">
      <div className="min-w-0">
        <h3 className="memoire-titre">Circulation</h3>
        <p className="mt-1.5 text-lu text-hermes-muted">Hermes OS n&apos;écrit que dans son coffre. Le tien reste en lecture seule.</p>

        {/* Le schéma : qui écrit où, et ce qui est indexé. */}
        <div className="machine-schema mt-6 grid grid-cols-[minmax(150px,1fr)_110px_minmax(220px,1.6fr)_110px_minmax(150px,1fr)] items-center gap-y-5">
          <Boite titre="Hermes OS" sous="missions · décisions · journal" />
          <Flux libelle="écrit" />
          <div className="grid gap-3">
            {hermes.length === 0 && <Boite titre="Vault Hermes OS" sous="absent du registre" vif />}
            {hermes.map((v) => <BoiteVault key={v.id} v={v} vif />)}
          </div>
          <Flux libelle="indexé" />
          <div className="machine-noeud vif row-span-2 self-stretch">
            <span className="tech-label">index</span>
            <b className="machine-chiffre num">{index ? nb(index.documents) : "—"}</b>
            <small className="b-mono block text-petit leading-relaxed text-hermes-dim">
              {index ? <>documents<br />{index.morceaux != null ? `${nb(index.morceaux)} morceaux` : "morceaux non mesurés"}</> : "index non lu"}
            </small>
          </div>

          <Boite titre="Toi" sous="Obsidian, à la main" pointille />
          <Flux libelle="tu écris" pointille />
          <div className="grid gap-3">
            {perso.length === 0 && <Boite titre="Vault Obsidian" sous="aucun coffre personnel enregistré" />}
            {perso.map((v) => (
              <BoiteVault key={v.id} v={v} action={
                <Bouton petit variante="f" disabled={occupe}
                  onClick={() => agir(() => knowledgeClient.vaultPersonnel(v.chemin, !v.actif))}>
                  {v.actif ? "Désactiver" : "Activer"}
                </Bouton>} />
            ))}
            {e.vaults_decouverts.map((d) => (
              <div key={d.chemin} className="border border-dashed border-[var(--line-2)] p-3.5">
                <b translate="no" className="text-lu font-medium text-hermes-muted">{d.nom}</b>
                <small className="b-mono mt-1 block text-petit text-hermes-dim">{chemin(d.chemin)} · connu d&apos;Obsidian</small>
                <div className="mt-2">
                  <Bouton petit variante="f" disabled={occupe} onClick={() => agir(() => knowledgeClient.vaultPersonnel(d.chemin, true))}>
                    Ajouter en lecture seule
                  </Bouton>
                </div>
              </div>
            ))}
          </div>
          <Flux libelle="lu, jamais écrit" />
        </div>

        <div className="mt-8 border-t border-[var(--line)] pt-5">
          <Constat source={e.job_courant ? `job en cours : ${e.job_courant}` : "aucun job en cours"}>
            {exports.length > 0
              ? <>Export : <em>{exports.length}</em> passage(s) dans les {e.jobs.length} derniers jobs, <em>{echecs}</em> en erreur{lues != null ? <>, {lues} fiches lues au dernier</> : null}.</>
              : <>Aucun export dans les {e.jobs.length} derniers jobs.</>}
          </Constat>
          <Trace jobs={e.jobs} />
        </div>

        <div className="machine-commandes mt-6">
          <Bouton disabled={occupe} onClick={() => agir(() => knowledgeClient.lancer("backfill", true))}>Simuler le backfill</Bouton>
          <Bouton disabled={occupe || !simulationFaite}
            onClick={() => {
              if (window.confirm("Écrire toutes les notes dans le coffre Hermes OS ? Les sources ne sont jamais modifiées."))
                agir(() => knowledgeClient.lancer("backfill", false));
            }}>Lancer le backfill</Bouton>
          <Bouton disabled={occupe} onClick={() => agir(() => knowledgeClient.lancer("export", false))}>Exporter les changements</Bouton>
          <Bouton variante="p" disabled={occupe} onClick={() => agir(() => knowledgeClient.lancer("ingestion", false))}>Indexer les vaults</Bouton>
          {e.job_courant && <Bouton variante="a" onClick={() => agir(() => knowledgeClient.annuler())}>Annuler</Bouton>}
          {!simulationFaite && (
            <span className="max-w-[22rem] text-petit leading-snug text-hermes-dim">L&apos;écriture pour de bon se débloque après une simulation terminée.</span>
          )}
        </div>
        {erreur && <p role="alert" className="b-mono mt-3 text-petit text-[var(--alarm)]">{erreur}</p>}
      </div>

      <aside className="machine-jobs mt-8 min-w-0 xl:mt-0">
        <h3 className="memoire-titre">Derniers passages</h3>
        {e.jobs.length === 0 ? (
          <p className="mt-3 text-corps text-hermes-muted">Aucun job lancé.</p>
        ) : (
          <ul className="mt-3">
            {e.jobs.map((j) => (
              <li key={j.id} className="grid grid-cols-[100px_1fr] gap-x-3 border-t border-[var(--line)] py-2 text-petit">
                <time className="b-mono text-petit text-hermes-dim">{horodate(j.debut)}</time>
                <span className="min-w-0">
                  <span className="b-mono text-hermes-text-bright">{j.genre}{j.simulation ? " (simulation)" : ""}</span>
                  {" "}
                  <span className={`b-mono ${j.statut === "termine" ? "text-hermes-muted" : j.statut === "en_cours" ? "text-[var(--ember)]" : "text-[var(--hot)]"}`}>
                    {STATUT[j.statut]}
                  </span>
                  <span className="b-mono block text-petit text-hermes-dim">{compteurs(j)}</span>
                  {j.erreur && <span className="b-mono block text-petit text-[var(--alarm)]">{j.erreur}</span>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </aside>
    </div>
  );
}

function Boite({ titre, sous, pointille, vif }: { titre: string; sous: string; pointille?: boolean; vif?: boolean }) {
  return (
    <div className={`machine-noeud ${pointille ? "pointille" : ""} ${vif ? "vif" : ""}`}>
      <b className="block text-[15px] font-medium text-hermes-text-bright">{titre}</b>
      <small className="b-mono mt-1 block text-petit leading-relaxed text-hermes-dim">{sous}</small>
    </div>
  );
}

function BoiteVault({ v, vif, action }: { v: VaultKnowledge; vif?: boolean; action?: React.ReactNode }) {
  return (
    <div className={`machine-noeud ${vif ? "vif" : ""}`}>
      <i className={`machine-voyant ${v.existe && v.actif ? "" : "a"}`} aria-hidden />
      <b className="flex items-center gap-2 text-[15px] font-medium text-hermes-text-bright">
        <span translate="no">{v.nom}</span>
        {!v.existe && <span className="b-mono text-mini font-normal text-[var(--alarm)]">absent du disque</span>}
        {!v.actif && <span className="b-mono text-mini font-normal text-[var(--hot)]">désactivé</span>}
      </b>
      <small className="b-mono mt-1 block text-petit text-hermes-dim">{chemin(v.chemin)}</small>
      <div className="mt-2 flex items-center gap-2">
        <span className="b-etiquette border border-[var(--line-2)] px-1.5 py-[3px] !text-mini">
          {v.ecriture ? "écriture contrôlée" : "lecture seule"}
        </span>
        {action}
      </div>
    </div>
  );
}

function Flux({ libelle, pointille }: { libelle: string; pointille?: boolean }) {
  return (
    <div className="machine-flux relative flex flex-col items-center px-2 text-center">
      <span className="b-etiquette mb-1.5 whitespace-nowrap !text-mini">{libelle}</span>
      <svg aria-hidden width="100%" height="8" viewBox="0 0 80 8" preserveAspectRatio="none" className="text-hermes-muted">
        <path d="M0 4H74" stroke="currentColor" strokeWidth="1" strokeDasharray={pointille ? "3 3" : undefined} vectorEffect="non-scaling-stroke" />
        {!pointille && <path className="machine-courant" d="M0 4H74" stroke="var(--ember)" strokeWidth="1.4" vectorEffect="non-scaling-stroke" />}
        <path d="M70 0L80 4L70 8Z" fill="currentColor" />
      </svg>
    </div>
  );
}

/** Un trait par job : la cadence de l'export se lit d'un coup d'œil. */
function Trace({ jobs }: { jobs: JobKnowledge[] }) {
  const ts = jobs.map((j) => Date.parse(j.debut)).filter((t) => !Number.isNaN(t));
  if (ts.length < 2) return null;
  const min = Math.min(...ts), max = Math.max(...ts);
  const etendue = Math.max(1, max - min);
  return (
    <div className="mt-4" aria-label="Cadence des jobs">
      <div className="relative h-[34px] border-b border-[var(--line-2)]">
        {jobs.map((j) => {
          const t = Date.parse(j.debut);
          if (Number.isNaN(t)) return null;
          return <i key={j.id} title={`${j.genre} ${j.debut}`} className="absolute bottom-0 block w-[2px]"
            style={{ left: `${((t - min) / etendue) * 99}%`, height: j.genre === "export" ? 28 : 34,
                     background: j.statut === "echoue" || j.erreur ? "var(--alarm)" : j.statut === "en_cours" ? "var(--ember)" : "var(--hermes-text-bright)" }} />;
        })}
      </div>
      <div className="b-mono mt-1 flex justify-between text-mini text-hermes-dim">
        <span>{horodate(new Date(min).toISOString())}</span>
        <span>{jobs.length} jobs lus</span>
        <span>{horodate(new Date(max).toISOString())}</span>
      </div>
    </div>
  );
}
