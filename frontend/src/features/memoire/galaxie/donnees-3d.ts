import type { DonneesGalaxie } from "@/components/galaxie3d/moteur";
import { hache, xAge } from "./moteur";
import type { Astre, Lien } from "./scene";

/** Le graphe tel que la mémoire le rend → les tableaux du moteur 3D. Aucun libellé n'y entre. */
export function donneesGalaxie(astres: Astre[], liens: Lien[]): { donnees: DonneesGalaxie; rang: Map<string, number> } {
  const n = astres.length, rang = new Map(astres.map((a, i) => [a.id, i]));
  const deg = new Uint16Array(n), paires: number[] = [], voisins: number[][] = Array.from({ length: n }, () => []);
  for (const l of liens) {
    const a = rang.get(l.source), b = rang.get(l.target);
    if (a === undefined || b === undefined || a === b) continue;
    paires.push(a, b);
    if (deg[a] < 65535) deg[a]++;
    if (deg[b] < 65535) deg[b]++;
    voisins[a].push(b); voisins[b].push(a);
  }
  const fam = Uint8Array.from(astres, (a) => Math.min(4, Math.max(0, a.bras)));
  // Un souvenir vit près de ce dont il parle : sa voisine la plus reliée, de la même famille de préférence.
  const amas = Uint16Array.from(astres, (_, i) => {
    if (deg[i] >= 40) return i;
    let m = i, s = -1;
    for (const v of voisins[i]) { const p = (fam[v] === fam[i] ? 1e6 : 0) + deg[v]; if (p > s) { s = p; m = v; } }
    return m;
  });
  return {
    rang,
    donnees: {
      n, fam, amas, deg, liens: Uint16Array.from(paires),
      age: Uint16Array.from(astres, (a) => (a.ageH === null ? 65535 : Math.min(65534, Math.max(0, Math.round(a.ageH * 10))))),
      graine: Uint16Array.from(astres, (a) => hache(a.id) * 65535),
    },
  };
}

/** Ce que chaque souvenir pèse à l'image : 0 caché, 0,15 en retrait, 0,22 périmé, 1 normal, au-delà mis en avant. */
export function poidsAstres(astres: Astre[], visibles: Set<string>, o: {
  survol: string | null; fenetre: [number, number] | null; lentille?: Map<string, number> | null;
}): Float32Array {
  return Float32Array.from(astres, (a) => {
    if (!visibles.has(a.id)) return 0;
    if (a.id === o.survol) return 2;
    if (o.lentille) { const s = o.lentille.get(a.id); return s === undefined ? 0.15 : 1 + Math.min(1, Math.max(0, s)); }
    if (o.fenetre) { const x = a.ageH === null ? -1 : xAge(a.ageH); if ( x < Math.min(...o.fenetre) || x > Math.max(...o.fenetre)) return 0.15; }
    return a.fantome ? 0.22 : 1;
  });
}
