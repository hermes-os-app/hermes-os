"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Clapperboard, Cpu, FileText, Hammer } from "lucide-react";
import { Essaim, type Forme } from "@/components/braise/essaim";
import { CadreDePoints, OndeDePoints } from "@/components/braise/nuees-saisie";
import { volumeMicro } from "@/features/voice/volume-micro";
import { useTelephone } from "@/hooks/use-telephone";
import { conversationClient, type MentionDTO } from "@/services/client";
import { SlashCommandMenu, matchSlashCommands, type SlashCommand } from "./slash-commands";

const SIGNES = { film: Clapperboard, travail: Hammer, modele: Cpu } as const;

/** Le `@…` en cours d'écriture juste avant le curseur, ou rien : `camille@exemple.fr` n'en est pas un. */
export function mentionEnCours(texte: string, curseur: number): { debut: number; cherche: string } | null {
  const m = texte.slice(0, curseur).match(/(^|\s)@([^\s@]*)$/);
  return m ? { debut: curseur - m[2].length - 1, cherche: m[2] } : null;
}

/** La zone de saisie (2026-12-23) : le texte d'abord, puis une seule rangée d'outils dessous.
 *
 *  Neuf commandes la précédaient, sur la même ligne que des mesures. Elle suit maintenant les gestes de Claude Code, que
 *  l'opérateur emploie déjà : `/` pour les commandes, `@` pour citer un fichier, Maj+Tab pour le mode Plan, Échap pour
 *  interrompre, flèche haut pour reprendre son dernier message, Tab pour accepter la suite proposée.
 *
 *  Le cadre et le signe de gauche disent l'état de l'agent (2026-12-26) : c'est là que l'œil revient pour écrire. */
export function Composeur({
  valeur, onChange, sessionId, enCours, pret, modePlan, onModePlan, suggestion, dernierMessage, commandes,
  onCommande, onEnvoyer, onFile, onStop, onFichiers, avant, outils, droite, champ, attente = null, ecoute = false,
}: {
  valeur: string;
  onChange: (t: string) => void;
  sessionId: string;
  /** Une réponse s'écrit. */
  enCours: boolean;
  /** Il y a de quoi envoyer : du texte ou une pièce jointe. */
  pret: boolean;
  modePlan: boolean;
  onModePlan: (actif: boolean) => void;
  suggestion: string;
  dernierMessage: string;
  commandes: SlashCommand[];
  onCommande: (c: SlashCommand) => void;
  onEnvoyer: (t: string) => void;
  /** Écrit pendant une réponse : remis à l'agent sans l'arrêter, sinon à la suite. */
  onFile: (t: string) => void;
  onStop: () => void;
  /** Fichiers collés dans le champ ou déposés dessus. */
  onFichiers: (files: File[]) => void;
  avant?: ReactNode;
  outils: ReactNode;
  droite: ReactNode;
  champ: React.RefObject<HTMLTextAreaElement | null>;
  /** L'agent attend l'opérateur : une réponse, ou un accord. */
  attente?: "question" | "accord" | null;
  /** Le micro est ouvert. */
  ecoute?: boolean;
}) {
  const [index, setIndex] = useState(0);
  const [survol, setSurvol] = useState(false);
  const [saisit, setSaisit] = useState(false);
  const telephone = useTelephone();
  const [mention, setMention] = useState<{ debut: number; cherche: string } | null>(null);
  const [fichiers, setFichiers] = useState<MentionDTO[]>([]);
  const slash = matchSlashCommands(valeur, commandes);

  useEffect(() => {
    const el = champ.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 260)}px`;
  }, [valeur, champ]);

  useEffect(() => {
    if (!mention || !sessionId) { setFichiers([]); return; }
    const arret = new AbortController();
    const t = window.setTimeout(() => {
      conversationClient.mentions(sessionId, mention.cherche, arret.signal)
        .then((r) => { setFichiers(r.fichiers); setIndex(0); }).catch(() => {});
    }, 120);
    return () => { window.clearTimeout(t); arret.abort(); };
  }, [mention, sessionId]);

  const suivre = (texte: string, curseur: number) => {
    onChange(texte);
    setIndex(0);
    setMention(mentionEnCours(texte, curseur));
  };

  const citer = useCallback((f: MentionDTO) => {
    if (!mention) return;
    // Un chemin avec espaces se cite entre guillemets : l'agent lirait sinon deux fichiers.
    const cite = !f.genre && /\s/.test(f.insertion) ? `"${f.insertion}"` : f.insertion;
    const suite = `${valeur.slice(0, mention.debut)}${cite} ${valeur.slice(mention.debut + 1 + mention.cherche.length)}`;
    const place = mention.debut + cite.length + 1;
    onChange(suite);
    setMention(null);
    requestAnimationFrame(() => { champ.current?.focus(); champ.current?.setSelectionRange(place, place); });
  }, [mention, valeur, onChange, champ]);

  const choix = slash.length ? slash.length : fichiers.length;
  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // Un accent composé ou un mot japonais en cours : Entrée le valide, elle n'envoie pas.
    if (e.nativeEvent.isComposing) return;
    if (choix) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        setIndex((i) => (i + (e.key === "ArrowDown" ? 1 : -1) + choix) % choix);
        return;
      }
      if ((e.key === "Enter" && !e.shiftKey) || (e.key === "Tab" && !e.shiftKey)) {
        e.preventDefault();
        if (slash.length) onCommande(slash[index] ?? slash[0]);
        else citer(fichiers[index] ?? fichiers[0]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        if (slash.length) onChange(""); else setMention(null);
        return;
      }
    }
    if (e.key === "Tab" && e.shiftKey) { e.preventDefault(); onModePlan(!modePlan); return; }
    if (e.key === "Tab" && !valeur && suggestion) { e.preventDefault(); onChange(suggestion); return; }
    if (e.key === "ArrowUp" && !valeur && dernierMessage) { e.preventDefault(); onChange(dernierMessage); return; }
    if (e.key === "Escape" && enCours) { e.preventDefault(); onStop(); return; }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (enCours && valeur.trim()) onFile(valeur); else onEnvoyer(valeur);
    }
  };

  const invite = attente === "question" ? "Réponds ici, ou choisis au-dessus"
    : enCours ? (telephone ? "Ajoute une précision" : "Corrige ou précise : l'agent le reçoit en plein travail")
    : suggestion ? `${suggestion}  (Tab)`
      : modePlan ? "Décris ce que tu veux : l'agent propose un plan, sans rien écrire"
        : "Demande quelque chose à Hermes";

  const signe: Forme = attente ?? (ecoute ? "micro" : enCours ? "travail" : modePlan ? "plan" : "repos");
  const cadre = attente ? "attente" : enCours ? "travail" : saisit ? "saisie" : null;

  return (
    <div data-cadre={cadre ?? "repos"} className={`chat-composeur ${modePlan ? "plan" : ""} ${survol ? "depot" : ""}`}
      onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setSurvol(true); } }}
      onDragLeave={() => setSurvol(false)}
      onDrop={(e) => {
        setSurvol(false);
        const fichiersDeposes = Array.from(e.dataTransfer.files);
        if (fichiersDeposes.length) { e.preventDefault(); onFichiers(fichiersDeposes); }
      }}>
      {cadre && <CadreDePoints etat={cadre} />}
      {avant}
      {slash.length > 0 && <SlashCommandMenu matches={slash} activeIndex={index} onPick={onCommande} />}
      {!slash.length && fichiers.length > 0 && (
        <div role="listbox" aria-label="Fichiers" className="chat-menu w-[min(34rem,calc(100vw-2rem))] p-1.5">
          {fichiers.map((f, i) => {
            const Signe = f.genre ? SIGNES[f.genre] : FileText;
            return (
            <button key={f.insertion} type="button" role="option" aria-selected={i === index} onMouseDown={(e) => { e.preventDefault(); citer(f); }}
              className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left ${i === index ? "bg-hermes-cyan/10" : ""}`}>
              <Signe size={15} aria-hidden className="shrink-0 text-hermes-muted" />
              <span className="max-w-[60%] shrink-0 truncate text-corps text-hermes-text-bright">{f.nom}</span>
              <span className="min-w-0 flex-1 truncate text-petit text-hermes-dim">{[f.lieu, f.chemin].filter(Boolean).join(" · ")}</span>
            </button>
            );
          })}
        </div>
      )}
      <label className="sr-only" htmlFor="chat-saisie">Message pour Hermes</label>
      <div className="chat-ligne">
      <Essaim forme={signe} vif={signe !== "repos" && signe !== "plan"} taille={24} className={signe === "repos" ? "cendre" : ""} />
      <textarea id="chat-saisie" ref={champ} value={valeur} rows={1} placeholder={invite} onKeyDown={onKeyDown}
        onChange={(e) => suivre(e.target.value, e.target.selectionStart)} onFocus={() => setSaisit(true)}
        onBlur={() => { setSaisit(false); setMention(null); }}
        onPaste={(e) => {
          // Un texte copié d'un traitement de texte porte aussi une image de lui-même : le texte l'emporte.
          const colles = Array.from(e.clipboardData.files);
          if (colles.length && !e.clipboardData.getData("text/plain")) { e.preventDefault(); onFichiers(colles); }
        }} />
      {ecoute && <OndeDePoints niveau={volumeMicro} />}
      </div>
      <div className="chat-rangee">
        {outils}
        <span className="flex-1" />
        {droite}
        {enCours && !valeur.trim() ? (
          <button type="button" onClick={onStop} className="chat-envoi stop" aria-label="Arrêter la réponse" title="Arrêter (Échap)">
            <Essaim forme="arreter" taille={20} />
          </button>
        ) : (
          <button type="button" onClick={() => (enCours ? onFile(valeur) : onEnvoyer(valeur))} disabled={!pret || !sessionId} className="chat-envoi"
            aria-label={enCours ? "Ajouter cette consigne" : "Envoyer"} title={enCours ? "Remettre à l'agent sans l'arrêter (Entrée)" : "Envoyer (Entrée)"}>
            <Essaim forme="envoyer" taille={20} />
          </button>
        )}
      </div>
    </div>
  );
}
