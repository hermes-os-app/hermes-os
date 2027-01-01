"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { quotidienClient as client, type ArticleDTO, type QuotidienDTO } from "@/services/client";
import { statutDe } from "@/services/erreur-api";

/** Au magasin, le réseau tombe entre deux rayons : une case se coche tout de suite, et le PC l'apprend quand il répond. Ce qui n'est pas
 *  parti reste sur le téléphone, même si la page se ferme. */

const CLE = "hermes.quotidien.magasin";
type Attente = Record<string, boolean>;
const lire = (): Attente => { try { return JSON.parse(localStorage.getItem(CLE) ?? "{}") as Attente; } catch { return {}; } };
const ecrire = (a: Attente) => { try { if (Object.keys(a).length) localStorage.setItem(CLE, JSON.stringify(a)); else localStorage.removeItem(CLE); } catch { /* stockage refusé : la case reste cochée à l'écran */ } };

/** Une réponse du PC, même un refus, règle la case ; un réseau absent la garde. */
const refuse = (e: unknown) => { const s = statutDe(e); return s !== null && s < 500; };

/** Envoie ce qui attend. `true` : plus rien n'attend. */
export async function envoyerAttente(): Promise<boolean> {
  for (const [id, fait] of Object.entries(lire())) {
    try { await client.article(id, { fait }); } catch (e) { if (!refuse(e)) return false; }
    const reste = lire();
    // Recochée pendant l'envoi : la nouvelle valeur partira à son tour.
    if (reste[id] === fait) { delete reste[id]; ecrire(reste); }
  }
  return !Object.keys(lire()).length;
}

/** Une case cochée sans réseau, puis la page fermée : elle part à l'ouverture suivante. */
export function ArretsMagasin() {
  const qc = useQueryClient();
  useEffect(() => { if (Object.keys(lire()).length) void envoyerAttente().then(() => qc.invalidateQueries({ queryKey: ["quotidien"] })); }, [qc]);
  return null;
}

export function useMagasin(rayons: QuotidienDTO["courses"]["rayons"]) {
  const qc = useQueryClient();
  // Figée à l'ouverture : une case cochée ne change pas de place sous le doigt.
  const [articles, setArticles] = useState<ArticleDTO[]>(() => { const a = lire(); return rayons.flatMap((r) => r.articles).map((x) => ({ ...x, fait: a[x.id] ?? x.fait })); });
  const [enAttente, setEnAttente] = useState(0);
  const envoi = useRef(false);
  const pousser = useCallback(async () => {
    if (envoi.current) return;
    envoi.current = true;
    try { while (Object.keys(lire()).length && (await envoyerAttente()) === false) break; } finally { envoi.current = false; }
    setEnAttente(Object.keys(lire()).length);
    void qc.invalidateQueries({ queryKey: ["quotidien"] });
  }, [qc]);
  useEffect(() => {
    const id = setInterval(() => { if (Object.keys(lire()).length) void pousser(); }, 8_000);
    window.addEventListener("online", pousser);
    return () => { clearInterval(id); window.removeEventListener("online", pousser); };
  }, [pousser]);
  const cocher = useCallback((id: string, fait: boolean) => {
    setArticles((l) => l.map((a) => (a.id === id ? { ...a, fait } : a)));
    ecrire({ ...lire(), [id]: fait });
    void pousser();
  }, [pousser]);
  return { articles, cocher, enAttente };
}
