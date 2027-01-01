/** Mesurer un micro sur le **signal réel**, sans rien enregistrer.
 *
 *  Pure : prend des échantillons flottants (−1…1) et rend niveaux et verdict.
 *  Le verdict ne dit « bon » que sur ce qui a été mesuré ; une capture vide
 *  est « aucun signal », jamais « niveau correct ». */
export interface MesureMicro {
  /** Niveau efficace en dBFS (0 = pleine échelle), `null` si aucune donnée. */
  rmsDb: number | null;
  /** Crête en dBFS. */
  creteDb: number | null;
  /** Part des échantillons à ≥ 0,99 en valeur absolue. */
  saturation: number;
  verdict: "aucun_signal" | "trop_faible" | "sature" | "correct";
}

const SEUIL_SILENCE_DB = -60;
const SEUIL_FAIBLE_DB = -45;
const SEUIL_SATURATION = 0.005;

const db = (v: number) => (v > 0 ? 20 * Math.log10(v) : -Infinity);

export function analyserEchantillons(blocs: Float32Array[]): MesureMicro {
  let n = 0, somme = 0, crete = 0, satures = 0;
  for (const bloc of blocs) {
    for (let i = 0; i < bloc.length; i++) {
      const a = Math.abs(bloc[i]!);
      somme += a * a;
      if (a > crete) crete = a;
      if (a >= 0.99) satures++;
      n++;
    }
  }
  if (n === 0) return { rmsDb: null, creteDb: null, saturation: 0, verdict: "aucun_signal" };
  const rmsDb = db(Math.sqrt(somme / n));
  const creteDb = db(crete);
  const saturation = satures / n;
  const verdict = rmsDb < SEUIL_SILENCE_DB ? "aucun_signal"
    : saturation > SEUIL_SATURATION ? "sature"
      : rmsDb < SEUIL_FAIBLE_DB ? "trop_faible" : "correct";
  return { rmsDb: Number.isFinite(rmsDb) ? rmsDb : null, creteDb: Number.isFinite(creteDb) ? creteDb : null, saturation, verdict };
}

export const LIBELLE_VERDICT: Record<MesureMicro["verdict"], string> = {
  aucun_signal: "Aucun signal : le micro est muet, coupé ou mal choisi.",
  trop_faible: "Signal trop faible : rapproche-toi ou monte le gain.",
  sature: "Signal saturé : baisse le gain, le son est écrêté.",
  correct: "Niveau correct.",
};
