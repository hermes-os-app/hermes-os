"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Forge, PalierQualite } from "@/components/forge3d/moteur";
import type { OccupationStation } from "./modele";

/** WebGL disponible ? Testé sur un canvas jetable, contexte rendu aussitôt. */
export function webglDisponible(): boolean {
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl2") ?? c.getContext("webgl");
    (gl as WebGLRenderingContext | null)?.getExtension("WEBGL_lose_context")?.loseContext();
    return !!gl;
  } catch {
    return false;
  }
}

export function mouvementReduit(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

// Styles des étiquettes que le moteur crée lui-même (il y écrit du texte via `textContent`, jamais du HTML).
const STYLES = `
.forge-3d{position:relative;overflow:hidden;background:#0a0a0a}
.forge-3d canvas{display:block;width:100%;height:100%;cursor:grab;touch-action:none}
.forge-etiquettes{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.forge-lab,.forge-tag{position:absolute;left:0;top:0;white-space:nowrap;text-align:center}
.forge-lab{display:flex;flex-direction:column;align-items:center;line-height:1.35;text-shadow:0 0 6px #000,0 0 3px #000,0 1px 2px #000}
.forge-lab b{font-size:13px;font-weight:600;color:#c9bfb2}.forge-lab i{font-style:normal;font-size:12px;color:#b9ada0}
.forge-lab.cours b{color:#ffe3bd}.forge-lab.cours i{color:#ffb35c}.forge-lab.attente b,.forge-lab.attente i{color:#ffd970}
.forge-lab.bloque b,.forge-lab.bloque i{color:#ff7a66}
.forge-tag{pointer-events:auto;cursor:pointer;max-width:190px;overflow:hidden;text-overflow:ellipsis;font-size:12px;line-height:1.3;padding:3px 9px;
  border-radius:3px;color:#fff;background:#0d0a08e0;border:1px solid #e68e0d}
.forge-tag.attente{border-color:#ffd970}.forge-tag.bloque{border-color:#ff5a45;color:#ffc9c0}.forge-tag.repos{border-color:#6d6258;color:#d8cec2}
.forge-tag.suivi{background:#4a2c08}.forge-tag.part{opacity:0;transition:opacity .8s}.forge-tag:focus-visible{outline:2px solid #ffd28a;outline-offset:2px}
.forge-tag.etroit{min-height:0!important;max-width:118px;font-size:11px;padding:3px 7px}.forge-tag.etroit:before{content:"";position:absolute;inset:-8px}
`;

/** La forge d'Héphaïstos alimentée par l'occupation réelle des six stations (`modele.occupation`) — la même projection que
 *  la vue 2D. Repli fourni par l'appelant si WebGL manque ou si le contexte est perdu. Suspendue hors écran et
 *  onglet masqué, tampons rendus après 20 s de veille, tout libéré au démontage. */
export default function Scene3D({
  stations, onChoisir, repli, qualite = "standard", fps = 30, suivi = null, jetonVue = 0, hauteur = "100%",
}: {
  stations: OccupationStation[];
  onChoisir: (id: string) => void;
  repli: ReactNode;
  qualite?: PalierQualite;
  fps?: 30 | 60;
  /** Travail que la caméra suit ; `null` = caméra libre. */
  suivi?: string | null;
  /** Incrémenté pour ramener la caméra à la vue d'ensemble. */
  jetonVue?: number;
  hauteur?: number | string;
}) {
  const hote = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const moteur = useRef<Forge | null>(null);
  const [indispo, setIndispo] = useState<string | null>(null);
  const derniers = useRef({ stations, qualite, fps, suivi });
  derniers.current = { stations, qualite, fps, suivi };
  const rappel = useRef(onChoisir);
  rappel.current = onChoisir;

  useEffect(() => {
    const el = canvas.current;
    const boite = hote.current;
    if (!el || !boite) return;
    if (!webglDisponible()) {
      setIndispo("WebGL indisponible : vue 2D.");
      return;
    }
    let annule = false;
    let nettoyer = () => {};
    void import("@/components/forge3d/moteur").then(({ creerForge }) => {
      if (annule) return;
      let m: Forge;
      try {
        m = creerForge(el, boite, {
          fps: derniers.current.fps,
          qualite: derniers.current.qualite,
          mouvementReduit: mouvementReduit(),
          onTravail: (id) => rappel.current(id),
          surContextePerdu: () => {
            setIndispo("Contexte WebGL perdu : vue 2D.");
            queueMicrotask(() => m.dispose());
          },
        });
      } catch {
        setIndispo("Initialisation WebGL impossible : vue 2D.");
        return;
      }
      moteur.current = m;
      m.maj(derniers.current.stations);
      m.suivre(derniers.current.suivi);
      const ro = typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => m.redimensionner(boite.clientWidth, boite.clientHeight))
        : null;
      ro?.observe(boite);
      m.demarrer();
      nettoyer = () => {
        ro?.disconnect();
        m.dispose();
        moteur.current = null;
      };
    });
    return () => {
      annule = true;
      nettoyer();
    };
  }, []);

  useEffect(() => { moteur.current?.maj(stations); }, [stations]);
  useEffect(() => { moteur.current?.definirQualite({ qualite, fps }); }, [qualite, fps]);
  useEffect(() => { moteur.current?.suivre(suivi); }, [suivi]);
  useEffect(() => { if (jetonVue) moteur.current?.vueEnsemble(); }, [jetonVue]);

  if (indispo) {
    return (
      <div>
        <p role="status" className="mb-2 text-petit text-hermes-gold">{indispo}</p>
        {repli}
      </div>
    );
  }
  return (
    <>
      <style dangerouslySetInnerHTML={{ __html: STYLES }} />
      <div ref={hote} className="forge-3d" style={{ height: hauteur }}>
        <canvas
          ref={canvas}
          aria-label="La forge d'Héphaïstos : six postes, un par étape, et un trépied par travail ; fais tourner avec la souris, zoome à la molette, clique un trépied pour ouvrir son travail"
        />
      </div>
    </>
  );
}
