"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { grains, place, type Forme } from "@/components/braise/essaim-formes";
import { alea } from "@/components/braise/horloge-points";
import { useToile } from "@/components/braise/use-toile";
import s from "@/components/braise/scene.module.css";
import { useTelephone } from "@/hooks/use-telephone";
import type { JourBilanDTO } from "@/services/api/bilan";
import { pluriel } from "@/lib/noms";
import { FIN, placerEtiquettes, type Moment } from "./journee";

const TOUR = Math.PI * 2;
/** Une cloche entre -1,5 et 1,5 : les points se serrent au milieu du courant. */
const cloche = (n: number) => alea(n) + alea(n + 7e3) + alea(n + 13e3) - 1.5;
const doux = (u: number) => (u < 0.5 ? 4 * u ** 3 : 1 - (-2 * u + 2) ** 3 / 2);

const ESSAIM = 1500, COURANT = 6200, MARGE = 30, AXE = 172, HAUTEUR = 346;
/** Au téléphone : l'essaim en tête, puis une ligne par moment. */
const PREMIER = 190, RANG = 52, COLONNE = 28;

/** Le courant du temps : de minuit à demain 6 h, un essaim à l'heure qu'il est. Sa forme dit ce que fait Hermes. */
export function NueeJournee({ moments, maintenant, forme, choisi, onChoisir }: {
  moments: Moment[]; maintenant: Date; forme: Forme; choisi: string | null; onChoisir: (cle: string | null) => void;
}) {
  const bas = useTelephone();
  const plan = useRef<HTMLDivElement>(null);
  const [largeur, setLargeur] = useState(900);
  useEffect(() => {
    const el = plan.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const o = new ResizeObserver(() => { if (el.clientWidth) setLargeur(el.clientWidth); });
    o.observe(el);
    return () => o.disconnect();
  }, []);

  const h = maintenant.getHours() + maintenant.getMinutes() / 60;
  const X = (t: number) => MARGE + (t / FIN) * (largeur - 2 * MARGE);
  const mx = bas ? largeur / 2 : X(h), my = bas ? 104 : AXE;
  const places = placerEtiquettes(moments, X, largeur, mx);
  const hauteur = bas ? PREMIER + moments.length * RANG + 8 : HAUTEUR;
  const caches = places.filter((p) => p.y === null).length;

  // Le courant : plus dense pendant ce qui dure, clairsemé dans ce qui reste à venir.
  const semis = useMemo(() => Array.from({ length: COURANT }, (_, i) => ({ t: alea(i + 1) * FIN, o: cloche(i + 20e3) / 1.5, s: alea(i + 3e3) * TOUR, k: alea(i + 5e3) })), []);
  const signature = moments.filter((m) => m.fin !== undefined).map((m) => `${m.a.toFixed(2)}-${m.fin!.toFixed(1)}`).join();
  const courant = useMemo(() => {
    const longs = moments.filter((m) => m.fin !== undefined);
    return semis.map((p) => ({ ...p, v: longs.some((m) => p.t >= m.a && p.t <= m.fin!) })).filter((p) => p.v || p.k < (p.t <= h ? 0.55 : 0.26));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- la signature dit ce qui change dans les moments
  }, [semis, signature, Math.floor(h * 6)]);

  const passage = useRef({ de: forme, vers: forme, a: -10 });
  if (passage.current.vers !== forme) passage.current = { de: passage.current.vers, vers: forme, a: performance.now() / 1000 };

  const yDe = (t: number) => {
    if (!moments.length) return PREMIER + t * 4;
    if (t < moments[0].a) return PREMIER - 18 + (18 * t) / Math.max(0.01, moments[0].a);
    let i = 0;
    while (i < moments.length - 1 && moments[i + 1].a <= t) i++;
    const z = moments[i + 1]?.a ?? FIN;
    return PREMIER + i * RANG + (moments[i + 1] ? RANG : 20) * Math.min(1, (t - moments[i].a) / Math.max(0.01, z - moments[i].a));
  };

  const toile = useToile(({ grain, l, t, calme, k }) => {
    // Le panneau peut être plus haut que la scène : la toile s'étire avec lui, le courant reste sous ses étiquettes.
    const oy = plan.current?.offsetTop ?? 0, W = l;
    const xDe = (u: number) => MARGE + (u / FIN) * (W - 2 * MARGE);
    for (const p of courant) {
      if (bas && p.k > 0.62) continue;
      const passe = p.t <= h, large = (p.v && passe ? 34 : p.v ? 24 : 15) * (bas ? 0.4 : 1);
      const ecart = p.o * large + Math.sin(p.t * 1.7 + t * 0.35 + p.s * 0.12) * (bas ? 4 : 9);
      const u = bas ? COLONNE + ecart * 0.75 : xDe(p.t) + Math.sin(t * 0.3 + p.s) * 3, v = bas ? yDe(p.t) : AXE + ecart;
      if (!bas && Math.hypot(u - mx, v - my) < 74) continue;
      grain(u, v + oy, p.k > 0.9 ? 2.1 : 1.4, passe ? (p.v && p.k > 0.6 ? k.chaude : k.vive) : k.faible,
        (passe ? (p.v ? 0.85 : 0.36) : p.v ? 0.55 : 0.32) * (0.65 + 0.35 * Math.sin(t * 1.1 + p.s)));
    }
    moments.forEach((m, i) => {
      if (m.fin !== undefined && !bas) return;
      const se = m.cle === choisi, futur = m.a > h, r = (se ? 26 : 20) * (bas ? 0.62 : 1), cx = bas ? COLONNE : xDe(m.a), cy = bas ? PREMIER + i * RANG : AXE;
      for (let j = 0; j < (bas ? 80 : 220); j++) {
        const n = i * 911 + j, w = Math.sin(t * 0.8 + alea(n) * TOUR), eclat = alea(n + 41e3) > 0.8;
        grain(cx + (cloche(n + 50e3) / 1.5) * r + w, cy + oy + (cloche(n + 90e3) / 1.5) * r + w * 0.6, eclat ? 2.2 : 1.5,
          m.ton === "mal" ? k.mal : se ? k.choisie : futur ? k.faible : j % 3 ? k.vive : k.chaude, futur ? 0.6 : 0.95);
      }
    });
    const { de, vers, a } = passage.current, q = calme ? 1 : Math.min(1, Math.max(0, performance.now() / 1000 - a) / 0.9), e = doux(q);
    const A = grains(de), B = grains(vers), rayon = bas ? 118 : 134, envol = Math.sin(e * Math.PI) * 0.5;
    if (!A.length || !B.length) return;
    for (let i = 0; i < ESSAIM; i++) {
      const [ax, ay] = place(A[i % A.length], t * 0.35, de), [bx, by] = place(B[i % B.length], t * 0.35, vers);
      // Un dessin compte environ cinq cents grains : les suivants le doublent, à un cheveu près.
      const f = i < B.length ? 0 : 0.028, z = 0.006 * Math.sin(t * 1.6 + alea(i) * TOUR);
      const u = ax + (bx - ax) * e + cloche(i + 200e3) * envol * 0.5 + (alea(i + 300e3) - 0.5) * f + z - 0.5;
      const v = ay + (by - ay) * e + cloche(i + 240e3) * envol * 0.5 + (alea(i + 340e3) - 0.5) * f + z - 0.5;
      const c = alea(i + 400e3);
      grain(mx + u * rayon, my + oy + v * rayon, c > 0.86 ? 2.3 : 1.5, vers === "defaut" ? (c > 0.75 ? k.choisie : k.mal) : c > 0.55 ? k.chaude : k.vive, 0.45 + 0.5 * alea(i + 440e3));
    }
  });

  const heure = maintenant.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  return (
    <>
      <canvas ref={toile} className={s.toile} aria-hidden="true" />
      <div ref={plan} className={s.plan} data-sens={bas ? "bas" : "droite"} style={{ height: hauteur }}>
        <button type="button" className={s.horloge} aria-pressed={choisi === null} aria-label={`Maintenant, ${heure}`} onClick={() => onChoisir(null)}
          style={{ left: Math.min(largeur - 50, Math.max(50, mx)), top: bas ? 4 : 8 }}>{heure}</button>
        {places.map(({ m, x, y }, i) => (!bas && y === null ? null : (
          <button key={m.cle} type="button" className={s.ev} data-futur={m.a > h} data-ton={m.ton} aria-pressed={choisi === m.cle} onClick={() => onChoisir(m.cle)} title={m.nom}
            style={bas ? { top: PREMIER + i * RANG - 24 } : { left: x, top: y ?? 0 }}>
            <b translate={m.ecrit ? "no" : undefined}>{!bas && m.nom.length > 26 ? `${m.nom.slice(0, 25).trimEnd()}…` : m.nom}</b><small>{m.heure}</small>
          </button>
        )))}
        {bas ? null : ([[0, "0 h"], [6, "6 h"], [12, "12 h"], [18, "18 h"], [24, "minuit"], [FIN, "6 h"]] as const).map(([t, n]) => (
          <span key={t} className={s.heure} style={{ left: X(t) }}>{n}</span>))}
        {!bas && caches ? <p className="sr-only">{pluriel(caches, "autre moment", "autres moments")} dans le panneau.</p> : null}
      </div>
    </>
  );
}

/** Les sept derniers jours : un essaim par jour, d'autant plus gros qu'il s'y est passé de choses. */
export function NueeSemaine({ jours }: { jours: JourBilanDTO[] }) {
  const bas = useTelephone();
  const total = (j: JourBilanDTO) => (j.conversations ?? 0) + (j.rendus ?? 0) + (j.travaux ?? 0);
  const hauteur = bas ? 440 : HAUTEUR;
  const centre = (i: number, l: number): [number, number] => (bas ? [l / 8 + (i % 4) * (l / 4) + (i > 3 ? l / 8 : 0), i > 3 ? 280 : 80] : [l / 14 + (i * l) / 7, 150]);
  const plan = useRef<HTMLUListElement>(null);
  const toile = useToile(({ grain, l, t, k }) => {
    const oy = plan.current?.offsetTop ?? 0;
    jours.forEach((j, i) => {
      const n = total(j), [cx, cy] = centre(i, l), r = Math.min(bas ? 38 : l / 16, 9 + Math.sqrt(n) * (bas ? 3.4 : 5));
      for (let g = 0; g < Math.min(1100, 90 + n * 15); g++) {
        const b = i * 1301 + g, d = Math.abs(cloche(b + 60e3) / 1.5) * 1.3, a = alea(b) * TOUR + t * 0.06 * (1.4 - d);
        grain(cx + Math.cos(a) * r * d, cy + oy + Math.sin(a) * r * d * 0.85, g % 5 ? 1.4 : 2, i === 6 ? (g % 4 ? k.vive : k.choisie) : g % 4 ? k.faible : k.vive, 0.35 + 0.6 * alea(b + 9e3));
      }
    });
  }, 60);
  return (
    <>
      <canvas ref={toile} className={s.toile} aria-hidden="true" />
      <ul ref={plan} className={s.plan} style={{ height: hauteur }} aria-label="Activité des sept derniers jours">
        {jours.map((j, i) => {
          const d = new Date(`${j.jour}T12:00`), dit = [
            j.conversations ? pluriel(j.conversations, "conversation") : "", j.rendus ? pluriel(j.rendus, "rendu") : "", j.travaux ? pluriel(j.travaux, "travail livré", "travaux livrés") : ""].filter(Boolean);
          const [x, y] = bas ? [`${((i % 4) * 2 + 1 + (i > 3 ? 1 : 0)) * 12.5}%`, i > 3 ? 326 : 126] : [`${((i * 2 + 1) / 14) * 100}%`, 214];
          return (
            <li key={j.jour} className={s.ev} style={{ left: x, right: "auto", top: y, display: "block", transform: "translateX(-50%)", textAlign: "center", whiteSpace: bas ? "normal" : "nowrap", width: bas ? "24%" : undefined }}>
              <b>{i === 6 ? "Aujourd'hui" : d.toLocaleDateString("fr-FR", { weekday: "short", day: "numeric" })}</b>
              {dit.length ? dit.map((x2) => <small key={x2}>{x2}</small>) : <small>rien</small>}
            </li>
          );
        })}
      </ul>
    </>
  );
}
