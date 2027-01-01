"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { Constellation, MoteurGalaxie, VueGalaxie } from "@/components/galaxie3d/moteur";
import { carteDisponible, carteEnPanne } from "@/components/matiere3d/disponible";
import { donneesGalaxie, poidsAstres } from "./donnees-3d";
import { formatAge, melange, type RGB } from "./moteur";
import { Galaxie, palette, type Astre, type Lien, type Props } from "./scene";

/* La galaxie de la mémoire en WebGL (maquette validée par l'opérateur le 2026-12-24, qui lève « jamais de WebGL » de
   `.scratch/neural-core/spec.md` pour cette page). Même contrat que `Galaxie` (canevas 2D), qui reste le repli :
   « Effets · non », pas d'accélération graphique, contexte perdu. Rayon = âge, bras = famille, éclat = fraîcheur ;
   gaz, poussière, étoiles de fond et soleil central sont un décor. */

type Props3D = Props & { tous: Astre[]; tousLiens: Lien[] };

const VUES: [VueGalaxie, string][] = [["galaxie", "Galaxie"], ["ciel", "Constellations"], ["dessus", "Dessus"], ["tranche", "Tranche"], ["coeur", "Cœur"]];
const TOI: [number, number, number] = [1.5, 0.75, -0.9];
const VERRE = "border border-[var(--line-2)] bg-[color-mix(in_srgb,var(--hermes-bg-deep)_74%,transparent)] backdrop-blur-md";
const css = (c: RGB) => `rgb(${c.map(Math.round).join(",")})`;

export function GalaxieMemoire({ tous, tousLiens, ...props }: Props3D) {
  const [possible, setPossible] = useState<boolean | null>(null);
  useEffect(() => setPossible(carteDisponible()), []);
  if (possible === null) return null;
  if (!possible || !props.effets) return <Galaxie {...props} />;
  return <Scene3D tous={tous} tousLiens={tousLiens} {...props} surPerte={() => { carteEnPanne(); setPossible(false); }} />;
}

type Etiquette = HTMLElement & { o?: number; x?: number; y?: number };
/** Pose une étiquette HTML ; ne touche au style que si quelque chose a bougé. */
function pose(e: Etiquette | null | undefined, [x, y, ok]: [number, number, boolean], a: number, W: number, H: number) {
  if (!e) return;
  const o = !ok || a < 0.05 || x < -160 || y < -60 || x > W || y > H ? 0 : Math.round(a * 20) / 20;
  if (o !== e.o) { e.o = o; e.style.opacity = String(o); e.style.visibility = o ? "" : "hidden"; }
  if (!o || (Math.abs(x - (e.x ?? -1e9)) < 0.25 && Math.abs(y - (e.y ?? -1e9)) < 0.25)) return;
  e.x = x; e.y = y; e.style.transform = `translate3d(${x.toFixed(1)}px,${y.toFixed(1)}px,0)`;
}

function Scene3D({ surPerte, ...props }: Props3D & { surPerte: () => void }) {
  const { tous, tousLiens, astres, bras, choisi, survol, fenetre, lentille, toi, onChoisir } = props;
  const cv = useRef<HTMLCanvasElement>(null);
  const etat = useRef(props);
  etat.current = props;
  const perte = useRef(surPerte);
  perte.current = surPerte;
  const moteur = useRef<MoteurGalaxie | null>(null);
  const [pret, setPret] = useState(false);
  const [figures, setFigures] = useState<Constellation[]>([]);
  const [figure, setFigure] = useState<number | null>(null);
  const [vue, setVue] = useState<VueGalaxie | null>("galaxie");
  const figureRef = useRef<Constellation[]>([]);
  const noms = useRef<(Etiquette | null)[]>([]), astresNoms = useRef<(Etiquette | null)[]>([]), ages = useRef<(Etiquette | null)[]>([]), voisinsNoms = useRef<(Etiquette | null)[]>([]);
  const toiRef = useRef<HTMLButtonElement>(null);
  const voisins = useRef<number[]>([]);
  const montrer = useRef<(k: number) => void>(() => {});

  const graphe = useMemo(() => donneesGalaxie(tous, tousLiens), [tous, tousLiens]);
  const grapheRef = useRef(graphe);
  const poids = useMemo(() => poidsAstres(tous, new Set(astres.map((a) => a.id)), { survol, fenetre, lentille }), [tous, astres, survol, fenetre, lentille]);
  const poidsRef = useRef(poids);
  poidsRef.current = poids;

  // Naissance du moteur : une fois. three.js et les constellations ne pèsent pas sur le chargement de la page.
  useEffect(() => {
    let mort = false, finir = () => {};
    void Promise.all([import("@/components/galaxie3d/moteur"), import("@/components/galaxie3d/constellations.json"), import("@/components/matiere3d/cadence")]).then(([{ creerGalaxie }, fig, { cadence }]) => {
      const toile = cv.current;
      if (mort || !toile) return;
      const calme = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false, petit = window.innerWidth < 820, P = palette();
      const liste = fig.default as unknown as Constellation[];
      const m = creerGalaxie(toile, grapheRef.current.donnees, liste, {
        ...(petit ? { decor: 60000, texture: 768, pasGaz: 18, echelleGaz: 0.34, petit: true } : {}), px: Math.min(window.devicePixelRatio || 1, 1.5),
        couleurs: { braise: css(melange(P.braise, [170, 30, 20], 0.42)), or: css(P.braise), blanc: css(P.blanc), cendre: css(melange(P.texte, [0, 0, 0], 0.25)) },
      });
      moteur.current = m; figureRef.current = liste;
      let W = 1, H = 1, visible = true;
      const ajuster = () => { W = Math.max(1, toile.clientWidth); H = Math.max(1, toile.clientHeight); m.taille(W, H); m.marges(petit ? 130 : 60, petit ? 240 : 165); };
      ajuster();
      const ro = new ResizeObserver(ajuster); ro.observe(toile);
      const io = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(([e]) => { visible = e.isIntersecting; }); io?.observe(toile);

      // Des images en retard : on allège d'un cran (définition, gaz, étoiles de fond), sans jamais remonter, pour ne pas osciller.
      const crans = petit ? [null, { px: 1.2, gaz: 0.34, pas: 14, fond: 0.7 }, { px: 1, gaz: 0.34, pas: 12, fond: 0.5 }, { px: 0.8, gaz: 0.34, pas: 9, fond: 0.3 }] : [null, { px: 1, gaz: 0.5, pas: 24, fond: 0.7 }, { px: 0.85, gaz: 0.4, pas: 16, fond: 0.4 }];
      let cran = 0, retards = 0, vues = 0;
      const dessiner = (dt: number, tard?: boolean) => {
        if (!visible) return;
        vues++; if (tard) retards++;
        if (vues >= 45) { const q = retards > 11 ? crans[cran + 1] : null; if (q) { cran++; m.qualite(q); } vues = retards = 0; }
        m.pas(dt, calme);
        const { choisi: c, cadre, bras: b, toi: moi } = etat.current, vk = m.visee(), f = Math.max(m.foc(), vk >= 0 ? 1 : 0), loin = (1 - f) * Math.min(1, Math.max(0, (m.distance() - 7) / 6));
        const etoiles = vk >= 0 ? figureRef.current[vk].noms : [];
        astresNoms.current.forEach((e, n) => {
          if (!e) return;
          if (!etoiles[n]) return pose(e, [0, 0, false], 0, W, H);
          const [i, nom] = etoiles[n];
          if (e.dataset.n !== nom) {
            const cote = "<^_".indexOf(nom[0]);
            e.dataset.n = nom; e.textContent = nom.slice(cote < 0 ? 0 : 1);
            e.style.margin = cote < 0 ? "-8px 0 0 13px" : [`-8px 0 0 ${-e.offsetWidth - 13}px`, `-30px 0 0 ${-e.offsetWidth / 2}px`, `12px 0 0 ${-e.offsetWidth / 2}px`][cote];
          }
          pose(e, m.astre(vk, i), m.cons[vk].U.uVis.value > 0.85 ? 0.85 : 0, W, H);
        });
        const etiquettes = b.map((_, k) => {
          const F = m.cons[k], a = (k * 2 * Math.PI) / 5 + 1.55 * Math.log(10.9 / 0.95), v = Math.min(1, F.U.uVis.value * 1.6);
          const [x, y] = m.ecran(Math.cos(a) * 10.9, 0, Math.sin(a) * 10.9), [u, w, ok] = m.ecran(F.base.x, F.base.y - 3.5, F.base.z);
          pose(noms.current[k], [u, w - 20, ok], vk === k ? 0 : F.U.uVis.value, W, H);
          // Le libellé de la famille suit sa constellation quand elle est levée, sinon le bout de son bras.
          const X = v > 0.5 ? u : x, Y = v > 0.5 ? w + 8 : y;
          return { X, Y, cote: 0 as const, devant: true, a: X < -60 || X > W + 60 || Y < 0 || Y > H - 60 ? 0 : v > 0.5 ? (vk >= 0 ? 0 : (v - 0.5) * 2) : loin * (1 - 2 * v) };
        });
        ages.current.forEach((e, k) => { const r = m.AGES[k]?.r; if (r) pose(e, m.ecran(Math.cos(2.2) * r, 0, Math.sin(2.2) * r), (1 - f) * 0.75, W, H); });
        const V = m.choix() >= 0 ? voisins.current : [], T = etat.current.tous;
        voisinsNoms.current.forEach((e, k) => {
          const i = V[k];
          if (!e || i === undefined || !T[i]) return pose(e, [0, 0, false], 0, W, H);
          if (e.dataset.i !== T[i].id) { e.dataset.i = T[i].id; e.textContent = T[i].label.slice(0, 32); }
          pose(e, m.ecran(...m.P(i)), f * 0.9, W, H);
        });
        const pToi = m.ecran(...TOI);
        pose(toiRef.current, pToi, moi && m.choix() < 0 && vk < 0 && m.distance() < 40 ? 0.9 : 0, W, H);
        const i = c ? grapheRef.current.rang.get(c) : undefined, q = c === "toi" ? pToi : i === undefined ? null : m.ecran(...m.P(i));
        cadre?.({ choisi: q && q[2] ? { X: q[0], Y: q[1] } : null, etiquettes, largeur: W, hauteur: H });
      };
      const arreter = cadence(dessiner, () => (m.vif && cran < (petit ? 2 : 3) ? 60 : 30));

      montrer.current = (k) => { etat.current.onChoisir(null); m.figure(k); setFigure(k); setVue(null); };
      const doigts = new Map<number, [number, number]>(); let bouge = 0, ecart = 0;
      const pos = (e: PointerEvent): [number, number] => [e.offsetX, e.offsetY];
      const bas = (e: PointerEvent) => { toile.setPointerCapture?.(e.pointerId); doigts.set(e.pointerId, pos(e)); if (doigts.size === 1) bouge = 0; ecart = 0; };
      const bougerDoigt = (e: PointerEvent) => {
        const [x, y] = pos(e), a = doigts.get(e.pointerId);
        if (!a) { if (!petit) toile.style.cursor = m.toucher(x, y) >= 0 || m.figureSous(x, y) >= 0 ? "pointer" : "grab"; return; }
        const dx = x - a[0], dy = y - a[1]; doigts.set(e.pointerId, [x, y]); bouge += Math.abs(dx) + Math.abs(dy);
        if (doigts.size === 1) { m.tourne(-dx, dy); return; }
        const [p, q] = [...doigts.values()], d = Math.hypot(p[0] - q[0], p[1] - q[1]);
        if (ecart) m.zoome(ecart / d);
        ecart = d;
      };
      const haut = (e: PointerEvent) => {
        const seul = doigts.size === 1; doigts.delete(e.pointerId); ecart = 0; m.lache();
        if (e.type !== "pointerup" || bouge >= 6 || !seul) return;
        const [x, y] = pos(e), k = m.figureSous(x, y), i = m.toucher(x, y);
        if (k >= 0 && k !== m.visee()) montrer.current(k);
        else if (i >= 0) { setFigure(null); etat.current.onChoisir(etat.current.tous[i]?.id ?? null); }
        else if (m.choix() >= 0) etat.current.onChoisir(null);
      };
      const roue = (e: WheelEvent) => { e.preventDefault(); m.zoome(Math.exp(e.deltaY * 0.0012)); };
      const perdu = (e: Event) => { e.preventDefault(); if (!mort) perte.current(); };
      toile.addEventListener("pointerdown", bas); toile.addEventListener("pointermove", bougerDoigt); toile.addEventListener("pointerup", haut);
      toile.addEventListener("pointercancel", haut); toile.addEventListener("wheel", roue, { passive: false }); toile.addEventListener("webglcontextlost", perdu);
      finir = () => {
        arreter(); ro.disconnect(); io?.disconnect();
        toile.removeEventListener("pointerdown", bas); toile.removeEventListener("pointermove", bougerDoigt); toile.removeEventListener("pointerup", haut);
        toile.removeEventListener("pointercancel", haut); toile.removeEventListener("wheel", roue); toile.removeEventListener("webglcontextlost", perdu);
        moteur.current = null; m.detruire();
      };
      setFigures(liste); setPret(true);
    }).catch((e) => { console.error("Galaxie 3D indisponible, repli 2D :", e); if (!mort) perte.current(); });
    return () => { mort = true; finir(); };
  }, []);

  // Le graphe vit : un souvenir garde sa place, un nouveau naît dans un éclat.
  const connus = useRef<Set<string> | null>(null);
  useEffect(() => {
    const m = moteur.current;
    const neufs = connus.current ? tous.filter((a) => !connus.current?.has(a.id)) : [];
    connus.current = new Set(tous.map((a) => a.id));
    if (!m || grapheRef.current === graphe) return;
    grapheRef.current = graphe; m.donnees(graphe.donnees); m.eclaire(poidsRef.current);
    const i = neufs.length ? graphe.rang.get(neufs[neufs.length - 1].id) : undefined;
    if (i !== undefined) m.nova(i);
  }, [graphe, tous, pret]);
  useEffect(() => { moteur.current?.eclaire(poids); }, [poids, pret]);

  // Choix venu de la carte, de la recherche ou d'une autre couche. Un rechargement du graphe peut changer son rang.
  const dernier = useRef<string | null>(null);
  useEffect(() => {
    const m = moteur.current;
    if (!m) return;
    const i = choisi && choisi !== "toi" ? graphe.rang.get(choisi) ?? -1 : -1;
    if (i >= 0) { if (i !== m.choix() || dernier.current !== choisi) { voisins.current = m.choisir(i); setFigure(null); setVue(null); } }
    else if (m.choix() >= 0) { voisins.current = m.choisir(-1); setVue("galaxie"); }
    dernier.current = choisi;
  }, [choisi, graphe, pret]);

  const aller = (v: VueGalaxie) => { onChoisir(null); setFigure(null); moteur.current?.vue(v); setVue(v); };
  const fiche = figure === null ? null : figures[figure];
  const phares = useMemo(() => {
    if (figure === null) return [];
    const { deg } = graphe.donnees;
    return tous.map((a, i) => ({ a, d: deg[i] })).filter((x) => x.a.bras === figure).sort((x, y) => y.d - x.d).slice(0, 5);
  }, [figure, graphe, tous]);
  const membres = figure === null ? [] : tous.filter((a) => a.bras === figure), actifs = membres.filter((a) => a.ageH !== null && a.ageH < 24).length;
  const nom = "pointer-events-none absolute left-0 top-0 whitespace-nowrap text-[13px] will-change-transform [text-shadow:0_0_6px_#000,0_1px_2px_#000]";

  return (
    <>
      <canvas ref={cv} role="img" aria-label="Galaxie de la mémoire, le cœur est maintenant, le bord l'oubli" data-moteur="webgl"
        className="absolute inset-0 h-full w-full cursor-grab touch-none" />
      {/* Conteneur de taille nulle : une couche plein écran serait repeinte à chaque image (40 Mio de mémoire graphique mesurés). */}
      <div aria-hidden className="pointer-events-none absolute left-0 top-0 z-10 h-0 w-0">
        {["1 h", "24 h", "7 j", "30 j", "50 j"].map((l, k) => <span key={l} ref={(e) => { ages.current[k] = e; }} className={`${nom} text-[var(--hermes-muted)]`} style={{ visibility: "hidden" }}>{l}</span>)}
        {figures.map((f, k) => (
          <span key={f.nom} ref={(e) => { noms.current[k] = e; }} className={`${nom} text-[var(--hermes-text-bright)]`} style={{ visibility: "hidden" }}><span className="block -translate-x-1/2 font-semibold">{f.nom}</span></span>
        ))}
        {Array.from({ length: 9 }, (_, n) => <span key={n} ref={(e) => { astresNoms.current[n] = e; }} className={`${nom} text-[var(--hermes-text)]`} style={{ visibility: "hidden" }} />)}
        {Array.from({ length: 6 }, (_, n) => <span key={n} ref={(e) => { voisinsNoms.current[n] = e; }} className={`${nom} text-[var(--hermes-text)]`} style={{ visibility: "hidden", margin: "10px 0 0 10px" }} />)}
      </div>
      {toi && (
        <button ref={toiRef} type="button" onClick={() => onChoisir("toi")} title="Ton profil, tel que l'agent le tient"
          className="absolute left-0 top-0 z-10 -ml-2 -mt-3 flex items-center gap-1.5 px-1 py-1 text-[13px] text-[var(--hermes-text-bright)] will-change-transform [text-shadow:0_0_6px_#000]" style={{ visibility: "hidden" }}>
          <i aria-hidden className="h-2 w-2 rounded-full bg-[var(--hermes-text-bright)] shadow-[0_0_10px_var(--hermes-text-bright)]" />Toi
        </button>
      )}
      <div role="group" aria-label="Point de vue" className={`absolute right-5 top-[84px] z-20 flex rounded-md max-[820px]:left-3 max-[820px]:right-3 max-[820px]:top-auto max-[820px]:bottom-[190px] ${VERRE} ${choisi ? "max-[820px]:hidden" : ""}`}>
        {VUES.map(([v, l]) => (
          <button key={v} type="button" aria-pressed={vue === v} onClick={() => aller(v)}
            className={`whitespace-nowrap px-3 py-2 text-[13px] max-[820px]:flex-1 max-[820px]:px-1 max-[820px]:py-3 max-[820px]:text-[12px] ${vue === v ? "text-[var(--hermes-sodium)]" : "text-[var(--hermes-muted)] hover:text-[var(--hermes-text-bright)]"}`}>{l}</button>
        ))}
      </div>
      {fiche && !choisi && (
        <aside aria-label={`Constellation ${fiche.nom}`} className={`absolute right-5 top-[136px] z-20 w-[300px] rounded-lg p-4 max-[820px]:left-3 max-[820px]:right-3 max-[820px]:top-auto max-[820px]:bottom-[246px] max-[820px]:w-auto ${VERRE}`}>
          <button type="button" aria-label="Fermer la constellation" onClick={() => aller("galaxie")} className="absolute right-2 top-2 h-8 w-8 text-[var(--hermes-muted)] hover:text-[var(--hermes-text-bright)]">×</button>
          <h3 className="pr-8 text-base font-semibold text-[var(--hermes-text-bright)]">{fiche.nom}</h3>
          <p className="mt-1 text-[13px] text-[var(--hermes-muted)]">{fiche.mythe}</p>
          <p className="mt-1 text-[13px] text-[var(--hermes-text)]">{bras[figure ?? 0]?.libelle} : {membres.length.toLocaleString("fr-FR")} souvenirs, {actifs.toLocaleString("fr-FR")} actif{actifs > 1 ? "s" : ""} depuis 24 h</p>
          <ul className="mt-2">
            {phares.map(({ a, d }) => (
              <li key={a.id}><button type="button" onClick={() => onChoisir(a.id)} className="flex w-full justify-between gap-3 border-t border-[var(--line-2)] py-1.5 text-left text-[13px] hover:text-[var(--hermes-sodium)]">
                <span translate="no" className="truncate">{a.label}</span><span className="shrink-0 text-[var(--hermes-muted)]" title={formatAge(a.ageH)}>{d} lien{d > 1 ? "s" : ""}</span>
              </button></li>
            ))}
          </ul>
        </aside>
      )}
    </>
  );
}
