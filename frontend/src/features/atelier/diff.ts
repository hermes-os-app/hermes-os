/** Lecture du diff unifié que la Factory range dans `changements.diff` (`backend/factory/changements.py`).
 *  Un fichier = un bloc `--- a/x` / `+++ b/x` ; les fichiers que le budget a écartés sont listés en pied (`# - x (raison)`).
 *  Aucun contenu n'est inventé : « avant » et « après » sont reconstruits des seules lignes que le diff porte. */

export type NatureLigne = "ctx" | "ajout" | "retrait" | "bloc";

export interface LigneDiff {
  nature: NatureLigne;
  ancien: number | null;
  nouveau: number | null;
  texte: string;
}

export interface FichierDiff {
  chemin: string;
  nature: "cree" | "modifie" | "supprime";
  ajouts: number;
  retraits: number;
  lignes: LigneDiff[];
}

export interface DiffLu {
  fichiers: FichierDiff[];
  /** Les fichiers que le diff n'a pas détaillés, avec la raison donnée par le backend. */
  omis: { chemin: string; raison: string }[];
}

const ENTETE_BLOC = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/;

export function lireDiff(brut: string | null | undefined): DiffLu {
  const sortie: DiffLu = { fichiers: [], omis: [] };
  if (!brut) return sortie;
  let courant: FichierDiff | null = null;
  let ancien = 0;
  let nouveau = 0;
  let depuis: string | null = null;
  let enOmis = false;
  for (const ligne of brut.split("\n")) {
    if (ligne.startsWith("# Non détaillés")) { enOmis = true; courant = null; continue; }
    if (enOmis) {
      const m = /^# - (.+?) \((.*)\)$/.exec(ligne);
      if (m) sortie.omis.push({ chemin: m[1], raison: m[2] });
      continue;
    }
    if (ligne.startsWith("--- ")) { depuis = ligne.slice(4).trim(); courant = null; continue; }
    if (ligne.startsWith("+++ ") && depuis !== null) {
      const vers = ligne.slice(4).trim();
      const nature = depuis === "/dev/null" ? "cree" : vers === "/dev/null" ? "supprime" : "modifie";
      const chemin = (nature === "supprime" ? depuis : vers).replace(/^[ab]\//, "");
      courant = { chemin, nature, ajouts: 0, retraits: 0, lignes: [] };
      sortie.fichiers.push(courant);
      depuis = null;
      continue;
    }
    if (!courant) continue;
    const bloc = ENTETE_BLOC.exec(ligne);
    if (bloc) {
      ancien = Number(bloc[1]);
      nouveau = Number(bloc[2]);
      courant.lignes.push({ nature: "bloc", ancien: null, nouveau: null, texte: ligne });
    } else if (ligne.startsWith("+")) {
      courant.ajouts++;
      courant.lignes.push({ nature: "ajout", ancien: null, nouveau: nouveau++, texte: ligne.slice(1) });
    } else if (ligne.startsWith("-")) {
      courant.retraits++;
      courant.lignes.push({ nature: "retrait", ancien: ancien++, nouveau: null, texte: ligne.slice(1) });
    } else if (ligne.startsWith(" ")) {
      courant.lignes.push({ nature: "ctx", ancien: ancien++, nouveau: nouveau++, texte: ligne.slice(1) });
    }
  }
  return sortie;
}

/** « avant » : le contexte et les lignes retirées ; « après » : le contexte et les lignes ajoutées. */
export function versionDe(f: FichierDiff, quelle: "avant" | "apres"): string {
  return f.lignes
    .filter((l) => l.nature === "ctx" || (quelle === "avant" ? l.nature === "retrait" : l.nature === "ajout"))
    .map((l) => l.texte)
    .join("\n");
}
