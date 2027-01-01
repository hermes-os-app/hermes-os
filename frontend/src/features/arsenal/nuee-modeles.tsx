"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Segment } from "@/components/braise";
import { alea, animer, mouvementCoupe, toileDe } from "@/components/braise/horloge-points";
import { teintes } from "@/components/braise/points";
import { gioFr } from "./modeles-logique";
import { carteSansModele, auCentre, AXES, cible, empreinte, NOM_AXE, nombreDeGrains, placer, type EssaimModele, type Grain, type VueNuee } from "./nuee-logique";
import s from "./nuee-modeles.module.css";

const TOUR = Math.PI * 2;
const doux = (u: number) => (u < 0.5 ? 4 * u * u * u : 1 - (-2 * u + 2) ** 3 / 2);
const LEGENDES: Record<VueNuee, string> = {
  memoire: "Un essaim par modèle, d'autant plus gros qu'il prend de place. Au centre, celui qui est chargé ; l'anneau montre ce qui est occupé sur la carte. En sombre : sans rôle.",
  vitesses: "En jetons par seconde. La longueur suit la vitesse mesurée, et les points avancent au même rythme.",
  forces: "Sept compétences, notées de 0 à 8. Plus la forme est large, plus le modèle est fort. Un vide : pas encore mesuré.",
};

/** Des points toujours les mêmes pour un modèle : la nuée ne saute pas quand la liste se relit. */
function semer(tag: string, n: number): Grain[] {
  let h = 7;
  for (const c of tag) h = (h * 31 + c.charCodeAt(0)) % 9973;
  const z = (k: number) => alea(h * 13 + k);
  return Array.from({ length: n }, (_, i) => ({ a: z(i * 5) * TOUR, r: z(i * 5 + 1) ** 0.62, p: z(i * 5 + 2), q: z(i * 5 + 3), s: z(i * 5 + 4), x: 0, y: 0, fx: 0, fy: 0 }));
}

/** La nuée des modèles : un canvas décoratif, et par-dessus un vrai bouton par modèle, qui dit la valeur en toutes lettres. */
export function NueeModeles({ modeles, choisi, onChoisir, occupation, sansModele }: {
  modeles: EssaimModele[]; choisi: string | null; onChoisir: (tag: string) => void;
  /** Part de la carte réellement occupée, ou `null` si elle n'est pas mesurée : l'anneau reste alors éteint. */
  occupation: number | null;
  /** Ce qui s'écrit au centre quand aucun modèle suivi n'est chargé. */
  sansModele: ReturnType<typeof carteSansModele>;
}) {
  const [vue, setVue] = useState<VueNuee>("memoire");
  const [largeur, setLargeur] = useState(900);
  const plan = useRef<HTMLDivElement>(null);
  const toile = useRef<HTMLCanvasElement>(null);
  const grains = useRef(new Map<string, Grain[]>());
  const depart = useRef(-10);
  const centre = auCentre(modeles);
  const p = useMemo(() => placer(vue, modeles, largeur, centre), [vue, modeles, largeur, centre]);
  const maxi = useMemo(() => ({ lecture: Math.max(1, ...modeles.map((m) => m.lecture ?? 0)), ecriture: Math.max(1, ...modeles.map((m) => m.ecriture ?? 0)) }), [modeles]);
  const etat = useRef({ vue, modeles, choisi, occupation, centre, p, maxi });
  etat.current = { vue, modeles, choisi, occupation, centre, p, maxi };

  useEffect(() => {
    const el = plan.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const o = new ResizeObserver(() => { if (el.clientWidth) setLargeur(el.clientWidth); });
    o.observe(el);
    return () => o.disconnect();
  }, []);

  // Autre rangement, ou autre modèle au centre : chaque point part d'où il est.
  useEffect(() => {
    for (const l of grains.current.values()) for (const b of l) { b.fx = b.x; b.fy = b.y; }
    depart.current = performance.now() / 1000;
  }, [vue, centre, largeur]);

  useEffect(() => {
    let couleurs: (ReturnType<typeof teintes> & { choisie: string }) | null = null, luesA = -1e9, vu = true;
    const o = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(([e]) => { vu = e.isIntersecting; });
    if (toile.current) o?.observe(toile.current);
    const fin = animer((ms) => {
      if (!vu) return 400;
      const c = toile.current, d = toileDe(c);
      if (!c || !d) return 400;
      if (!couleurs || ms - luesA > 2000) { couleurs = { ...teintes(c), choisie: getComputedStyle(c).caretColor }; luesA = ms; }
      const { vue: v, modeles: m, choisi: sel, occupation: occ, centre: au, p: pl, maxi: mx } = etat.current;
      const { x } = d, t = ms / 1000, oy = plan.current?.offsetTop ?? 0, calme = mouvementCoupe(), k = couleurs;
      if (v === "memoire") {
        const q = pl.centre, ra = q.r + 22;
        for (let anneau = 0; anneau < 3; anneau++) for (let i = 0; i < 230; i++) {
          const f = i / 230, a = -Math.PI / 2 + f * TOUR, plein = occ != null && f < occ;
          x.fillStyle = plein ? (anneau === 1 ? k.chaude : k.vive) : k.vide;
          x.globalAlpha = plein ? 0.6 + 0.35 * Math.sin(t * 2 - f * 18 + anneau) : 0.8;
          x.fillRect(q.x + Math.cos(a) * (ra + anneau * 3.4) - 0.8, q.y + oy + Math.sin(a) * (ra + anneau * 3.4) - 0.8, 1.7, 1.7);
        }
      }
      if (v === "forces") {
        x.fillStyle = k.vide; x.globalAlpha = 0.9;
        for (const q of pl.places) if (!q.cache) for (let a = 0; a < AXES.length; a++) {
          const A = -Math.PI / 2 + (a * TOUR) / AXES.length;
          x.fillRect(q.x + Math.cos(A) * q.r - 1.2, q.y + oy + Math.sin(A) * q.r - 1.2, 2.4, 2.4);
        }
      }
      m.forEach((y, i) => {
        const q = pl.places[i];
        if (!q) return;
        let l = grains.current.get(y.tag);
        if (!l) { l = semer(y.tag, nombreDeGrains(y)); for (const b of l) { b.fx = q.x; b.fy = q.y; } grains.current.set(y.tag, l); }
        const on = y.charge || y.tag === au, se = y.tag === sel, repos = v === "memoire" && !on && !se && !y.actif;
        for (const b of l) {
          const [X, Y] = cible(v, y, b, q, t, pl, mx);
          const brut = calme ? 1 : performance.now() / 1000 - depart.current - b.s * 0.35, u = brut <= 0 ? 0 : brut >= 1 ? 1 : doux(brut);
          b.x = b.fx + (X - b.fx) * u; b.y = b.fy + (Y - b.fy) * u;
          if (q.cache && u >= 1) continue;
          const vif = b.s > 0.86, z = vif ? 2.2 : 1.7;
          x.fillStyle = on ? (vif ? k.chaude : k.vive) : se ? k.choisie : vif ? k.choisie : k.faible;
          x.globalAlpha = (repos ? 0.4 : on || se ? 0.9 : 0.68) * (0.55 + 0.45 * b.q) * (v === "forces" && y.vieux && !se ? 0.6 : 1);
          x.fillRect(b.x - z / 2, b.y + oy - z / 2, z, z);
        }
      });
      x.globalAlpha = 1;
    });
    return () => { fin(); o?.disconnect(); };
  }, []);

  const visibles = modeles.map((m, i) => ({ m, q: p.places[i] })).filter(({ q }) => !q.cache);
  const premiere = visibles[0]?.q;
  return (
    <div className={s.scene} data-testid="nuee-modeles">
      <canvas ref={toile} className={s.toile} aria-hidden="true" />
      <div className={s.barre}>
        <Segment<VueNuee> label="Ranger les modèles par" valeur={vue} onChange={setVue}
          options={[{ id: "memoire", label: "Mémoire" }, { id: "vitesses", label: "Vitesses" }, { id: "forces", label: "Forces" }]} />
      </div>
      <div ref={plan} className={s.plan} data-vue={vue} style={{ height: p.hauteur }}>
        {vue === "vitesses" && premiere ? <><span className={s.entete} style={{ left: premiere.x }}>Lecture</span><span className={s.entete} style={{ left: premiere.x1 }}>Écriture</span></> : null}
        {vue === "memoire" && !centre ? <p className={s.nom} style={{ left: p.centre.x, top: p.centre.y - 10 }}>{sansModele === "occupee" ? "Occupée par autre chose" : sansModele === "libre" ? "Carte libre" : "Aucun modèle chargé"}</p> : null}
        {vue === "forces" && !visibles.length ? <p className="p-4 text-corps text-hermes-muted">Aucun modèle mesuré pour le moment.</p> : null}
        {visibles.map(({ m, q }) => {
          const mesurees = Object.keys(m.notes).length;
          const sous = vue === "forces" ? `${mesurees} sur ${AXES.length}${m.vieux ? ", à refaire" : mesurees > 1 ? " mesurées" : " mesurée"}`
            : m.processeur ? "processeur" : m.gio == null ? "non mesuré" : `${gioFr(m.gio)} Gio${m.charge ? " · chargé" : ""}`;
          const gauche = vue === "vitesses" ? (p.etroit ? 10 : 14) : q.x;
          const haut = vue === "vitesses" ? q.y - (p.etroit ? 34 : 12) : q.y + q.r + (m.tag === centre && vue === "memoire" ? 34 : 6);
          return (
            <button key={m.tag} type="button" className={s.nom} style={{ left: gauche, top: haut }} aria-pressed={m.tag === choisi} title={m.tag}
              data-charge={m.charge} data-repos={!m.actif && !m.charge} onClick={() => onChoisir(m.tag)}>
              <b>{m.nom}</b>{vue === "vitesses" ? null : <small>{sous}</small>}
            </button>
          );
        })}
        {vue === "vitesses" ? visibles.flatMap(({ m, q }) => [
          <span key={`${m.tag}-l`} className={s.valeur} style={{ left: q.x + (q.lecture ? q.lecture + 8 : 0), top: q.y }}>{m.lecture ? m.lecture.toLocaleString("fr-FR") : "non mesurée"}</span>,
          <span key={`${m.tag}-e`} className={s.valeur} style={{ left: (q.x1 ?? 0) + (q.ecriture ? q.ecriture + 8 : 0), top: q.y }}>{m.ecriture ? Math.round(m.ecriture) : "—"}</span>,
        ]) : null}
      </div>
      <p className={s.legende}>{LEGENDES[vue]}</p>
    </div>
  );
}

/** L'empreinte d'un seul modèle, avec le nom et la note de chaque compétence. */
export function Empreinte({ modele }: { modele: EssaimModele }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const m = useRef(modele);
  m.current = modele;
  useEffect(() => {
    let grains: Grain[] = [], pour = "";
    return animer((ms) => {
      const c = ref.current, d = toileDe(c);
      if (!c || !d) return 400;
      const y = m.current, k = teintes(c), st = getComputedStyle(c), { x, l, h } = d, cx = l / 2, cy = h / 2 + 4, r = Math.max(40, Math.min(82, l / 2 - 96));
      if (pour !== y.tag) { grains = semer(y.tag, 480); pour = y.tag; }
      const angle = (i: number) => -Math.PI / 2 + (i * TOUR) / AXES.length;
      x.fillStyle = k.vide;
      for (let n = 1; n <= 4; n++) AXES.forEach((_, i) => {
        for (let j = 0; j < 14; j++) {
          const u = j / 14, R = (r * n) / 4;
          x.fillRect(cx + ((1 - u) * Math.cos(angle(i)) + u * Math.cos(angle(i + 1))) * R, cy + ((1 - u) * Math.sin(angle(i)) + u * Math.sin(angle(i + 1))) * R, 1.3, 1.3);
        }
      });
      x.font = `12.5px ${st.fontFamily}`; x.textBaseline = "middle";
      AXES.forEach((a, i) => {
        const co = Math.cos(angle(i)), n = y.notes[a], X = cx + co * (r + 10), Y = cy + Math.sin(angle(i)) * (r + 12);
        x.textAlign = Math.abs(co) < 0.2 ? "center" : co > 0 ? "left" : "right";
        x.fillStyle = n == null ? k.faible : st.caretColor;
        x.fillText(NOM_AXE[a], X, Y - 7); x.fillText(n == null ? "–" : n.toFixed(1).replace(".", ","), X, Y + 8);
      });
      for (const b of grains) {
        const [X, Y] = empreinte(y.notes, b, cx, cy, r, ms / 1000);
        x.fillStyle = b.s > 0.86 ? k.chaude : k.vive; x.globalAlpha = (y.vieux ? 0.55 : 0.9) * (0.5 + 0.5 * b.q);
        x.fillRect(X - 1, Y - 1, 2, 2);
      }
      x.globalAlpha = 1;
    }, 50);
  }, []);
  const dit = AXES.filter((a) => modele.notes[a] != null).map((a) => `${NOM_AXE[a]} ${modele.notes[a]?.toFixed(1).replace(".", ",")}`).join(", ");
  return <canvas ref={ref} className={s.empreinte} role="img" aria-label={`Notes sur 8 : ${dit}`} />;
}

/** Une note en grains : la quantité se voit, le chiffre à côté la dit. Dessinée une fois, sans boucle. */
export function NoteEnGrains({ note }: { note: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current, d = toileDe(c);
    if (!c || !d) return;
    const k = teintes(c);
    for (let i = 0; i < 8; i++) for (let j = 0; j < 14; j++) {
      const n = i * 14 + j, plein = alea(n + 5) < Math.max(0, Math.min(1, note - i));
      d.x.fillStyle = plein ? (alea(n + 31) > 0.85 ? k.chaude : k.vive) : k.vide; d.x.globalAlpha = plein ? 0.9 : 0.5;
      d.x.fillRect((i + alea(n + 71) * 0.92) * (d.l / 8), 3 + alea(n + 131) * (d.h - 6), 1.8, 1.8);
    }
  }, [note]);
  return <canvas ref={ref} className={s.grain} aria-hidden="true" />;
}

/** La nuit qui vient : un ruban de points, une part par modèle choisi. */
export function RubanDeNuit({ parts }: { parts: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const n = useRef(parts);
  n.current = parts;
  useEffect(() => animer((ms) => {
    const c = ref.current, d = toileDe(c);
    if (!c || !d) return 400;
    const k = teintes(c), t = ms / 1000, tons = [k.vive, k.chaude, k.faible];
    for (let i = 0; i < 520; i++) {
      const f = (alea(i) + t * 0.006) % 1, part = Math.floor(f * Math.max(1, n.current)), dedans = (f * Math.max(1, n.current)) % 1;
      d.x.fillStyle = n.current ? tons[part % 3] : k.vide; d.x.globalAlpha = 0.45 + 0.5 * alea(i + 900);
      d.x.fillRect(f * d.l, d.h / 2 + (alea(i + 300) - 0.5) * d.h * 0.8 * (0.25 + 0.75 * Math.sin(dedans * Math.PI)) + Math.sin(t + f * 9) * 2, 1.9, 1.9);
    }
    d.x.globalAlpha = 1;
  }, 60), []);
  return <canvas ref={ref} className={s.ciel} aria-hidden="true" />;
}
