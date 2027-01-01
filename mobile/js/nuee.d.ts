// Le paquet est minifié : `tsc` lit ces types, pas le fichier.
export const TETE: string;
export function nuee(toile: HTMLCanvasElement, b64: string, options?: { cote?: number; accent?: string; bloom?: boolean }): Promise<any>;
export function cadence(pas: (dt: number, retard: boolean) => void, voulue?: () => number): () => void;
export function prepare(n: any, libre?: () => boolean): () => void;
export function reglage(petit: boolean, logiciel: boolean): { cote: number; bloom: boolean; px: number };
export function cadre(l: number, h: number): [number, number];
export function carte(): { logiciel: boolean; nom?: string } | null;
