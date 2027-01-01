"use client";

import { Badge } from "@/components/ui/card";
import type { Recuperation, TacheExecution } from "@/types/execution";

const STATUT: Record<string, { libelle: string; variante: "default" | "success" | "warning" | "danger" | "info" | "purple" }> = {
  pending: { libelle: "en attente", variante: "default" },
  ready: { libelle: "prête", variante: "info" },
  running: { libelle: "en cours", variante: "purple" },
  completed: { libelle: "terminée", variante: "success" },
  failed: { libelle: "échouée", variante: "danger" },
  blocked: { libelle: "bloquée", variante: "warning" },
  skipped: { libelle: "sautée", variante: "default" },
};

export function duree(ms: number | null | undefined): string {
  if (!ms || ms <= 0) return "—";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)} s`;
  const entier = Math.round(s);
  return `${Math.floor(entier / 60)} min ${entier % 60} s`;
}

/** Le modèle d'une tâche, sans jamais confondre ce que le planificateur
 *  a **recommandé** avant de tourner avec ce qui a été **servi**. Le
 *  premier est une intention ; l'afficher comme le second ferait croire
 *  qu'un modèle a travaillé alors que rien n'a encore tourné. */
export function ModeleTache({ tache }: { tache: TacheExecution }) {
  if (tache.modele_servi) {
    return (
      <span data-testid="modele-servi" className="font-mono text-hermes-text">
        {tache.modele_servi}
        {tache.modele_demande && tache.modele_demande !== tache.modele_servi && (
          <span className="text-hermes-gold"> (demandé {tache.modele_demande})</span>
        )}
      </span>
    );
  }
  if (tache.recommande) {
    return (
      <span data-testid="modele-recommande" className="font-mono text-hermes-muted italic">
        {tache.recommande} <span className="not-italic">· recommandé</span>
      </span>
    );
  }
  return <span className="font-mono text-hermes-muted">—</span>;
}

/** Les vagues de la mission, en colonnes. Une vague est ce qui peut tourner
 *  ensemble ; la colonne suivante attend la précédente. */
export function PanneauTaches({
  taches,
  vagues,
  courante,
  selection,
  onSelection,
}: {
  taches: TacheExecution[];
  vagues: string[][];
  courante: string | null;
  selection: string | null;
  onSelection: (id: string) => void;
}) {
  const parId = new Map(taches.map((t) => [t.id, t]));
  const colonnes: TacheExecution[][] = vagues.length
    ? vagues.map((v) => v.map((id) => parId.get(id)).filter((t): t is TacheExecution => !!t))
    : [taches];
  const places = new Set(colonnes.flat().map((t) => t.id));
  const orphelines = taches.filter((t) => !places.has(t.id));
  if (orphelines.length) colonnes.push(orphelines);

  if (taches.length === 0) {
    return <p className="text-petit font-mono text-hermes-muted">Aucune tâche — le plan n’est pas encore produit.</p>;
  }
  return (
    <div className="flex gap-3 overflow-x-auto pb-1">
      {colonnes.map((col, i) => (
        <div key={i} className="min-w-[200px] flex-1 space-y-2">
          <div className="text-mini font-mono libelle text-hermes-muted">
            {vagues.length ? `Vague ${i + 1}` : "Tâches"}
          </div>
          {col.map((t) => {
            const s = STATUT[t.statut] ?? { libelle: t.statut, variante: "default" as const };
            const actif = t.id === courante;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => onSelection(t.id)}
                className={`w-full text-left px-2.5 py-2 border clip-corner-sm text-petit space-y-1 transition-colors
                  ${actif ? "border-hermes-sodium/70 bg-hermes-sodium/[0.08]" : "border-hermes-border bg-hermes-elevated/40"}
                  ${selection === t.id ? "ring-1 ring-hermes-sodium/60" : ""}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-hermes-text font-semibold truncate">{t.titre}</span>
                  <Badge variant={s.variante}>{s.libelle}</Badge>
                </div>
                <div className="truncate"><ModeleTache tache={t} /></div>
                <div className="flex gap-2 text-mini font-mono text-hermes-muted flex-wrap">
                  {t.runtime_servi && <span>{t.runtime_servi}</span>}
                  <span>{duree(t.duree_ms)}</span>
                  {t.tentatives > 1 && <span>{t.tentatives} tentatives</span>}
                  {t.outils_appeles > 0 && <span>{t.outils_appeles} outils</span>}
                </div>
                {t.depend_de.length > 0 && (
                  <div className="text-mini font-mono text-hermes-muted truncate">
                    après {t.depend_de.map((d) => parId.get(d)?.titre ?? d).join(", ")}
                  </div>
                )}
              </button>
            );
          })}
        </div>
      ))}
    </div>
  );
}

function Ligne({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <>
      <dt className="font-mono text-hermes-muted">{k}</dt>
      <dd className="text-hermes-text break-words">{v ?? "—"}</dd>
    </>
  );
}

/** « Pourquoi ? » — ce que le routeur a décidé pour cette tâche, et ce
 *  qui s'est passé. Uniquement ce que le backend a consigné. */
export function InspecteurTache({
  tache,
  recuperation,
  onFermer,
}: {
  tache: TacheExecution;
  recuperation?: Recuperation;
  onFermer: () => void;
}) {
  const r = tache.routage;
  const run = tache.run;
  return (
    <div className="border border-hermes-border bg-hermes-elevated/40 clip-corner-sm p-3 space-y-3 text-petit">
      <div className="flex items-center justify-between">
        <span className="font-semibold text-hermes-text">{tache.titre}</span>
        <button type="button" onClick={onFermer} className="text-hermes-muted hover:text-hermes-text font-mono text-mini">
          fermer ✕
        </button>
      </div>
      {tache.description && <p className="text-hermes-muted">{tache.description}</p>}

      <section>
        <h4 className="text-mini font-mono libelle text-hermes-sodium mb-1">Pourquoi ce modèle ?</h4>
        {r ? (
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
            <Ligne k="demandé" v={r.modele_demande} />
            <Ligne k="servi" v={r.modele} />
            <Ligne k="runtime" v={r.runtime_servi ? `${r.runtime_servi}${r.runtime_demande && r.runtime_demande !== r.runtime_servi ? ` (demandé ${r.runtime_demande})` : ""}` : undefined} />
            <Ligne k="fournisseur" v={r.fournisseur} />
            <Ligne k="raison" v={r.raison} />
            {r.arbitrage && Object.keys(r.arbitrage).length > 0 && (
              <Ligne k="arbitrage" v={<code className="font-mono text-mini">{JSON.stringify(r.arbitrage)}</code>} />
            )}
            {r.jetons_mesures && (
              <Ligne
                k="jetons"
                v={`${r.jetons_entree ?? 0} → ${r.jetons_sortie ?? 0}${r.debit_tok_s ? ` · ${r.debit_tok_s.toFixed(1)} tok/s` : ""}`}
              />
            )}
          </dl>
        ) : tache.recommande ? (
          <p className="text-hermes-muted">Pas encore routée. Le planificateur recommande <span className="font-mono">{tache.recommande}</span> — ce n’est pas une décision.</p>
        ) : (
          <p className="text-hermes-muted">Aucune décision de routage consignée.</p>
        )}
      </section>

      {run && (
        <section>
          <h4 className="text-mini font-mono libelle text-hermes-sodium mb-1">Run</h4>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
            <Ligne k="identifiant" v={<span className="font-mono">{run.identifiant}</span>} />
            <Ligne k="statut" v={run.statut} />
            <Ligne k="agent" v={run.agent} />
            <Ligne k="tentative" v={run.tentative} />
            {run.cause && <Ligne k="cause" v={run.cause} />}
            {run.raison && <Ligne k="raison" v={run.raison} />}
            {run.remede && <Ligne k="remède" v={run.remede} />}
          </dl>
        </section>
      )}

      {tache.erreurs.length > 0 && (
        <section>
          <h4 className="text-mini font-mono libelle text-hermes-alarm mb-1">Erreurs</h4>
          <ul className="space-y-1">
            {tache.erreurs.map((e, i) => (
              <li key={i}>
                <span className="text-hermes-text">{e.titre}</span>
                {e.cause && <span className="text-hermes-muted"> — cause : {e.cause}</span>}
                {e.remede && <div className="text-hermes-arc">remède : {e.remede}</div>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {recuperation && (
        <section>
          <h4 className="text-mini font-mono libelle text-hermes-gold mb-1">Récupération</h4>
          <p className="text-hermes-text">{recuperation.cause}{recuperation.indice ? ` (${recuperation.indice})` : ""}</p>
          {recuperation.remede && <p className="text-hermes-arc">remède : {recuperation.remede}</p>}
          {recuperation.raison && <p className="text-hermes-muted">{recuperation.raison}</p>}
        </section>
      )}

      {tache.resultat && (
        <section>
          <h4 className="text-mini font-mono libelle text-hermes-sodium mb-1">Résultat</h4>
          <pre className="whitespace-pre-wrap break-words text-hermes-text max-h-60 overflow-auto font-mono text-mini">{tache.resultat}</pre>
        </section>
      )}
    </div>
  );
}
