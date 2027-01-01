"use client";

/**
 * Ce que le tour a réellement fait, relevé sur le disque, le plan de l'agent et le
 * bilan de l'atelier. Le texte du modèle ne prouve rien (`success = true` sur un
 * workspace vide, cinq fois) : ces blocs lisent la mesure, jamais la réponse.
 */
import { pluriel } from "@/lib/noms";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, CheckCircle2, Circle, CircleDot, RotateCcw, ShieldCheck, TriangleAlert, Wrench } from "lucide-react";
import { conversationClient } from "@/services/client";
import { parGeste } from "./fichiers-conversation";
import type { Livraison, PlanAgent, VerificationLivraison } from "@/services/conversation-stream";

const nomCourt = (chemin: string) => chemin.split(/[\\/]/).pop() ?? chemin;

export function CarteLivraison({ sessionId, livraison, outilsEcriture }: {
  sessionId: string; livraison: Livraison; outilsEcriture: boolean;
}) {
  const [verification, setVerification] = useState<VerificationLivraison | null>(null);
  const [etat, setEtat] = useState<"repos" | "verifie" | "confirme" | "annule" | "annulation">("repos");
  const [erreur, setErreur] = useState<string | null>(null);
  const { crees, modifies, supprimes, deplaces } = parGeste(livraison);
  const total = crees.length + modifies.length + supprimes.length + deplaces.length;
  if (total === 0) {
    if (!outilsEcriture) return null;
    return (
      <p className="mt-2 flex items-center gap-1.5 text-petit text-hermes-amber" data-testid="livraison-vide">
        <TriangleAlert size={12} /> Écriture annoncée, mais aucun fichier du projet n&apos;a changé sur le disque.
      </p>
    );
  }
  const verifier = async () => {
    setEtat("verifie"); setErreur(null);
    try { setVerification(await conversationClient.verifier(sessionId)); }
    catch (e) { setErreur(e instanceof Error ? e.message : "échec"); }
    setEtat("repos");
  };
  const revenir = async () => {
    setEtat("annulation"); setErreur(null);
    try { await conversationClient.revenir(sessionId, livraison.point); setEtat("annule"); }
    catch (e) { setErreur(e instanceof Error ? e.message : "échec"); setEtat("repos"); }
  };
  const groupes: [string, string[]][] = [["créé", crees], ["modifié", modifies], ["déplacé", deplaces], ["supprimé", supprimes]];
  return (
    <div className="mt-2 rounded-lg border border-hermes-border/70 px-3 py-2 text-petit" data-testid="livraison">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="flex items-center gap-1.5 font-mono text-mini libelle text-hermes-dim">
          <ShieldCheck size={14} aria-hidden /> Vérifié sur le disque
        </span>
        {groupes.filter(([, l]) => l.length).map(([nom, liste]) => (
          <span key={nom} title={liste.join("\n")} className="text-hermes-text">{pluriel(liste.length, `fichier ${nom}`, `fichiers ${nom}s`)}</span>
        ))}
        <span className="ml-auto flex items-center gap-2">
          {etat === "annule" ? <span className="text-hermes-amber">Tour annulé sur le disque</span> : etat === "confirme" ? (
            <>
              <span className="text-hermes-amber">Remettre les fichiers d&apos;avant ce tour ?</span>
              <button onClick={() => void revenir()} className="text-hermes-amber underline">Oui</button>
              <button onClick={() => setEtat("repos")} className="text-hermes-muted">Non</button>
            </>
          ) : (
            <>
              <button onClick={() => void verifier()} disabled={etat !== "repos"} className="flex items-center gap-1 text-hermes-muted hover:text-hermes-sodium">
                <Wrench size={11} /> {etat === "verifie" ? "Vérification…" : "Vérifier"}
              </button>
              <button onClick={() => setEtat("confirme")} disabled={etat !== "repos"} className="flex items-center gap-1 text-hermes-muted hover:text-hermes-sodium">
                <RotateCcw size={11} /> Annuler ce tour
              </button>
            </>
          )}
        </span>
      </div>
      <p className="mt-1 truncate font-mono text-mini text-hermes-dim" title={[...crees, ...modifies, ...deplaces].join("\n")}>
        {[...crees, ...modifies, ...deplaces].slice(0, 6).map(nomCourt).join(" · ")}{total > 6 ? ` · +${total - 6}` : ""}
      </p>
      {verification && (
        <div className="mt-1.5">
          <p className={verification.passed ? "text-hermes-green" : "text-hermes-amber"}>
            {verification.ran
              ? `${verification.runner} : ${verification.passed ? "réussi" : "en échec"}${verification.duree_s != null ? ` en ${Math.round(verification.duree_s)} s` : ""}`
              : verification.reason}
          </p>
          {verification.ran && !verification.passed && verification.sortie && (
            <pre className="mt-1 max-h-40 overflow-auto rounded bg-hermes-bg-deep p-2 font-mono text-mini text-hermes-muted">{verification.sortie}</pre>
          )}
        </div>
      )}
      {erreur && <p className="mt-1 text-hermes-alarm">{erreur}</p>}
    </div>
  );
}

/** Modifier un message : la suite part dans une branche, l'original reste. Les fichiers ne
 *  reviennent en arrière que si l'opérateur le coche : c'est lui qui sait s'il les garde. */
/** Une vérification annoncée dans un tour où aucun outil n'a tourné (l'heure inventée du 5 novembre). */
export function DireSansOutil({ phrase }: { phrase: string }) {
  return (
    <p className="mt-2 flex items-center gap-1.5 text-petit text-hermes-amber" data-testid="dire-sans-outil">
      <TriangleAlert size={12} /> « {phrase} » : aucun outil n&apos;a tourné dans ce tour.
    </p>
  );
}

/** « Les tests passent », alors que sa dernière commande venait d'échouer (2026-12-28). */
export function EchecTu({ phrase, panne }: { phrase: string; panne: string }) {
  return (
    <p className="mt-2 flex items-start gap-1.5 text-petit text-hermes-red" data-testid="echec-tu">
      <TriangleAlert size={12} className="mt-0.5 shrink-0" />
      <span className="min-w-0 break-words">« {phrase} » : sa dernière commande a pourtant échoué ({panne}).</span>
    </p>
  );
}

/** Ce qu'un contrôle de sécurité cite, relu sur le disque : une faille imaginaire se cite avec le même aplomb qu'une vraie. */
export function ReferencesRelues({ justes, fausses }: { justes: number; fausses: string[] }) {
  return (
    <div className="mt-2 space-y-1 text-petit" data-testid="references-relues">
      {justes > 0 && <p className="text-hermes-muted">Endroits cités et retrouvés sur le disque : {justes}.</p>}
      {fausses.length > 0 && <p className="break-words text-hermes-red">Cités mais introuvables, à ne pas croire : {fausses.join(", ")}.</p>}
    </div>
  );
}

export function EditionMessage({ texte, point, onValider, onAnnuler }: {
  texte: string; point?: string; onValider: (texte: string, point?: string) => void; onAnnuler: () => void;
}) {
  const [valeur, setValeur] = useState(texte);
  const [remettre, setRemettre] = useState(false);
  return (
    <div className="border border-hermes-sodium/50 bg-hermes-surface p-2" data-testid="edition-message">
      <textarea value={valeur} onChange={(e) => setValeur(e.target.value)} rows={Math.min(10, valeur.split("\n").length + 1)}
        aria-label="Message modifié" className="w-full resize-y bg-transparent text-lu text-hermes-text-bright outline-none" />
      {point && (
        <label className="mt-1 flex items-center gap-1.5 text-petit text-hermes-muted">
          <input type="checkbox" checked={remettre} onChange={(e) => setRemettre(e.target.checked)} />
          Remettre aussi les fichiers d&apos;avant ce message
        </label>
      )}
      <div className="mt-1.5 flex justify-end gap-2">
        <button onClick={onAnnuler} className="text-petit text-hermes-muted">Annuler</button>
        <button onClick={() => onValider(valeur.trim(), remettre ? point : undefined)} disabled={!valeur.trim()}
          className="b-bouton s">Relancer dans une branche</button>
      </div>
    </div>
  );
}

export function planInacheve(plan: PlanAgent | null | undefined): boolean {
  return Boolean(plan?.etapes?.some((e) => e.statut !== "completed"));
}

export function PlanDeLAgent({ plan, onReprendre }: { plan: PlanAgent; onReprendre?: () => void }) {
  return (
    <div className="space-y-1 text-petit" data-testid="plan-agent">
      {plan.etapes.map((e, i) => (
        <p key={i} className={`flex items-start gap-1.5 ${e.statut === "completed" ? "text-hermes-dim line-through" : "text-hermes-text"}`}>
          {e.statut === "completed" ? <CheckCircle2 size={12} className="mt-0.5 shrink-0" />
            : e.statut === "in_progress" ? <CircleDot size={12} className="mt-0.5 shrink-0 text-hermes-sodium" />
              : <Circle size={12} className="mt-0.5 shrink-0" />}
          {e.texte}
        </p>
      ))}
      {onReprendre && (
        <button onClick={onReprendre} className="b-bouton s mt-1">Reprendre le plan</button>
      )}
    </div>
  );
}

export function BilanAtelier({ sessionId }: { sessionId: string | null }) {
  const { data } = useQuery({
    queryKey: ["conversation", sessionId, "bilan"], enabled: Boolean(sessionId), refetchInterval: 30000,
    queryFn: () => conversationClient.bilan(sessionId!),
  });
  if (!data?.lignes.length) return null;
  return (
    <div className="space-y-1 text-petit" data-testid="bilan-atelier">
      {data.lignes.map((l) => (
        <p key={l.cle} className="flex items-start gap-1.5" title={l.detail}>
          {l.ok ? <Check size={12} className="mt-0.5 shrink-0 text-hermes-green" />
            : <TriangleAlert size={12} className="mt-0.5 shrink-0 text-hermes-amber" />}
          <span className="text-hermes-muted">{l.libelle}</span>
          <span className={`ml-auto text-right ${l.ok ? "text-hermes-text" : "text-hermes-amber"}`}>{l.detail}</span>
        </p>
      ))}
    </div>
  );
}
