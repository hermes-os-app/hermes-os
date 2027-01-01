"use client";

/** Aegis en braises (sculpture validée par l'opérateur le 2026-12-24) : même état que la constellation 2D, qui reste le repli. */
import { useEffect, useRef, useState } from "react";
import type { MoteurAegis, VueAegis } from "@/components/aegis3d/moteur";
import type { EtatAthena } from "./athena-moteur";

const VUES: [VueAegis, string][] = [["silhouette", "Silhouette"], ["visage", "Visage"], ["chouette", "Chouette"], ["bouclier", "Bouclier"]];
const TEINTE = { ouverte: "var(--ok, var(--hermes-text-bright))", accord: "var(--hermes-sodium)", fermee: "var(--hermes-muted)" } as const;

export function Aegis3D({ etat, surPerte }: { etat: EtatAthena; surPerte: () => void }) {
  const toile = useRef<HTMLCanvasElement>(null), moteur = useRef<MoteurAegis | null>(null), noms = useRef<(HTMLDivElement | null)[]>([]);
  const etatRef = useRef(etat); etatRef.current = etat;
  const perte = useRef(surPerte); perte.current = surPerte;
  const [vue, setVue] = useState<VueAegis>("silhouette");
  const [etiquette, setEtiquette] = useState<{ l: string; x: number; y: number } | null>(null);

  useEffect(() => {
    let mort = false, finir = () => {};
    const cv = toile.current;
    if (!cv) return;
    void Promise.all([import("@/components/aegis3d/moteur"), import("@/components/aegis3d/sculpture.json"), import("@/components/matiere3d/cadence")]).then(async ([{ creerAegis }, { sculpture }, { cadence }]) => {
      if (mort) return;
      const petit = window.innerWidth < 820, calme = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
      const m = await creerAegis(cv, sculpture, { etoiles: petit ? 160000 : 220000 });
      if (mort) { m.detruire(); return; }
      moteur.current = m;
      const accent = getComputedStyle(document.documentElement).getPropertyValue("--hermes-sodium").trim();
      if (/^#|^rgb/.test(accent)) m.accent(accent);
      let W = 1, visible = true, prise: [number, number] | null = null;
      const ajuster = () => { W = Math.max(1, cv.clientWidth); m.taille(W, Math.max(1, cv.clientHeight), Math.min(window.devicePixelRatio || 1, petit ? 1.75 : 2)); };
      ajuster(); m.maj(etatRef.current);
      const ro = new ResizeObserver(ajuster); ro.observe(cv);
      const io = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(([e]) => { visible = e.isIntersecting; }); io?.observe(cv);
      const arreter = cadence((dt) => {
        if (!visible) return;
        m.pas(dt, calme);
        const entiere = m.laquelle() === "silhouette";
        m.portes().forEach(([x, y], k) => {
          const n = noms.current[k];
          if (!n) return;
          const w = n.offsetWidth, X = Math.max(4, Math.min(W - w - 4, k === 0 ? x - w - 14 : k === 1 ? x - w / 2 : x - w * 0.85));
          n.style.transform = `translate(${X.toFixed(1)}px,${(k === 1 ? y + 30 : k ? y + 14 : y - 16).toFixed(1)}px)`;
          n.style.opacity = entiere ? "1" : "0";
        });
      }, () => 30);
      const bas = (e: PointerEvent) => { prise = [e.clientX, e.clientY]; if (e.pointerType === "mouse") cv.setPointerCapture?.(e.pointerId); };
      const haut = () => { prise = null; m.lache(); };
      const bouger = (e: PointerEvent) => {
        if (prise) { m.tourne(e.clientX - prise[0], e.pointerType === "mouse" ? e.clientY - prise[1] : 0); prise = [e.clientX, e.clientY]; }
        const t = m.touche(e.offsetX, e.offsetY);
        setEtiquette(t && t.porte === undefined ? { l: t.l, x: Math.min(W - 210, t.x), y: t.y } : null);
      };
      const sortir = () => setEtiquette(null), perdu = (e: Event) => { e.preventDefault(); if (!mort) perte.current(); };
      cv.addEventListener("pointerdown", bas); cv.addEventListener("pointerup", haut); cv.addEventListener("pointercancel", haut);
      cv.addEventListener("pointermove", bouger); cv.addEventListener("pointerleave", sortir); cv.addEventListener("webglcontextlost", perdu);
      finir = () => {
        arreter(); ro.disconnect(); io?.disconnect();
        cv.removeEventListener("pointerdown", bas); cv.removeEventListener("pointerup", haut); cv.removeEventListener("pointercancel", haut);
        cv.removeEventListener("pointermove", bouger); cv.removeEventListener("pointerleave", sortir); cv.removeEventListener("webglcontextlost", perdu);
        moteur.current = null; m.detruire();
      };
    }).catch((e) => { console.error("Aegis 3D indisponible, repli 2D :", e); if (!mort) perte.current(); });
    return () => { mort = true; finir(); };
  }, []);

  useEffect(() => { moteur.current?.maj(etat); }, [etat]);

  return (
    <div className="flex h-full min-h-[420px] w-full flex-col" data-testid="athena" data-moteur="webgl">
      <div className="relative min-h-0 flex-1 overflow-hidden">
        <canvas ref={toile} className="absolute inset-0 block h-full w-full cursor-grab touch-pan-y" role="img"
          aria-label="Aegis : son bouclier porte les règles, ses portes et ses demandes" />
        {etat.portes.map((p, k) => (
          <div key={p.nom} ref={(e) => { noms.current[k] = e; }} className="pointer-events-none absolute left-0 top-0 whitespace-nowrap text-petit leading-tight transition-opacity [text-shadow:0_0_6px_#000,0_1px_2px_#000]" style={{ opacity: 0 }}>
            <b className="block font-semibold" style={{ color: TEINTE[p.regime] }}>{p.nom}</b><span className="text-hermes-muted">{p.detail}</span>
          </div>
        ))}
        {etiquette ? (
          <div className="b-mono pointer-events-none absolute z-[2] max-w-[260px] rounded-lg border border-[var(--line)] bg-[color-mix(in_srgb,var(--hermes-bg-deep)_88%,transparent)] px-2.5 py-1.5 text-petit text-hermes-text"
            style={{ left: Math.max(8, etiquette.x + 12), top: etiquette.y + 12 }}>{etiquette.l}</div>
        ) : null}
      </div>
      <div role="group" aria-label="Point de vue sur Aegis" className="flex flex-wrap justify-end gap-1.5 px-5 pt-2">
        {VUES.map(([v, l]) => (
          <button key={v} type="button" aria-pressed={vue === v} onClick={() => { moteur.current?.vue(v); setVue(v); }}
            className={`rounded-md border border-[var(--line)] bg-[color-mix(in_srgb,var(--hermes-bg-deep)_70%,transparent)] px-2.5 text-petit hover:text-hermes-text-bright ${vue === v ? "text-[var(--hermes-sodium)]" : "text-hermes-muted"}`}>{l}</button>
        ))}
      </div>
    </div>
  );
}
