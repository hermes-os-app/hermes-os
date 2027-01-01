export interface TravailPoste {
  id: string;
  titre: string;
  bloque: boolean;
  enCours: boolean;
  attente: boolean;
  /** Bloqué depuis plus d'un jour : son trépied reste rouge, mais Héphaïstos ne reste pas prostré pour lui. */
  ancien?: boolean;
}

export interface PosteForge {
  id: string;
  label: string;
  travaux: TravailPoste[];
}

export type PalierQualite = "standard" | "frugal";

export interface OptionsForge {
  /** Cadence maximale : 30 par défaut (60 coûte ×1,8 de temps GPU pour 13 Mio de VRAM de plus). */
  fps?: 30 | 60;
  qualite?: PalierQualite;
  /** Mouvement réduit : aucune boucle, une image par changement. */
  mouvementReduit?: boolean;
  /** Un clic sur un trépied ou sur son nom. */
  onTravail?: (id: string) => void;
  /** Le contexte WebGL a été perdu : l'appelant bascule sur le repli 2D. */
  surContextePerdu?: () => void;
}

export interface Forge {
  /** Pousse l'occupation réelle des six stations ; les déplacements sont déduits des changements. */
  maj(postes: PosteForge[]): void;
  /** La caméra suit un travail jusqu'à `vueEnsemble()`. */
  suivre(id: string | null): void;
  vueEnsemble(): void;
  redimensionner(largeur: number, hauteur: number): void;
  definirQualite(o: { qualite?: PalierQualite; fps?: 30 | 60 }): void;
  demarrer(): void;
  suspendre(): void;
  dispose(): void;
}

export const PALIERS: Record<PalierQualite, { msaa: number; bloom: boolean; prMax: number; densite: number }>;
export function creerForge(canvas: HTMLCanvasElement, hote: HTMLElement, options?: OptionsForge): Forge;
