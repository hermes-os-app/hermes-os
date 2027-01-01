"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { alea } from "@/components/braise/horloge-points";
import { useToile, type Pinceau } from "@/components/braise/use-toile";
import s from "@/components/braise/scene.module.css";
import { studioClient } from "@/services/api/studio";
import { genreDe, type Etat } from "./tableau";

/** Position, dérive et retard d'un point, avec sa couleur dans l'image. */
interface Grain { u: number; v: number; dx: number; dy: number; retard: number; couleur: string }
interface Trame { grains: Grain[]; colonnes: number; lignes: number }
const POINTS = 9000, SECONDES = 1.1;
const autour = (n: number) => (alea(n) + alea(n + 0.31) + alea(n + 0.67) - 1.5) / 1.5;

/** L'image réduite à ses propres points. Les couleurs sont arrondies et groupées : changer d'encre coûte plus cher que
 *  poser un grain. */
function tramer(i: HTMLImageElement): Trame | null {
  const c = document.createElement("canvas"), x = c.getContext("2d", { willReadFrequently: true });
  if (!x || !i.naturalWidth) return null;
  const rapport = i.naturalWidth / i.naturalHeight, colonnes = Math.max(1, Math.round(Math.sqrt(POINTS * rapport))), lignes = Math.max(1, Math.round(colonnes / rapport));
  c.width = colonnes; c.height = lignes;
  x.drawImage(i, 0, 0, colonnes, lignes);
  const d = x.getImageData(0, 0, colonnes, lignes).data, grains: Grain[] = [];
  for (let k = 0; k < colonnes * lignes; k++) {
    const q = (n: number) => d[k * 4 + n] & 0xf0 | 8;
    grains.push({ u: (k % colonnes + 0.5) / colonnes, v: (Math.floor(k / colonnes) + 0.5) / lignes, dx: autour(k), dy: autour(k + 2e4), retard: alea(k + 4e4), couleur: `rgb(${q(0)},${q(1)},${q(2)})` });
  }
  return { grains: grains.sort((a, b) => (a.couleur < b.couleur ? -1 : 1)), colonnes, lignes };
}

/** La toile, montée seulement pendant qu'elle sert : une image nette n'a plus de points à calculer. */
function Condensation({ trame, vide, part, onNette }: { trame: Trame | null; vide: boolean; part?: number; onNette: () => void }) {
  const depart = useRef(0), fini = useRef(onNette);
  fini.current = onNette;
  useEffect(() => { depart.current = 0; }, [trame]);
  const essaim = useMemo(() => Array.from({ length: 2600 }, (_, i) => [alea(i), Math.pow(alea(i + 3e3), 0.6), alea(i + 6e3) * Math.PI * 2]), []);
  const cours = part !== undefined;
  const toile = useToile(({ grain, l, h, t, calme, k }: Pinceau) => {
    if (!trame) {
      if (vide) for (const [r, a, d] of essaim) { const ang = d + t * (0.05 + 0.1 * (1 - a)); grain(l / 2 + Math.cos(ang) * a * l * 0.46, h * 0.46 + Math.sin(ang) * a * h * 0.4, 1.7, r > 0.8 ? k.vive : k.faible, 0.3 + 0.5 * r); }
      return;
    }
    if (!depart.current) depart.current = performance.now();
    const passe = calme ? 1 : (performance.now() - depart.current) / 1000 / SECONDES;
    const q = cours ? Math.min(Math.max(0.12, part), passe * 0.97) : passe;
    if (q >= 1) { fini.current(); return; }
    // La même place que l'image une fois nette : entière, centrée.
    const e = Math.min(l / trame.colonnes, h / trame.lignes), L = e * trame.colonnes, H = e * trame.lignes, x0 = (l - L) / 2, y0 = (h - H) / 2;
    for (const g of trame.grains) {
      const p = Math.max(0, Math.min(1, q * 1.7 - g.retard * 0.7)), loin = 1 - p * p * (3 - 2 * p), derive = loin * (60 + 34 * Math.sin(t * 0.9 + g.retard * 6));
      grain(x0 + g.u * L + g.dx * derive, y0 + g.v * H + g.dy * derive, loin > 0.3 ? 1.8 : e + 0.6, loin > 0.55 ? (g.retard > 0.6 ? k.vive : k.faible) : g.couleur, 0.35 + 0.65 * p);
    }
  }, 40);
  return <canvas ref={toile} className={s.toile} aria-hidden="true" />;
}

/**
 * Le plan choisi, en grand. L'image se condense à partir de ses propres points quand on l'ouvre ; pendant un rendu, elle
 * reste à la part déjà faite, et c'est le vrai avancement qu'on lit. Rendue, la vidéo se lit ici.
 */
export function GrandeVue({ bloc, apercu, etat, nom, legende }: { bloc?: { choisi: string }; apercu: string; etat?: Etat; nom: string; legende?: string }) {
  const chemin = bloc?.choisi || apercu, cours = etat?.etat === "cours";
  const [trame, setTrame] = useState<Trame | null>(null);
  const [nette, setNette] = useState(false);
  useEffect(() => {
    setTrame(null); setNette(false);
    if (!chemin) return;
    let vivant = true;
    const i = new Image();
    i.onload = () => { if (!vivant) return; let t: Trame | null = null; try { t = tramer(i); } catch { /* image d'un autre domaine : elle s'affiche sans se condenser */ } setTrame(t); if (!t) setNette(true); };
    i.onerror = () => { if (vivant) setNette(true); };
    i.src = studioClient.vignetteUrl(chemin);
    return () => { vivant = false; };
  }, [chemin]);
  const montree = nette && !cours;
  const part = Math.round((etat?.part ?? 0) * 100);
  return (
    <figure className="st-vue">
      <div>
        {!montree && <Condensation trame={trame} vide={!chemin} part={cours ? etat?.part ?? 0.5 : undefined} onNette={() => setNette(true)} />}
        {montree && chemin && (genreDe(chemin) === "video"
          ? <video key={chemin} src={studioClient.apercuUrl(chemin)} poster={studioClient.vignetteUrl(chemin)} controls loop playsInline preload="metadata" aria-label={nom} />
          : <img src={studioClient.fichierUrl(chemin)} alt={nom} decoding="async" />)}
      </div>
      <figcaption>
        {cours ? <><span role="progressbar" aria-label="Avancement du rendu" aria-valuemin={0} aria-valuemax={100} aria-valuenow={part}>En cours, {etat!.libelle}</span><b>{part} %</b></>
          : <span>{chemin ? legende : "Rien encore dans ce plan"}</span>}
      </figcaption>
    </figure>
  );
}
