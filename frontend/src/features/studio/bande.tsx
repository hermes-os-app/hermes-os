"use client";

import { useEffect, useMemo, useRef, useState, type PointerEvent as PE } from "react";
import { alea } from "@/components/braise/horloge-points";
import { useToile, type Pinceau } from "@/components/braise/use-toile";
import s from "@/components/braise/scene.module.css";
import { studioClient } from "@/services/api/studio";
import { dureeLue, type EtatDuPlan } from "./film-logique";

const BORD = 58, FIN = 104, PAS_MINI = 92, AXE = 82, TOUR = Math.PI * 2;
/** Un tirage entre −1 et 1, serré autour de zéro : le courant est dense au milieu et se perd sur ses bords. */
const autour = (n: number) => (alea(n) + alea(n + 0.31) + alea(n + 0.67) - 1.5) / 1.5;

/**
 * Le film : un courant de points, avec les plans posés dessus dans l'ordre, jusqu'à l'essaim « Le film » qui se remplit à
 * mesure. Le courant s'éclaire sous un plan qui a sa vidéo, s'élargit sous celui qui se fabrique, pâlit sous un plan vide.
 *
 * La toile ne fait que la largeur visible : un film de 74 plans en demanderait une de 7 000 points de large. Elle suit le
 * défilement, elle ne défile pas.
 */
export function Bande({ plans, choisi, secondes, total, onChoisir, onDeplacer, onVoir }: {
  plans: EtatDuPlan[]; choisi: string; secondes: Record<string, number>; total: number;
  onChoisir: (id: string) => void; onDeplacer: (id: string, vers: number) => void; onVoir: () => void;
}) {
  const defile = useRef<HTMLDivElement>(null);
  const [largeur, setLargeur] = useState(900);
  useEffect(() => {
    const el = defile.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const o = new ResizeObserver(() => setLargeur(el.clientWidth));
    o.observe(el);
    return () => o.disconnect();
  }, []);
  const n = Math.max(1, plans.length), W = Math.max(largeur, n * PAS_MINI + BORD + FIN), pas = (W - BORD - FIN) / n;
  const x = (i: number) => BORD + i * pas;
  const rang = plans.findIndex((p) => p.plan.id === choisi);
  useEffect(() => {
    const el = defile.current, u = BORD + rang * pas;
    if (el && rang >= 0 && (u < el.scrollLeft + 50 || u > el.scrollLeft + el.clientWidth - 50)) el.scrollTo?.({ left: u - el.clientWidth / 2 });
  }, [rang, pas]);

  const compte = plans.filter((p) => !p.plan.ecarte), part = compte.length ? compte.filter((p) => p.video).length / compte.length : 0;
  const grains = useMemo(() => Array.from({ length: 5200 }, (_, i) => [alea(i), autour(i + 6e3), alea(i + 12e3) * TOUR, alea(i + 18e3)]), []);
  const toile = useToile(({ grain, l, t, k }: Pinceau) => {
    const d = defile.current?.scrollLeft ?? 0, fin = W - 68;
    for (let i = 0, m = Math.min(grains.length, Math.round(l * 3)); i < m; i++) {
      const g = grains[i], u = (((g[0] * l - d + t * 3 * (1 + g[3])) % l) + l) % l, a = u + d;
      if (a > fin) continue;
      const p = plans[Math.min(n - 1, Math.max(0, Math.round((a - BORD) / pas)))];
      const ampleur = p?.cours ? 40 : p?.apercu ? 26 : 15, gros = g[3] > 0.9 ? 2.1 : 1.4;
      const teinte = p?.echec ? k.mal : p?.video ? (g[3] > 0.7 ? k.chaude : k.vive) : p?.apercu && g[3] > 0.4 ? k.vive : k.faible;
      grain(u, AXE + Math.sin(a * 0.018 + t * 0.4) * 9 + g[1] * ampleur, gros, teinte, (p?.video ? 0.75 : p?.apercu ? 0.55 : 0.5) * (0.6 + 0.4 * Math.sin(t + g[2])));
    }
    const cx = fin - d;
    if (cx > l + 50) return;
    for (let i = 0; i < 620; i++) {
      const tour = alea(i + 3e4), plein = tour <= part, r = 33 + autour(i + 3.2e4) * 5, a = tour * TOUR - Math.PI / 2;
      grain(cx + Math.cos(a) * r, 66 + Math.sin(a) * r, 1.7, plein ? (i % 3 ? k.vive : k.chaude) : k.vide, plein ? 0.9 : 0.8);
    }
    for (let i = 0; i < 260; i++) {
      const a = alea(i + 4e4) * TOUR + t * 0.25, r = Math.sqrt(alea(i + 4.2e4)) * 15;
      grain(cx + Math.cos(a) * r, 66 + Math.sin(a) * r, 1.6, part ? (i % 3 ? k.vive : k.chaude) : k.faible, 0.9);
    }
  });

  // À la souris, un plan se glisse à une autre place ; au doigt, le même geste fait défiler la bande.
  const [glisse, setGlisse] = useState<{ id: string; dx: number } | null>(null);
  const bouge = useRef(false);
  const saisir = (id: string, i: number) => (e: PE) => {
    if (e.button !== 0 || e.pointerType === "touch") return;
    const x0 = e.clientX;
    bouge.current = false;
    const suivre = (m: PointerEvent) => { if (bouge.current || Math.abs(m.clientX - x0) > 6) { bouge.current = true; setGlisse({ id, dx: m.clientX - x0 }); } };
    const lacher = (m: PointerEvent) => {
      window.removeEventListener("pointermove", suivre); window.removeEventListener("pointerup", lacher); window.removeEventListener("pointercancel", lacher);
      setGlisse(null);
      if (bouge.current && m.type !== "pointercancel") onDeplacer(id, Math.max(0, Math.min(plans.length - 1, i + Math.round((m.clientX - x0) / pas))));
    };
    window.addEventListener("pointermove", suivre); window.addEventListener("pointerup", lacher); window.addEventListener("pointercancel", lacher);
  };
  return (
    <div className="st-bande">
      <canvas ref={toile} className={s.toile} aria-hidden="true" />
      <div className="st-defile" ref={defile} role="group" aria-label="Les plans du film, dans l'ordre">
        <div style={{ width: W }}>
          {plans.map((p, i) => (
            <button key={p.plan.id} type="button" className={`st-pose ${p.plan.ecarte ? "ecarte" : ""}`} aria-pressed={p.plan.id === choisi} data-glisse={glisse?.id === p.plan.id || undefined}
              aria-label={`Plan ${i + 1}, ${p.plan.nom}${p.cours ? ", en cours" : p.echec ? ", échec" : p.video ? ", prêt" : p.apercu ? ", sans vidéo" : ", vide"}`} title={p.plan.nom}
              style={{ left: x(i) + (glisse?.id === p.plan.id ? glisse.dx : 0) }} onPointerDown={saisir(p.plan.id, i)}
              onClick={() => { if (bouge.current) bouge.current = false; else onChoisir(p.plan.id); }}>
              {p.apercu ? <img src={studioClient.vignetteUrl(p.apercu)} alt="" loading="lazy" decoding="async" draggable={false} /> : <i aria-hidden />}
              <span>{i + 1}{secondes[p.video] ? ` · ${Math.round(secondes[p.video])} s` : ""}</span>
            </button>
          ))}
          <button type="button" className="st-pose fin" style={{ left: W - 68 }} disabled={!part} onClick={onVoir}><i aria-hidden /><b>Voir le film</b><span>{total ? dureeLue(total) : "rien à voir"}</span></button>
        </div>
      </div>
    </div>
  );
}
