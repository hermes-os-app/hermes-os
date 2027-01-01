"use client";

/** Le détail d'une capacité, sous sa ligne. Pour une compétence : ses changements, tels que l'agent les a écrits, et sa
 *  signature. Rien n'est complété : une compétence sans historique le dit, elle n'a pas de « v1 ». */
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { pluriel } from "@/lib/noms";
import { skillsClient } from "@/services/client";
import { CONFIANCE, formatJetons, nomLigne, nomRisque, PROVENANCE, type Ligne } from "./capacites-logique";
import { dateClaire, Volet } from "./capacites-pieces";
import { BoutonSigner } from "./capacites-signer";
import { fichiersClairs, nomActeur, SansRetour } from "./capacites-suivi";

const Fait = ({ nom, titre, children }: { nom: string; titre?: string; children: ReactNode }) => (
  <div className="flex gap-3" title={titre}><dt className="w-32 shrink-0 text-hermes-muted">{nom}</dt><dd className="min-w-0 text-hermes-text">{children}</dd></div>
);

export function LigneDetail({ l }: { l: Ligne }) {
  return (
    <div className="max-w-prose space-y-4 py-2 text-corps">
      <p className="text-hermes-text">{l.description || "Cette capacité n'a pas de description."}</p>
      <dl className="space-y-1">
        <Fait nom="Nom exact"><code>{l.nom}</code></Fait>
        <Fait nom={l.genre === "outil" ? "Famille" : "Domaine"}>{l.groupe}</Fait>
        <Fait nom="Origine" titre={l.provenancePreuve}>{l.provenance ? PROVENANCE[l.provenance] ?? l.provenance : l.origine}{l.provenanceConflit?.length ? ` (${l.provenanceConflit.join(" ou ")})` : ""}</Fait>
        <Fait nom="Coût estimé">{l.jetons == null ? "non mesuré" : `${formatJetons(l.jetons)} jetons`}</Fait>
        {l.genre === "outil" ? <Fait nom="Ce qu'il peut faire" titre={l.risque ?? undefined}>{nomRisque(l.risque)}</Fait> : null}
        {l.genre === "mcp" ? <Fait nom="État">{l.etat ?? "inconnu"}</Fait> : <Fait nom="Réussite">{l.reussite == null ? "non mesurée : l'agent ne la publie pas" : `${Math.round(l.reussite * 100)} %`}</Fait>}
        {l.genre === "skill" ? <Fait nom="Signature" titre={[l.confiancePreuve, l.confianceMotif].filter(Boolean).join(" · ")}>{l.confiance ? CONFIANCE[l.confiance]?.texte ?? l.confiance : "non lue"}</Fait> : null}
      </dl>
      {l.genre === "skill" ? <HistoriqueSkill l={l} /> : null}
    </div>
  );
}

function HistoriqueSkill({ l }: { l: Ligne }) {
  const versions = useQuery({ queryKey: ["skills", "versions"], queryFn: () => skillsClient.versions(), staleTime: 30_000 });
  const miennes = (versions.data?.entrees ?? []).filter((e) => e.skill === l.nom);
  const signable = l.confiance === "empreinte_connue" || l.confiance === "inconnue";
  return (
    <div className="space-y-3">
      {signable ? <BoutonSigner noms={[l.nom]} libelle={`Signer ${nomLigne(l)}`} /> : null}
      <Volet requete={versions} vide={miennes.length ? null : "L'agent ne l'a jamais modifiée."}>
        <p className="font-medium text-hermes-text-bright">{pluriel(miennes.length, "changement")}</p>
        <ul className="space-y-1">
          {miennes.map((e) => (
            <li key={e.id} title={e.action}>{dateClaire(e.horodatage) ?? "date inconnue"}, par {nomActeur(e.acteur)} : fichiers {fichiersClairs(e.fichiers)}{e.rollback_de ? `, annule ${e.rollback_de}` : ""}</li>
          ))}
        </ul>
        {versions.data ? <SansRetour raison={versions.data.rollback_absent_raison} /> : null}
      </Volet>
    </div>
  );
}
