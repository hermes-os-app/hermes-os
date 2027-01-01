"use client";

import { useState } from "react";
import { Badge, Button } from "@/components/ui/card";
import { iconeGenre, LIBELLES_GENRE } from "@/lib/flux-execution";
import type { Approbation, EntreeJournal } from "@/types/execution";

function heure(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleTimeString("fr-FR", { hour12: false });
}

const TEINTE_NIVEAU: Record<string, string> = {
  info: "border-hermes-border",
  warning: "border-hermes-gold/50",
  error: "border-hermes-alarm/60",
};

/** Une entrée du fil. Les `donnees` restent repliées : c'est la preuve,
 *  pas le récit — on l'ouvre quand on doute du titre. */
export function CarteEntree({
  entree,
  titreTache,
}: {
  entree: EntreeJournal;
  titreTache?: string;
}) {
  const [ouvert, setOuvert] = useState(false);
  const aDonnees = entree.donnees && Object.keys(entree.donnees).length > 0;
  return (
    <li
      data-testid="entree-journal"
      data-seq={entree.seq}
      className={`flex gap-3 px-3 py-2 border-l-2 ${TEINTE_NIVEAU[entree.niveau] ?? "border-hermes-border"} bg-hermes-elevated/30`}
    >
      <span aria-label={LIBELLES_GENRE[entree.genre] ?? entree.genre} className="text-base leading-5 w-5 text-center shrink-0">
        {iconeGenre(entree.genre)}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2 flex-wrap">
          <span className="text-petit text-hermes-text">{entree.titre}</span>
          {titreTache && (
            <span className="text-mini font-mono text-hermes-steel truncate">· {titreTache}</span>
          )}
          {entree.attribution === "projet" && (
            <span
              className="text-mini font-mono text-hermes-gold"
              title="Aucune preuve ne relie cet événement à l'exécution : il est rattaché parce qu'elle était la seule à tourner sur ce projet."
            >
              rattaché par projet
            </span>
          )}
          {entree.attempt > 1 && (
            <span className="text-mini font-mono text-hermes-muted">tentative {entree.attempt}</span>
          )}
        </div>
        {aDonnees && (
          <button
            type="button"
            onClick={() => setOuvert((o) => !o)}
            className="text-mini font-mono text-hermes-muted hover:text-hermes-text"
          >
            {ouvert ? "▾ masquer le détail" : "▸ détail"}
          </button>
        )}
        {ouvert && aDonnees && (
          <pre className="mt-1 text-mini font-mono text-hermes-muted whitespace-pre-wrap break-all max-h-60 overflow-auto">
            {JSON.stringify(entree.donnees, null, 2)}
          </pre>
        )}
      </div>
      <time className="text-mini font-mono text-hermes-muted shrink-0" dateTime={entree.horodatage}>
        {heure(entree.horodatage)}
      </time>
    </li>
  );
}

/** Une demande d'accord Aegis, dans le fil, là où l'exécution s'est arrêtée.
 *  La décision passe par la même porte que la page Sécurité (usage unique,
 *  durée limitée) ; la suite qu'en donne le backend est affichée telle
 *  quelle, parce qu'« approuvé » ne veut pas dire « reparti ». */
export function CarteAegis({
  approbation,
  verdict,
  onDecider,
  enCours,
  suite,
  erreur,
}: {
  approbation: Approbation;
  verdict?: string;
  onDecider: (approuve: boolean) => void;
  enCours: boolean;
  suite?: Record<string, unknown>;
  erreur?: string;
}) {
  const enAttente = approbation.status === "pending" && !approbation.expired;
  return (
    <div
      data-testid="carte-aegis"
      className="border border-hermes-gold/50 bg-hermes-gold/[0.06] clip-corner-sm px-4 py-3 space-y-2"
    >
      <div className="flex items-center gap-2">
        <span className="text-base">🛡</span>
        <span className="text-petit font-semibold text-hermes-gold">Aegis demande un accord</span>
        <Badge variant={enAttente ? "warning" : approbation.status === "approved" ? "success" : "danger"}>
          {approbation.expired ? "expirée" : { pending: "en attente", approved: "approuvée", refused: "refusée", used: "utilisée" }[approbation.status]}
        </Badge>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-petit">
        <dt className="font-mono text-hermes-muted">action</dt>
        <dd className="text-hermes-text">{approbation.action_type}{approbation.description ? ` — ${approbation.description}` : ""}</dd>
        <dt className="font-mono text-hermes-muted">cible</dt>
        <dd className="text-hermes-text font-mono break-all">{approbation.target_path ?? "—"}</dd>
        <dt className="font-mono text-hermes-muted">raison</dt>
        <dd className="text-hermes-text">{approbation.reason || "—"}</dd>
        {verdict && (
          <>
            <dt className="font-mono text-hermes-muted">verdict</dt>
            <dd className="text-hermes-text">{verdict}</dd>
          </>
        )}
        {approbation.portee && (
          <>
            <dt className="font-mono text-hermes-muted">portée</dt>
            <dd className="text-hermes-text">{approbation.portee}</dd>
          </>
        )}
      </dl>
      {enAttente && (
        <div className="flex gap-2">
          <Button variant="success" size="sm" disabled={enCours} onClick={() => onDecider(true)}>
            Approuver
          </Button>
          <Button variant="danger" size="sm" disabled={enCours} onClick={() => onDecider(false)}>
            Refuser
          </Button>
        </div>
      )}
      {erreur && <p className="text-petit text-hermes-alarm">{erreur}</p>}
      {suite && (
        <p data-testid="suite-accord" className="text-petit font-mono text-hermes-muted">
          suite : {formaterSuite(suite)}
        </p>
      )}
    </div>
  );
}

function formaterSuite(suite: Record<string, unknown>): string {
  const parties = Object.entries(suite)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => `${k} ${typeof v === "object" ? JSON.stringify(v) : String(v)}`);
  return parties.join(" · ") || "aucune";
}
