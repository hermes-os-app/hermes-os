"use client";

import { useEffect, useRef, useState } from "react";

const PERIODE_MS = 60_000;
export const REPOS_MS = 5 * 60_000;

/** Recharger seul, seulement si personne n'y perd rien : fenêtre cachée ou délaissée, et aucun texte en cours. */
export function peutRecharger({ cachee, inactifMs, brouillon }: { cachee: boolean; inactifMs: number; brouillon: boolean }): boolean {
  return !brouillon && (cachee || inactifMs >= REPOS_MS);
}

function brouillonEnCours(): boolean {
  return [...document.querySelectorAll<HTMLTextAreaElement | HTMLInputElement>("textarea, input[type=text], input:not([type])")]
    .some((c) => c.value.trim() !== "" && c.value !== c.defaultValue);
}

/** Une fenêtre ouverte garde l'interface de son ouverture. Le 2026-12-26, celle de l'opérateur avait trois jours : aucune des
 *  livraisons n'y était visible, et elle relisait encore le thème toutes les 10 s (17 000 lignes par jour en base). */
export function NouvelleVersion() {
  const depart = useRef<string | null>(null);
  const dernierGeste = useRef(Date.now());
  const [prete, setPrete] = useState(false);

  useEffect(() => {
    const geste = () => { dernierGeste.current = Date.now(); };
    const gestes = ["pointerdown", "keydown", "wheel"] as const;
    gestes.forEach((g) => window.addEventListener(g, geste, { passive: true }));
    const regarder = async () => {
      try {
        const r = await fetch("/version-cockpit", { cache: "no-store" });
        if (!r.ok) return;
        const { version } = (await r.json()) as { version?: string };
        if (!version) return;
        depart.current ??= version;
        if (version === depart.current) return;
        if (peutRecharger({ cachee: document.hidden, inactifMs: Date.now() - dernierGeste.current, brouillon: brouillonEnCours() })) {
          window.location.reload();
        } else setPrete(true);
      } catch { /* serveur en redémarrage : on regardera à la minute suivante */ }
    };
    void regarder();
    const minuteur = setInterval(() => void regarder(), PERIODE_MS);
    return () => { clearInterval(minuteur); gestes.forEach((g) => window.removeEventListener(g, geste)); };
  }, []);

  if (!prete) return null;
  return (
    <div role="status" data-testid="nouvelle-version" className="fixed bottom-4 left-1/2 z-50 flex -translate-x-1/2 items-center gap-3 border border-hermes-border bg-hermes-surface px-4 py-2 text-sm">
      <span>Hermes OS a été mis à jour.</span>
      <button type="button" className="underline" onClick={() => window.location.reload()}>Recharger</button>
    </div>
  );
}
