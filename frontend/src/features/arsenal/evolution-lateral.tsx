"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { Tableau, styles } from "@/features/atelier/pieces";
import {
  useDriftAck, useDriftScan, useIntelligenceMeasures, useIntelligenceOverview, useIntelligencePolicy,
  useIntelligenceShadow, useModelEvolution, useShadowConfig,
} from "@/hooks/use-api";
import { nomModele, pluriel } from "@/lib/noms";
import { systemClient, type DiagnosticReglages, type IntelDriftDTO, type PropositionReglage } from "@/services/client";
import { fmt, pct, VERDICTS_CALIBRATION } from "./evolution-logique";

/** Ce qui s'écarte de ce qui a été mesuré, ce que Hermes a appris, et le jugement de ses choix. Chaque bloc a son état vide,
 *  son chargement et son erreur ; un chiffre sans mesure s'écrit « non mesuré ». */

const message = (e: unknown) => (e instanceof Error ? e.message : String(e ?? "erreur inconnue"));
const Note = ({ children }: { children: React.ReactNode }) => <p className="text-corps text-hermes-muted">{children}</p>;
const Panne = ({ children }: { children: React.ReactNode }) => <p role="alert" className="text-corps text-hermes-alarm">{children}</p>;

const CHAMPS: Record<string, string> = { runtime: "le moteur", served_context: "le contexte servi", supported_context: "le contexte possible", quantization: "la compression", kv_cache: "le cache KV" };
/** « served_context 196608 → 169984 » se lit dans `changes` ; le message brut reste au survol. */
function phraseDerive(d: IntelDriftDTO): string {
  const c = Object.entries(d.changes ?? {});
  if (!c.length) return (d.message ?? "Son réglage a changé.").replace(/^DRIFT_DETECTED\s*—\s*/, "");
  const dire = (v: unknown) => (typeof v === "number" ? v.toLocaleString("fr-FR") : v == null ? "inconnu" : String(v));
  return `${c.map(([k, v]) => `${CHAMPS[k] ?? k.replace(/_/g, " ")} est passé de ${dire(v.before)} à ${dire(v.after)}`).join(", ")}.`;
}

/* ── Dérives ───────────────────────────────────────────────────────── */

/** Un modèle qui n'est plus servi comme il a été mesuré : ses notes ne valent plus. En tête de page quand il y en a. */
export function Derives({ operateur }: { operateur: string }) {
  const vue = useIntelligenceOverview();
  const scan = useDriftScan();
  const ack = useDriftAck();
  const nomme = operateur.trim().length > 0;
  const alertes = vue.data?.drift_alerts ?? [];
  if (vue.isLoading) return null;
  if (vue.isError) return <Panne>Impossible de vérifier que les modèles sont servis comme ils ont été mesurés.</Panne>;
  return (
    <section className={`space-y-3 ${alertes.length ? "rounded-lg border border-hermes-alarm p-4" : ""}`} aria-label="Réglages servis">
      {alertes.length > 0 ? (
        <>
          <h3 className="text-lu font-medium text-hermes-text-bright">{pluriel(alertes.length, "modèle n'est plus servi comme il a été mesuré", "modèles ne sont plus servis comme ils ont été mesurés")}</h3>
          <ul className="space-y-3">
            {alertes.map((d) => (
              <li key={d.drift_id} className="space-y-1.5 text-corps text-hermes-text">
                <p title={`${d.model} · ${d.message}`}><b className="font-medium text-hermes-text-bright">{nomModele(d.model)}</b> : {phraseDerive(d)}{d.rebenchmark_recommended ? " Il faudrait le mesurer à nouveau." : ""}</p>
                <Bouton petit disabled={!nomme || ack.isPending} title={nomme ? undefined : "Écris d'abord ton nom, en haut"} aria-label={`Vu : ${nomModele(d.model)}`}
                  onClick={() => ack.mutate({ id: d.drift_id, by: operateur.trim() })}>J&apos;ai vu</Bouton>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="flex flex-wrap items-center gap-3 text-corps text-hermes-text">
          Chaque modèle est servi comme il a été mesuré.
          <Bouton petit variante="f" disabled={scan.isPending} onClick={() => scan.mutate()}>{scan.isPending ? "Vérification…" : "Vérifier à nouveau"}</Bouton>
        </p>
      )}
      {scan.isError && <Panne>{message(scan.error)}</Panne>}
      {ack.isError && <Panne>{message(ack.error)}</Panne>}
    </section>
  );
}

/* ── Réglages appris ───────────────────────────────────────────────── */

const STATUTS_REGLAGE: Record<PropositionReglage["statut"], string> = {
  proposee: "essai réussi", refusee_par_le_banc: "essai raté", a_mesurer: "à essayer",
  approbation_requise: "attend ton accord", appliquee: "appliqué", retablie: "retiré",
};
const NOMS_REGLAGE: Record<string, string> = { "decide.seuil_oui": "Seuil pour répondre « oui »", "decide.seuil_exigeant": "Seuil pour les décisions sensibles" };
const nomReglage = (k: string) => NOMS_REGLAGE[k] ?? k.replace(/[._]/g, " ");
const valeur = (v: unknown) => (Array.isArray(v) ? v.join(" → ") : typeof v === "number" ? v.toLocaleString("fr-FR") : String(v));

/** Diagnostic → banc de non-régression → accord d'Aegis → application vérifiée par le chemin réel. Le diagnostic ne change
 *  rien ; appliquer dépose d'abord une demande dans la Garde ; rétablir rend la main au catalogue livré. */
export function ReglagesAppris() {
  const qc = useQueryClient();
  const [examen, setExamen] = useState<DiagnosticReglages["examen"] | null>(null);
  const etat = useQuery({
    queryKey: ["system", "reglages-appris"], queryFn: () => systemClient.reglagesAppris(), staleTime: 10_000, retry: false,
  });
  const diagnostic = useMutation({
    mutationFn: () => systemClient.diagnostiquerReglages(),
    onSuccess: (r) => { setExamen(r.examen); qc.invalidateQueries({ queryKey: ["system", "reglages-appris"] }); },
  });
  const d = etat.data;
  const cles = d ? [...new Set([...Object.keys(d.livres), ...Object.keys(d.reglages)])] : [];
  return (
    <div className="space-y-3">
      <Note>Hermes apprend de tes avis, à partir de cinq par modèle et par tâche. Rien ne change sans ton accord.</Note>
      {etat.isLoading && <Note>Lecture…</Note>}
      {etat.isError && <Panne>Réglages indisponibles : {message(etat.error)}</Panne>}
      {cles.length > 0 && d && (
        <Tableau nom="Réglages en vigueur">
          <thead><tr><th scope="col">Réglage</th><th scope="col" className={styles.n}>D&apos;origine</th><th scope="col" className={styles.n}>En vigueur</th></tr></thead>
          <tbody>{cles.map((k) => (
            <tr key={k}><th scope="row" title={k}>{nomReglage(k)}</th><td className={styles.n}>{k in d.livres ? valeur(d.livres[k]) : "aucune"}</td><td className={styles.n}>{d.reglages[k] ? `${valeur(d.reglages[k].valeur)}, appris` : "d'origine"}</td></tr>
          ))}</tbody>
        </Tableau>
      )}
      {d?.propositions.map((p) => <LigneReglage key={p.id} p={p} />)}
      <div className="flex flex-wrap items-center gap-3">
        <Bouton petit disabled={diagnostic.isPending} onClick={() => diagnostic.mutate()}>{diagnostic.isPending ? "Examen en cours…" : "Chercher un meilleur réglage"}</Bouton>
        <span className="text-petit text-hermes-muted">Environ 25 secondes. Ça ne change rien.</span>
      </div>
      {diagnostic.isError && <Panne>{message(diagnostic.error)}</Panne>}
      {examen && (
        <ul className="space-y-1 text-corps text-hermes-muted" data-testid="examen">
          {Object.entries(examen).map(([cible, texte]) => <li key={cible} title={cible}><span className="text-hermes-text">{nomReglage(cible)}</span> : {texte}</li>)}
        </ul>
      )}
    </div>
  );
}

function LigneReglage({ p }: { p: PropositionReglage }) {
  const qc = useQueryClient();
  const rafraichir = () => {
    qc.invalidateQueries({ queryKey: ["system", "reglages-appris"] });
    qc.invalidateQueries({ queryKey: ["approbations-aegis"] });
  };
  const appliquer = useMutation({ mutationFn: () => systemClient.appliquerReglage(p.id), onSuccess: rafraichir });
  const retablir = useMutation({ mutationFn: () => systemClient.retablirReglage(p.id), onSuccess: rafraichir });
  return (
    <div className="space-y-2 rounded-lg border border-hermes-border p-4 text-corps" data-testid="proposition">
      <p className="text-hermes-text-bright" title={p.cible}>{nomReglage(p.cible)} : {valeur(p.actuelle)} → {valeur(p.proposee)} <span className="text-hermes-muted">({STATUTS_REGLAGE[p.statut]})</span></p>
      <p className="text-hermes-text">{p.diagnostic}</p>
      <p className="text-hermes-muted">Essai : {p.porte.raison}</p>
      {p.verification && <p className={p.verification.conforme ? "text-hermes-text" : "text-hermes-alarm"}>Vérifié après coup : {p.verification.raison}</p>}
      {(p.statut === "proposee" || p.statut === "approbation_requise") && (
        <Bouton petit disabled={appliquer.isPending} onClick={() => appliquer.mutate()}>{appliquer.isPending ? "Application…" : "Appliquer"}</Bouton>
      )}
      {p.statut === "appliquee" && <Bouton petit variante="f" disabled={retablir.isPending} onClick={() => retablir.mutate()}>Revenir au réglage d&apos;origine</Bouton>}
      {appliquer.data?.statut === "approbation_requise" && <p role="status" className="text-hermes-gold">Rien n&apos;a changé : il faut ton accord. Décide dans la Garde, puis applique de nouveau.</p>}
      {appliquer.isError && <Panne>{message(appliquer.error)}</Panne>}
      {retablir.isError && <Panne>{message(retablir.error)}</Panne>}
    </div>
  );
}

/* ── Jugement des choix de modèle ──────────────────────────────────── */

export function JugementRoutage() {
  const vue = useIntelligenceOverview();
  const evo = useModelEvolution();
  const politique = useIntelligencePolicy();
  const o = vue.data;
  const sante = o?.routing_health;
  const faibles = (evo.data?.underperforming ?? []) as { model_id: string; name: string; success_rate: number; total_runs: number; suggestion: string }[];
  const histo = (politique.data?.history ?? []) as { version: number; status: string; provenance: string; reason: string }[];
  const actif = politique.data?.active as { version: number; weights: Record<string, number> } | undefined;
  if (vue.isLoading) return <Note>Lecture…</Note>;
  if (vue.isError) return <Panne>Ce jugement ne se lit pas pour le moment.</Panne>;
  if (!o || !sante) return <Note>Aucune mesure pour le moment.</Note>;
  const derogations = (sante as { overrides?: number }).overrides ?? 0;
  const lignes: [string, string, string][] = [
    ["Choix réussis", "la tâche a abouti", fmt(sante.success_rate, pct, "aucun choix jugé")],
    ["Choix regrettés", "un autre modèle aurait fait mieux", `${fmt(sante.regret_rate, pct, "pas encore évaluable")}${sante.evaluable ? ` sur ${sante.evaluable}` : ""}`],
    ["Confiance", "Hermes se croit-il à juste titre ?", `${VERDICTS_CALIBRATION[o.calibration.verdict] ?? o.calibration.verdict} (${o.calibration.decisions} sur ${o.calibration.min_decisions})`],
    ["Écarts", "un autre modèle a répondu", `${derogations}${sante.override_rate != null ? ` (${pct(sante.override_rate)})` : ""}`],
    ["Modèles en difficulté", "sous 70 % de réussite, sur 5 tâches au moins", evo.isLoading ? "lecture…" : evo.isError ? "illisible" : String(faibles.length)],
  ];
  return (
    <div className="space-y-4">
      <Tableau nom="Jugement des choix de modèle">
        <thead><tr><th scope="col">Mesure</th><th scope="col">Sens</th><th scope="col">Résultat</th></tr></thead>
        <tbody>{lignes.map(([a, b, c]) => <tr key={a}><th scope="row">{a}</th><td className="text-hermes-muted">{b}</td><td>{c}</td></tr>)}</tbody>
      </Tableau>
      {faibles.map((m) => (
        <p key={m.model_id} className="text-corps text-hermes-text" title={m.name}><b className="font-medium">{nomModele(m.name)}</b> : {Math.round(m.success_rate * 100)} % de réussite sur {pluriel(m.total_runs, "tâche")}. {m.suggestion}</p>
      ))}
      {o.learning_trend.length > 0 && (
        <Tableau nom="Progrès dans le temps">
          <thead><tr><th scope="col">Depuis le</th><th scope="col" className={styles.n}>Choix</th><th scope="col" className={styles.n}>Réussite</th><th scope="col" className={styles.n}>Regret</th></tr></thead>
          <tbody>{o.learning_trend.map((t) => (
            <tr key={t.from}><th scope="row">{new Date(t.from * 1000).toLocaleDateString("fr-FR")}</th><td className={styles.n}>{t.decisions}</td><td className={styles.n}>{fmt(t.success_rate, pct)}</td><td className={styles.n}>{fmt(t.mean_regret, undefined, "pas évaluable")}</td></tr>
          ))}</tbody>
        </Tableau>
      )}
      {actif && (
        <p className="text-corps text-hermes-muted" title={`Politique de score v${actif.version} · ${histo.map((h) => `v${h.version} ${h.status}`).join(", ")}`}>
          Ce qui compte dans un choix : {Object.entries(actif.weights).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${POIDS[k] ?? k.replace(/_/g, " ")} ${pct(v)}`).join(", ")}.
        </p>
      )}
    </div>
  );
}
const POIDS: Record<string, string> = { quality: "qualité", speed: "vitesse", reliability: "fiabilité", resource_efficiency: "économie de mémoire", benchmark: "bancs", energy: "énergie" };

/* ── Essais en parallèle et mesures par réglage ────────────────────── */

export function RoutageShadow() {
  const shadow = useIntelligenceShadow();
  const cfg = useShadowConfig();
  const s = shadow.data;
  return (
    <div className="space-y-3">
      <Note>Quand la machine est libre, Hermes rejoue une demande avec un autre modèle, pour comparer. Ça ne change jamais ta réponse.</Note>
      {shadow.isLoading && <Note>Lecture…</Note>}
      {shadow.isError && <Panne>Les essais en parallèle ne se lisent pas pour le moment.</Panne>}
      {s && (
        <>
          <p className="text-corps text-hermes-text">
            {s.policy.enabled ? "Activés" : "Arrêtés"} : {pct(s.policy.sample_rate)} des demandes, au plus {s.policy.max_per_hour} par heure et {s.policy.max_per_day} par jour. {pluriel(s.runs.length, "essai noté", "essais notés")}.
          </p>
          <Bouton petit disabled={cfg.isPending} onClick={() => cfg.mutate({ enabled: !s.policy.enabled })}>{s.policy.enabled ? "Arrêter les essais" : "Activer les essais"}</Bouton>
        </>
      )}
      {cfg.isError && <Panne>{message(cfg.error)}</Panne>}
    </div>
  );
}

/** Ce qui a été mesuré par configuration (modèle × moteur × quantification × contexte), sur exécutions réelles : une
 *  estimation ne partage jamais une colonne avec une mesure. */
export function MesuresConfiguration() {
  const m = useIntelligenceMeasures();
  const [n, setN] = useState(15);
  const lignes = (m.data?.measures ?? []) as Array<{
    model: string; runtime: string; quantization: string | null; num_ctx: number | null; executions: number;
    success_rate: number | null; tokens_per_second: number | null; energy_j_per_1k_tokens: number | null; sufficient: boolean;
  }>;
  if (m.isLoading) return <Note>Lecture…</Note>;
  if (m.isError) return <Panne>Ces mesures ne se lisent pas pour le moment.</Panne>;
  if (!lignes.length) return <Note>Aucune tâche mesurée pour le moment.</Note>;
  return (
    <div className="space-y-3">
      <Tableau nom="Mesures par réglage">
        <thead><tr><th scope="col">Modèle</th><th scope="col" className={styles.n}>Tâches</th><th scope="col" className={styles.n}>Réussite</th><th scope="col" className={styles.n}>Vitesse</th><th scope="col" className={styles.n}>Énergie</th></tr></thead>
        <tbody>
          {lignes.slice(0, n).map((l) => (
            <tr key={`${l.model}|${l.runtime}|${l.quantization}|${l.num_ctx}`}>
              <th scope="row" title={`${l.model} · ${l.runtime} · ${l.quantization ?? "quantification inconnue"} · contexte ${l.num_ctx ?? "inconnu"}`}>{nomModele(l.model)}</th>
              <td className={styles.n}>{l.executions}{l.sufficient ? "" : " (trop peu)"}</td>
              <td className={styles.n}>{fmt(l.success_rate, pct)}</td>
              <td className={styles.n}>{fmt(l.tokens_per_second, (x) => `${x.toLocaleString("fr-FR")} jetons/s`)}</td>
              <td className={styles.n}>{fmt(l.energy_j_per_1k_tokens, (x) => `${x.toLocaleString("fr-FR")} J pour 1 000 jetons`, "sans capteur")}</td>
            </tr>
          ))}
        </tbody>
      </Tableau>
      {lignes.length > n && <Bouton petit variante="f" onClick={() => setN(n + 15)}>Voir de plus ({lignes.length - n})</Bouton>}
    </div>
  );
}
