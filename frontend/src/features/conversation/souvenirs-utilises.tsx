"use client";

import { useState } from "react";
import { Brain } from "lucide-react";
import { Bouton } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { memoryClient } from "@/services/client";
import type { SouvenirLu } from "@/services/conversation-stream";

/** Ce que Hermes savait déjà et qui est parti avec la question (2026-12-26) : un souvenir faux se voit là où il nuit,
 *  sous la réponse, et s'écarte d'un clic. « Obsolète » ne supprime rien : la page Mémoire peut le remettre. */
export function SouvenirsUtilises({ souvenirs }: { souvenirs: SouvenirLu[] }) {
  const [ouvert, setOuvert] = useState(false);
  const [ecartes, setEcartes] = useState<Record<string, "ecarte" | "echec">>({});
  if (souvenirs.length === 0) return null;
  const basculer = async (s: SouvenirLu) => {
    const remettre = ecartes[s.id] === "ecarte";
    try {
      await memoryClient.etat(s.id, remettre ? "actif" : "obsolete", s.projet ?? null);
      setEcartes(({ [s.id]: _, ...reste }) => (remettre ? reste : { ...reste, [s.id]: "ecarte" }));
    } catch { if (!remettre) setEcartes((e) => ({ ...e, [s.id]: "echec" })); }
  };
  return (
    <div className="mt-2 text-petit text-hermes-muted">
      <button type="button" aria-expanded={ouvert} onClick={() => setOuvert((o) => !o)} className="flex items-center gap-1.5 hover:text-hermes-text">
        <Brain size={12} aria-hidden /> {pluriel(souvenirs.length, "souvenir utilisé", "souvenirs utilisés")}
      </button>
      {ouvert && (
        <ul className="mt-1.5 flex flex-col gap-1.5">
          {souvenirs.map((s) => (
            <li key={s.id} className="flex items-start gap-3 border-l border-hermes-border pl-3">
              <span className={`min-w-0 flex-1 text-hermes-text ${ecartes[s.id] === "ecarte" ? "line-through opacity-60" : ""}`} translate="no">{s.texte}</span>
              {ecartes[s.id] === "echec" && <span role="alert" className="text-hermes-alarm">Pas enregistré</span>}
              <Bouton petit variante="f" onClick={() => void basculer(s)}>{ecartes[s.id] === "ecarte" ? "Remettre" : "Ne plus s'en servir"}</Bouton>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
