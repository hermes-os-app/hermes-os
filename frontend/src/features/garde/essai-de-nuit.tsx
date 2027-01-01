"use client";

/** Chaque nuit, Hermes OS s'utilise lui-même (2026-12-26) : ce qui a marché pour de vrai, et ce qui a cassé. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { essaiDeNuitClient, type EssaiDeNuitDTO } from "@/services/api/essais-lents";
import { Erreur, Replie, quand } from "./garde-ui";

const CLE = ["garde", "essai-de-nuit"];
const ETATS = { ok: "réussi", echec: "en échec", passe: "pas joué" } as const;

export function resumeNuit(d: EssaiDeNuitDTO | undefined): string {
  if (!d) return "lecture…";
  if (d.en_cours) return "en cours";
  if (!d.essais.length) return "premier passage cette nuit";
  const rates = d.essais.filter((e) => e.etat === "echec").length;
  return rates ? `${rates} en échec` : `${d.essais.filter((e) => e.etat === "ok").length} sur ${d.essais.length} réussis`;
}

export function EssaiDeNuit() {
  const cache = useQueryClient();
  const q = useQuery({ queryKey: CLE, queryFn: essaiDeNuitClient.lire, retry: false, refetchInterval: (r) => (r.state.data?.en_cours ? 15_000 : false) });
  const jouer = useMutation({ mutationFn: essaiDeNuitClient.jouer, onSuccess: (r) => cache.setQueryData(CLE, r) });
  const d = q.data;
  return (
    <Replie titre="Essai de la nuit" resume={q.isError ? "illisible" : resumeNuit(d)}>
      {q.isError ? <Erreur quoi="Essai illisible" erreur={q.error} /> : d ? (
        <div className="grid gap-3 pb-3">
          {!!d.essais.length && (
            <ul className="grid gap-2 text-corps">
              {d.essais.map((e) => (
                <li key={e.nom}>
                  {e.nom} : <span className={e.etat === "echec" ? "text-[var(--alarm)]" : "text-hermes-muted"}>{ETATS[e.etat]}</span>
                  <br /><span className="text-hermes-muted">{e.dit}</span>
                </li>
              ))}
            </ul>
          )}
          {d.le && <p className="text-petit text-hermes-muted">Dernier passage : {quand(d.le)}</p>}
          <p className="text-corps text-hermes-muted">
            Vers 1 h, si la carte graphique est libre, Hermes OS pose une vraie question, fait un petit travail d’Atelier et rend une image, puis vérifie le résultat sur le disque.
          </p>
          <div><Bouton disabled={jouer.isPending || d.en_cours} onClick={() => jouer.mutate()}>{d.en_cours ? "Essai en cours" : "Le jouer maintenant"}</Bouton></div>
          {jouer.isError && <Erreur quoi="Essai refusé" erreur={jouer.error} />}
        </div>
      ) : null}
    </Replie>
  );
}
