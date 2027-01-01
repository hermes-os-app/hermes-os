/** Ce qu'un message envoyé contient devant sa question : fichiers, documents, descriptions d'images.
 *
 *  Le serveur garde le message tel que le modèle l'a reçu. À la réouverture d'une conversation, un PDF joint affichait
 *  donc ses 40 000 caractères au-dessus de la question ; ici on les sépare, et l'écran les replie. */
export interface PieceDuMessage {
  nom: string;
  texte: string;
}

export const OUVRE_DOCUMENT = "[Document joint : ";
export const FERME_DOCUMENT = "[Fin du document]";
const OUVRE_IMAGES = "[Images jointes par l'opérateur";
const FERME_IMAGES = "[Fin des images]";

function bloc(texte: string, debutContenu: number, fin: string): { contenu: string; reste: string } | null {
  const i = texte.indexOf(fin, debutContenu);
  if (i < 0) return null;
  return { contenu: texte.slice(debutContenu, i).trim(), reste: texte.slice(i + fin.length).replace(/^\s+/, "") };
}

export function separerPieces(message: string): { pieces: PieceDuMessage[]; texte: string } {
  const pieces: PieceDuMessage[] = [];
  let reste = message;
  for (;;) {
    const fichier = /^```[\w+-]*\n\/\/ (.+)\n/.exec(reste);
    let suite: { contenu: string; reste: string } | null = null;
    let nom = "";
    if (fichier) {
      nom = fichier[1];
      suite = bloc(reste, fichier[0].length, "\n```\n\n");
    } else if (reste.startsWith(OUVRE_DOCUMENT)) {
      const ligne = reste.indexOf("\n");
      nom = reste.slice(OUVRE_DOCUMENT.length, ligne).replace(/\]$/, "");
      suite = ligne > 0 ? bloc(reste, ligne, FERME_DOCUMENT) : null;
    } else if (reste.startsWith(OUVRE_IMAGES)) {
      suite = bloc(reste, 0, FERME_IMAGES);
      nom = suite ? images(suite.contenu) : "";
    }
    if (!suite) return { pieces, texte: reste };
    pieces.push({ nom, texte: suite.contenu });
    reste = suite.reste;
  }
}

function images(annexe: string): string {
  const n = (annexe.match(/^- `/gm) ?? []).length;
  return n > 1 ? `${n} images` : "1 image";
}
