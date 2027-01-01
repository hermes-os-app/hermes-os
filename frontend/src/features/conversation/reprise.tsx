"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ListCollapse } from "lucide-react";
import { assistantClient, raisonDuRefus } from "@/services/api/assistant";

/** Assez long pour avoir oublié, assez court pour une pause de midi. */
export const OUBLI_MS = 3 * 3600_000;

/** « Où tu en étais », en bas d'une conversation rouverte des heures plus tard (2026-12-27). Rien si le serveur n'a rien de sûr à dire :
 *  un rappel vague coûte plus à lire que la dernière réponse. */
export function OuTuEnEtais({ sessionId, dernier, maintenant = Date.now() }: { sessionId: string; dernier?: number; maintenant?: number }) {
  const vieux = !!dernier && maintenant - dernier > OUBLI_MS;
  const [ferme, setFerme] = useState(false);
  const { data } = useQuery({ queryKey: ["assistant", "reprise", sessionId, dernier], queryFn: () => assistantClient.ouJenEtais(sessionId),
    enabled: vieux && !!sessionId && !ferme, staleTime: Infinity, retry: false });
  if (!vieux || ferme || !data || (!data.phrase && !data.reste.length)) return null;
  return (
    <aside aria-label="Où tu en étais" className="my-3 border-l-2 border-hermes-amber/60 pl-3 text-corps">
      <p className="flex items-baseline justify-between gap-3 text-petit text-hermes-muted">Où tu en étais
        <button type="button" onClick={() => setFerme(true)} className="min-h-8 hover:text-hermes-text">Masquer</button></p>
      {data.phrase && <p className="text-hermes-text-bright">{data.phrase}</p>}
      {data.reste.length > 0 && <ul className="mt-1 list-disc pl-4 text-hermes-text">{data.reste.map((r) => <li key={r}>{r}</li>)}</ul>}
    </aside>
  );
}

/** Résumer un côté d'un message, dans une autre conversation. L'original garde tout. */
export function ResumerDici({ sessionId, garder, total, onOuvrir }: { sessionId: string; garder: number; total: number; onOuvrir: (id: string) => void }) {
  const [ouvert, setOuvert] = useState(false);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState("");
  const lancer = (sens: "avant" | "apres") => {
    setOccupe(true); setErreur("");
    assistantClient.resumer(sessionId, garder, sens).then((r) => onOuvrir(r.session_id)).catch((e) => setErreur(raisonDuRefus(e))).finally(() => setOccupe(false));
  };
  const avant = garder >= 2, apres = total - garder >= 2;
  if (!avant && !apres) return null;
  return (
    <>
      <button type="button" aria-expanded={ouvert} onClick={() => setOuvert((o) => !o)} title="Remplacer une partie de la conversation par son résumé, dans une nouvelle conversation">
        <ListCollapse size={14} aria-hidden /> {occupe ? "Résumé en cours…" : "Résumer"}</button>
      {ouvert && !occupe && (
        <>
          {avant && <button type="button" onClick={() => lancer("avant")}>jusqu&apos;ici</button>}
          {apres && <button type="button" onClick={() => lancer("apres")}>à partir d&apos;ici</button>}
        </>
      )}
      {erreur && <span role="alert" className="text-petit text-hermes-red">{erreur}</span>}
    </>
  );
}
