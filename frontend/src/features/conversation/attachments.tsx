"use client";

import React, { useCallback, useRef } from "react";
import { FileText, ImageIcon, X } from "lucide-react";
import { Essaim } from "@/components/braise/essaim";
import { conversationClient } from "@/services/client";
import { FERME_DOCUMENT, OUVRE_DOCUMENT } from "./pieces-du-message";

/**
 * Text/code attachments (HOS-075).
 *
 * Read entirely client-side and folded into the outgoing message as a
 * fenced code block — there is no upload endpoint, no server-side file
 * storage, and `/chat`/`/conversation/stream` accept plain text messages
 * only. Archives stay out of scope: a zip has no defined "what happens to
 * its contents".
 *
 * Images (2026-10-08) : le modèle du chat ne les lit pas, mais les missions
 * savent depuis le 2026-10-07 les déposer dans le workspace et les faire
 * décrire par Hermes Eyes (`runs/pieces_jointes.py`). Le chat passe par le
 * même module (`POST /conversation/{id}/images`) ; la puce dit « décrite
 * par Hermes Eyes », pas « vue par le modèle ».
 *
 * PDF et Word (2026-12-23) : leur texte est lu par le serveur
 * (`backend/conversation/documents_joints.py`), dès que le fichier est joint.
 */

export const MAX_ATTACHMENT_BYTES = 200 * 1024;

export interface Attachment {
  id: string;
  name: string;
  content: string;
  bytes: number;
  /** Une image : `content` est alors son URI `data:` — envoyée à
   *  Hermes Eyes, jamais pliée dans le texte du message. */
  image?: boolean;
  /** Un PDF ou un document Word : `content` est son texte, lu par le serveur. */
  document?: boolean;
  /** Ce qu'il faut savoir avant d'envoyer : pages lues, début seulement. */
  note?: string;
}

/** Comme le serveur (`documents_joints.MAX_OCTETS`). */
const MAX_DOCUMENT_BYTES = 25 * 1024 * 1024;
const estDocument = (nom: string) => /\.(pdf|docx)$/i.test(nom);

/** Comme les missions (`pieces_jointes.MAX_OCTETS`). */
export const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif"];

const ACCEPTED_EXTENSIONS =
  ".pdf,.docx," +
  ".png,.jpg,.jpeg,.webp,.gif," +
  ".txt,.md,.markdown,.json,.yaml,.yml,.toml,.ini,.cfg,.csv,.log," +
  ".py,.js,.jsx,.ts,.tsx,.java,.go,.rs,.c,.h,.cpp,.hpp,.cs,.rb,.php,.sh,.sql,.css,.scss,.html,.xml";

const NUL = String.fromCharCode(0);
const REPLACEMENT_CHAR = "�";

function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : "";
}

function lireDataUrl(file: File): Promise<string> {
  return new Promise((ok, ko) => {
    const lecteur = new FileReader();
    lecteur.onload = () => ok(String(lecteur.result));
    lecteur.onerror = () => ko(lecteur.error ?? new Error(`Impossible de lire ${file.name}.`));
    lecteur.readAsDataURL(file);
  });
}

async function lireDocument(file: File, sessionId: string): Promise<Attachment> {
  if (file.size > MAX_DOCUMENT_BYTES) {
    throw new Error(`${file.name} dépasse ${MAX_DOCUMENT_BYTES / (1024 * 1024)} Mo.`);
  }
  const r = await conversationClient.lireDocument(sessionId, file.name, await lireDataUrl(file));
  if (!r.success || !r.contenu) throw new Error(r.error ?? `${file.name} n'a pas pu être lu.`);
  const note = [r.note, r.chemin ? "début dans le message, suite dans le projet" : ""].filter(Boolean).join(" · ");
  return { id: `a_${Math.random().toString(36).slice(2, 10)}`, name: file.name, content: r.contenu, bytes: file.size,
    document: true, ...(note ? { note } : {}) };
}

async function readAsAttachment(file: File, sessionId: string): Promise<Attachment> {
  if (estDocument(file.name)) return lireDocument(file, sessionId);
  if (IMAGE_TYPES.includes(file.type)) {
    if (file.size > MAX_IMAGE_BYTES) {
      throw new Error(`${file.name} dépasse ${MAX_IMAGE_BYTES / (1024 * 1024)} Mo.`);
    }
    return { id: `a_${Math.random().toString(36).slice(2, 10)}`, name: file.name,
      content: await lireDataUrl(file), bytes: file.size, image: true };
  }
  if (file.size > MAX_ATTACHMENT_BYTES) {
    throw new Error(`${file.name} dépasse ${Math.round(MAX_ATTACHMENT_BYTES / 1024)} Ko (${Math.round(file.size / 1024)} Ko) — trop volumineux pour un envoi direct.`);
  }
  const text = await file.text();
  // Binary files decoded as UTF-8 text surface as NUL bytes or the
  // replacement character — a clear refusal beats sending garbage tokens
  // to the model.
  if (text.includes(NUL) || text.includes(REPLACEMENT_CHAR)) {
    throw new Error(`${file.name} ne ressemble pas à un fichier texte — le chat lit le texte, le code, les images, les PDF et les documents Word.`);
  }
  return { id: `a_${Math.random().toString(36).slice(2, 10)}`, name: file.name, content: text, bytes: file.size };
}

/** Lit chaque fichier ; un refus est dit et n'empêche pas les autres. */
export async function lireFichiers(files: File[], sessionId: string, onError: (message: string) => void): Promise<Attachment[]> {
  const results: Attachment[] = [];
  for (const file of files) {
    try {
      results.push(await readAsAttachment(file, sessionId));
    } catch (err) {
      onError(err instanceof Error ? err.message : `Impossible de lire ${file.name}.`);
    }
  }
  return results;
}

/** Turns pending attachments into the fenced-code preamble prepended to the
 *  outgoing message — the model sees exactly what the chip promised. */
export function buildAttachmentPreamble(attachments: Attachment[]): string {
  const textes = attachments.filter((a) => !a.image);
  if (textes.length === 0) return "";
  return textes
    .map((a) => (a.document
      ? `${OUVRE_DOCUMENT}${a.name}]\n${a.content}\n${FERME_DOCUMENT}`
      : `\`\`\`${extensionOf(a.name)}\n// ${a.name}\n${a.content}\n\`\`\``))
    .join("\n\n") + "\n\n";
}

export function AttachButton({ onFichiers }: { onFichiers: (files: File[]) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);

  const handleChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    e.target.value = ""; // allow re-selecting the same file later
    if (files.length) onFichiers(files);
  }, [onFichiers]);

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        multiple
        accept={ACCEPTED_EXTENSIONS}
        className="hidden"
        onChange={handleChange}
      />
      <button
        onClick={() => inputRef.current?.click()}
        title="Joindre un PDF, un document Word, une image, du texte ou du code"
        aria-label="Joindre un fichier"
        type="button"
        className="chat-outil"
      >
        <Essaim forme="joindre" taille={19} />
      </button>
    </>
  );
}

export function AttachmentChips({
  attachments, onRemove, lecture = [],
}: {
  attachments: Attachment[];
  onRemove: (id: string) => void;
  /** Noms des fichiers en cours de lecture (un scan prend plusieurs secondes par page). */
  lecture?: string[];
}) {
  if (attachments.length === 0 && lecture.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1.5 px-3 pt-3">
      {lecture.map((nom) => (
        <span key={`lecture-${nom}`} role="status" className="flex items-center gap-1.5 rounded-lg border border-dashed border-hermes-border px-2 py-1 text-mini text-hermes-muted">
          <FileText size={10} className="animate-pulse text-hermes-cyan/70" /> Lecture de {nom}…
        </span>
      ))}
      {attachments.map((a) => (
        <span
          key={a.id}
          className="flex items-center gap-1.5 rounded-lg border border-hermes-border bg-hermes-elevated/50
            px-2 py-1 font-mono text-mini text-hermes-muted"
        >
          {a.image ? <ImageIcon size={10} className="text-hermes-violet/80" /> : <FileText size={10} className="text-hermes-cyan/70" />}
          {a.name}
          {a.image && <span className="text-hermes-dim" title="Le modèle ne voit pas l'image : Hermes Eyes la décrit avant l'envoi">→ Hermes Eyes</span>}
          <span className="text-hermes-dim">{a.note ?? `${Math.max(1, Math.round(a.bytes / 1024))} Ko`}</span>
          <button onClick={() => onRemove(a.id)} aria-label={`Retirer ${a.name}`} className="text-hermes-dim hover:text-hermes-red">
            <X size={10} />
          </button>
        </span>
      ))}
    </div>
  );
}
