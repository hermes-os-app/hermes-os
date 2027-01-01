"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCockpitStore } from "@/hooks/use-store";
import { envoisCoupesClient } from "@/services/api/envois";
import { conversationClient, executionsClient } from "@/services/client";
import type { ExecutionSituation } from "@/types/cockpit";
import { sujetDe } from "@/lib/noms";
import { ilYA } from "@/lib/temps";
import s from "@/components/braise/scene.module.css";

const JOURS = 14;
const sujet = (t: string) => sujetDe(t) || "Conversation sans titre";

/** Reprendre (E6, 2026-12-23) : L'opérateur travaille le soir, sur plusieurs sujets, et retrouvait le fil dans des notes
 *  écrites à la main. Ici, ses dernières conversations et ce qu'un redémarrage a coupé, sous le film en cours. */
export function Reprendre({ interrompues }: { interrompues: ExecutionSituation[] }) {
  const ouvrir = useCockpitStore((x) => x.setActiveView);
  const qc = useQueryClient();
  const conv = useQuery({ queryKey: ["reprendre", "conversations"], queryFn: () => conversationClient.sessions({ limit: 12 }), staleTime: 60_000, retry: false });
  const relancer = useMutation({ mutationFn: (id: string) => executionsClient.action(id, "reprendre"), onSettled: () => qc.invalidateQueries({ queryKey: ["cockpit"] }) });
  const coupes = useQuery({ queryKey: ["reprendre", "envois"], queryFn: envoisCoupesClient.lister, staleTime: 60_000, retry: false });
  const trancher = useMutation({
    mutationFn: ({ id, geste }: { id: string; geste: "renvoyer" | "oublier" }) => envoisCoupesClient[geste](id),
    onSettled: () => qc.invalidateQueries({ queryKey: ["reprendre", "envois"] }),
  });
  const envois = coupes.data?.envois ?? [];
  const depuis = Date.now() - JOURS * 86_400_000;
  // Trois essais du même sujet n'en font qu'un : le plus récent, les autres sont dans le Dialogue.
  const vus = new Set<string>();
  const recentes = (conv.data?.sessions ?? []).filter((c) => c.message_count > 1 && Date.parse(c.updated_at) > depuis)
    .filter((c) => { const t = sujet(c.title); return !vus.has(t) && vus.add(t); }).slice(0, 3);
  if (!recentes.length && !interrompues.length && !envois.length) return null;
  return (
    <>
      <ul>
        {envois.slice(0, 3).map((e) => (
          <li key={e.id} className={s.li}>
            <div className="min-w-0"><p title={e.titre}>{e.titre}</p><small>Coupé pendant l’envoi sur Telegram, {ilYA(new Date(e.le * 1000).toISOString())} : regarde s’il est arrivé</small></div>
            <span className="flex shrink-0 gap-3">
              <button className={s.lien} disabled={trancher.isPending} aria-label={`Renvoyer : ${e.titre}`} onClick={() => trancher.mutate({ id: e.id, geste: "renvoyer" })}>Renvoyer</button>
              <button className={s.lien} disabled={trancher.isPending} aria-label={`Il est arrivé : ${e.titre}`} onClick={() => trancher.mutate({ id: e.id, geste: "oublier" })}>Il est arrivé</button>
            </span>
          </li>
        ))}
        {interrompues.slice(0, 2).map((x) => (
          <li key={x.id} className={s.li}>
            <div className="min-w-0"><p>{sujet(x.titre)}</p><small>Travail coupé avant la fin</small></div>
            <button className={s.lien} disabled={relancer.isPending} onClick={() => relancer.mutate(x.id)}>Relancer</button>
          </li>
        ))}
        {recentes.map((c) => (
          <li key={c.session_id} className={s.li}>
            <div className="min-w-0"><p title={c.title} translate="no">{sujet(c.title)}</p><small>{c.generating ? "Hermes répond en ce moment" : `Conversation, ${ilYA(c.updated_at)}`}</small></div>
            <button className={s.lien} aria-label={`Continuer : ${sujet(c.title)}`} onClick={() => ouvrir("conversation", c.session_id)}>Continuer</button>
          </li>
        ))}
      </ul>
      {trancher.isError ? <p role="alert" className={`${s.note} ${s.mal} mt-2`}>Message non envoyé : {(trancher.error as Error).message}</p> : null}
      {relancer.isError ? <p role="alert" className={`${s.note} ${s.mal} mt-2`}>Relance refusée : {(relancer.error as Error).message}</p> : null}
    </>
  );
}
