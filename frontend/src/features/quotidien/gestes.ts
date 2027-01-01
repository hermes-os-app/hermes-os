"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { quotidienClient } from "@/services/client";
import { confianceClient } from "@/services/api/confiance";

/** Une erreur de l'API arrive « 422 Unprocessable: {"detail":"…"} » : seule la phrase se lit. */
export function lisible(e: unknown): string {
  const m = e instanceof Error ? e.message : String(e);
  try { const d = JSON.parse(m.slice(m.indexOf("{"))).detail; if (typeof d === "string") return d.charAt(0).toUpperCase() + d.slice(1); } catch { /* pas un JSON : la phrase telle quelle */ }
  return m;
}

export type Faire = (action: () => Promise<unknown>, muet?: boolean) => Promise<boolean>;
export interface Fait { texte: string; ids: string[] }

/** Un geste, sa trace et son retour en arrière. « Annuler » passe par l'historique de Hermes : le même que celui de Jarvis et du chat. */
export function useGestes() {
  const qc = useQueryClient();
  const [fait, setFait] = useState<Fait | null>(null);
  const [erreur, setErreur] = useState("");
  const [occupe, setOccupe] = useState(false);
  const vus = useRef<Set<string> | null>(null);
  const neufs = useCallback(async () => {
    const lignes = (await confianceClient.historique()).lignes;
    const n = vus.current ? lignes.filter((l) => l.source === "carnet" && l.annulable && !vus.current?.has(l.id)) : [];
    vus.current = new Set(lignes.map((l) => l.id));
    return n;
  }, []);
  useEffect(() => { void neufs().catch(() => undefined); }, [neufs]);
  const relire = useCallback(() => qc.invalidateQueries({ queryKey: ["quotidien"] }), [qc]);
  const annoncer = useCallback(async (dit = "") => {
    const n = await neufs().catch(() => []);
    if (dit || n.length) setFait({ texte: dit || n[0].quoi, ids: n.map((l) => l.id) });
  }, [neufs]);
  const faire: Faire = useCallback(async (action, muet = false) => {
    setOccupe(true); setErreur("");
    try {
      const r = await action();
      await annoncer(muet ? "" : (r as { dit?: string } | null)?.dit ?? "");
      if (muet) setFait(null);
      return true;
    } catch (e) { setErreur(lisible(e)); return false; } finally { setOccupe(false); void relire(); }
  }, [annoncer, relire]);
  const annuler = useCallback(async () => {
    const ids = fait?.ids ?? [];
    setFait(null);
    // Le plus récent d'abord : une phrase qui change trois choses se défait dans l'ordre inverse.
    try { for (const id of ids) await confianceClient.annuler(id); setErreur(""); } catch (e) { setErreur(lisible(e)); }
    await neufs().catch(() => undefined);
    void relire();
  }, [fait, neufs, relire]);
  return { faire, fait, annuler, erreur, occupe, annoncer };
}

export function useSemaine(semaine: string) {
  return useQuery({
    queryKey: ["quotidien", semaine], queryFn: () => quotidienClient.lire(semaine), placeholderData: (avant) => avant,
    // Les prix se relèvent en fond : la liste se complète sous les yeux au lieu d'attendre une minute.
    refetchInterval: (q) => (q.state.data?.travail.etat === "en_cours" ? 2_000 : q.state.data?.courses.prix_en_cours ? 4_000 : 60_000),
  });
}
