"use client";

import { useState } from "react";
import { Bouton } from "@/components/braise";
import { ConfirmAction } from "@/components/confirm-action";
import { Repli, Tableau, styles } from "@/features/atelier/pieces";
import {
  useDetectFromRegret, useEvolutionAction, useEvolutionProposals, useEvolutionReports,
  useIntelligenceEvolution, useIntelligenceEvolutionAction,
} from "@/hooks/use-api";
import { pluriel } from "@/lib/noms";
import type { IntelEvolutionDTO } from "@/services/client";
import { base, fmt, GESTES_NOMMES, gestes, grouperSignaux, jourHeure, LIBELLES_GESTES, lireSignal, pct, STATUTS, type GroupeSignaux } from "./evolution-logique";

/** Les propositions d'évolution, une ligne par constat. Deux journaux existent : celui de l'intelligence
 *  (`/intelligence/evolution`, les gestes nommés d'Aegis) et le moteur historique (`/evolution/*`, simuler/approuver/appliquer
 *  sous confirmation). Le second est aujourd'hui vide ; il reste rendu dès qu'il propose quelque chose, pour qu'aucune de ses
 *  fonctions ne disparaisse. */

const message = (e: unknown) => (e instanceof Error ? e.message : String(e ?? "erreur inconnue"));
const RISQUES: Record<string, string> = { low: "faible", medium: "moyen", high: "élevé", critical: "très élevé" };
const risque = (r: string | null | undefined) => (r ? RISQUES[r.toLowerCase()] ?? r : "inconnu");
const PAR_PAGE = 10;

interface PropositionMoteur {
  proposal_id: string; evolution_type: string; target_component: string; description: string;
  expected_gain: number; risk_level: string; confidence: number; status: string;
}
interface RapportMoteur { report_id: string; improvements_found: number; applied_changes: string[]; rejected_changes: string[]; total_gain_percent: number | null }

/** Aegis veut un nom sur les gestes qui engagent. Il n'y a qu'un opérateur : écrit une fois, il est retenu. */
export function NomOperateur({ valeur, onChange }: { valeur: string; onChange: (s: string) => void }) {
  return (
    <label className="flex flex-wrap items-center gap-3 text-corps text-hermes-text">
      Ton nom, pour signer
      <input value={valeur} onChange={(e) => onChange(e.target.value)} autoComplete="given-name" className="b-champ !w-44 !flex-none" />
    </label>
  );
}

export function EvolutionPropositions({ operateur }: { operateur: string }) {
  const evo = useIntelligenceEvolution();
  const action = useIntelligenceEvolutionAction();
  const regret = useDetectFromRegret();
  const moteur = useEvolutionProposals();
  const rapports = useEvolutionReports();
  const [ouvert, setOuvert] = useState<string | null>(null);
  const liste = evo.data?.proposals ?? [];
  const historiques = (moteur.data ?? []) as PropositionMoteur[];
  const rapportsLus = (rapports.data ?? []) as RapportMoteur[];

  return (
    <section aria-label="Constats et propositions" className="space-y-3">
      <h3 className="text-lu font-medium text-hermes-text-bright">Ce que Hermes a remarqué</h3>
      {evo.isLoading && <p className="text-corps text-hermes-muted">Lecture des constats…</p>}
      {evo.isError && <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">Les constats sont injoignables ({message(evo.error)}).</p>}
      {evo.isSuccess && liste.length === 0 && historiques.length === 0 && <p className="text-corps text-hermes-muted">Rien pour le moment. Hermes ne se prononce qu&apos;à partir de vraies tâches.</p>}
      {action.isError && <p role="alert" className="text-corps text-hermes-alarm">{message(action.error)}</p>}

      {liste.length > 0 && (
        <Tableau nom="Constats">
          <thead><tr><th scope="col">Constat</th><th scope="col">Dernier relevé</th><th scope="col">Où ça en est</th><th scope="col" className={styles.n}>Relevés</th></tr></thead>
          <tbody>
            {grouperSignaux(liste).map((g) => {
              const on = ouvert === g.cle, dernier = g.propositions[0];
              return [
                <tr key={g.cle} data-choisi={on}>
                  <th scope="row"><button type="button" aria-expanded={on} title={dernier.title} className={styles.ligneBouton} onClick={() => setOuvert(on ? null : g.cle)}>{g.phrase}</button></th>
                  <td>{lireSignal(dernier.title).valeur ?? "sans valeur"}, {jourHeure(dernier.created_at)}</td>
                  <td>{STATUTS[g.statut] ?? g.statut}</td>
                  <td className={styles.n}>{g.propositions.length}</td>
                </tr>,
                on ? (
                  <tr key={`${g.cle}-detail`}><td colSpan={4}>
                    <Releves g={g} nomme={operateur.trim().length > 0} occupe={action.isPending}
                      onGeste={(id, geste) => action.mutate({ id, action: geste, body: { by: operateur.trim(), reason: geste } })} />
                  </td></tr>
                ) : null,
              ];
            })}
          </tbody>
        </Tableau>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <Bouton petit disabled={regret.isPending} onClick={() => regret.mutate()}>{regret.isPending ? "Recherche…" : "Chercher une amélioration"}</Bouton>
        <span className="text-petit text-hermes-muted">Hermes relit ses derniers choix de modèle. Ça ne change rien.</span>
      </div>
      {regret.data && !regret.data.proposal && <p role="status" className="text-corps text-hermes-muted">{regret.data.reason}</p>}
      {regret.isError && <p role="alert" className="text-corps text-hermes-alarm">{message(regret.error)}</p>}

      {historiques.length > 0 && <Historiques liste={historiques} />}
      {rapportsLus.length > 0 && (
        <Repli titre="Rapports du moteur" note={pluriel(rapportsLus.length, "rapport")}>
          <Tableau nom="Rapports du moteur">
            <thead><tr><th scope="col">Rapport</th><th scope="col">Améliorations</th><th scope="col">Gain</th><th scope="col">Appliquées</th><th scope="col">Rejetées</th></tr></thead>
            <tbody>
              {rapportsLus.map((r) => (
                <tr key={r.report_id}>
                  <th scope="row">{r.report_id}</th><td>{r.improvements_found}</td><td>{r.total_gain_percent == null ? "non mesuré" : `+${r.total_gain_percent} %`}</td>
                  <td>{r.applied_changes.join(", ") || "aucune"}</td><td>{r.rejected_changes.join(", ") || "aucune"}</td>
                </tr>
              ))}
            </tbody>
          </Tableau>
        </Repli>
      )}
    </section>
  );
}

/** Les relevés d'un même constat, dix à la fois : 200 lignes montaient 400 boutons. */
function Releves({ g, nomme, occupe, onGeste }: {
  g: GroupeSignaux; nomme: boolean; occupe: boolean;
  onGeste: (id: string, geste: ReturnType<typeof gestes>[number]) => void;
}) {
  const [n, setN] = useState(PAR_PAGE);
  const reste = g.propositions.length - n;
  const engage = g.propositions.some((p) => gestes(p).some((x) => GESTES_NOMMES.includes(x)));
  return (
    <div className="space-y-3 py-2">
      {!g.propositions[0].applicable && <p className="text-corps text-hermes-text">C&apos;est un constat : Hermes ne sait pas le corriger tout seul. L&apos;approuver le garde au dossier.</p>}
      {engage && !nomme && <p className="text-corps text-hermes-gold">Écris ton nom en haut de ce tableau pour pouvoir décider.</p>}
      <Tableau nom={`Relevés : ${g.phrase}`}>
        <thead><tr><th scope="col">Relevé</th><th scope="col">Gain annoncé</th><th scope="col">Risque</th><th scope="col">Décision</th></tr></thead>
        <tbody>{g.propositions.slice(0, n).map((p) => <Releve key={p.proposal_id} p={p} occupe={occupe} nomme={nomme} onGeste={(x) => onGeste(p.proposal_id, x)} />)}</tbody>
      </Tableau>
      {reste > 0 && <Bouton petit variante="f" onClick={() => setN(n + PAR_PAGE)}>Voir {Math.min(PAR_PAGE, reste)} relevés de plus sur {reste}</Bouton>}
      <p className="text-petit text-hermes-muted">Le gain annoncé est une estimation, jamais une mesure.</p>
    </div>
  );
}

function Releve({ p, occupe, nomme, onGeste }: { p: IntelEvolutionDTO; occupe: boolean; nomme: boolean; onGeste: (g: ReturnType<typeof gestes>[number]) => void }) {
  const gain = p.expected?.gain_percent as number | undefined;
  const conf = p.expected?.confidence as number | undefined;
  const { phrase, valeur } = lireSignal(p.title);
  const notes = [
    p.simulation ? `rejoué : ${p.simulation.verdict ?? "sans verdict"} (${base(p.simulation.basis)})` : "",
    p.validation ? `Aegis : ${p.validation.aegis_verdict}, ${p.validation.aegis_reason}` : "",
    p.verification?.status === "pending" ? "pas encore vérifié, il manque des tâches" : "",
    p.realized ? `obtenu : ${fmt(p.realized.success_rate_delta ?? null, pct, "sans point de comparaison")} de réussite (${base(p.realized.basis)})` : "",
  ].filter(Boolean);
  return (
    <tr>
      <th scope="row" title={`${p.title} · ${p.target}`}>{valeur ?? phrase}<small className="block text-petit text-hermes-muted">{jourHeure(p.created_at)}{notes.length ? ` · ${notes.join(" · ")}` : ""}</small></th>
      <td title={gain == null ? undefined : `Estimation (${base(p.expected?.basis)})${conf == null ? "" : `, confiance ${pct(conf)}`}`}>{gain == null ? "non mesuré" : `+${gain} %`}</td>
      <td>{risque(p.risk?.level)}</td>
      <td>
        <span className="flex flex-wrap gap-1.5">
          {gestes(p).map((g) => (
            <Bouton key={g} petit variante={g === "rollback" ? "a" : g === "reject" ? "f" : undefined}
              disabled={occupe || (GESTES_NOMMES.includes(g) && !nomme)} title={GESTES_NOMMES.includes(g) && !nomme ? "Écris d'abord ton nom, en haut" : undefined}
              onClick={() => onGeste(g)}>{LIBELLES_GESTES[g]}</Bouton>
          ))}
        </span>
      </td>
    </tr>
  );
}

function Historiques({ liste }: { liste: PropositionMoteur[] }) {
  const action = useEvolutionAction();
  const [refus, setRefus] = useState<string | null>(null);
  return (
    <div className="space-y-2">
      <h4 className="text-corps font-medium text-hermes-text-bright">Ancien moteur : simuler, approuver, appliquer</h4>
      {refus && <p role="alert" className="text-corps text-hermes-alarm">{refus}</p>}
      <Tableau nom="Propositions de l'ancien moteur">
        <thead><tr><th scope="col">Proposition</th><th scope="col">Gain annoncé</th><th scope="col">Risque</th><th scope="col">Décision</th></tr></thead>
        <tbody>
          {liste.map((p) => (
            <tr key={p.proposal_id}>
              <th scope="row" title={`${p.evolution_type} · ${p.target_component} · ${p.status}`}>{lireSignal(p.description).phrase}</th>
              <td title={`Confiance ${pct(p.confidence)}`}>+{p.expected_gain} %</td>
              <td>{risque(p.risk_level)}</td>
              <td><span className="flex flex-wrap gap-1.5">
                {(["simulate", "approve", "apply"] as const).map((verb) => (
                  <ConfirmAction key={verb} label={verb === "simulate" ? "Simuler" : verb === "approve" ? "Approuver" : "Appliquer"}
                    severity={verb === "apply" ? "destructive" : "impactful"}
                    description={verb === "simulate" ? "Projette ce que la proposition annonce. Ce n'est pas une mesure."
                      : verb === "approve" ? "Marque la proposition approuvée, sous contrôle d'Aegis. Rien n'est appliqué."
                        : "Un constat ne s'applique pas tout seul : le serveur refusera et dira pourquoi."}
                    target={`${p.evolution_type} : ${p.target_component}`} pending={action.isPending}
                    onConfirm={() => {
                      setRefus(null);
                      action.mutate({ id: p.proposal_id, action: verb }, {
                        // `/evolution/apply` répond `success: false` avec sa raison :
                        // la taire ferait croire que le clic a changé quelque chose.
                        onSuccess: (res) => {
                          const r = res as { success?: boolean; reason?: string } | undefined;
                          if (r && r.success === false) setRefus(r.reason ?? "Refusé");
                        },
                        onError: (err) => setRefus(message(err)),
                      });
                    }} />
                ))}
              </span></td>
            </tr>
          ))}
        </tbody>
      </Tableau>
    </div>
  );
}
