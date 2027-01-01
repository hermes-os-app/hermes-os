"use client";

import React, { useEffect, useState } from "react";
import { ShieldAlert, ShieldCheck, ShieldX } from "lucide-react";
import type { AccordDemande } from "@/services/conversation-stream";
import { Bloc } from "./rendu-outils";

/**
 * Une action suspendue par Aegis, dans le tour qui l'a demandée (2026-10-08).
 *
 * La carte dit ce qui va être fait, où, pourquoi, avec quel risque et
 * jusqu'à quand l'action attend. « Autoriser » et « Refuser » passent par
 * la file d'Aegis (`POST /security/approvals/{id}`) : c'est la porte qui
 * attendait côté serveur qui relance l'action — la même, au même endroit
 * du tour. Rien ici ne l'exécute.
 */

export type EtatAccord = "attente" | "envoi" | "approved" | "refused" | "expired";

export interface AccordEntry extends AccordDemande {
  etat: EtatAccord;
  detail?: string;
}

const RISQUE: Record<string, string> = {
  faible: "border-hermes-green/40 text-hermes-green",
  moyen: "border-hermes-amber/40 text-hermes-amber",
  "élevé": "border-hermes-red/50 text-hermes-red",
};

function restant(expire: string, maintenant: number): string {
  const ms = new Date(expire).getTime() - maintenant;
  if (!Number.isFinite(ms) || ms <= 0) return "échéance passée";
  const s = Math.round(ms / 1000);
  return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
}

export function CarteAccord({ accord, onDecider }: {
  accord: AccordEntry;
  onDecider: (id: string, approuve: boolean, racineDeProjet?: string, toujours?: boolean) => void;
}) {
  const [maintenant, setMaintenant] = useState(() => Date.now());
  const [diffOuvert, setDiffOuvert] = useState(false);
  const enAttente = accord.etat === "attente" || accord.etat === "envoi";
  useEffect(() => {
    if (!enAttente) return;
    const t = setInterval(() => setMaintenant(Date.now()), 1000);
    return () => clearInterval(t);
  }, [enAttente]);

  const Icone = accord.etat === "approved" ? ShieldCheck : accord.etat === "attente" || accord.etat === "envoi"
    ? ShieldAlert : ShieldX;
  const cadre = accord.etat === "approved" ? "border-hermes-green/35 bg-hermes-green/[0.05]"
    : enAttente ? "border-hermes-amber/45 bg-hermes-amber/[0.07]" : "border-hermes-red/30 bg-hermes-red/[0.05]";

  return (
    <div role="group" aria-label="Autorisation Aegis" data-approval-id={accord.approval_id}
      className={`mb-2 rounded-lg border px-3 py-2.5 ${cadre}`}>
      <div className="flex items-start gap-2">
        <Icone size={14} className={`mt-0.5 shrink-0 ${enAttente ? "text-hermes-amber" : accord.etat === "approved" ? "text-hermes-green" : "text-hermes-red"}`} />
        <div className="min-w-0 flex-1">
          <p className="text-corps leading-snug text-hermes-text-bright">
            Hermes demande ton accord pour <strong>{accord.action || accord.action_type}</strong>
            {accord.cible && <> — <code className="font-mono text-petit text-hermes-cyan">{accord.cible}</code></>}
          </p>
          <p className="mt-1 text-petit leading-snug text-hermes-muted">{accord.raison}</p>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 font-mono text-mini">
            <span className={`rounded border px-1.5 py-0.5 libelle ${RISQUE[accord.risque] ?? RISQUE["élevé"]}`}>
              risque {accord.risque}
            </span>
            <span className="rounded border border-hermes-border px-1.5 py-0.5 text-hermes-dim">{accord.action_type}</span>
            {enAttente && (
              <span className="text-hermes-dim" title="Au-delà, l'action est refusée à l'agent ; la demande reste dans la Garde.">
                action suspendue · encore {restant(accord.expire_le, maintenant)}
              </span>
            )}
          </div>
        </div>
      </div>

      {accord.diff && (
        <div className="mt-2">
          <button onClick={() => setDiffOuvert((v) => !v)}
            className="font-mono text-mini libelle text-hermes-dim hover:text-hermes-cyan">
            {diffOuvert ? "Masquer" : "Voir"} ce qui change
          </button>
          {diffOuvert && <div className="mt-1"><Bloc titre="Diff" texte={accord.diff} diff /></div>}
        </div>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-2">
        {accord.etat === "attente" && (
          <>
            <button onClick={() => onDecider(accord.approval_id, true)}
              className="rounded-md border border-hermes-green/50 bg-hermes-green/10 px-2.5 py-1 font-mono
                text-mini uppercase tracking-wider text-hermes-green hover:bg-hermes-green/20">
              Autoriser
            </button>
            {accord.toujours && (
              <button onClick={() => onDecider(accord.approval_id, true, undefined, true)}
                title={accord.action_type === "file_write"
                  ? "L'assistant pourra modifier les fichiers de ce dossier sans demander. À reprendre dans la Garde, Sécurité, Mes autorisations."
                  : "Cette commande passera sans carte dans ce projet. À reprendre dans la Garde, Sécurité, Mes autorisations."}
                className="max-w-full truncate rounded-md border border-hermes-green/40 px-2.5 py-1 text-petit
                  text-hermes-green hover:bg-hermes-green/10">
                Toujours autoriser <code>{accord.toujours}</code>
              </button>
            )}
            {accord.portee_racine && (
              <button onClick={() => onDecider(accord.approval_id, true, accord.portee_racine)}
                title="Les prochaines commandes de ce projet passent sans carte pendant 30 min, 50 au plus. Les commandes sensibles gardent la leur."
                className="rounded-md border border-hermes-green/40 px-2.5 py-1 font-mono text-mini
                  uppercase tracking-wider text-hermes-green hover:bg-hermes-green/10">
                Projet · 30 min
              </button>
            )}
            <button onClick={() => onDecider(accord.approval_id, false)}
              className="rounded-md border border-hermes-red/50 bg-hermes-red/10 px-2.5 py-1 font-mono
                text-mini uppercase tracking-wider text-hermes-red hover:bg-hermes-red/20">
              Refuser
            </button>
            <span className="font-mono text-mini text-hermes-dim">ou dites « autorise » / « refuse »</span>
          </>
        )}
        {accord.etat === "envoi" && <span className="font-mono text-mini text-hermes-dim">décision transmise…</span>}
        {accord.etat === "approved" && (
          <span className="font-mono text-mini text-hermes-green">✓ autorisée — {accord.detail || "l'action reprend"}</span>
        )}
        {accord.etat === "refused" && (
          <span className="font-mono text-mini text-hermes-red">✗ refusée — {accord.detail || "l'action n'a pas lieu"}</span>
        )}
        {accord.etat === "expired" && (
          <span className="font-mono text-mini text-hermes-amber">⏱ {accord.detail || "sans décision"}</span>
        )}
      </div>
    </div>
  );
}
