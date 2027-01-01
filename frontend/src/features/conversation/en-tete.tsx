"use client";

import { useState } from "react";
import { Ellipsis, EyeOff, Globe, GraduationCap, PanelLeft, MessageCircleQuestion, PanelRight, Sparkles } from "lucide-react";
import { Bouton } from "@/components/braise";
import { useEnFaireUneCompetence } from "@/features/arsenal/capacites-brouillons";
import { useCockpitStore } from "@/hooks/use-store";
import { InterrupteurTerminal } from "./terminal-du-projet";

/** L'en-tête d'une conversation : son titre, et ce qui la concerne (2026-12-23).
 *
 *  L'identifiant de session et « 0 message(s) » ont disparu : ils ne servent qu'à un journal, qui les a déjà. */
export function EnTeteConversation({ titre, sessionId, enCours, listeOuverte, onListe, panneauOuvert, onPanneau, aparteOuvert, onAparte, onJarvis, onApercu, onRenommer, ephemere = false, onEphemere }: {
  titre: string; sessionId: string; enCours: boolean;
  listeOuverte: boolean; onListe: () => void;
  panneauOuvert: boolean; onPanneau: () => void; aparteOuvert: boolean; onAparte: () => void;
  onJarvis: () => void; onApercu: () => void;
  onRenommer?: (titre: string) => void;
  ephemere?: boolean;
  /** Présent tant que rien n'est écrit : passer en éphémère, ou en revenir. */
  onEphemere?: () => void;
}) {
  const [menu, setMenu] = useState(false);
  const [edition, setEdition] = useState<string | null>(null);
  const competence = useEnFaireUneCompetence();
  const ouvrir = useCockpitStore((s) => s.setActiveView);
  const valider = () => { if (edition !== null) onRenommer?.(edition.trim()); setEdition(null); };
  return (
    <header className="chat-entete">
      <Bouton petit variante="f" className="!px-2" onClick={onListe} aria-expanded={listeOuverte}
        aria-label={listeOuverte ? "Masquer les conversations" : "Afficher les conversations"} title={listeOuverte ? "Masquer les conversations" : "Afficher les conversations"}>
        <PanelLeft size={16} aria-hidden />
      </Bouton>
      {edition !== null ? (
        <input autoFocus value={edition} aria-label="Titre de la conversation" onChange={(e) => setEdition(e.target.value)} onBlur={valider}
          onKeyDown={(e) => { if (e.key === "Enter") valider(); if (e.key === "Escape") setEdition(null); }} className="chat-titre-edition" />
      ) : (
        <h1 translate={titre ? "no" : undefined} title={onRenommer ? "Double-clic pour renommer" : undefined} onDoubleClick={() => onRenommer && setEdition(titre)}>
          {titre || (ephemere ? "Conversation éphémère" : "Nouvelle conversation")}
        </h1>
      )}
      {ephemere && !onEphemere && <span className="shrink-0 text-petit text-hermes-muted" title="Rien n'est enregistré. La quitter l'efface.">Éphémère</span>}
      {onEphemere && (
        <Bouton petit variante="f" aria-pressed={ephemere} onClick={onEphemere} className={ephemere ? "!text-hermes-cyan" : undefined}
          title="Rien n'est enregistré, aucun souvenir n'est lu ni retenu. La conversation s'efface quand on la quitte.">
          <EyeOff size={14} aria-hidden /> <span className="max-sm:sr-only">Éphémère</span>
        </Bouton>
      )}
      {enCours && <span className="shrink-0 text-petit text-hermes-cyan" role="status">Hermes répond</span>}
      {competence.isPending ? <span className="shrink-0 text-petit text-hermes-muted" role="status">Compétence en cours d&apos;écriture</span>
        : competence.isSuccess ? <Bouton petit onClick={() => { competence.reset(); ouvrir("skills"); }}>Relire la compétence</Bouton>
        : competence.isError ? <span role="alert" className="min-w-0 truncate text-petit text-hermes-alarm">{competence.error.message}</span> : null}
      <span className="flex-1" />
      <InterrupteurTerminal sessionId={sessionId} />
      <div className="relative">
        <Bouton petit variante="f" className="!px-2" aria-label="Autres actions" aria-expanded={menu} onClick={() => setMenu((m) => !m)}>
          <Ellipsis size={16} aria-hidden />
        </Bouton>
        {menu && (
          <>
            <div className="fixed inset-0 z-10" onClick={() => setMenu(false)} />
            <div role="menu" className="conv-menu" onKeyDown={(e) => { if (e.key === "Escape") setMenu(false); }}>
              <button role="menuitem" onClick={() => { setMenu(false); onJarvis(); }}><Sparkles size={14} aria-hidden /> Parler à voix haute</button>
              <button role="menuitem" onClick={() => { setMenu(false); onApercu(); }}><Globe size={14} aria-hidden /> Aperçu d&apos;une page web</button>
              {onRenommer ? <button role="menuitem" disabled={competence.isPending} onClick={() => { setMenu(false); competence.mutate({ genre: "conversation", source: sessionId }); }}><GraduationCap size={14} aria-hidden /> En faire une compétence</button> : null}
            </div>
          </>
        )}
      </div>
      <Bouton petit variante="f" className="!px-2" onClick={onAparte} aria-expanded={aparteOuvert} aria-label="Chat parallèle" title="Chat parallèle (/btw)">
        <MessageCircleQuestion size={16} aria-hidden />
      </Bouton>
      <Bouton petit variante="f" className="!px-2" onClick={onPanneau} aria-expanded={panneauOuvert}
        aria-label={panneauOuvert ? "Masquer le panneau" : "Afficher le panneau"} title={panneauOuvert ? "Masquer le panneau" : "Afficher le panneau"}>
        <PanelRight size={16} aria-hidden />
      </Bouton>
    </header>
  );
}
