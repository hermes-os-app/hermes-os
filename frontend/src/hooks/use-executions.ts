"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  executionsClient,
  type ActionExecution,
  type NouvelleExecutionDTO,
} from "@/services/client";
import { openEventStream, type ConnectionState } from "@/lib/events";
import {
  dernierSeqContinu,
  etatReseau,
  fusionner,
  phaseVivante,
  trous,
  type EtatReseau,
} from "@/lib/flux-execution";
import type { EntreeJournal, ProjectionExecution } from "@/types/execution";

/** Préfixe de toutes les clés de cache de la vue d'exécution.
 *
 *  Pas `"executions"` : `use-api.ts` l'emploie déjà pour l'ancienne route
 *  `/execution`, montée en même temps. Les deux requêtes partageaient une
 *  entrée de cache, et l'historique affichait le `[]` de l'autre route —
 *  « Aucune exécution » au-dessus de six missions (smoke test du 2026-10-07). */
export const CLE_VUE_EXECUTIONS = "vue-executions";

export function useListeExecutions() {
  return useQuery({
    queryKey: [CLE_VUE_EXECUTIONS],
    queryFn: () => executionsClient.list(),
    refetchInterval: 10_000,
  });
}

/** La projection. Interrogée lentement en secours seulement : en direct,
 *  c'est chaque nouvelle entrée du journal qui la fait relire. */
export function useProjectionExecution(id: string | null | undefined, enDirect = false) {
  return useQuery({
    queryKey: [CLE_VUE_EXECUTIONS, id],
    queryFn: () => executionsClient.get(id as string),
    enabled: !!id,
    refetchInterval: (q) => {
      const p = q.state.data as ProjectionExecution | undefined;
      if (!p || !phaseVivante(p.phase, p.vivant)) return false;
      return enDirect ? 30_000 : 4_000;
    },
  });
}

export function useJournalExecution(id: string | null | undefined) {
  return useQuery({
    queryKey: [CLE_VUE_EXECUTIONS, id, "journal"],
    queryFn: () => executionsClient.journal(id as string, 0),
    enabled: !!id,
  });
}

export function usePolitiqueExecution() {
  return useQuery({ queryKey: [CLE_VUE_EXECUTIONS, "politique"], queryFn: executionsClient.politique, staleTime: 30_000 });
}

export function useDiffExecution(id: string | null | undefined, chemin: string | null) {
  return useQuery({
    queryKey: [CLE_VUE_EXECUTIONS, id, "diff", chemin],
    queryFn: () => executionsClient.diff(id as string, chemin as string),
    enabled: !!id && !!chemin,
  });
}

function poser(qc: ReturnType<typeof useQueryClient>, p: ProjectionExecution) {
  qc.setQueryData([CLE_VUE_EXECUTIONS, p.id], p);
  qc.invalidateQueries({ queryKey: [CLE_VUE_EXECUTIONS], exact: true });
}

export function useCreerExecution() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (d: NouvelleExecutionDTO) => executionsClient.create(d),
    onSuccess: (p) => poser(qc, p),
  });
}

export function useActionExecution(id: string | null | undefined) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (action: ActionExecution) => executionsClient.action(id as string, action),
    onSuccess: (p) => poser(qc, p),
  });
}

export function useSupprimerExecution() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => executionsClient.supprimer(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: [CLE_VUE_EXECUTIONS], exact: true }),
  });
}

export function usePublication(id: string | null | undefined) {
  const qc = useQueryClient();
  const cle = [CLE_VUE_EXECUTIONS, id, "publication"];
  const etat = useQuery({
    queryKey: cle,
    queryFn: () => executionsClient.publication(id as string),
    enabled: !!id,
  });
  const publier = useMutation({
    mutationFn: () => executionsClient.publier(id as string),
    onSuccess: (e) => qc.setQueryData(cle, e),
  });
  const depublier = useMutation({
    mutationFn: () => executionsClient.depublier(id as string),
    onSuccess: (e) => qc.setQueryData(cle, e),
  });
  return { etat, publier, depublier };
}

export function usePurgerExecutions() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (mode?: "mission" | "objectif") => executionsClient.purger(mode),
    onSuccess: () => qc.invalidateQueries({ queryKey: [CLE_VUE_EXECUTIONS], exact: true }),
  });
}

export function useDecisionApprobation(id: string | null | undefined) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ approbationId, approuve }: { approbationId: string; approuve: boolean }) =>
      executionsClient.decider(id as string, approbationId, approuve),
    onSuccess: (p) => poser(qc, p),
  });
}

/**
 * Le fil vivant d'une exécution : relecture du journal + direct WS, fusionnés
 * par `seq`, trous comblés par relecture, état réseau honnête.
 */
export function useFluxExecution(id: string | null | undefined, projection?: ProjectionExecution) {
  const qc = useQueryClient();
  const [entrees, setEntrees] = useState<EntreeJournal[]>([]);
  const [socket, setSocket] = useState<ConnectionState>("connecting");
  const dejaOuverte = useRef(false);
  const enRelecture = useRef(false);
  const idRef = useRef(id);
  idRef.current = id;
  const entreesRef = useRef<EntreeJournal[]>([]);
  entreesRef.current = entrees;

  const vivante = phaseVivante(projection?.phase, projection?.vivant);

  const relire = useCallback(async (apres: number) => {
    const cible = idRef.current;
    if (!cible || enRelecture.current) return;
    enRelecture.current = true;
    try {
      const r = await executionsClient.journal(cible, apres);
      if (idRef.current === cible) setEntrees((prev) => fusionner(prev, r.entrees));
    } catch {
      // L'état réseau le dira ; rien à inventer ici.
    } finally {
      enRelecture.current = false;
    }
  }, []);

  // Changement d'exécution : on repart de zéro, par relecture complète.
  useEffect(() => {
    setEntrees([]);
    if (id) void relire(0);
  }, [id, relire]);

  // Rafraîchir la projection après une rafale d'entrées.
  const minuteur = useRef<ReturnType<typeof setTimeout> | null>(null);
  const rafraichir = useCallback(() => {
    if (minuteur.current) clearTimeout(minuteur.current);
    minuteur.current = setTimeout(() => {
      const cible = idRef.current;
      if (cible) {
        qc.invalidateQueries({ queryKey: [CLE_VUE_EXECUTIONS, cible], exact: true });
        qc.invalidateQueries({ queryKey: [CLE_VUE_EXECUTIONS], exact: true });
      }
    }, 400);
  }, [qc]);

  useEffect(() => {
    if (!id || !vivante) {
      setSocket("closed");
      return;
    }
    dejaOuverte.current = false;
    const fermer = openEventStream(["execution.journal"], {
      onState: (s) => {
        setSocket(s);
        if (s === "open") {
          // À chaque (re)connexion : ce qui a pu passer pendant la coupure.
          if (dejaOuverte.current) {
            void relire(dernierSeqContinu(entreesRef.current));
          }
          dejaOuverte.current = true;
        }
      },
      onEvent: (ev) => {
        if (ev.type !== "execution.journal") return;
        const e = ev.payload as unknown as EntreeJournal;
        if (!e || e.execution !== idRef.current) return;
        setEntrees((prev) => fusionner(prev, [e]));
        rafraichir();
      },
    });
    return fermer;
  }, [id, vivante, relire, rafraichir]);

  const manquants = useMemo(() => trous(entrees), [entrees]);
  useEffect(() => {
    if (manquants.length > 0) void relire(dernierSeqContinu(entrees));
  }, [manquants.length, entrees, relire]);

  // La projection annonce plus d'entrées que le fil n'en a : relire.
  const dernierConnu = projection?.journal?.dernier_seq ?? 0;
  const dernierRecu = entrees.length ? entrees[entrees.length - 1].seq : 0;
  useEffect(() => {
    if (dernierConnu > dernierRecu) void relire(dernierSeqContinu(entreesRef.current));
  }, [dernierConnu, dernierRecu, relire]);

  const etat: EtatReseau = etatReseau({
    socket,
    dejaOuverte: dejaOuverte.current,
    phase: projection?.phase,
    vivant: projection?.vivant,
    manquants: manquants.length,
  });

  return { entrees, etat, manquants: manquants.length, connecte: socket === "open" };
}
