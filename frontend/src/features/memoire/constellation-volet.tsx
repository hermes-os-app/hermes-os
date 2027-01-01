/** La constellation d'un volet de la Mémoire : vraies étoiles (ascension droite et déclinaison J2000, en degrés), tracé usuel.
 *  La Balance pour décider, la Grande Ourse pour le savoir et Orion pour les missions (les mêmes que dans la galaxie),
 *  l'Éridan, le fleuve, pour ce qui alimente la mémoire. */
type Astre = readonly [number, number, number];
interface Figure { nom: string; astres: readonly Astre[]; fils: readonly (readonly [number, number])[] }

const suite = (n: number) => Array.from({ length: n - 1 }, (_, i) => [i, i + 1] as const);
export const FIGURES = {
  balance: { nom: "La Balance", astres: [[222.72, -16.04, 0.9], [229.25, -9.38, 1], [233.88, -14.79, 0.6], [226.02, -25.28, 0.7], [234.26, -28.14, 0.6], [234.66, -29.78, 0.6]],
    fils: [[0, 1], [1, 2], [0, 2], [0, 3], [2, 4], [4, 5]] },
  ourse: { nom: "La Grande Ourse", astres: [[165.93, 61.75, 1], [165.46, 56.38, 0.8], [178.46, 53.69, 0.8], [183.86, 57.03, 0.5], [193.51, 55.96, 1], [200.98, 54.93, 0.9], [206.89, 49.31, 1]],
    fils: [[0, 1], [1, 2], [2, 3], [3, 0], [3, 4], [4, 5], [5, 6]] },
  orion: { nom: "Orion", astres: [[88.79, 7.41, 1], [81.28, 6.35, 0.8], [85.19, -1.94, 0.8], [84.05, -1.2, 0.8], [83, -0.3, 0.7], [86.94, -9.67, 0.7], [78.63, -8.2, 1], [83.78, 9.93, 0.5]],
    fils: [[0, 2], [2, 3], [3, 4], [4, 1], [2, 5], [4, 6], [5, 6], [0, 7], [7, 1]] },
  eridan: { nom: "L'Éridan", astres: [[76.96, -5.09, 0.8], [71.38, -3.25, 0.5], [69.08, -3.35, 0.5], [62.97, -6.84, 0.5], [59.51, -13.51, 0.8], [55.81, -9.76, 0.6], [53.23, -9.46, 0.6], [44.11, -8.9, 0.6], [49.88, -21.76, 0.6], [59.98, -24.02, 0.5], [68.89, -30.56, 0.6], [64.47, -33.8, 0.6], [44.57, -40.3, 0.8], [34.13, -51.51, 0.5], [28.99, -51.61, 0.5], [24.43, -57.24, 1]],
    fils: suite(16) },
} as const satisfies Record<string, Figure>;
export type NomFigure = keyof typeof FIGURES;

/** Étoiles ramenées dans un carré de 64, sans déformer la figure. Le ciel se lit de l'intérieur : l'est est à gauche. */
export function projeter(figure: Figure, cote = 64, marge = 7) {
  const milieu = figure.astres.reduce((s, a) => s + a[1], 0) / figure.astres.length;
  const k = Math.cos((milieu * Math.PI) / 180);
  const pts = figure.astres.map(([ad, dec, eclat]) => ({ x: -ad * k, y: -dec, eclat }));
  const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
  const x0 = Math.min(...xs), y0 = Math.min(...ys), l = Math.max(...xs) - x0, h = Math.max(...ys) - y0;
  const e = (cote - 2 * marge) / Math.max(l, h);
  const n = (v: number) => Math.round(v * 100) / 100;
  return pts.map((p) => ({ x: n((cote - l * e) / 2 + (p.x - x0) * e), y: n((cote - h * e) / 2 + (p.y - y0) * e), eclat: p.eclat }));
}

export function ConstellationVolet({ figure, className = "" }: { figure: NomFigure; className?: string }) {
  const f = FIGURES[figure];
  const pts = projeter(f);
  return (
    <svg viewBox="0 0 64 64" className={`memoire-figure ${className}`} aria-hidden>
      {f.fils.map(([a, b]) => <line key={`${a}-${b}`} x1={pts[a].x} y1={pts[a].y} x2={pts[b].x} y2={pts[b].y} />)}
      {pts.map((p, i) => <g key={i}><circle className="halo" cx={p.x} cy={p.y} r={2 + 2.6 * p.eclat} /><circle className="astre" cx={p.x} cy={p.y} r={0.8 + p.eclat} /></g>)}
    </svg>
  );
}
