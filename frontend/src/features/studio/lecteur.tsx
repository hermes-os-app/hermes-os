"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { studioClient, type MontageDTO } from "@/services/api/studio";
import { gardee, instantDe, positions } from "./montage-logique";

/**
 * Lire un montage sans l'assembler : deux lecteurs se relaient, l'un montre le plan, l'autre attend le suivant déjà
 * ouvert. Les voix et les bruitages suivent la même horloge. Rien ne tourne à l'arrêt.
 */
export function useLecture(m: MontageDTO) {
  const a = useRef<HTMLVideoElement>(null), b = useRef<HTMLVideoElement>(null);
  const sons = useRef<Map<string, HTMLAudioElement>>(new Map());
  const [t, setT] = useState(0);
  const [joue, setJoue] = useState(false);
  const [devant, setDevant] = useState<0 | 1>(0);
  const etat = useRef({ t: 0, i: -1, devant: 0 as 0 | 1 });
  const { departs, total } = positions(m.plans);
  const indexA = useCallback((x: number) => {
    for (let i = m.plans.length - 1; i >= 0; i -= 1) if (x >= departs[i] - 0.001) return i;
    return 0;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m.plans]);

  const ouvrir = (v: HTMLVideoElement | null, i: number, local: number) => {
    const p = m.plans[i];
    if (!v || !p) return;
    const url = studioClient.apercuUrl(p.chemin);
    if (v.dataset.url !== url) { v.dataset.url = url; v.src = url; }
    const x = p.debut_s + Math.max(0, local);
    if (Math.abs(v.currentTime - x) > 0.12) { try { v.currentTime = x; } catch { /* pas encore de métadonnées : repris au prochain pas */ } }
  };

  /** Montre l'instant `x` ; `lire` : en lecture, l'horloge est celle de la vidéo. */
  const montrer = useCallback((x: number, lire: boolean) => {
    const i = indexA(x), e = etat.current;
    const deux = [a.current, b.current];
    if (i !== e.i) {
      const autre = deux[1 - e.devant];
      const url = m.plans[i] && studioClient.apercuUrl(m.plans[i].chemin);
      // Le lecteur en attente a déjà ce plan : on passe à lui sans écran noir.
      if (autre?.dataset.url === url && e.i >= 0) { deux[e.devant]?.pause(); e.devant = (1 - e.devant) as 0 | 1; setDevant(e.devant); }
      e.i = i;
    }
    ouvrir(deux[e.devant], i, x - departs[i]);
    if (m.plans[i + 1]) ouvrir(deux[1 - e.devant], i + 1, 0);
    const v = deux[e.devant];
    if (v) {
      v.volume = !m.reglages.son_des_plans ? 0 : m.repliques.length || m.voix ? Math.min(1, m.reglages.volume_plans) : 1;
      if (lire && v.paused) void v.play().catch(() => undefined); else if (!lire) v.pause();
    }
    e.t = x; setT(x);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m, indexA]);

  const pistes = useCallback(() => [
    ...m.repliques.map((r) => ({ cle: `r:${r.id}`, chemin: r.chemin, debut: instantDe(r, m.plans, departs), volume: 1, boucle: false })),
    ...(m.voix && !m.repliques.length ? [{ cle: "voix", chemin: m.voix, debut: 0, volume: 1, boucle: false }] : []),
    ...m.bruitages.map((s, i) => ({ cle: `b:${i}`, chemin: s.chemin, debut: s.debut_s, volume: Math.min(1, s.volume), boucle: false })),
    ...(m.ambiance ? [{ cle: "ambiance", chemin: m.ambiance, debut: 0, volume: m.reglages.volume_ambiance, boucle: true }] : []),
    // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [m]);

  const taire = useCallback(() => { sons.current.forEach((s) => s.pause()); a.current?.pause(); b.current?.pause(); }, []);
  const accorder = useCallback((x: number) => {
    const vivantes = new Set<string>();
    for (const p of pistes()) {
      const cle = `${p.cle}|${p.chemin}`; vivantes.add(cle);
      let s = sons.current.get(cle);
      if (!s) { s = new Audio(studioClient.fichierUrl(p.chemin)); s.preload = "auto"; s.loop = p.boucle; sons.current.set(cle, s); }
      s.volume = p.volume;
      const local = x - p.debut;
      if (local >= 0 && (p.boucle || !s.duration || local < s.duration)) {
        const voulu = p.boucle && s.duration ? local % s.duration : local;
        if (Math.abs(s.currentTime - voulu) > 0.25) s.currentTime = voulu;
        if (s.paused) void s.play().catch(() => undefined);
      } else if (!s.paused) s.pause();
    }
    sons.current.forEach((s, cle) => { if (!vivantes.has(cle)) { s.pause(); sons.current.delete(cle); } });
  }, [pistes]);

  useEffect(() => {
    if (!joue) { taire(); return; }
    let image = 0, avant = performance.now();
    const pas = (maintenant: number) => {
      const e = etat.current, v = [a.current, b.current][e.devant], p = m.plans[e.i];
      const dt = (maintenant - avant) / 1000; avant = maintenant;
      // L'horloge suit la vidéo tant qu'elle avance ; pendant un chargement, elle attend avec elle.
      let x = p && v && v.readyState >= 2 && v.dataset.url === studioClient.apercuUrl(p.chemin) ? departs[e.i] + v.currentTime - p.debut_s : e.t;
      if (p && x >= departs[e.i] + gardee(p) - (e.i < m.plans.length - 1 ? p.fondu_s : 0) - Math.min(dt, 0.03)) x = e.i < m.plans.length - 1 ? departs[e.i + 1] : total;
      if (x >= total - 0.02) { montrer(total, false); setJoue(false); return; }
      montrer(Math.max(e.t - 0.05, x), true); accorder(x);
      image = requestAnimationFrame(pas);
    };
    if (etat.current.t >= total - 0.05) { etat.current.i = -1; montrer(0, true); } else montrer(etat.current.t, true);
    image = requestAnimationFrame(pas);
    return () => cancelAnimationFrame(image);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [joue, m, montrer, accorder, taire]);
  useEffect(() => () => { taire(); sons.current.clear(); }, [taire]);
  // Une coupe changée à l'arrêt se voit tout de suite.
  useEffect(() => {
    if (!joue && m.plans.length) { etat.current.i = -1; montrer(Math.min(etat.current.t, total), false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- seul le montage qui change doit rejouer l'image
  }, [m]);

  return { a, b, devant, t, total, departs, joue, index: indexA(t), basculer: () => setJoue((j) => !j), aller: (x: number) => { setJoue(false); montrer(Math.max(0, Math.min(total, x)), false); } };
}

/** Les deux lecteurs superposés ; celui de devant seul se voit. */
export function Ecran({ l, sousTitre }: { l: ReturnType<typeof useLecture>; sousTitre?: string }) {
  return (
    <figure className="st-ecran" onClick={l.basculer}>
      <video ref={l.a} playsInline preload="auto" className={l.devant === 0 ? "" : "derriere"} />
      <video ref={l.b} playsInline preload="auto" className={l.devant === 1 ? "" : "derriere"} />
      {sousTitre && <figcaption>{sousTitre}</figcaption>}
    </figure>
  );
}
