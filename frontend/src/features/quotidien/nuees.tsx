"use client";

import { useEffect, useRef } from "react";
import { alea, toileDe } from "@/components/braise/horloge-points";
import { teintes } from "@/components/braise/points";
import { useToile, type Pinceau } from "@/components/braise/use-toile";
import scene from "@/components/braise/scene.module.css";
import st from "./onglets.module.css";

/** Les nuées du Quotidien (maquette validée le 2026-12-30). Chacune montre une donnée de l'onglet : l'heure et les repas du jour, les cases du
 *  menu, le budget, les rendez-vous, ce qui attend. Rien n'est posé là pour décorer. */

const T = Math.PI * 2;
/** Un écart centré, plus dense au milieu : c'est lui qui fait la matière. */
const ecart = (n: number) => (alea(n) + alea(n + 7e3) + alea(n + 13e3) - 1.5) / 1.5;

function amas({ grain, k, t }: Pinceau, u: number, v: number, z: number, n: number, g = 0) {
  for (let i = 0; i < n; i++) {
    const w = Math.sin(t * 1.3 + alea(i + g) * T);
    grain(u + ecart(i + g + 21e4) * z + w, v + ecart(i + g + 25e4) * z + w * 0.6, alea(i + 9e3) > 0.7 ? 2.4 : 1.7, i % 3 ? k.vive : k.chaude, 0.92);
  }
}
function fleuve({ grain, k, t, l }: Pinceau, v: number, n: number, e: number) {
  for (let i = 0; i < n; i++) {
    const u = alea(i + 1);
    grain(u * l, v + Math.sin(u * 22 + t * 0.3) * e * 0.8 + ecart(i + 3e4) * e, 1.4, k.faible, 0.22 + 0.3 * Math.sin(t + alea(i + 5e3) * T) ** 2);
  }
}

/** Vingt-quatre heures en anneau, minuit en haut. Ce qui est passé est allumé ; les repas sont des amas, les rendez-vous des anneaux. */
export function NueeJour({ heure, repas, rdv }: { heure: number; repas: number[]; rdv: number[] }) {
  const toile = useToile((p) => {
    const { l, h, t, grain, k } = p, cx = l / 2, cy = h / 2, r = Math.min(l * 0.27, h * 0.31);
    for (let i = 0; i < 2600; i++) {
      const a = alea(i) * T, fait = (a / T) * 24 < heure, z = r * (1 + ecart(i + 4e4) * 0.12);
      grain(cx + Math.sin(a) * z, cy - Math.cos(a) * z, alea(i + 9e3) > 0.85 ? 2.2 : 1.5, fait ? (alea(i + 3) > 0.7 ? k.chaude : k.vive) : k.faible,
        (fait ? 0.35 + 0.6 * alea(i + 5e4) : 0.5) + 0.15 * Math.sin(t + i));
    }
    for (const x of repas) { const a = (x / 24) * T; amas(p, cx + Math.sin(a) * r, cy - Math.cos(a) * r, 15, 150, x * 99); }
    for (const x of rdv) {
      const a = (x / 24) * T;
      for (let i = 0; i < 190; i++) {
        const b = alea(i + x) * T + t * 0.4, z = 9 + ecart(i + 77) * 4;
        grain(cx + Math.sin(a) * r * 0.93 + Math.cos(b) * z, cy - Math.cos(a) * r * 0.93 + Math.sin(b) * z, 1.8, k.chaude, 0.9);
      }
    }
    const a = (heure / 24) * T;
    for (let i = 0; i < 120; i++) { const d = r * (0.8 + 0.42 * alea(i)); grain(cx + Math.sin(a) * d + ecart(i) * 1.6, cy - Math.cos(a) * d + ecart(i + 8) * 1.6, 1.6, k.choisie, 0.95); }
  });
  return <canvas ref={toile} aria-hidden="true" className={scene.toile} />;
}

export interface JourEnQuarts { quarts: boolean[]; neufs: boolean[]; passe: boolean; choisi: boolean }

/** Un anneau par jour, un quart par repas : le matin en haut à droite, puis dans le sens de l'heure. Une case vide reste éteinte. */
export function NueeMenu({ jours, y, rayon }: { jours: JourEnQuarts[]; y: number; rayon: number }) {
  const arrive = useRef(-9), signature = useRef("");
  const toile = useToile((p) => {
    const { l, t, grain, k, calme } = p, r = Math.min(rayon, l / jours.length / 3), n = r < 20 ? 260 : 900;
    const s = jours.map((j) => j.neufs.map(Number).join("")).join();
    if (s !== signature.current) { signature.current = s; arrive.current = t; }
    fleuve(p, y, r < 20 ? 300 : 1100, r < 20 ? 5 : 12);
    jours.forEach((j, q) => {
      const cx = (l * (q + 0.5)) / jours.length, vol = calme ? 1 : Math.min(1, (t - arrive.current - q * 0.08) / 1.1);
      for (let i = 0; i < n; i++) {
        const a = alea(i + q * 911) * T, tour = (a / T) * 4, m = Math.floor(tour);
        if (Math.abs(tour - m - 0.5) > 0.455 || (!j.quarts[m] && i % 4)) continue;
        const loin = j.neufs[m] && vol < 1 ? (1 - Math.max(0, vol)) ** 3 * 60 : 0, d = r * (1 + ecart(i + 4e4) * 0.17), plein = j.quarts[m];
        grain(cx + Math.sin(a) * d + ecart(i + 9e4) * loin, y - Math.cos(a) * d + ecart(i + 7e4) * loin, alea(i + 9e3) > 0.85 ? 2.2 : 1.5,
          plein ? (alea(i + 8e4) > 0.68 ? k.chaude : k.vive) : k.faible, (plein ? 0.5 + 0.5 * alea(i + 5e4) : 0.45) * (j.passe ? 0.4 : 1));
      }
      if (j.choisi) for (let i = 0; i < n / 5; i++) { const a = alea(i + 5) * T - t * 0.12; grain(cx + Math.cos(a) * r * 1.36, y + Math.sin(a) * r * 1.36, 1.4, k.chaude, 0.75); }
    });
  });
  return <canvas ref={toile} aria-hidden="true" className={scene.toile} />;
}

/** Le panier face au plafond : la part dépensée est allumée, et rougit quand elle le dépasse. */
export function NueeBudget({ part }: { part: number }) {
  const toile = useToile(({ l, h, t, grain, k }) => {
    const p = Math.min(1, part), trop = part > 1;
    for (let i = 0; i < 1100; i++) {
      const u = alea(i), ok = u < p;
      if (!ok && i % 3) continue;
      grain(u * l, h / 2 + ecart(i + 4e3) * 9 * (ok ? 1 : 0.6) + Math.sin(u * 18 + t) * 1.5, 1.7, ok ? (trop ? k.mal : u > p - 0.03 ? k.chaude : k.vive) : k.faible, ok ? 0.5 + 0.5 * alea(i + 7) : 0.5);
    }
  });
  return <canvas ref={toile} aria-hidden="true" className={`${scene.toile} ${st.budgetToile}`} />;
}

/** Sept journées en colonnes de points, un amas à côté de chaque rendez-vous. */
export function NueeAgenda({ jours, y0 }: { jours: { passe: boolean; aujourdhui: boolean; y: number[] }[]; y0: number }) {
  const toile = useToile((p) => {
    const { l, h, t, grain, k } = p, large = l / jours.length;
    jours.forEach((j, i) => {
      const cx = large * (i + 0.5);
      for (let q = 0; q < 260; q++) {
        const v = alea(q + i * 300);
        grain(cx + ecart(q + i * 500) * 7 + Math.sin(v * 9 + t * 0.4) * 4, y0 + v * (h - y0 - 12), 1.4, j.aujourdhui ? k.vive : k.faible, j.passe ? 0.18 : j.aujourdhui ? 0.6 : 0.38);
      }
      j.y.forEach((y, n) => amas(p, large * (i + 1) - 16, y0 + y + 12, 13, 170, (i * 9 + n) * 700));
    });
  });
  return <canvas ref={toile} aria-hidden="true" className={scene.toile} />;
}

/** Une pile : autant d'enveloppes ou de feuilles que ce qui attend, quatre au plus. `tri` : un tas de points en vrac. */
export function NueePile({ genre, n, choisi }: { genre: "mail" | "papier" | "tri"; n: number; choisi: boolean }) {
  const toile = useToile((p) => {
    const { l, h, t, grain, k } = p, v = h * 0.4, vus = Math.min(4, n), z = Math.min(21, l / 11);
    const [fort, clair] = choisi ? [k.vive, k.chaude] : [k.faible, k.vive];
    fleuve(p, v, 300, 14);
    if (genre === "tri") {
      for (let i = 0; i < 1100; i++) {
        const a = alea(i) * T + t * 0.05, d = Math.sqrt(alea(i + 3e3)) * z * 2.4;
        grain(l / 2 + Math.cos(a) * d * 1.5, v + Math.sin(a) * d * 0.62 + Math.sin(t + i) * 1.5, 1.7, i % 3 ? fort : clair, 0.4 + 0.5 * alea(i + 7));
      }
      return;
    }
    for (let e = 0; e < vus; e++) {
      const cx = l / 2 + (e - (vus - 1) / 2) * Math.min(66, l / 4.4), b = Math.sin(t + e) * 3;
      for (let g = 0; g < 360; g++) {
        const c = Math.floor(alea(g + e) * 4), x = alea(g + e * 50 + 7) * 2 - 1;
        const [w, y] = c < 2 ? [x * z * 1.2, (c - 0.5) * 2 * z * 0.85] : [(c - 2.5) * 2 * z * 1.2, x * z * 0.85];
        grain(cx + w + ecart(g) * 1.5, v + y + ecart(g + 90) * 1.5 + b, 1.7, g % 3 ? fort : clair, 0.85);
        if (g > 118) continue;
        const m = alea(g + 3) * 2 - 1;
        if (genre === "mail") grain(cx + m * z * 1.2, v - z * 0.85 + (1 - Math.abs(m)) * z * 0.9 + b, 1.7, fort, 0.85);
        else grain(cx + m * z * 0.75, v + ((g % 3) - 1) * z * 0.42 + b, 1.6, fort, 0.85);
      }
    }
  });
  return <canvas ref={toile} aria-hidden="true" className={scene.toile} />;
}

// ── Les aliments frais, dessinés en braises ──────────────────────────

const DESSINS: [RegExp, string][] = [
  [/carotte/, "🥕"], [/oignon|échalote|echalote/, "🧅"], [/ail\b/, "🧄"], [/pommes? de terre|patate/, "🥔"], [/tomate/, "🍅"], [/salade|laitue|mâche|roquette|épinard|chou|blette|poireau/, "🥬"],
  [/brocoli/, "🥦"], [/concombre|courgette|cornichon/, "🥒"], [/poivron/, "🫑"], [/aubergine/, "🍆"], [/maïs|mais\b/, "🌽"], [/champignon/, "🍄"], [/avocat/, "🥑"], [/potiron|courge|potimarron/, "🎃"],
  [/citron/, "🍋"], [/orange|clémentine|mandarine/, "🍊"], [/banane/, "🍌"], [/poire/, "🍐"], [/pomme/, "🍎"], [/fraise|framboise/, "🍓"], [/raisin/, "🍇"], [/ananas/, "🍍"], [/kiwi/, "🥝"], [/pêche|abricot|nectarine/, "🍑"],
  [/poulet|dinde|volaille|canard/, "🍗"], [/lardon|bacon|jambon|porc|saucisse/, "🥓"], [/bœuf|boeuf|steak|viande|veau|agneau/, "🥩"], [/crevette/, "🍤"], [/poisson|saumon|cabillaud|thon|colin|truite/, "🐟"],
  [/œuf|oeuf/, "🥚"], [/beurre/, "🧈"], [/fromage|emmental|gruyère|comté|parmesan|mozzarella|feta|chèvre/, "🧀"], [/lait|crème|yaourt/, "🥛"], [/pain|baguette/, "🥖"], [/croissant|brioche/, "🥐"],
  [/riz/, "🍚"], [/pâte|spaghetti|coquillette|lasagne/, "🍝"], [/pizza/, "🍕"], [/soupe|velouté/, "🍲"], [/café/, "☕"], [/thé\b/, "🍵"], [/eau\b/, "💧"], [/vin\b/, "🍷"], [/chocolat/, "🍫"], [/miel/, "🍯"], [/haricot|lentille|pois|chili/, "🫘"],
  [/noix|amande|noisette/, "🌰"], [/huile|olive/, "🫒"], [/thym|laurier|persil|basilic|coriandre|menthe|herbe/, "🌿"], [/sel\b|épice|poivre\b/, "🧂"], [/savon|lessive|liquide/, "🧴"], [/papier/, "🧻"], [/glace/, "🍦"], [/salade|bol/, "🥗"], [/gratin|quiche|tarte/, "🥧"], [/omelette/, "🍳"], [/burger/, "🍔"],
];
const PAR_RAYON: Record<string, string> = { "Fruits et légumes": "🥬", "Boucherie et poisson": "🥩", "Boissons": "🥤", "Surgelés": "🧊", "Maison et hygiène": "🧴", "Frais": "🧀", "Épicerie": "🥫" };
/** Le premier aliment nommé donne le dessin : « poulet rôti, carottes » est un poulet. À la même place, le mot le plus précis (« pomme de terre »). */
export function dessinDe(texte: string, rayon = ""): string {
  let vu = "", a = Infinity;
  for (const [m, dessin] of DESSINS) { const i = texte.toLowerCase().search(m); if (i >= 0 && i < a) { a = i; vu = dessin; } }
  return vu || PAR_RAYON[rayon] || "🍽️";
}

const COTE = 46;
/** Un dessin lu point par point. Fixe : trente toiles animées dans une liste coûteraient plus que le menu entier. */
export function Braises({ texte, rayon, taille = 46 }: { texte: string; rayon?: string; taille?: number }) {
  const toile = useRef<HTMLCanvasElement>(null);
  const dessin = dessinDe(texte, rayon);
  useEffect(() => {
    const peindre = () => {
      const d = toileDe(toile.current);
      if (!d || !toile.current) return;
      const source = document.createElement("canvas");
      source.width = source.height = COTE;
      const y = source.getContext("2d", { willReadFrequently: true });
      if (!y) return;
      y.font = '38px "Noto Color Emoji","Apple Color Emoji","Segoe UI Emoji",sans-serif';
      y.textAlign = "center"; y.textBaseline = "middle";
      y.fillText(dessin, COTE / 2, COTE / 2 + 3);
      const px = y.getImageData(0, 0, COTE, COTE).data, k = teintes(toile.current), e = d.l / COTE;
      for (let j = 0; j < COTE; j++) for (let i = 0; i < COTE; i++) {
        const n = j * COTE + i, q = n * 4;
        if (px[q + 3] < 90 || alea(n) > 0.8) continue;
        const clair = Math.min(1, 0.18 + (1.15 * (px[q] * 0.4 + px[q + 1] * 0.45 + px[q + 2] * 0.15)) / 255);
        d.x.globalAlpha = 0.45 + clair * 0.55; d.x.fillStyle = clair > 0.72 ? k.chaude : k.vive;
        d.x.fillRect((i + 0.5 + ecart(n) * 0.3) * e, (j + 0.5) * e, e * 0.72, e * 0.72);
      }
      d.x.globalAlpha = 1;
    };
    peindre();
    // Le thème du bureau change sans recharger la page.
    const o = new MutationObserver(peindre);
    o.observe(document.documentElement, { attributes: true, attributeFilter: ["style", "class"] });
    return () => o.disconnect();
  }, [dessin, taille]);
  return <canvas ref={toile} aria-hidden="true" className={`${scene.toile} ${st.braises}`} style={{ width: taille, height: taille }} />;
}
