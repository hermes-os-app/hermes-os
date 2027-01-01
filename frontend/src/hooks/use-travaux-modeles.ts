"use client";

import { useQuery } from "@tanstack/react-query";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

/** Le strict nécessaire d'un bail d'exécution : qui tient un modèle, lequel, depuis quand. */
export interface Bail { lease_id: string; source: string; model: string; raison?: string; accorde_a?: number; attente_s?: number }
export interface EtatDesBaux { actifs: Bail[]; en_attente?: Bail[]; refus?: { source: string; model: string; raison: string; a: number }[] }

export type EtatTravail = "calcule" | "reserve" | "attend" | "refuse";
/** Un refus reste affiché une minute : assez pour être vu, pas assez pour passer pour une panne en cours. */
const REFUS_VISIBLE_S = 60;
export interface TravailModele {
  id: string; lieu: string; vue: string; nom: string; modele: string; etat: EtatTravail;
  /** Secondes de l'époque où le modèle lui a été confié ; rien tant qu'il attend. */
  depuis: number | null;
  /** Pourquoi la carte lui a été refusée. */
  raison?: string;
}

/** De la source d'un bail au lieu où ce travail se regarde. L'ordre compte : `assistant:harnais` avant `agent:`. */
const LIEUX: [RegExp, string, string, string][] = [
  [/^candidat/, "arsenal", "catalogue", "Essai d'un modèle"],
  [/qualif|banc|campagne|shadow|benchmark/, "arsenal", "models", "Banc d'essai"],
  [/jarvis|omni|voix|voice|whisper|tts/, "dialogue", "voice", "Voix"],
  [/^studio|comfyui/, "studio", "studio", "Studio"],
  [/embedding|rerank|memoire|memory|knowledge|neural/, "memoire", "neural", "Mémoire"],
  [/routine/, "foyer", "dashboard", "Routine"],
  [/^maj|mise.?a.?jour/, "garde", "garde", "Mise à jour"],
  [/task_executor|mission|factory|atelier/, "atelier", "factory", "Atelier"],
  [/assistant|relais|hermes_agent|conversation|agent:/, "dialogue", "conversation", "Conversation"],
];

export function lieuDuBail(source: string): { lieu: string; vue: string; nom: string } {
  const s = source.toLowerCase().replace(/^implicite:/, "");
  const [, lieu, vue, nom] = LIEUX.find(([motif]) => motif.test(s)) ?? [null, "arsenal", "models", "Modèle"];
  return { lieu, vue, nom };
}

/** Les travaux qui tiennent un modèle ou l'attendent, un par lieu et par modèle : dix appels d'un même banc n'en font qu'un. */
export function travauxDesBaux(etat: EtatDesBaux | undefined, maintenant = Date.now() / 1000): TravailModele[] {
  const vus = new Map<string, TravailModele>();
  const ajouter = (b: Bail, etat: EtatTravail) => {
    const ou = lieuDuBail(b.source), cle = `${ou.nom}|${b.model}`, deja = vus.get(cle);
    const depuis = b.accorde_a || null;
    if (deja) { if (depuis && (!deja.depuis || depuis < deja.depuis)) deja.depuis = depuis; return; }
    vus.set(cle, { id: b.lease_id, ...ou, modele: b.model, etat, depuis });
  };
  // Jarvis garde ses modèles chargés tant qu'il est ouvert : le bail dit qu'il est prêt, pas qu'il calcule.
  for (const b of etat?.actifs ?? []) ajouter(b, !b.accorde_a ? "attend" : lieuDuBail(b.source).vue === "voice" ? "reserve" : "calcule");
  for (const b of etat?.en_attente ?? []) ajouter(b, "attend");
  for (const r of etat?.refus ?? []) {
    const ou = lieuDuBail(r.source), cle = `${ou.nom}|${r.model}`;
    if (maintenant - r.a < REFUS_VISIBLE_S && !vus.has(cle)) vus.set(cle, { id: `refus-${r.a}`, ...ou, modele: r.model, etat: "refuse", depuis: null, raison: r.raison });
  }
  const rang = { calcule: 0, attend: 1, refuse: 2, reserve: 3 };
  return [...vus.values()].sort((a, b) => rang[a.etat] - rang[b.etat]);
}

/** Ce qui occupe les modèles, partout dans Hermes OS. Le registre des baux est l'unique porte vers la carte : un travail lancé
 *  par un autre onglet, une routine ou une autre session y figure aussi. */
export function useTravauxModeles(): TravailModele[] {
  const { data } = useQuery({
    queryKey: ["system", "execution-leases"],
    queryFn: async (): Promise<EtatDesBaux> => {
      const r = await fetch(`${API_BASE}/system/execution-leases`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    },
    refetchInterval: 4000,
    retry: false,
    select: (d) => travauxDesBaux(d),
  });
  return data ?? [];
}
