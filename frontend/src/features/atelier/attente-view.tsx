"use client";

import { useState } from "react";
import { Bouton, Pt } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import type { TravailFactory } from "@/services/client";
import { erreurArchivage, useArchiverTravaux } from "./archives";
import { attendLePlan, estArchive, raisonDeBlocage, rangerAttente } from "./blocage";
import { Repli } from "./pieces";

const quand = (s: number) => new Date(s * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" });

/** « T'attend » : d'abord ce qui demande vraiment une décision, avec sa raison en une phrase ; les essais de banc bloqués en
 *  une seule carte, rangeables d'un geste réversible. Le 2026-12-23, 18 essais y passaient pour 18 décisions. */
export function AttenteView({ travaux, onVoir }: { travaux: TravailFactory[]; onVoir: (id: string) => void }) {
  const { aDecider, essais, groupes } = rangerAttente(travaux);
  const archives = travaux.filter(estArchive);
  return (
    <div className="space-y-6">
      {aDecider.length ? (
        <ul className="space-y-3">
          {aDecider.map((t) => {
            const bloque = t.statut === "BLOCKED";
            return (
              <li key={t.id} className="space-y-2 rounded-lg border border-hermes-border p-4">
                <h3 className="flex items-center gap-2 text-lu font-medium text-hermes-text-bright"><Pt etat={bloque ? "a" : "v"} />{t.titre}</h3>
                <p className="text-corps text-hermes-text">
                  {bloque || attendLePlan(t) ? raisonDeBlocage(t) : `Prêt à livrer, il attend ton accord${t.decision?.raison ? ` : ${t.decision.raison}` : ""}.`}
                </p>
                <Bouton petit variante="p" onClick={() => onVoir(t.id)}>{attendLePlan(t) ? "Voir son plan" : bloque ? "Décider de la suite" : "Voir la demande"}</Bouton>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-lu text-hermes-text">Rien ne t&apos;attend.{essais.length ? " Il reste seulement du rangement." : ""}</p>
      )}
      {essais.length ? <Essais essais={essais} groupes={groupes} onVoir={onVoir} /> : null}
      {archives.length ? <Archives travaux={archives} onVoir={onVoir} /> : null}
    </div>
  );
}

function Essais({ essais, groupes, onVoir }: {
  essais: TravailFactory[]; groupes: ReturnType<typeof rangerAttente>["groupes"]; onVoir: (id: string) => void;
}) {
  const archiver = useArchiverTravaux();
  const [confirme, setConfirme] = useState(false);
  const n = essais.length;
  return (
    <section className="space-y-3 rounded-lg border border-hermes-border p-4" aria-label="Essais de banc bloqués">
      <h3 className="text-lu font-medium text-hermes-text-bright">{pluriel(n, "essai de banc bloqué", "essais de banc bloqués")}</h3>
      <p className="text-corps text-hermes-muted">
        {n > 1 ? "Ce sont des mesures laissées par les bancs. Elles ne te demandent rien." : "C'est une mesure laissée par un banc. Elle ne te demande rien."}
      </p>
      {confirme ? (
        <div className="space-y-2" role="group" aria-label="Confirmer l'archivage">
          <p className="text-corps text-hermes-text">Ils quittent cette liste, avec leurs mesures. Rien n&apos;est effacé, tu peux les ressortir.</p>
          <div className="flex flex-wrap gap-2">
            <Bouton petit variante="p" disabled={archiver.isPending}
              onClick={() => archiver.mutate({ ids: essais.map((t) => t.id), archiver: true }, { onSuccess: () => setConfirme(false) })}>
              {archiver.isPending ? "Archivage…" : `Archiver ${pluriel(n, "essai")}`}
            </Bouton>
            <Bouton petit variante="f" onClick={() => setConfirme(false)}>Annuler</Bouton>
          </div>
        </div>
      ) : <Bouton petit onClick={() => setConfirme(true)}>Archiver les essais</Bouton>}
      {archiver.isError ? <p role="alert" className="text-corps text-hermes-alarm">{erreurArchivage(archiver.error)}</p> : null}
      {archiver.data?.gardes.length ? (
        <p role="status" className="text-corps text-hermes-gold">{pluriel(archiver.data.gardes.length, "essai n'a pas pu être archivé", "essais n'ont pas pu être archivés")} : {archiver.data.gardes[0].raison}.</p>
      ) : null}
      <div>
        {groupes.map((g) => (
          <Repli key={g.titre} titre={g.titre} note={pluriel(g.travaux.length, "essai")}>
            <ul className="space-y-3">{g.travaux.map((t) => <Ligne key={t.id} t={t} onVoir={onVoir} />)}</ul>
          </Repli>
        ))}
      </div>
    </section>
  );
}

function Ligne({ t, onVoir }: { t: TravailFactory; onVoir: (id: string) => void }) {
  return (
    <li className="flex items-start justify-between gap-3">
      <p className="min-w-0 text-corps text-hermes-text" title={t.id}><span className="text-hermes-muted">{quand(t.modifie_le)} · </span>{raisonDeBlocage(t)}</p>
      <Bouton petit variante="f" className="flex-none" aria-label={`Voir ${t.titre}, bloqué le ${quand(t.modifie_le)}`} onClick={() => onVoir(t.id)}>Voir</Bouton>
    </li>
  );
}

function Archives({ travaux, onVoir }: { travaux: TravailFactory[]; onVoir: (id: string) => void }) {
  const archiver = useArchiverTravaux();
  return (
    <Repli titre="Archives" note={pluriel(travaux.length, "travail", "travaux")}>
      <div className="space-y-3">
        <Bouton petit variante="f" disabled={archiver.isPending} onClick={() => archiver.mutate({ ids: travaux.map((t) => t.id), archiver: false })}>Tout ressortir</Bouton>
        {archiver.isError ? <p role="alert" className="text-corps text-hermes-alarm">{erreurArchivage(archiver.error)}</p> : null}
        <ul className="space-y-3">{travaux.map((t) => <Ligne key={t.id} t={t} onVoir={onVoir} />)}</ul>
      </div>
    </Repli>
  );
}
