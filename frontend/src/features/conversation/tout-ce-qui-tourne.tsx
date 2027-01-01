"use client";

import { useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import "@/app/garde.css";
import { Tiroir } from "@/features/garde/garde-ui";
import { useApproveAction, useRejectAction, useStudioNight } from "@/hooks/use-api";
import { useAnnulerTravail, usePauserTravail, useTravauxFactory } from "@/hooks/use-factory";
import { useCockpitStore } from "@/hooks/use-store";
import { assistantClient, raisonDuRefus, type TourEnCours } from "@/services/api/assistant";
import { conversationClient, studioClient } from "@/services/client";
import type { EtatFactory } from "@/services/api/factory";
import { QuestionAChoix } from "./question-a-choix";
import { direTravail } from "./suites";

/** Un travail de l'Atelier posé, fini ou à l'arrêt n'est pas « en train de tourner ». */
const AU_TRAVAIL = new Set<EtatFactory>(["RECEIVED", "TRIAGED", "SPECIFIED", "PLANNED", "BUILDING", "VERIFYING", "REVIEWING", "NEEDS_REPAIR", "AUDITING"]);
const depuis = (iso: string) => {
  const min = Math.floor((Date.now() - Date.parse(iso)) / 60_000);
  return min < 1 ? "depuis moins d'une minute" : `depuis ${min} min`;
};

/** Tout ce qui tourne, où que ce soit, avec la réponse et l'arrêt sur place (2026-12-27). Il fallait ouvrir trois lieux pour savoir
 *  ce qui tenait la carte, et retrouver la bonne conversation pour répondre à une question. */
export function ToutCeQuiTourne({ onFermer, onConversation }: { onFermer: () => void; onConversation: (id: string) => void }) {
  const cache = useQueryClient();
  const [erreur, setErreur] = useState("");
  const { data, error } = useQuery({ queryKey: ["assistant", "en-cours"], queryFn: assistantClient.enCours, refetchInterval: 3000, retry: false });
  const atelier = useTravauxFactory(false);
  const nuit = useStudioNight();
  const annuler = useAnnulerTravail(), pauser = usePauserTravail();
  const accorder = useApproveAction(), refuser = useRejectAction();
  const aller = useCockpitStore((s) => s.setActiveView);
  const faire = (p: Promise<unknown>) => {
    setErreur("");
    p.catch((e) => setErreur(raisonDuRefus(e))).finally(() => void cache.invalidateQueries({ queryKey: ["assistant"] }));
  };
  const travauxAtelier = (atelier.data ?? []).filter((t) => AU_TRAVAIL.has(t.statut) && !t.archive);
  const rien = data && !data.tours.length && !data.travaux.length && !travauxAtelier.length && !nuit.data?.en_cours;

  return (
    <Tiroir titre="Tout ce qui tourne" onFermer={onFermer} testid="tout-ce-qui-tourne">
      {error && <p role="alert" className="text-corps text-hermes-red">Liste illisible : {raisonDuRefus(error)}</p>}
      {erreur && <p role="alert" className="text-corps text-hermes-red">{erreur}</p>}
      {rien && <p className="text-corps text-hermes-muted">Rien ne tourne en ce moment.</p>}
      <ul>
        {data?.tours.map((t) => (
          <Ligne key={t.tour_id} lieu="Chat" titre={t.titre} etat={`${t.question ? "attend ta réponse" : t.accord ? "attend ton accord" : "répond"}, ${depuis(t.debut)}${t.modele ? ` · ${t.modele}` : ""}`}
            gestes={<>
              <Geste onClick={() => { onConversation(t.session_id); onFermer(); }}>Ouvrir</Geste>
              <Geste nom={`Arrêter : ${t.titre}`} onClick={() => faire(conversationClient.annulerTour(t.session_id, t.tour_id))}>Arrêter</Geste>
            </>}>
            {t.question && <QuestionAChoix question={t.question.question} choix={t.question.choix} recommande={t.question.recommande} multiple={t.question.multiple}
              onRepondre={(r) => faire(conversationClient.repondre(t.session_id, t.question!.id, r))} onPasser={() => faire(conversationClient.repondre(t.session_id, t.question!.id, null))} />}
            {t.accord && <Accord accord={t.accord} onDecider={(oui) => faire((oui ? accorder : refuser).mutateAsync({ id: t.accord!.approval_id }))} />}
          </Ligne>
        ))}
        {data?.travaux.map((t) => (
          <Ligne key={t.id} lieu="À côté" titre={t.texte || t.cible || "Travail du chat"} etat={direTravail(t, !!data.tours.length)}
            gestes={<>
              {(t.fille || t.session_id) && <Geste onClick={() => { onConversation(t.fille || t.session_id); onFermer(); }}>Ouvrir</Geste>}
              <Geste nom={`Arrêter : ${t.texte || t.cible}`} onClick={() => faire(assistantClient.arreter(t.id))}>Arrêter</Geste>
            </>} />
        ))}
        {travauxAtelier.map((t) => (
          <Ligne key={t.id} lieu="Atelier" titre={t.titre} etat="en construction"
            gestes={<>
              <Geste onClick={() => { aller("factory", t.id); onFermer(); }}>Ouvrir</Geste>
              <Geste nom={`Mettre en pause : ${t.titre}`} onClick={() => faire(pauser.mutateAsync(t.id))}>Pause</Geste>
              <Geste perte nom={`Arrêter : ${t.titre}`} onClick={() => faire(annuler.mutateAsync(t.id))}>Arrêter</Geste>
            </>} />
        ))}
        {nuit.data?.en_cours && (
          <Ligne lieu="Studio" titre="La file de rendus" etat="un plan se calcule"
            gestes={<>
              <Geste onClick={() => { aller("studio"); onFermer(); }}>Ouvrir</Geste>
              <Geste perte nom="Arrêter la file du Studio" onClick={() => faire(studioClient.arreterNuit())}>Arrêter</Geste>
            </>} />
        )}
      </ul>
    </Tiroir>
  );
}

function Accord({ accord, onDecider }: { accord: NonNullable<TourEnCours["accord"]>; onDecider: (oui: boolean) => void }) {
  return (
    <div className="my-2 rounded-lg border border-hermes-gold/50 px-3 py-2.5">
      <p className="break-words text-corps text-hermes-text-bright">{accord.action}</p>
      {accord.raison && <p className="text-petit text-hermes-muted">{accord.raison}</p>}
      <div className="mt-2 flex gap-2">
        <button type="button" className="b-bouton p s" onClick={() => onDecider(true)}>Accorder</button>
        <button type="button" className="b-bouton f s" onClick={() => onDecider(false)}>Refuser</button>
      </div>
    </div>
  );
}

function Ligne({ lieu, titre, etat, gestes, children }: { lieu: string; titre: string; etat: string; gestes: ReactNode; children?: ReactNode }) {
  return (
    <li className="border-t border-[var(--line)] py-3 first:border-t-0">
      <p className="text-petit text-hermes-muted">{lieu}</p>
      <p className="line-clamp-2 break-words text-corps text-hermes-text-bright">{titre}</p>
      <p className="text-petit text-hermes-muted">{etat}</p>
      {children}
      <div className="flex flex-wrap gap-x-4">{gestes}</div>
    </li>
  );
}

/** `perte` : ce que l'arrêt jette ne se rattrape pas (un rendu, une construction) ; il se confirme au même endroit. */
function Geste({ nom, onClick, perte, children }: { nom?: string; onClick: () => void; perte?: boolean; children: ReactNode }) {
  const [sur, setSur] = useState(false);
  if (perte && !sur) return <Geste nom={nom} onClick={() => setSur(true)}>{children}</Geste>;
  if (perte) return <><Geste nom={`Confirmer. ${nom}`} onClick={() => { setSur(false); onClick(); }}>Oui, arrêter</Geste><Geste onClick={() => setSur(false)}>Non</Geste></>;
  return <button type="button" aria-label={nom} onClick={onClick} className="min-h-10 text-corps text-hermes-text underline underline-offset-4 hover:text-hermes-text-bright">{children}</button>;
}
