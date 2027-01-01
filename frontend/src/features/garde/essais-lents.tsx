"use client";

/** Les tests lents de la semaine (audit F10) : ce qu'ils ont donné, et ceux qui n'ont pas pu être joués. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { essaisLentsClient, type EssaisLentsDTO } from "@/services/api/essais-lents";
import { Erreur, KV, Replie, quand } from "./garde-ui";

const CLE = ["garde", "essais-lents"];

export function resumeEssais(d: EssaisLentsDTO | undefined): string {
  if (!d) return "lecture…";
  const r = d.resultat;
  if (!r) return d.programme ? "premier passage dimanche" : "jamais joués";
  if (r.interrompu) return "passage interrompu";
  return r.echecs.length ? `${r.echecs.length} en échec` : pluriel(r.reussis, "réussi");
}

export function EssaisLents() {
  const q = useQuery({ queryKey: CLE, queryFn: essaisLentsClient.lire, retry: false });
  return (
    <Replie titre="Essais de la semaine" resume={q.isError ? "illisibles" : resumeEssais(q.data)}>
      {q.isError ? <Erreur quoi="Essais illisibles" erreur={q.error} /> : q.data ? <Detail d={q.data} /> : null}
    </Replie>
  );
}

function Detail({ d }: { d: EssaisLentsDTO }) {
  const cache = useQueryClient();
  const programmer = useMutation({ mutationFn: essaisLentsClient.programmer, onSuccess: (r) => cache.setQueryData(CLE, r) });
  const r = d.resultat;
  return (
    <div className="grid gap-3 pb-3">
      {r?.interrompu && <p role="alert" className="text-corps text-[var(--alarm)]">Le passage n’a pas fini : {r.interrompu}.</p>}
      {r && (
        <div>
          <KV k="Dernier passage" v={`${quand(r.le)}, ${pluriel(Math.max(1, Math.round(r.duree_s / 60)), "minute")}`} />
          <KV k="Réussis" v={r.reussis} />
          <KV k="En échec" v={r.echecs.length} />
          <KV k="Non joués" v={r.sautes.length} />
        </div>
      )}
      {r?.carte && <p className="text-corps text-hermes-muted">Les essais avec un vrai modèle n’ont pas été joués : {r.carte}.</p>}
      {!!r?.echecs.length && (
        <ul className="grid gap-2 text-corps">
          {r.echecs.map((e) => <li key={e.nom}><span className="b-mono text-petit">{e.nom}</span><br /><span className="text-hermes-muted">{e.raison}</span></li>)}
        </ul>
      )}
      <p className="text-corps text-hermes-muted">
        Chaque dimanche à 3 h 15, Hermes OS joue ses tests les plus longs. Il ne charge un modèle que si la carte graphique est libre, et finit avant le briefing.
      </p>
      <div><Bouton disabled={programmer.isPending} onClick={() => programmer.mutate(!d.programme)}>{d.programme ? "Ne plus les jouer" : "Les jouer chaque dimanche"}</Bouton></div>
      {programmer.isError && <Erreur quoi="Réglage refusé" erreur={programmer.error} />}
      {programmer.data && programmer.variables && !programmer.data.programme && (
        <p role="alert" className="text-corps text-[var(--alarm)]">Le minuteur n’est pas installé, rien ne partira dimanche. Relance l’installation de Hermes OS.</p>
      )}
    </div>
  );
}
