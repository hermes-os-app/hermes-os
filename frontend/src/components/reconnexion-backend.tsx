"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";
/** Tout va bien : une sonde lente suffit, car toute requête en échec en déclenche une aussitôt.
 *  À 1,5 s en permanence, cette seule sonde faisait la moitié du trafic d'un écran au repos. */
const REPOS_MS = 15_000;
const COUPURE_MS = 1500;
/** Deux sondes de suite sans réponse : une seule peut tomber sur un pic de charge. */
const ECHECS_AVANT_COUPURE = 2;

/** Sonde de vivacité du backend, sans dépendre de React Query : c'est elle qui
 *  décide quand les requêtes des panneaux valent la peine d'être affichées. */
export async function backendRepond(signal?: AbortSignal): Promise<boolean> {
  try {
    const r = await fetch(`${API_BASE}/health`, { cache: "no-store", signal });
    return r.ok;
  } catch {
    return false;
  }
}

/** Pendant un redémarrage du backend (bouton Services, `systemctl`, mise à
 *  jour), chaque panneau affichait sa propre erreur brute — « Failed to fetch »,
 *  « 502 », « Connection refused » — des dizaines à la fois, puis se
 *  rafraîchissait seul à son prochain tour. Un seul écran dit désormais la vérité
 *  (le backend revient), et au retour tout est relu d'un coup au lieu
 *  d'attendre dix secondes par panneau. */
export function ReconnexionBackend() {
  const queryClient = useQueryClient();
  const [coupe, setCoupe] = useState(false);
  const [depuis, setDepuis] = useState<number | null>(null);
  const [secondes, setSecondes] = useState(0);
  const echecs = useRef(0);
  const etaitCoupe = useRef(false);

  useEffect(() => {
    let actif = true;
    let enCours = false;
    let minuterie: number | undefined;
    const planifier = (ms: number) => {
      window.clearTimeout(minuterie);
      // Fenêtre cachée : personne ne lit l'écran, et le retour au premier plan relance la sonde.
      if (actif && !document.hidden) minuterie = window.setTimeout(sonder, ms);
    };
    const sonder = async () => {
      if (enCours) return;
      enCours = true;
      const ok = await backendRepond();
      enCours = false;
      if (!actif) return;
      if (ok) {
        echecs.current = 0;
        if (etaitCoupe.current) {
          etaitCoupe.current = false;
          setCoupe(false);
          setDepuis(null);
          // Les erreurs en cache datent de la coupure : on relit tout.
          void queryClient.resetQueries();
        }
      } else {
        echecs.current += 1;
        if (echecs.current >= ECHECS_AVANT_COUPURE && !etaitCoupe.current) {
          etaitCoupe.current = true;
          setCoupe(true);
          setDepuis(Date.now());
        }
      }
      planifier(ok ? REPOS_MS : COUPURE_MS);
    };
    // Une requête en échec est le premier signe d'une coupure ; pendant une coupure connue, la sonde a son propre rythme.
    const desabonner = queryClient.getQueryCache().subscribe((e) => {
      if (e.type === "updated" && e.action.type === "error" && echecs.current === 0) void sonder();
    });
    const auRetour = () => {
      if (document.hidden) window.clearTimeout(minuterie);
      else void sonder();
    };
    document.addEventListener("visibilitychange", auRetour);
    planifier(COUPURE_MS);
    return () => {
      actif = false;
      window.clearTimeout(minuterie);
      desabonner();
      document.removeEventListener("visibilitychange", auRetour);
    };
  }, [queryClient]);

  useEffect(() => {
    if (depuis === null) return;
    const id = window.setInterval(() => setSecondes(Math.round((Date.now() - depuis) / 1000)), 500);
    return () => window.clearInterval(id);
  }, [depuis]);

  if (!coupe) return null;
  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="reconnexion-backend"
      className="fixed z-50 flex flex-col items-center justify-center gap-4 text-center"
      style={{
        left: "var(--rail-w)",
        top: "var(--bar-h)",
        right: 0,
        bottom: "var(--foot-h)",
        background: "color-mix(in srgb, var(--hermes-bg-deep) 96%, transparent)",
      }}
    >
      <span className="b-pt v" style={{ width: 10, height: 10 }} />
      <div className="b-constat" style={{ maxWidth: "32rem" }}>
        Hermes OS ne répond plus.
        <small>redémarrage ou coupure, reconnexion automatique · {secondes} s · les écrans se relisent au retour</small>
      </div>
    </div>
  );
}
