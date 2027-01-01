import { describe, expect, it } from "vitest";
import { buildAttachmentPreamble, type Attachment } from "./attachments";

describe("pièces jointes du chat", () => {
  it("une image ne se plie jamais dans le texte du message", () => {
    // L'incident à empêcher : une URI `data:` de plusieurs Mo versée dans
    // la fenêtre du modèle — c'est Hermes Eyes qui la décrit, à part.
    const pieces: Attachment[] = [
      { id: "a", name: "notes.md", content: "# titre", bytes: 7 },
      { id: "b", name: "capture.png", content: "data:image/png;base64,AAAA", bytes: 3, image: true },
    ];
    const preambule = buildAttachmentPreamble(pieces);
    expect(preambule).toContain("// notes.md");
    expect(preambule).not.toContain("base64");
    expect(buildAttachmentPreamble([pieces[1]])).toBe("");
  });
});
