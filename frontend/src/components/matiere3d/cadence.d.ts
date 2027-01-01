/** Une image dessinée toutes les k images de l'écran, à pas de temps exact. Rend la fonction d'arrêt. */
export function cadence(dessine: (dt: number, enRetard?: boolean) => void, voulue: () => number): () => void;
export function prepare(n: { avance(): boolean }, libre: () => boolean): () => void;
export function reglage(petit: boolean, logiciel: boolean): { cote: number; bloom: boolean; px: number };
export function cadre(L: number, H: number): [number, number];
/** `null` sans WebGL2 ; `logiciel` quand la 3D serait calculée par le processeur. */
export function carte(): { puce: string; logiciel: boolean } | null;
