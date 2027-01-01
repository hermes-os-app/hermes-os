"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, ProgressBar } from "@/components/ui/card";
import {
  useDecisionApprobation,
  useProjectionExecution,
  useActionExecution,
  useFluxExecution,
} from "@/hooks/use-executions";
import {
  LIBELLES_PHASE,
  LIBELLES_RESEAU,
  variantePhase,
  type EtatReseau,
} from "@/lib/flux-execution";
import type { ActionExecution } from "@/services/client";
import type { ProjectionExecution } from "@/types/execution";
import { CarteAegis, CarteEntree } from "./flux";
import { InspecteurTache, PanneauTaches } from "./taches";
import { BlocResultat, RessourcesCompactes } from "./resultat";

const TEINTE_RESEAU: Record<EtatReseau, string> = {
  live: "text-hermes-arc",
  reconnexion: "text-hermes-gold",
  deconnecte: "text-hermes-alarm",
  evenements_manquants: "text-hermes-gold",
  relecture: "text-hermes-muted",
};

export function IndicateurReseau({ etat }: { etat: EtatReseau }) {
  return (
    <span data-testid="etat-reseau" data-etat={etat} className={`text-mini font-mono ${TEINTE_RESEAU[etat]}`}>
      {etat === "live" ? "● " : "○ "}
      {LIBELLES_RESEAU[etat]}
    </span>
  );
}

const ACTIONS: { id: ActionExecution; libelle: string; variante: "primary" | "ghost" | "danger" }[] = [
  { id: "demarrer", libelle: "Démarrer", variante: "primary" },
  { id: "pause", libelle: "Pause", variante: "ghost" },
  { id: "reprendre", libelle: "Reprendre", variante: "primary" },
  { id: "annuler", libelle: "Annuler", variante: "danger" },
];

export function ExecutionViewer({ id }: { id: string }) {
  const [enDirect, setEnDirect] = useState(false);
  const { data: projection, error, isLoading } = useProjectionExecution(id, enDirect);
  const flux = useFluxExecution(id, projection);
  useEffect(() => setEnDirect(flux.connecte), [flux.connecte]);

  if (isLoading) return <p className="text-petit font-mono text-hermes-muted p-4">chargement de l’exécution…</p>;
  if (error || !projection)
    return <p className="text-petit text-hermes-alarm p-4">Exécution introuvable : {String((error as Error | null)?.message ?? id)}</p>;
  return <Vue projection={projection} flux={flux} />;
}

function Vue({
  projection: p,
  flux,
}: {
  projection: ProjectionExecution;
  flux: ReturnType<typeof useFluxExecution>;
}) {
  const action = useActionExecution(p.id);
  const decision = useDecisionApprobation(p.id);
  const [refus, setRefus] = useState<string | null>(null);
  const [suite, setSuite] = useState<Record<string, unknown> | undefined>();
  const [tacheOuverte, setTacheOuverte] = useState<string | null>(null);
  const [curseur, setCurseur] = useState<number | null>(null);
  const [vueTaches, setVueTaches] = useState(true);

  const taches = useMemo(() => p.plan?.taches ?? [], [p.plan]);
  const titreDe = useMemo(() => new Map(taches.map((t) => [t.id, t.titre])), [taches]);
  const enRelecture = flux.etat === "relecture";
  const dernier = flux.entrees.length ? flux.entrees[flux.entrees.length - 1].seq : 0;
  const visibles = enRelecture && curseur !== null ? flux.entrees.filter((e) => e.seq <= curseur) : flux.entrees;

  // Suivre le bas du fil en direct, sans voler le défilement en relecture.
  const finDuFil = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!enRelecture) finDuFil.current?.scrollIntoView?.({ block: "nearest" });
  }, [flux.entrees.length, enRelecture]);

  const agir = (a: ActionExecution) => {
    setRefus(null);
    action.mutate(a, {
      onSuccess: (r) => setRefus(r.refus ?? r.avertissement ?? null),
      onError: (e) => setRefus((e as Error).message),
    });
  };

  // Une demande en file n'existe que parce qu'Aegis a rendu
  // `require_human_validation` : le verdict se lit sur elle, jamais sur la
  // dernière décision du fil, qui peut concerner une demande antérieure.
  const approbation = p.approbation_en_attente;
  const verdictAegis = approbation ? "require_human_validation" : undefined;

  const ouverte = taches.find((t) => t.id === tacheOuverte);
  const enPreparation = p.phase === "preparation";

  return (
    <div className="space-y-3">
      {/* En-tête */}
      <div className="border border-hermes-border bg-hermes-elevated/30 clip-corner-sm px-4 py-3 space-y-2">
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-lu font-semibold text-hermes-text truncate">{p.titre || p.demande}</span>
              <Badge variant="magenta">{p.mode === "mission" ? "Mission" : "Objectif"}</Badge>
              <Badge variant={variantePhase(p.phase)}>{LIBELLES_PHASE[p.phase] ?? p.phase}</Badge>
              <IndicateurReseau etat={flux.etat} />
            </div>
            {p.projet ? (
              <div className="text-mini font-mono text-hermes-muted truncate">
                projet {p.projet.nom} · {p.projet.racine || p.projet.depot}{p.projet.branche ? ` · ${p.projet.branche}` : ""}
              </div>
            ) : (
              <div className="text-mini font-mono text-hermes-muted">aucun projet — pas d’accès aux fichiers</div>
            )}
            {p.raison && <div className="text-petit text-hermes-gold">{p.raison}</div>}
          </div>
          <div className="flex gap-2">
            {ACTIONS.filter((a) => p.actions[a.id]).map((a) => (
              <Button key={a.id} size="sm" variant={a.variante} disabled={action.isPending} onClick={() => agir(a.id)}>
                {a.libelle}
              </Button>
            ))}
          </div>
        </div>
        {p.progression.total > 0 && (
          <div className="flex items-center gap-3">
            <ProgressBar value={p.progression.pct} size="sm" className="flex-1" />
            <span className="text-mini font-mono text-hermes-muted shrink-0">
              {p.progression.terminees}/{p.progression.total}
              {p.progression.echouees > 0 && ` · ${p.progression.echouees} échouée(s)`}
            </span>
          </div>
        )}
        <RessourcesCompactes projection={p} />
        {refus && <p data-testid="refus" className="text-petit text-hermes-alarm">{refus}</p>}
        {p.avertissement && <p className="text-petit text-hermes-gold">{p.avertissement}</p>}
      </div>

      {/* Aperçu d'une mission préparée : le plan avant le lancement */}
      {enPreparation && (
        <div className="border border-hermes-sodium/40 bg-hermes-sodium/[0.04] clip-corner-sm px-4 py-3 space-y-2">
          <div className="text-petit font-semibold text-hermes-text">
            Aperçu du plan — {taches.length} tâche(s), {p.plan?.vagues.length ?? 0} vague(s)
            {p.plan?.generique && <span className="text-hermes-gold font-normal"> · plan générique</span>}
          </div>
          {p.porte_previsionnelle && (
            <p className="text-petit">
              <span className="font-mono text-hermes-muted">🛡 porte prévisionnelle :</span>{" "}
              <span className="text-hermes-text">{p.porte_previsionnelle.verdict}</span>
              {p.porte_previsionnelle.raison && <span className="text-hermes-muted"> — {p.porte_previsionnelle.raison}</span>}
            </p>
          )}
        </div>
      )}

      {/* Tâches / DAG */}
      {taches.length > 0 && (
        <div className="space-y-2">
          <button
            type="button"
            onClick={() => setVueTaches((v) => !v)}
            className="text-mini font-mono libelle text-hermes-muted hover:text-hermes-text"
          >
            {vueTaches ? "▾" : "▸"} Tâches
          </button>
          {vueTaches && (
            <PanneauTaches
              taches={taches}
              vagues={p.plan?.vagues ?? []}
              courante={p.tache_courante}
              selection={tacheOuverte}
              onSelection={(t) => setTacheOuverte((o) => (o === t ? null : t))}
            />
          )}
          {ouverte && (
            <InspecteurTache
              tache={ouverte}
              recuperation={p.recuperation.find((r) => r.tache === ouverte.id)}
              onFermer={() => setTacheOuverte(null)}
            />
          )}
        </div>
      )}

      {/* Le fil */}
      <div className="space-y-2">
        {enRelecture && dernier > 0 && (
          <label className="flex items-center gap-3 text-mini font-mono text-hermes-muted">
            <span>Relecture</span>
            <input
              aria-label="Curseur de relecture"
              type="range"
              min={1}
              max={dernier}
              value={curseur ?? dernier}
              onChange={(e) => setCurseur(Number(e.target.value))}
              className="flex-1"
            />
            <span>{curseur ?? dernier}/{dernier}</span>
          </label>
        )}
        {visibles.length === 0 ? (
          <p className="text-petit font-mono text-hermes-muted">
            {enPreparation ? "Rien n’a encore tourné." : "Aucune entrée dans le journal."}
          </p>
        ) : (
          <ol className="space-y-1">
            {visibles.map((e) => (
              <CarteEntree key={e.seq} entree={e} titreTache={e.task_id ? titreDe.get(e.task_id) : undefined} />
            ))}
          </ol>
        )}
        {approbation && (
          <CarteAegis
            approbation={approbation}
            verdict={verdictAegis}
            enCours={decision.isPending}
            erreur={decision.error ? (decision.error as Error).message : undefined}
            suite={suite}
            onDecider={(approuve) =>
              decision.mutate({ approbationId: approbation.id, approuve }, { onSuccess: (r) => setSuite(r.suite) })
            }
          />
        )}
        {!approbation && suite && (
          <p data-testid="suite-accord" className="text-petit font-mono text-hermes-muted">
            suite de l’accord : {JSON.stringify(suite)}
          </p>
        )}
        {(!enRelecture || curseur === null || curseur >= dernier) && <BlocResultat projection={p} />}
        <div ref={finDuFil} />
      </div>
    </div>
  );
}
