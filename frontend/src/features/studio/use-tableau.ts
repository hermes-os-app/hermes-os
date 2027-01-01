"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { studioClient, type TableauDTO } from "@/services/api/studio";
import { TABLEAU_VIDE } from "./tableau";

const DELAI_MS = 500;

/**
 * Le tableau d'un projet, gardé par le serveur et partagé entre l'ordinateur et le téléphone.
 *
 * Une retouche s'affiche tout de suite et part une demi-seconde après la dernière. Tant qu'elle n'est pas partie, aucune
 * relecture ne la recouvre. Si un autre appareil a écrit entre-temps, le serveur refuse et l'écran reprend sa version : le
 * dire vaut mieux que de choisir en silence lequel des deux travaux disparaît.
 */
export function useTableau(projet: string) {
  const qc = useQueryClient();
  const nom = projet || "-";
  const attente = useRef<{ projet: string; timer: ReturnType<typeof setTimeout> } | null>(null);
  const suite = useRef<Promise<unknown>>(Promise.resolve());
  const enVol = useRef(0);
  const [avis, setAvis] = useState("");
  const [, rafraichir] = useState(0);
  const [passe, setPasse] = useState<{ projet: string; piles: TableauDTO[] }>({ projet: nom, piles: [] });

  const q = useQuery({
    queryKey: ["studio", "tableau", nom],
    queryFn: async () => {
      const enCours = qc.getQueryData<TableauDTO>(["studio", "tableau", nom]);
      if ((attente.current?.projet === nom || enVol.current > 0) && enCours) return enCours;
      const lu = await studioClient.tableau(projet);
      // Une retouche faite pendant la lecture l'emporte sur ce qui vient d'être lu.
      const depuis = qc.getQueryData<TableauDTO>(["studio", "tableau", nom]);
      return (attente.current?.projet === nom || enVol.current > 0) && depuis ? depuis : lu;
    },
    refetchInterval: 20000, staleTime: 5000,
  });

  const envoyer = useCallback((n: string) => {
    if (attente.current) { clearTimeout(attente.current.timer); attente.current = null; }
    enVol.current += 1;
    suite.current = suite.current.then(async () => {
      const t = qc.getQueryData<TableauDTO>(["studio", "tableau", n]);
      if (!t) return;
      const r = await studioClient.ecrireTableau(n === "-" ? "" : n, t);
      if (!r.success) throw new Error(r.raison === "perime" ? "Le film a changé sur un autre appareil : il vient d'être relu." : r.error);
      // La révision avance sans toucher à ce qui a été retouché pendant l'envoi.
      qc.setQueryData<TableauDTO>(["studio", "tableau", n], (x) => (x ? { ...x, revision: r.revision! } : x));
    }).then(() => { enVol.current -= 1; }, (e: Error) => {
      enVol.current -= 1;
      setAvis(`Non enregistré. ${e.message}`);
      void qc.invalidateQueries({ queryKey: ["studio", "tableau", n] });
    });
  }, [qc]);

  // Quitter l'écran ou changer de projet envoie ce qui attendait.
  useEffect(() => () => { if (attente.current) envoyer(attente.current.projet); }, [nom, envoyer]);

  const poser = useCallback((t: TableauDTO) => {
    qc.setQueryData(["studio", "tableau", nom], t);
    // TanStack prévient l'écran au tour suivant : sans ce rendu immédiat, deux frappes rapprochées partaient du même texte
    // (la première se perdait) et le curseur sautait en fin de champ.
    rafraichir((n) => n + 1);
    if (attente.current) clearTimeout(attente.current.timer);
    attente.current = { projet: nom, timer: setTimeout(() => envoyer(nom), DELAI_MS) };
  }, [qc, nom, envoyer]);

  /** Retoucher. `muet` : une frappe ou un rattachement, qu'« Annuler » n'a pas à défaire un par un. */
  const changer = useCallback((f: (t: TableauDTO) => TableauDTO, muet = false) => {
    const avant = qc.getQueryData<TableauDTO>(["studio", "tableau", nom]);
    if (!avant) return;   // rien lu : écrire effacerait ce qui existe
    const apres = f(avant);
    if (apres === avant) return;
    setAvis("");
    if (!muet) setPasse((p) => ({ projet: nom, piles: [...(p.projet === nom ? p.piles : []), avant].slice(-30) }));
    poser(apres);
  }, [qc, nom, poser]);

  const piles = useMemo(() => (passe.projet === nom ? passe.piles : []), [passe, nom]);
  const annuler = useCallback(() => {
    const avant = piles[piles.length - 1];
    const courant = qc.getQueryData<TableauDTO>(["studio", "tableau", nom]);
    if (!avant || !courant) return;
    setPasse({ projet: nom, piles: piles.slice(0, -1) });
    // Les rendus arrivés depuis restent : on défait une retouche, pas un rendu.
    const ids = new Map([...courant.blocs, ...courant.bibliotheque].map((b) => [b.id, b]));
    const fusion = <T extends { id: string; rendus: string[]; fichiers: string[] }>(b: T): T => {
      const c = ids.get(b.id);
      return c ? { ...b, rendus: [...new Set([...b.rendus, ...c.rendus])], fichiers: [...new Set([...b.fichiers, ...c.fichiers])] } : b;
    };
    poser({ ...avant, revision: courant.revision, versions: courant.versions, blocs: avant.blocs.map(fusion), bibliotheque: avant.bibliotheque.map(fusion) });
  }, [piles, qc, nom, poser]);

  const tableau = qc.getQueryData<TableauDTO>(["studio", "tableau", nom]) ?? q.data;
  return {
    tableau: tableau ?? TABLEAU_VIDE, pret: q.data !== undefined, erreur: (q.error as Error | null)?.message ?? "",
    avis, changer, annuler, annulable: piles.length > 0,
  };
}
export type Changer = ReturnType<typeof useTableau>["changer"];
