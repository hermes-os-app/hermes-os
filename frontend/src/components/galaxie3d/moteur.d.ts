/** Moteur WebGL de la galaxie de la mémoire (three.js). Chargé à la demande par `scene-3d.tsx`. */
export type DonneesGalaxie = {
  n: number;
  fam: Uint8Array;
  /** Dixièmes d'heure depuis la dernière activité ; 65535 = sans date. */
  age: Uint16Array;
  /** Indice du souvenir voisin autour duquel celui-ci se range (lui-même s'il est isolé). */
  amas: Uint16Array;
  deg: Uint16Array;
  /** Paires d'indices. */
  liens: Uint16Array;
  /** Nombre stable tiré de l'identifiant : la place ne dépend pas de l'ordre du graphe. */
  graine: Uint16Array;
};
export type Constellation = {
  nom: string; mythe: string; n: number; pts: string; etoiles: number[][]; eclat: number[];
  noms: [number, string][]; rouges: number[]; traits: number[][];
};
export type Reglage = {
  decor?: number; texture?: number; pasGaz?: number; echelleGaz?: number; px?: number; lueur?: boolean; petit?: boolean;
  couleurs?: { braise?: string; or?: string; blanc?: string; cendre?: string };
};
export type VueGalaxie = "galaxie" | "ciel" | "dessus" | "tranche" | "coeur";
type Point = [number, number, boolean];
export type MoteurGalaxie = {
  vif: boolean;
  AGES: { l: string; r: number }[];
  cons: { base: { x: number; y: number; z: number }; U: { uVis: { value: number } } }[];
  donnees(d: DonneesGalaxie): void;
  eclaire(poids: Float32Array): void;
  actifs(): number[];
  visee(): number;
  astre(k: number, i: number): Point;
  figure(k: number): void;
  figureSous(x: number, y: number): number;
  ecran(x: number, y: number, z: number): Point;
  P(i: number): [number, number, number];
  choisir(i: number): number[];
  vue(v: VueGalaxie): void;
  nova(i: number): void;
  toucher(x: number, y: number): number;
  tourne(dx: number, dy: number): void;
  lache(): void;
  zoome(f: number): void;
  choix(): number;
  distance(): number;
  foc(): number;
  pas(dt: number, calme: boolean): void;
  qualite(q: { px: number; gaz: number; pas: number; fond: number }): void;
  marges(haut: number, bas: number): void;
  taille(w: number, h: number): void;
  detruire(): void;
};
export function creerGalaxie(toile: HTMLCanvasElement, donnees: DonneesGalaxie, figures: Constellation[], reglage?: Reglage): MoteurGalaxie;
