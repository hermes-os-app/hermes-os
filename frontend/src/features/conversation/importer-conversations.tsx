"use client";

import { useRef, useState } from "react";
import { Upload } from "lucide-react";
import { pluriel } from "@/lib/noms";
import { conversationClient } from "@/services/client";

/** Reprendre ses conversations de ChatGPT ou de Claude (2026-12-26). Réimporter la même archive ne double rien. */
export function ImporterConversations({ onFini }: { onFini: () => void }) {
  const champ = useRef<HTMLInputElement>(null);
  const [etat, setEtat] = useState<{ dit: string; rate?: boolean } | null>(null);
  const [enCours, setEnCours] = useState(false);
  const importer = async (f: File) => {
    setEnCours(true); setEtat(null);
    try {
      const r = await conversationClient.importer(f);
      setEtat({ dit: r.ajoutees + r.completees === 0 ? "Tout y était déjà." : `${pluriel(r.ajoutees, "conversation ajoutée", "conversations ajoutées")}${r.completees ? `, ${pluriel(r.completees, "complétée")}` : ""}.` });
      onFini();
    } catch (e) { setEtat({ dit: e instanceof Error ? e.message : String(e), rate: true }); }
    setEnCours(false);
  };
  return (
    <div className="border-t border-hermes-border px-3 py-2 text-petit">
      <input ref={champ} type="file" accept=".zip,.json" hidden aria-label="Archive de conversations"
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void importer(f); }} />
      <button type="button" disabled={enCours} onClick={() => champ.current?.click()} className="flex items-center gap-2 text-hermes-muted hover:text-hermes-text"
        title="L'archive que ChatGPT ou Claude t'envoie quand tu demandes l'export de tes données. Elle reste sur ta machine.">
        <Upload size={14} aria-hidden /> {enCours ? "Lecture de l'archive…" : "Importer de ChatGPT ou Claude"}
      </button>
      {etat && <p role={etat.rate ? "alert" : "status"} className={`mt-1 ${etat.rate ? "text-hermes-red" : "text-hermes-muted"}`}>{etat.dit}</p>}
    </div>
  );
}
