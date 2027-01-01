"use client";

/** L'Égide : Athéna en constellation 3D au centre de la Garde (validée le 2026-11-15).
 *  Le nuage (~330 Ko) se charge à la demande ; jsdom n'a pas de canvas 2D, le composant s'y réduit à sa légende. */
import { useEffect, useRef, useState } from "react";
import { carteDisponible, carteEnPanne } from "@/components/matiere3d/disponible";
import { Aegis3D } from "./aegis-3d";
import type { EtatAthena } from "./athena-moteur";

export function AthenaConstellation({ etat }: { etat: EtatAthena }) {
  const [volume, setVolume] = useState(false);
  useEffect(() => setVolume(carteDisponible()), []);
  return volume ? <Aegis3D etat={etat} surPerte={() => { carteEnPanne(); setVolume(false); }} /> : <Constellation2D etat={etat} />;
}

/** La version d'avant la sculpture, gardée pour les navigateurs sans accélération graphique. */
function Constellation2D({ etat }: { etat: EtatAthena }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const scene = useRef<{ maj(e: EtatAthena): void; recentrer(s: "figure" | "visage"): void; detruire(): void } | null>(null);
  const etatRef = useRef(etat);
  const [etiquette, setEtiquette] = useState<{ l: string; x: number; y: number } | null>(null);
  const [echec, setEchec] = useState<string | null>(null);
  etatRef.current = etat;

  useEffect(() => {
    let vivant = true;
    const cv = ref.current;
    if (!cv || typeof cv.getContext !== "function" || !cv.getContext("2d")) return;
    void Promise.all([import("./athena-points"), import("./athena-moteur")]).then(([pts, moteur]) => {
      if (!vivant || !ref.current) return;
      try {
        scene.current = moteur.creerScene(ref.current, moteur.decoderNuage(pts.ATHENA_B64), etatRef.current,
          (l, x, y) => setEtiquette(l ? { l, x, y } : null));
      } catch (e) { setEchec(e instanceof Error ? e.message : String(e)); }
    }).catch((e) => setEchec(String(e)));
    return () => { vivant = false; scene.current?.detruire(); scene.current = null; };
  }, []);

  useEffect(() => { scene.current?.maj(etat); }, [etat]);

  return (
    <div className="flex h-full min-h-[340px] w-full flex-col" data-testid="athena">
      <div className="relative min-h-0 flex-1 overflow-hidden">
      <canvas ref={ref} className="absolute inset-0 block h-full w-full cursor-grab touch-pan-y" aria-label="Constellation d'Athéna : l'égide d'Aegis, ses règles, ses portes et ses demandes" role="img" />
      {echec ? <p className="b-mono absolute inset-x-4 top-1/2 text-center text-petit text-[var(--alarm)]">Constellation indisponible : {echec}</p> : null}
      {etiquette ? (
        <div className="b-mono pointer-events-none absolute z-[2] max-w-[260px] rounded-lg border border-[var(--line)] bg-[color-mix(in_srgb,var(--hermes-bg-deep)_88%,transparent)] px-2.5 py-1.5 text-petit text-hermes-text"
          style={{ left: Math.max(8, etiquette.x + 12), top: etiquette.y + 12 }}>{etiquette.l}</div>
      ) : null}
      </div>
      <div className="flex flex-nowrap justify-end gap-1.5 px-5 pt-2">
        <button type="button" className="rounded-md border border-[var(--line)] bg-[color-mix(in_srgb,var(--hermes-bg-deep)_70%,transparent)] px-2.5 text-petit text-hermes-muted hover:text-hermes-text-bright" onClick={() => scene.current?.recentrer("visage")}>Visage</button>
        <button type="button" className="rounded-md border border-[var(--line)] bg-[color-mix(in_srgb,var(--hermes-bg-deep)_70%,transparent)] px-2.5 text-petit text-hermes-muted hover:text-hermes-text-bright" onClick={() => scene.current?.recentrer("figure")}>Silhouette</button>
      </div>
    </div>
  );
}
