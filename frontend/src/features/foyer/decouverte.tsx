"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import scene from "@/components/braise/scene.module.css";
import { ouvrirNouvelle } from "@/components/palette-elements";
import { useCockpitOverview } from "@/hooks/use-api";
import { usePreferences } from "@/hooks/use-preferences";
import { ecrireStockage, lireStockage } from "@/lib/stockage";
import { conversationClient } from "@/services/client";
import { quotidienClient } from "@/services/api/quotidien";

/** Trois premiers succès (proposition 47, 2026-12-26).
 *
 *  Une visite guidée se ferme sans être lue. Ici, trois choses à réussir pour de vrai, chacune écrite d'avance dans le
 *  Dialogue ; elle ne se coche que quand Hermes OS en a gardé la trace, jamais parce qu'on a cliqué. */
const CLE = "hermes.decouverte";
interface Garde { faits: string[]; fermee: boolean }

export const SUCCES = [
  { id: "question", titre: "Pose une question", pourquoi: "Il répond depuis ta machine, sans rien envoyer.", phrase: "Explique-moi en cinq lignes ce que tu peux faire pour moi." },
  { id: "rappel", titre: "Fais-lui faire quelque chose", pourquoi: "Il propose, tu acceptes, et ton PC te prévient.", phrase: "Rappelle-moi demain à 9 h de sauvegarder mes photos." },
  { id: "travail", titre: "Fais construire une page", pourquoi: "Il la construit, la vérifie et te montre la preuve.", phrase: "Construis-moi une page web avec un minuteur de cuisine, trois durées toutes prêtes et une sonnerie douce." },
] as const;

export function suite(faits: string[]) {
  return SUCCES.find((s) => !faits.includes(s.id)) ?? null;
}

export function Decouverte() {
  const [garde, setGarde] = useState<Garde | null>(null);
  const { mode, regler } = usePreferences();
  useEffect(() => setGarde(lireStockage<Garde>(CLE, { faits: [], fermee: false })), []);
  const active = !!garde && !garde.fermee;
  const conversations = useQuery({ queryKey: ["decouverte", "conversations"], queryFn: () => conversationClient.sessions({ limit: 10 }), enabled: active, refetchInterval: 30_000 });
  const semaine = useQuery({ queryKey: ["decouverte", "rappels"], queryFn: () => quotidienClient.lire(""), enabled: active, refetchInterval: 30_000 });
  const { data: situation } = useCockpitOverview();

  const constates = [
    conversations.data?.sessions.some((s) => s.message_count >= 2) && "question",
    semaine.data?.rappels?.length && "rappel",
    (situation?.compte?.executions ?? 0) > 0 && "travail",
  ].filter(Boolean) as string[];
  const faits = [...new Set([...(garde?.faits ?? []), ...constates])];
  const signature = faits.join();
  useEffect(() => {
    // Un rappel sonné disparaît de la liste : ce qui a été réussi une fois le reste.
    if (garde && signature !== garde.faits.join()) { const g = { ...garde, faits: signature.split(",").filter(Boolean) }; setGarde(g); ecrireStockage(CLE, g); }
  }, [garde, signature]);
  const essayer = useMutation({ mutationFn: (phrase: string) => ouvrirNouvelle({ texte: phrase }) });

  // Tant que rien n'est lu, rien ne s'affiche : la carte clignotait chez qui a déjà tout fait.
  if (!active || !conversations.data || !situation) return null;
  const prochain = suite(faits);
  if (!prochain) return null;
  const fermer = () => { const g = { faits, fermee: true }; setGarde(g); ecrireStockage(CLE, g); };
  return (
    // Ouvert tant que rien n'est réussi ; ensuite une ligne en bas de page, qui ne pousse plus la journée hors de l'écran.
    <details aria-label="Premiers pas" className={scene.pied} open={!faits.length || undefined}>
      <summary className="gap-3"><span>Premiers pas</span><span className="text-petit" role="status">{faits.length} sur {SUCCES.length} réussis</span></summary>
      <ol className="mt-3 grid gap-4 sm:grid-cols-3">
        {SUCCES.map((s) => {
          const fait = faits.includes(s.id);
          return (
            <li key={s.id} data-fait={fait || undefined}>
              <p className={`text-corps ${fait ? "text-hermes-muted" : "text-hermes-text-bright"}`}>{s.titre}{fait ? " : réussi" : ""}</p>
              {fait ? null : <>
                <p className="mt-1 text-petit text-hermes-muted">{s.pourquoi}</p>
                <div className="mt-2"><Bouton petit variante={s === prochain ? "p" : undefined} disabled={essayer.isPending} title={s.phrase} onClick={() => essayer.mutate(s.phrase)}>Essayer</Bouton></div>
              </>}
            </li>
          );
        })}
      </ol>
      {essayer.isError ? <p role="alert" className="mt-2 text-petit text-hermes-alarm">La conversation ne s&apos;est pas ouverte. Réessaie.</p> : null}
      {mode === "complet" ? (
        <p className="mt-3 text-petit text-hermes-muted">Trop d&apos;écrans d&apos;un coup ?{" "}
          <button type="button" className="min-h-8 text-hermes-sodium underline-offset-4 hover:underline" onClick={() => regler({ mode: "simple" })}>Passer en mode Simple</button></p>
      ) : null}
      <div className="mt-3"><Bouton petit variante="f" onClick={fermer}>Ne plus afficher</Bouton></div>
    </details>
  );
}
