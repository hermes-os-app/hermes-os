"use client";

import { useState } from "react";
import { Bouton } from "@/components/braise";
import { titreClair } from "@/features/atelier/noms";
import { Tableau, styles } from "@/features/atelier/pieces";
import { useIntelligenceDecision, useIntelligenceDecisions, useIntelligenceOverview } from "@/hooks/use-api";
import { nomModele, pluriel } from "@/lib/noms";
import type { IntelTraceStepDTO } from "@/services/client";
import { base, fmt, jourHeure, jugement, pct } from "./evolution-logique";

/** Les derniers choix de modèle ; en ouvrir un dit comment Hermes a tranché. Tout vient du journal persistant
 *  (`/intelligence/*`) ; rien n'est recalculé et rien ne déclenche d'inférence. */

const PAR_PAGE = 15;

export function DecisionsRoutage() {
  const liste = useIntelligenceDecisions(50);
  const vue = useIntelligenceOverview();
  const [ouverte, setOuverte] = useState<string | null>(null);
  const [n, setN] = useState(PAR_PAGE);
  const cal = vue.data?.calibration;
  const decisions = liste.data?.decisions ?? [];
  return (
    <section aria-label="Choix de modèle" className="space-y-3">
      {liste.isLoading && <p className="text-corps text-hermes-muted">Lecture du journal…</p>}
      {liste.isError && <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">Le journal des choix est injoignable.</p>}
      {liste.isSuccess && decisions.length === 0 && <p className="text-corps text-hermes-muted">Aucun choix noté pour le moment.</p>}
      {decisions.length > 0 && (
        <>
          <p className="text-corps text-hermes-muted">
            {pluriel(liste.data?.total ?? decisions.length, "choix", "choix")} au journal{cal ? `, ${pluriel(cal.decisions, "jugé")}. Il en faut ${cal.min_decisions} jugés pour que Hermes corrige sa confiance` : ""}.
          </p>
          <Tableau nom="Derniers choix de modèle">
            <thead><tr><th scope="col">Tâche</th><th scope="col">Modèle choisi</th><th scope="col">Quand</th><th scope="col">Résultat</th></tr></thead>
            <tbody>
              {decisions.slice(0, n).map((d) => {
                const j = jugement(d), on = ouverte === d.decision_id;
                return [
                  <tr key={d.decision_id} data-choisi={on}>
                    <th scope="row"><button type="button" aria-expanded={on} className={styles.ligneBouton} onClick={() => setOuverte(on ? null : d.decision_id)}>{titreClair(d.task.title || d.task.task_type?.replace(/_/g, " ") || d.kind)}</button></th>
                    <td title={d.model ?? undefined}>{nomModele(d.model)}</td>
                    <td className="whitespace-nowrap">{jourHeure(d.created_at)}</td>
                    <td className={j === "échoué" ? "text-hermes-alarm" : j === "dérogation" ? "text-hermes-gold" : ""}>{j}</td>
                  </tr>,
                  on ? <tr key={`${d.decision_id}-trace`}><td colSpan={4}><TraceDecision id={d.decision_id} /></td></tr> : null,
                ];
              })}
            </tbody>
          </Tableau>
          {decisions.length > n && <Bouton petit variante="f" onClick={() => setN(n + PAR_PAGE)}>Voir de plus ({decisions.length - n})</Bouton>}
        </>
      )}
    </section>
  );
}

const CRITERES: Record<string, string> = { quality: "la qualité", speed: "la vitesse", reliability: "la fiabilité", resource_efficiency: "l'économie de mémoire", benchmark: "les bancs", energy: "l'énergie" };
type Ligne = Record<string, unknown>;

function Corps({ etape }: { etape: IntelTraceStepDTO }) {
  const data = etape.data as unknown;
  if (data === null || data === undefined) return <small>Rien d&apos;enregistré.</small>;
  if (etape.step === "filters") {
    const rejets = data as Ligne[];
    if (rejets.length === 0) return <small>Aucun modèle écarté.</small>;
    return <small>{rejets.map((r) => `${nomModele(String(r.model_id))} écarté${r.reason ? ` : ${String(r.reason)}` : ` (${String(r.code)})`}`).join(" · ")}</small>;
  }
  if (etape.step === "scoring") {
    return (
      <small>
        {(data as Ligne[]).map((c) => {
          const facteurs = (c.factors ?? {}) as Record<string, { measured?: boolean }>;
          const non = Object.entries(facteurs).filter(([, f]) => !f.measured).map(([k]) => k);
          return (
            <span key={String(c.model_id)} className="block">
              {nomModele(String(c.model_id))} : {Number(c.score).toLocaleString("fr-FR", { maximumFractionDigits: 2 })}, sur {fmt(c.coverage as number | null, pct)} des critères
              {non.length ? ` (manquent : ${non.map((k) => CRITERES[k] ?? k.replace(/_/g, " ")).join(", ")})` : ""}
            </span>
          );
        })}
      </small>
    );
  }
  if (etape.step === "pareto") {
    const p = data as { frontier?: string[]; best?: Record<string, string | null>; dominant?: string | null };
    return (
      <small>
        En lice : {(p.frontier ?? []).map(nomModele).join(", ") || "personne"}. {p.dominant ? `${nomModele(p.dominant)} est meilleur partout.` : "Aucun n'est meilleur partout : c'est un compromis."}
        {Object.entries(p.best ?? {}).map(([k, v]) => ` Meilleur pour ${CRITERES[k.replace("best_", "")] ?? k.replace("best_", "").replace(/_/g, " ")} : ${v ? nomModele(v) : "personne de mesuré"}.`)}
      </small>
    );
  }
  if (etape.step === "context") {
    const c = data as { supported?: number | null; served?: number | null; required?: number | null; effective?: number | null };
    const f = (v: number | null | undefined) => fmt(v, undefined, "inconnu");
    return <small>possible {f(c.supported)} · servi {f(c.served)} · demandé {f(c.required)} · utilisé {f(c.effective)}</small>;
  }
  if (etape.step === "confidence") {
    const c = data as { raw?: number | null; calibrated?: number | null };
    return <small>annoncée {fmt(c.raw, pct)} · corrigée {fmt(c.calibrated, pct, "pas encore, il manque des décisions jugées")}</small>;
  }
  return <pre className="mt-1 max-h-40 overflow-auto font-mono text-petit text-hermes-muted" tabIndex={0} aria-label="Données brutes">{JSON.stringify(data, null, 2)}</pre>;
}

function TraceDecision({ id }: { id: string }) {
  const [vue, setVue] = useState(id);
  const detail = useIntelligenceDecision(vue);
  const d = detail.data;
  return (
    <section aria-label="Comment Hermes a tranché" className="py-2">
      {detail.isLoading && <p className="text-corps text-hermes-muted">Lecture…</p>}
      {detail.isError && <p role="alert" className="text-corps text-hermes-alarm">Le détail de ce choix ne se lit pas pour le moment.</p>}
      {d && d.trace.length === 0 && <p className="text-corps text-hermes-muted">Aucun détail enregistré pour ce choix.</p>}
      {d && (
        <ol className="space-y-3 border-l border-hermes-border pl-4 text-corps text-hermes-text [&_small]:block [&_small]:text-petit [&_small]:text-hermes-muted">
          {d.trace.map((e) => (
            <li key={e.step}>
              {e.label}{e.basis ? <span className="ml-2 text-petit text-hermes-muted">({base(e.basis)})</span> : null}
              {e.reason ? <small>{e.reason}</small> : null}
              <Corps etape={e} />
            </li>
          ))}
          {d.children.length > 0 && (
            <li>Essais suivants
              <span className="mt-1 flex flex-wrap gap-2">{d.children.map((c) => <Bouton key={c.decision_id} petit variante="f" title={`${c.kind} : ${c.model}`} onClick={() => setVue(c.decision_id)}>{nomModele(c.model)}</Bouton>)}</span>
            </li>
          )}
          {d.shadows.length > 0 && <li className="text-hermes-muted">{pluriel(d.shadows.length, "essai en parallèle", "essais en parallèle")}, sans effet sur le résultat.</li>}
        </ol>
      )}
      {vue !== id && <Bouton petit variante="f" className="mt-3" onClick={() => setVue(id)}>← Premier choix</Bouton>}
    </section>
  );
}
