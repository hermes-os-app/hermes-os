/**
 * La palette du thème Omarchy actif, traduite en variables CSS de Hermes.
 *
 * Pur, sans React ni DOM : partagé par le pont du Cockpit
 * (`omarchy-theme-bridge.tsx`) et par Hermes Mobile
 * (`mobile/js/omarchy-palette.js`, transpilé par `npm run build:mobile-partage`).
 * Le téléphone prend ainsi exactement les couleurs du bureau.
 */

/** WCAG AA, texte normal. */
const SEUIL = 4.5;

export interface OmarchyThemePalette {
  theme: string;
  mode: "dark" | "light";
  source: string | null;
  colors: Record<string, string>;
  available: boolean;
  reason: string;
}

/** Mélange deux couleurs du thème — laissé au navigateur (`color-mix`)
 *  plutôt que calculé ici, pour que le rendu suive exactement ce que CSS
 *  ferait d'une variable changée à chaud. */
export function mix(a: string | undefined, pct: number, b: string | undefined): string | undefined {
  if (!a) return b;
  if (!b) return a;
  return `color-mix(in srgb, ${a} ${pct}%, ${b})`;
}

type Rvb = readonly [number, number, number];

function rvb(couleur: string | undefined): Rvb | null {
  const m = /^#?([0-9a-f]{6}|[0-9a-f]{3})$/i.exec((couleur ?? "").trim());
  if (!m) return null;
  const h = m[1].length === 3 ? [...m[1]].map((x) => x + x).join("") : m[1];
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)) as unknown as Rvb;
}

function luminance(c: Rvb): number {
  const [r, v, b] = c.map((x) => { const s = x / 255; return s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4; });
  return .2126 * r + .7152 * v + .0722 * b;
}

/** Le contraste WCAG entre deux couleurs opaques, de 1 à 21. */
export function contraste(a: string, b: string): number {
  const x = rvb(a), y = rvb(b);
  if (!x || !y) return 21; // une couleur que l'on ne sait pas lire n'est pas corrigée à l'aveugle
  const [clair, sombre] = [luminance(x), luminance(y)].sort((p, q) => q - p);
  return (clair + .05) / (sombre + .05);
}

const hexa = (c: readonly number[]) => `#${c.map((x) => Math.round(x).toString(16).padStart(2, "0")).join("")}`;

/** `a` mélangée à `b`, juste assez pour atteindre `cible` sur **tous** les fonds où elle se lit. Le mélange part de `pct` et
 *  monte vers `a` ; si `a` seule ne suffit pas, elle est rendue telle quelle.
 *
 *  2026-12-23 : un mélange fixe à 46 % donnait 2,16:1 sur Matte Black, 36 à 51 textes par écran, noms d'onglets compris. */
export function melangeLisible(a: string | undefined, b: string | undefined, fonds: (string | undefined)[], pct: number, cible: number): string | undefined {
  const x = rvb(a), y = rvb(b);
  if (!x || !y) return mix(a, pct, b);
  const lus = fonds.filter((f): f is string => rvb(f) !== null);
  for (let p = pct; p < 100; p += 2) {
    const c = hexa(x.map((v, i) => (v * p + y[i] * (100 - p)) / 100));
    if (lus.every((f) => contraste(c, f) >= cible)) return c;
  }
  return a;
}

/** Palette Omarchy → variables structurelles Hermes (méga-prompt §17).
 *
 *  2026-09-27 : les bordures prenaient `muted` et `foreground` bruts. Sur
 *  Osaka Jade, `foreground` est un ivoire (#C1C497) — chaque panneau était
 *  cerclé de crème. Les bordures, le fond des cartes et les textes
 *  secondaires sont désormais dérivés de l'accent et du fond du thème,
 *  pour que l'interface prenne la teinte du fond d'écran plutôt que de le
 *  contredire. L'échelle de santé (`arc`/`gold`/`alarm`) prend les
 *  couleurs *vives* du thème : sur Osaka Jade, `yellow` vaut #459451, un
 *  vert — un avertissement vert ne se lirait plus comme un avertissement. */
export function variablesDePalette(palette: OmarchyThemePalette): Record<string, string | undefined> {
  const c = palette.colors;
  const fond = c.background || c.dark_background || c.darker_background;
  const accent = c.accent || c.blue || c.cyan;
  // Trois niveaux de texte, chacun avec un contraste garanti sur page, tuile et encart : 7 au moins pour le texte et 4,5 pour
  // le plus discret. Demande explicite du 2026-09-27 : pas de texte trop proche du fond.
  // « La plus claire » n'est pas toujours `light_foreground` : sur Matte Black elle est plus sombre que `foreground`.
  const candidates = [c.bright_foreground, c.foreground, c.light_foreground].filter((x): x is string => !!x);
  const texte = [...candidates].sort((x, y) => contraste(y, fond) - contraste(x, fond))[0];
  // Les fonds sur lesquels un texte se pose vraiment : page, tuile, encart.
  const carte = rvb(c.lighter_background) && rvb(fond)
    ? hexa(rvb(c.lighter_background)!.map((v, i) => v * .45 + rvb(fond)![i] * .55)) : fond;
  const fonds = [fond, carte, c.lighter_background || c.selection || fond];
  // Une couleur de signal garde sa teinte, éclaircie vers le texte seulement s'il le faut pour se lire.
  const signal = (x: string | undefined) => melangeLisible(texte, x, [fond, carte], 0, SEUIL);
  return {
    "--hermes-bg-deep": c.darker_background || c.dark_background || fond,
    "--hermes-bg": fond,
    "--hermes-surface": c.dark_background || fond,
    "--hermes-card": mix(c.lighter_background, 45, fond),
    "--hermes-elevated": c.lighter_background || c.selection || fond,
    // Braise : les filets sont gris cendre (tirés du texte), jamais teintés de
    // l'accent — la chaleur est réservée à ce qui est vivant.
    "--hermes-border": mix(texte, 11, fond),
    "--hermes-border-bright": mix(texte, 22, fond),
    "--hermes-sodium": signal(accent),
    "--hermes-sodium-deep": mix(accent, 68, c.darker_background || fond),
    "--hermes-glacier": c.cyan || c.bright_cyan || c.blue || accent,
    "--hermes-steel": c.bright_blue || c.blue || accent,
    "--hermes-arc": signal(c.bright_green || c.green),
    "--hermes-gold": signal(c.bright_yellow || c.yellow || c.orange),
    "--hermes-alarm": signal(c.red || c.bright_red),
    "--hermes-text": texte,
    "--hermes-text-bright": mix(palette.mode === "light" ? "#000000" : "#ffffff", 45, texte),
    "--hermes-muted": melangeLisible(texte, fond, fonds, 66, 5.5),
    "--hermes-dim": melangeLisible(texte, fond, fonds, 46, SEUIL),
  };
}
