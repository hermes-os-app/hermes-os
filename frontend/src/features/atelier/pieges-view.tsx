"use client";

import { useState } from "react";
import { Bouton } from "@/components/braise";
import { useActiverPiege, usePiegesProposes, useRejeterPiege } from "@/hooks/use-factory";
import { pluriel } from "@/lib/noms";
import type { PiegeProposeDTO } from "@/services/client";
import { Repli } from "./pieces";

const MONTRES = 3;
const MINIMUM = 20;

/** Les erreurs que la Factory a réparées et propose de retenir : sans conseil écrit par l'opérateur, rien n'est appris. */
export function PiegesProposes() {
  const propositions = usePiegesProposes();
  const [tous, setTous] = useState(false);
  const attente = (propositions.data?.propositions ?? []).filter((p) => p.etat === "proposee");
  if (attente.length === 0) return null;
  return (
    <section className="space-y-3" data-testid="pieges-proposes" aria-label="Erreurs à retenir">
      <h3 className="text-lu font-medium text-hermes-text-bright">{pluriel(attente.length, "erreur réparée à retenir", "erreurs réparées à retenir")}</h3>
      <p className="text-corps text-hermes-muted">Écris un conseil : il sera donné au constructeur quand l&apos;erreur reviendra.</p>
      <ul className="space-y-3">
        {(tous ? attente : attente.slice(0, MONTRES)).map((p) => <Piege key={p.id} p={p} />)}
      </ul>
      {!tous && attente.length > MONTRES ? <Bouton petit variante="f" onClick={() => setTous(true)}>Voir les {attente.length - MONTRES} autres</Bouton> : null}
    </section>
  );
}

function Piege({ p }: { p: PiegeProposeDTO }) {
  const activer = useActiverPiege();
  const rejeter = useRejeterPiege();
  const [conseil, setConseil] = useState("");
  const manque = MINIMUM - conseil.trim().length;
  return (
    <li className="space-y-2 rounded-lg border border-hermes-border p-4" title={p.id}>
      <p className="break-words font-mono text-petit text-hermes-text">{p.signature.replace(/=+\s*ERRORS\s*=+/, "Erreurs au chargement des tests")}</p>
      <p className="text-corps text-hermes-muted">
        Vue {p.occurrences > 1 ? `${p.occurrences} fois` : "une fois"}{p.fichiers.length ? ` · ${p.fichiers.slice(0, 2).join(", ")}${p.fichiers.length > 2 ? ` et ${pluriel(p.fichiers.length - 2, "autre")}` : ""}` : ""}
      </p>
      <Repli titre="Écrire un conseil">
        <div className="space-y-2">
          <textarea className="b-champ w-full" rows={2} aria-label={`Conseil pour l'erreur ${p.signature.slice(0, 60)}`}
            placeholder="Exemple : crée toujours la base dans un dossier temporaire pendant les tests" value={conseil} onChange={(e) => setConseil(e.target.value)} />
          <div className="flex flex-wrap items-center gap-2">
            <Bouton petit variante="p" disabled={activer.isPending || manque > 0} onClick={() => activer.mutate({ id: p.id, conseil })}>Retenir ce conseil</Bouton>
            {conseil && manque > 0 ? <span className="text-petit text-hermes-muted">Encore {pluriel(manque, "caractère")}</span> : null}
          </div>
        </div>
      </Repli>
      <Bouton variante="f" petit disabled={rejeter.isPending} onClick={() => rejeter.mutate(p.id)}>Écarter</Bouton>
    </li>
  );
}
