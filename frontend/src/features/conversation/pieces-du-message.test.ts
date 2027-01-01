import { describe, expect, it } from "vitest";
import { buildAttachmentPreamble, type Attachment } from "./attachments";
import { separerPieces } from "./pieces-du-message";

const piece = (p: Partial<Attachment>): Attachment => ({ id: "a", name: "x", content: "", bytes: 1, ...p });

describe("les pièces d'un message rouvert", () => {
  it("retrouve la question sous un PDF et un fichier de code, dans l'ordre", () => {
    const envoye = buildAttachmentPreamble([
      piece({ name: "devis.pdf", content: "Toiture : 12 400 €\n\nDélai : mars", document: true }),
      piece({ name: "main.py", content: "print('a')\n\nprint('b')" }),
    ]) + "Que manque-t-il ?";
    const { pieces, texte } = separerPieces(envoye);
    expect(pieces.map((p) => p.nom)).toEqual(["devis.pdf", "main.py"]);
    expect(pieces[0].texte).toContain("Délai : mars");
    expect(texte).toBe("Que manque-t-il ?");
  });

  it("replie la description des images et en dit le nombre", () => {
    const { pieces, texte } = separerPieces(
      "[Images jointes par l'opérateur. Tu ne les vois pas.]\n- `assets/a.png` (PNG)\n- `assets/b.png` (PNG)\n[Fin des images]\n\nCompare.");
    expect(pieces[0].nom).toBe("2 images");
    expect(texte).toBe("Compare.");
  });

  it("laisse intact un message sans pièce, et un bloc de code écrit à la main", () => {
    const main = "```python\nprint(1)\n```\n\nCorrige ceci";
    expect(separerPieces(main)).toEqual({ pieces: [], texte: main });
  });
});
