"use client";

import { useState } from "react";
import { useKvCapabilities, useSetKvOverride } from "@/hooks/use-kv-override";

/** Édition réelle du KV cache d'un tag llama.cpp résident (2026-09-26,
 *  volet frontend du chantier llama.cpp §2). Les options viennent
 *  toujours de `GET .../kv-capabilities/{tag}` — jamais une liste
 *  hardcodée — et "Appliquer" ne prétend jamais un succès local : l'état
 *  affiché après coup vient de la réponse réelle du serveur
 *  (`reload_triggered`/`reloaded`/`status`), et `/system/model-runtime`
 *  est réinterrogé pour montrer ce qui tourne vraiment. */
export function KvOverrideControl({ tag }: { tag: string }) {
  const [open, setOpen] = useState(false);
  const capabilities = useKvCapabilities(open ? tag : null);
  const setOverride = useSetKvOverride();
  const [ctk, setCtk] = useState<string | null>(null);
  const [ctv, setCtv] = useState<string | null>(null);

  if (!open) {
    return (
      <button
        onClick={() => setOpen(true)}
        className="mt-1 font-mono text-mini libelle text-hermes-sodium hover:text-hermes-cyan"
      >
        Modifier KV
      </button>
    );
  }

  const data = capabilities.data;
  const selectedCtk = ctk ?? data?.ctk_applied ?? "";
  const selectedCtv = ctv ?? data?.ctv_applied ?? "";
  const inchange = data && selectedCtk === data.ctk_applied && selectedCtv === data.ctv_applied;

  return (
    <div className="mt-2 border border-hermes-border/50 p-2 clip-corner-sm">
      {capabilities.isPending && (
        <div className="font-mono text-mini text-hermes-muted">Lecture des capacités…</div>
      )}
      {capabilities.isError && (
        <div className="font-mono text-mini text-hermes-alarm">
          Capacités indisponibles : {capabilities.error instanceof Error ? capabilities.error.message : "erreur"}
        </div>
      )}
      {data && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1 font-mono text-mini text-hermes-muted">
              K
              <select
                value={selectedCtk}
                onChange={(e) => setCtk(e.target.value)}
                className="rounded border border-hermes-border/60 bg-hermes-elevated/50 px-1 py-0.5 font-mono text-mini text-hermes-text-bright"
              >
                {data.ctk_options.map((opt) => <option key={opt} value={opt}>{opt}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-1 font-mono text-mini text-hermes-muted">
              V
              <select
                value={selectedCtv}
                onChange={(e) => setCtv(e.target.value)}
                className="rounded border border-hermes-border/60 bg-hermes-elevated/50 px-1 py-0.5 font-mono text-mini text-hermes-text-bright"
              >
                {data.ctv_options.map((opt) => <option key={opt} value={opt}>{opt}</option>)}
              </select>
            </label>
            <button
              disabled={inchange || setOverride.isPending}
              onClick={() => setOverride.mutate({ tag, ctk: selectedCtk, ctv: selectedCtv })}
              className="rounded border border-hermes-cyan/50 px-2 py-0.5 font-mono text-mini uppercase
                text-hermes-cyan transition-colors hover:bg-hermes-cyan/10 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {setOverride.isPending ? "Application…" : "Appliquer"}
            </button>
            <button
              onClick={() => setOpen(false)}
              className="font-mono text-mini text-hermes-dim hover:text-hermes-muted"
            >
              Fermer
            </button>
          </div>
          <KvOverrideStatus result={setOverride.data} error={setOverride.error} resident={data.resident} />
        </>
      )}
    </div>
  );
}

/** Distingue les quatre états réels que le closure criterion demande :
 *  appliqué, en attente d'un prochain chargement, reload nécessaire (posé
 *  mais pas encore résident), échec — jamais un "appliqué" optimiste. */
function KvOverrideStatus({
  result, error, resident,
}: {
  result: { status: string; reload_triggered: boolean; reloaded: boolean } | undefined;
  error: unknown;
  resident: boolean;
}) {
  if (error) {
    return (
      <div className="mt-1.5 font-mono text-mini text-hermes-alarm">
        Échec : {error instanceof Error ? error.message : "erreur inconnue"}
      </div>
    );
  }
  if (!result) return null;
  if (result.status === "en_attente") {
    return (
      <div className="mt-1.5 font-mono text-mini text-hermes-amber">
        En attente — s&apos;appliquera au prochain chargement de ce modèle
        {!resident && " (non résident actuellement)"}.
      </div>
    );
  }
  if (result.reload_triggered && result.reloaded) {
    return <div className="mt-1.5 font-mono text-mini text-hermes-green">Appliqué — llama-server a rechargé.</div>;
  }
  if (result.reload_triggered && !result.reloaded) {
    return <div className="mt-1.5 font-mono text-mini text-hermes-muted">Déjà dans cet état — aucun rechargement nécessaire.</div>;
  }
  return null;
}