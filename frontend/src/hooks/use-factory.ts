"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { factoryClient, type JalonSaisi, type NouveauTravailFactory, type PlanValideFactory, type SuiteFactory } from "@/services/client";
import { openEventStream, type ConnectionState, type EventType } from "@/lib/events";

/** Clé de cache de la Factory. Le flux `factory.*` ne transporte pas l'état :
 *  il dit seulement « relis », et la vérité revient du backend. */
export const CLE_FACTORY = "factory";

const SUJETS: EventType[] = [
  "factory.travail.cree",
  "factory.travail.transition",
  "factory.travail.decision",
  "factory.travail.supprime",
  "factory.travail.fusion",
  "factory.travail.refuse",
  "factory.travail.rapport_etape",
  "factory.travail.strategie",
  "factory.travail.file",
  "factory.role.demarre",
  "factory.role.termine",
  "factory.role.ecart_modele",
  "factory.role.panne",
  "factory.role.bascule_fenetre",
  "factory.role.verdict_douteux",
  "factory.tache.terminee",
  "factory.tache.a_reparer",
  "factory.travail.gabarit",
  "factory.travail.revues_sans_verdict",
  "factory.role.repli_modele",
  "factory.acceptation.posee",
  "factory.acceptation.jouee",
  "factory.acceptation.retablie",
  "factory.acceptation.arbitree",
  "factory.lot.relu",
  "factory.construction.reprise",
];

/** Le flux temps réel. Déconnecté, l'interrogation lente reprend et la vue
 *  dit que ses données peuvent être périmées — jamais un faux « live ». */
export function useFluxFactory(): ConnectionState {
  const qc = useQueryClient();
  const [etat, setEtat] = useState<ConnectionState>("connecting");
  useEffect(() => {
    if (typeof window === "undefined" || typeof WebSocket === "undefined") return;
    return openEventStream(SUJETS, {
      onState: (s) => {
        setEtat(s);
        if (s === "open") void qc.invalidateQueries({ queryKey: [CLE_FACTORY] });
      },
      onEvent: (e) => {
        const tid = (e.payload as { travail_id?: string }).travail_id;
        void qc.invalidateQueries({ queryKey: [CLE_FACTORY, "travaux"], exact: true });
        void qc.invalidateQueries({ queryKey: [CLE_FACTORY, "etat"] });
        if (tid) void qc.invalidateQueries({ queryKey: [CLE_FACTORY, "travail", tid] });
      },
    });
  }, [qc]);
  return etat;
}

export function useTravauxFactory(enDirect: boolean) {
  return useQuery({
    queryKey: [CLE_FACTORY, "travaux"],
    queryFn: factoryClient.lister,
    refetchInterval: enDirect ? 30_000 : 5_000,
  });
}

export function useEtatFactory(enDirect: boolean) {
  return useQuery({
    queryKey: [CLE_FACTORY, "etat"],
    queryFn: factoryClient.etat,
    refetchInterval: enDirect ? 30_000 : 5_000,
  });
}

export function useTravailFactory(id: string | null, enDirect: boolean) {
  return useQuery({
    queryKey: [CLE_FACTORY, "travail", id],
    queryFn: () => factoryClient.detail(id as string),
    enabled: !!id,
    refetchInterval: enDirect ? 30_000 : 4_000,
  });
}

/** Le rapport relu de la base : remarques des revues et coût mesuré. Rafraîchi moins vite que le détail. */
export function useRapportFactory(id: string | null, enDirect: boolean) {
  return useQuery({
    queryKey: [CLE_FACTORY, "rapport", id],
    queryFn: () => factoryClient.rapport(id as string),
    enabled: !!id,
    refetchInterval: enDirect ? 60_000 : 15_000,
  });
}

export function useEstimationFactory(projetId: string) {
  return useQuery({
    queryKey: [CLE_FACTORY, "estimation", projetId],
    queryFn: () => factoryClient.estimation(projetId),
    staleTime: 60_000,
  });
}

export function useRolesFactory() {
  return useQuery({ queryKey: [CLE_FACTORY, "roles"], queryFn: factoryClient.roles, staleTime: 300_000 });
}

function useActionFactory<A>(fn: (a: A) => Promise<unknown>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY] }),
  });
}

export const useCreerTravail = () => useActionFactory((d: NouveauTravailFactory) => factoryClient.creer(d));
export const useDemarrerTravail = () => useActionFactory((id: string) => factoryClient.demarrer(id));
export const useSupprimerTravail = () => useActionFactory((id: string) => factoryClient.supprimer(id));
export const useNettoyerTravaux = () => useActionFactory((statuts: string[]) => factoryClient.nettoyer(statuts));
export function usePiegesProposes() {
  return useQuery({ queryKey: [CLE_FACTORY, "pieges"], queryFn: factoryClient.piegesProposes, refetchInterval: 30_000 });
}
export const useActiverPiege = () =>
  useActionFactory(({ id, conseil }: { id: string; conseil: string }) => factoryClient.activerPiege(id, conseil));
export const useRejeterPiege = () => useActionFactory((id: string) => factoryClient.rejeterPiege(id));
export const useAnnulerTravail = () => useActionFactory((id: string) => factoryClient.annuler(id));
export const useDebloquerTravail = () =>
  useActionFactory(({ id, note }: { id: string; note: string }) => factoryClient.debloquer(id, note));
export const useRelireApprobation = () => useActionFactory((id: string) => factoryClient.relireApprobation(id));
export const usePauserTravail = () => useActionFactory((id: string) => factoryClient.pauser(id));
export const useReprendreTravail = () => useActionFactory((id: string) => factoryClient.reprendre(id));

// ── Ce que l'opérateur décide d'un travail : son plan, ses consignes, sa suite ──

export const useValiderPlan = () => useActionFactory(({ id, ...d }: PlanValideFactory & { id: string }) => factoryClient.validerPlan(id, d));
export function useDireAuTravail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, texte }: { id: string; texte: string }) => factoryClient.dire(id, texte),
    onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY] }),
  });
}
export function useSuiteTravail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...d }: SuiteFactory & { id: string }) => factoryClient.suite(id, d),
    onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY] }),
  });
}
export const useDeuxVersions = () =>
  useActionFactory((d: NouveauTravailFactory & { premiere: string; seconde: string }) => factoryClient.deuxVersions(d));

export function useProgrammations() {
  return useQuery({ queryKey: [CLE_FACTORY, "programmations"], queryFn: factoryClient.programmations, refetchInterval: 60_000 });
}
export const useProgrammer = () => useActionFactory(factoryClient.programmer);
export const useBasculerProgrammation = () =>
  useActionFactory(({ id, actif }: { id: string; actif: boolean }) => factoryClient.basculerProgrammation(id, actif));
export const useSupprimerProgrammation = () => useActionFactory((id: string) => factoryClient.supprimerProgrammation(id));
export function useFicheProjet(projetId: string) {
  return useQuery({ queryKey: [CLE_FACTORY, "fiche", projetId], queryFn: () => factoryClient.ficheProjet(projetId), enabled: !!projetId });
}
export const useEcrireFiche = () =>
  useActionFactory(({ projetId, texte }: { projetId: string; texte: string }) => factoryClient.ecrireFiche(projetId, texte));
export function useTickets(projetId: string, voulu: boolean) {
  return useQuery({ queryKey: [CLE_FACTORY, "tickets", projetId], queryFn: () => factoryClient.tickets(projetId), enabled: voulu && !!projetId, staleTime: 60_000 });
}

// ── Programmes : un gros projet en jalons, chacun un travail Factory complet ──

export function useProgrammesFactory(enDirect: boolean) {
  return useQuery({
    queryKey: [CLE_FACTORY, "programmes"],
    queryFn: factoryClient.programmes,
    refetchInterval: enDirect ? 30_000 : 5_000,
  });
}

export const useCreerProgramme = () =>
  useActionFactory((d: { titre: string; demande: string; projet_id: string; jalons: JalonSaisi[] }) =>
    factoryClient.creerProgramme(d));
export const useProposerJalons = () => useActionFactory((id: string) => factoryClient.proposerJalons(id));
export const useValiderProgramme = () => useActionFactory((id: string) => factoryClient.validerProgramme(id));
export const useReprendreProgramme = () => useActionFactory((id: string) => factoryClient.reprendreProgramme(id));
export const useAnnulerProgramme = () => useActionFactory((id: string) => factoryClient.annulerProgramme(id));
