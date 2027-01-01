"use client";

import { useEffect, useRef, type RefObject } from "react";

import { alea, animer, mouvementCoupe, toileDe } from "./horloge-points";
import { teintes } from "./points";

/** Les mots d'une réponse se condensent depuis la nuée (2026-12-26) : des grains montent, forment le mot, puis il refroidit.
 *
 *  Le texte est dans la page dès qu'il arrive : il se lit, se copie et s'énonce. Seule sa couleur est voilée le temps de la
 *  formation, par l'API Highlight, sans toucher un nœud que React possède. Rien n'est jamais retardé ni laissé caché. */
const FORME = 0.6, REFROIDIT = 1.3, PALIERS = 4;
/** Au-delà, un modèle rapide laisserait une phrase entière en suspens : les plus anciens apparaissent d'un coup. */
const EN_VOL = 18;
const HAUTEUR = 240, DESSOUS = 26;

type Mot = { debut: number; fin: number; ne: number };

const dessins = new Map<string, [number, number][]>();
/** Les points d'un mot, à sa police. Gardés un moment : les mêmes petits mots reviennent sans cesse. */
function pointsDuMot(mot: string, police: string): [number, number][] {
  const cle = `${police}|${mot}`;
  const deja = dessins.get(cle);
  if (deja) return deja;
  const c = document.createElement("canvas");
  const x = c.getContext("2d", { willReadFrequently: true });
  if (!x) return [];
  x.font = police;
  const m = x.measureText(mot), haut = Math.ceil(m.fontBoundingBoxAscent), l = Math.ceil(m.width) + 2;
  c.width = Math.max(1, l);
  c.height = Math.max(1, haut + Math.ceil(m.fontBoundingBoxDescent));
  x.font = police;
  x.fillStyle = "#fff";
  x.fillText(mot, 0, haut);
  const d = x.getImageData(0, 0, c.width, c.height).data, o: [number, number][] = [];
  for (let j = 0; j < c.height; j += 1.4) for (let i = 0; i < c.width; i += 1.4) {
    if (d[(Math.floor(j) * c.width + Math.floor(i)) * 4 + 3] > 110) o.push([i, j]);
  }
  if (dessins.size > 500) dessins.clear();
  dessins.set(cle, o);
  return o;
}

/** Les textes de la fin de l'hôte, du dernier au premier, avec leur place dans le texte entier. */
function* textesDeLaFin(hote: HTMLElement, longueur: number): Generator<{ noeud: Text; debut: number; fige: boolean }> {
  const marche = document.createTreeWalker(hote, NodeFilter.SHOW_TEXT);
  let n: Node | null = hote, fin = longueur;
  while (n?.lastChild) n = n.lastChild;
  if (!n) return;
  marche.currentNode = n;
  let courant: Node | null = n.nodeType === Node.TEXT_NODE ? n : marche.previousNode();
  while (courant) {
    const t = courant as Text;
    fin -= t.data.length;
    yield { noeud: t, debut: fin, fige: !!t.parentElement?.closest("pre, svg, .katex, table, button") };
    courant = marche.previousNode();
  }
}

/** Faux sans l'API Highlight ou quand le mouvement est réduit : la réponse garde alors son curseur ordinaire. */
export function motsCondenses(): boolean {
  return typeof CSS !== "undefined" && "highlights" in CSS && typeof Highlight !== "undefined" && !mouvementCoupe();
}

/** À poser à côté de la réponse qui s'écrit, dans une boîte en position relative ; `hote` ne contient que son texte. */
export function Condensation({ hote }: { hote: RefObject<HTMLElement | null> }) {
  const toile = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const h = hote.current, c = toile.current;
    if (!h || !c || !motsCondenses()) return;
    let vus = (h.textContent ?? "").length, mots: Mot[] = [];
    const effacer = () => {
      CSS.highlights.delete("mot-naissant");
      for (let p = 1; p <= PALIERS; p++) CSS.highlights.delete(`mot-tiede-${p}`);
    };
    const arreter = animer((instant) => {
      const maintenant = instant / 1000;
      const texte = h.textContent ?? "";
      if (!instant) { effacer(); mots = []; vus = texte.length; return; }
      if (texte.length < vus) {
        // Une syntaxe vient de se refermer (`**gras**`) : le texte a raccourci, les mots en vol reculent d'autant.
        const recul = vus - texte.length;
        mots = mots.map((m) => ({ ...m, debut: Math.max(0, m.debut - recul), fin: Math.max(0, m.fin - recul) }));
      } else if (texte.length > vus) {
        const neufs = [...texte.slice(vus).matchAll(/\S+/g)];
        neufs.forEach((n, i) => mots.push({ debut: vus + n.index, fin: vus + n.index + n[0].length, ne: maintenant + Math.min(0.35, i * 0.045) }));
      }
      vus = texte.length;
      mots = mots.filter((m) => m.fin > m.debut && maintenant - m.ne < FORME + REFROIDIT);
      const enVol = mots.filter((m) => maintenant - m.ne < FORME);
      for (const m of enVol.slice(0, Math.max(0, enVol.length - EN_VOL))) m.ne = maintenant - FORME;

      const d = toileDe(c);
      if (!mots.length || !d) { effacer(); return; }
      const t = teintes(c), boite = c.getBoundingClientRect(), premier = Math.min(...mots.map((m) => m.debut));
      const naissants = new Highlight(), tiedes = Array.from({ length: PALIERS }, () => new Highlight());
      for (const { noeud, debut, fige } of textesDeLaFin(h, texte.length)) {
        const fin = debut + noeud.data.length;
        if (fin <= premier) break;
        if (fige) continue;
        for (const m of mots) {
          const a = Math.max(m.debut, debut) - debut, b = Math.min(m.fin, fin) - debut;
          if (a >= b) continue;
          const age = maintenant - m.ne, zone = new Range();
          zone.setStart(noeud, a);
          zone.setEnd(noeud, b);
          if (age >= FORME) { tiedes[Math.min(PALIERS - 1, Math.floor(((age - FORME) / REFROIDIT) * PALIERS))].add(zone); continue; }
          const [r, coupe] = zone.getClientRects();
          // Hors de la toile, coupé sur deux lignes : le mot apparaît sans se former, plutôt que de manquer.
          if (!r || coupe || r.top < boite.top || !noeud.parentElement) { m.ne = maintenant - FORME; continue; }
          naissants.add(zone);
          if (age < 0) continue;
          const police = getComputedStyle(noeud.parentElement).font, forme = pointsDuMot(noeud.data.slice(a, b), police);
          const avance = age / FORME, x0 = r.left - boite.left, y0 = r.top - boite.top;
          forme.forEach(([i, j], k) => {
            const g = alea(k + (b - a) * 7), z = 1 - Math.pow(1 - Math.max(0, Math.min(1, avance * 1.5 - g * 0.5)), 3);
            d.x.globalAlpha = Math.min(1, avance * 4) * (0.35 + 0.65 * z);
            d.x.fillStyle = g > 0.75 ? t.chaude : t.vive;
            d.x.fillRect(x0 + i + (1 - z) * (alea(k + 3) - 0.5) * 70, y0 + j + (1 - z) * (18 + alea(k + 8) * 46), 1.15, 1.15);
          });
        }
      }
      d.x.globalAlpha = 1;
      CSS.highlights.set("mot-naissant", naissants);
      tiedes.forEach((z, p) => CSS.highlights.set(`mot-tiede-${p + 1}`, z));
    });
    return () => { arreter(); effacer(); };
  }, [hote]);

  return <canvas ref={toile} aria-hidden="true" className="b-condensation" style={{ height: HAUTEUR, bottom: -DESSOUS }} />;
}
