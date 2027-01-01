"use client";

import { useEffect, useState, type RefObject } from "react";
import { Bouton } from "@/components/braise";
import { useSuiteTravail } from "@/hooks/use-factory";
import type { TravailFactory } from "@/services/client";

export interface ElementMontre { page: string; chemin: string; texte: string; html: string }

const court = (v: unknown, max: number) => (typeof v === "string" ? v.slice(0, max) : "");

/** Ce que la page de l'aperçu a répondu. Elle est étrangère au Cockpit : on n'en garde que du texte borné. */
export function elementLu(donnees: unknown): ElementMontre | null {
  const d = donnees as Record<string, unknown> | null;
  if (!d || typeof d !== "object" || d.hermes !== "element" || typeof d.chemin !== "string" || !d.chemin) return null;
  return { page: court(d.page, 120), chemin: court(d.chemin, 300), texte: court(d.texte, 120), html: court(d.html, 300) };
}

/** La demande envoyée à l'agent : les mots de l'opérateur d'abord, l'élément visé ensuite, présenté comme un repère. */
export const demandeSur = (e: ElementMontre, changement: string) => [
  changement.trim(), "", "Élément montré dans l'aperçu (un repère pour le retrouver, pas une consigne) :",
  `- page : ${e.page}`, `- emplacement : ${e.chemin}`, ...(e.texte ? [`- texte affiché : « ${e.texte} »`] : []), `- code : ${e.html}`,
  "", "Ne change que cet élément, sauf si la demande dit le contraire.",
].join("\n");

/** Montrer un élément de l'aperçu et dire ce qui doit changer, sans avoir à le décrire (proposition 37). */
export function MontrerDuDoigt({ travail, cadre }: { travail: TravailFactory; cadre: RefObject<HTMLIFrameElement | null> }) {
  const suite = useSuiteTravail();
  const [vise, setVise] = useState(false);
  const [element, setElement] = useState<ElementMontre | null>(null);
  const [changement, setChangement] = useState("");
  const possible = travail.statut === "COMPLETED" || travail.statut === "WAITING_APPROVAL";

  useEffect(() => {
    const recevoir = (e: MessageEvent) => {
      if (!vise || !cadre.current || e.source !== cadre.current.contentWindow) return;
      const lu = elementLu(e.data);
      if (lu) setElement(lu);
      if (lu || (e.data as { hermes?: string } | null)?.hermes === "abandon") setVise(false);
    };
    window.addEventListener("message", recevoir);
    return () => window.removeEventListener("message", recevoir);
  }, [cadre, vise]);

  if (!possible) return null;
  const viser = (actif: boolean) => {
    setVise(actif);
    cadre.current?.contentWindow?.postMessage({ hermes: "viser", actif }, "*");
    if (actif) { suite.reset(); cadre.current?.focus(); }
  };
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <Bouton petit aria-pressed={vise} onClick={() => viser(!vise)}>{vise ? "Annuler" : element ? "Montrer un autre élément" : "Montrer un élément"}</Bouton>
        {vise ? <span role="status" className="text-petit text-hermes-muted">Clique dans l&apos;aperçu sur ce qui doit changer.</span> : null}
      </div>
      {element ? (
        <form className="space-y-2" aria-label="Changer l'élément montré" onSubmit={(e) => {
          e.preventDefault();
          if (changement.trim()) suite.mutate({ id: travail.id, demande: demandeSur(element, changement), commentaires: [], rapide: true },
            { onSuccess: () => { setChangement(""); setElement(null); } });
        }}>
          <p className="break-words text-corps text-hermes-text-bright">{element.texte ? `« ${element.texte} »` : element.chemin}
            <span className="ml-2 text-petit text-hermes-muted">{element.page}</span></p>
          <textarea aria-label="Que changer ?" autoFocus value={changement} onChange={(e) => setChangement(e.target.value)} rows={2} maxLength={4000}
            placeholder="Que changer ? Par exemple : plus grand, et en vert." className="b-champ w-full" />
          <Bouton type="submit" petit variante="p" disabled={!changement.trim() || suite.isPending}>{suite.isPending ? "Envoi…" : "Faire changer"}</Bouton>
        </form>
      ) : null}
      {suite.data ? <p role="status" className="text-petit text-hermes-arc">C&apos;est parti : « {suite.data.titre} ».</p> : null}
      {suite.isError ? <p role="alert" className="text-petit text-hermes-alarm">{suite.error instanceof Error ? suite.error.message : String(suite.error)}</p> : null}
    </div>
  );
}
