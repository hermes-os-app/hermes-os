"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Radio } from "lucide-react";
import { Essaim } from "@/components/braise/essaim";
import type { VoiceCapability, VoicePreferences } from "@/services/client";
import { useVoicePrefs } from "@/features/voice/voice-prefs-store";
import { useCockpitStore } from "@/hooks/use-store";
import {
  useConversationVocale, type ConversationVocale, type MesureTranscription,
} from "@/features/voice/conversation-vocale";
import { reconnaitre, type CommandeControle, type ModeVocal } from "@/features/voice/commandes-controle";

/**
 * La voix dans l'Assistant (Voice 2.0, 2026-09-27, propositions §12–13).
 *
 * La page Voix n'était qu'un banc d'essai à côté du chat : on y dictait
 * un texte, puis on le recopiait. Ici la voix est une façon de tenir la
 * même conversation — ce qui est dit part par le même `send()` que ce qui
 * est écrit, et la réponse est lue pendant qu'elle s'écrit.
 */

/** Plus court qu'un appui : un clic, qui bascule les mains libres. */
const APPUI_MIN_MS = 250;

export interface VoixAssistant {
  vocale: ConversationVocale;
  /** Le serveur sait détecter la parole et transcrire : sans lui, le
   *  chat garde la dictée du navigateur. */
  disponible: boolean;
  eveil: boolean;
  /** Ce tour doit-il être lu ? Faux en mode silencieux ; sinon vrai s'il a
   *  été dit, ou si le mode lit toutes les réponses. Consomme le drapeau. */
  reponseParlee: () => boolean;
  /** Le mode vocal réel, dérivé des préférences enregistrées. */
  mode: ModeVocal;
  changerMode: (mode: ModeVocal) => void;
  changerDebit: (sens: "plus_lent" | "plus_vite") => void;
  prefs: VoicePreferences | null;
  capacites: VoiceCapability[];
}

/** Le mode vocal que les préférences décrivent — une seule source, le
 *  fichier de préférences du serveur, jamais un état local qui divergerait. */
export function modeDe(prefs: VoicePreferences | null): ModeVocal {
  return prefs?.mode_vocal ?? "reponses";
}

export function useVoixAssistant({
  envoyer, interrompre, streaming, onCommande, onPremierAudio, onFinLecture,
}: {
  envoyer: (texte: string, mesure?: MesureTranscription) => void;
  interrompre: () => void;
  streaming: boolean;
  /** Une commande de contrôle reconnue dans la parole — exécutée par
   *  l'interface, jamais envoyée au modèle (`commandes-controle.ts`). */
  onCommande: (commande: CommandeControle) => void;
  onPremierAudio?: () => void;
  onFinLecture?: (coupee: boolean) => void;
}): VoixAssistant {
  // La même copie que le Voice Center (`voice-prefs-store`) : un réglage fait
  // là-bas est lu ici sans second chargement, et une écriture d'ici ne peut
  // pas écraser une version plus récente de là-bas. Sans `/voice/state`, le
  // chat garde la dictée du navigateur (`prefs` reste nul).
  const { prefs, capacites: serveur, ecoute, modifier } = useVoicePrefs();
  const capacites: VoiceCapability[] = [...serveur, ...ecoute];
  const mode = modeDe(prefs);

  const dispo = (genre: string) => capacites.some((c) => c.genre === genre && c.ou === "serveur" && c.disponible);
  const disponible = dispo("detection") && dispo("transcription");
  const eveil = dispo("eveil");

  const ditRef = useRef(false);
  // Les énoncés dits pendant que le flux précédent se referme. Une seule
  // variable n'en gardait qu'un : le second écrasait le premier, perdu
  // sans un mot (2026-10-08). Ils partent ensemble, dans l'ordre.
  const enAttente = useRef<{ texte: string; mesure?: MesureTranscription }[]>([]);
  const streamingRef = useRef(streaming);
  streamingRef.current = streaming;
  const commandeRef = useRef(onCommande);
  commandeRef.current = onCommande;

  const vocale = useConversationVocale({
    modeContinu: prefs?.mot_eveil && eveil ? "eveil" : "mains_libres",
    reglagesNavigateur: prefs ? {
      voix: prefs.voix, debit: prefs.debit, hauteur: prefs.hauteur, langue: prefs.langue_synthese,
    } : undefined,
    onInterruption: () => { if (streamingRef.current) interrompre(); },
    onPremierAudio, onFinLecture,
    onTranscription: (texte, mesure) => {
      // Le plan de contrôle d'abord : « stop », « autorise »… ne sont pas
      // des questions pour le modèle.
      const commande = reconnaitre(texte);
      if (commande) { commandeRef.current(commande); return; }
      // L'interruption vient d'annuler le tour précédent, mais son flux
      // se referme de façon asynchrone : `send` refuserait ce texte.
      // Il attend donc la fin du flux au lieu d'être perdu.
      if (streamingRef.current) { enAttente.current.push({ texte, mesure }); return; }
      ditRef.current = true;
      envoyer(texte, mesure);
    },
  });

  useEffect(() => {
    if (!streaming && enAttente.current.length) {
      const attente = enAttente.current;
      enAttente.current = [];
      ditRef.current = true;
      envoyer(attente.map((e) => e.texte).join(" "), attente[attente.length - 1].mesure);
    }
  }, [streaming, envoyer]);

  // Mains libres dès l'ouverture : au premier geste, parce que le
  // navigateur n'ouvre ni micro ni contexte audio sans geste de
  // l'opérateur — les ouvrir au montage rendrait un micro muet.
  const { basculerContinu, continu, etat } = vocale;
  useEffect(() => {
    if (mode !== "mains_libres" || !disponible || continu || etat !== "ferme") return;
    const geste = () => basculerContinu();
    window.addEventListener("pointerdown", geste, { once: true });
    window.addEventListener("keydown", geste, { once: true });
    return () => {
      window.removeEventListener("pointerdown", geste);
      window.removeEventListener("keydown", geste);
    };
    // Une seule fois par ouverture : relancé après chaque fermeture, il
    // rouvrirait le micro que l'opérateur vient de couper.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode === "mains_libres", disponible]);

  // La posture de l'opérateur (HOS-182) : le bus n'a aucun topic pour la
  // voix, elle se déclare donc ici, là où l'on sait.
  const signalerOperateur = useCockpitStore((s) => s.signalerOperateur);
  const tairelOperateur = useCockpitStore((s) => s.tairelOperateur);
  useEffect(() => {
    if (vocale.etat === "operateur") signalerOperateur("ecoute", "l'opérateur parle", 60_000);
    else if (vocale.hermesParle) signalerOperateur("parole", "Hermes parle", 60_000);
    else if (vocale.etat === "ferme") tairelOperateur();
  }, [vocale.etat, vocale.hermesParle, signalerOperateur, tairelOperateur]);

  const reponseParlee = useCallback(() => {
    ditRef.current = false;
    // Le mode « Réponses vocales » promet que « chaque réponse est lue » (voice-center, barre de l'Assistant).
    // Il ne lisait que les réponses aux tours **dits**, sous un réglage (`lire_tours_ecrits`) sans interrupteur
    // à l'écran : l'opérateur tapait, rien ne parlait, même mode actif (2026-10-28). Seul « Muet » se tait.
    return mode !== "silencieux";
  }, [mode]);

  const enregistrer = modifier;

  const changerMode = useCallback((nouveau: ModeVocal) => {
    enregistrer({ mode_vocal: nouveau });
    if (nouveau === "silencieux") vocale.taire();
    // Le micro suit le mode : ouvert en mains libres, refermé en quittant.
    if (nouveau === "mains_libres" && !vocale.continu && disponible) vocale.basculerContinu();
    if (nouveau !== "mains_libres" && vocale.continu) vocale.basculerContinu();
  }, [enregistrer, vocale, disponible]);

  const changerDebit = useCallback((sens: "plus_lent" | "plus_vite") => {
    const actuel = prefs?.debit ?? 1;
    enregistrer({ debit: Math.round((actuel + (sens === "plus_vite" ? 0.15 : -0.15)) * 100) / 100 });
  }, [enregistrer, prefs?.debit]);

  return { vocale, disponible, eveil, reponseParlee, mode, changerMode, changerDebit, prefs, capacites };
}

/** Maintenir pour parler, cliquer pour les mains libres. */
export function MicroAssistant({ voix }: { voix: VoixAssistant }) {
  const { vocale } = voix;
  const debut = useRef(0);
  const [tenu, setTenu] = useState(false);

  const presser = (e: React.PointerEvent) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    debut.current = performance.now();
    setTenu(true);
    vocale.appuyer();
  };
  const lacher = () => {
    if (!tenu) return;
    setTenu(false);
    const duree = performance.now() - debut.current;
    vocale.relacher();
    if (duree < APPUI_MIN_MS) vocale.basculerContinu();
  };

  const actif = vocale.continu || tenu;
  const titre = vocale.continu
    ? "Mains libres actives — cliquer pour couper"
    : "Maintenir pour parler · cliquer pour les mains libres";

  return (
    <button
      type="button"
      onPointerDown={presser}
      onPointerUp={lacher}
      onPointerCancel={lacher}
      title={titre}
      aria-label={titre}
      aria-pressed={actif}
      className={`chat-outil ${tenu || vocale.etat === "operateur" ? "ecoute" : vocale.continu ? "ouvert" : ""}`}
    >
      <Essaim forme={vocale.etat === "connexion" ? "travail" : "micro"} vif={vocale.etat === "connexion"} taille={19} />
      {vocale.continu && <span className="text-petit">Mains libres</span>}
    </button>
  );
}

const LIBELLES: Record<string, string> = {
  connexion: "ouverture du micro…",
  attente_eveil: "« hey Mycroft » pour parler",
  ecoute: "à l'écoute",
  operateur: "tu parles",
  transcription: "transcription…",
};

/** Ce qui se dit, des deux côtés, en direct. */
export function SousTitres({ voix }: { voix: VoixAssistant }) {
  const { vocale } = voix;
  if (vocale.etat === "ferme" && !vocale.hermesParle && !vocale.erreur) return null;

  const texte = vocale.hermesParle ? vocale.phraseHermes
    : vocale.etat === "operateur" ? vocale.provisoire : "";
  return (
    <div className="mb-2 flex items-start gap-2 rounded-lg border border-hermes-border/70 bg-hermes-elevated/40 px-3 py-2"
      aria-live="polite">
      <span className={`mt-0.5 flex shrink-0 items-center gap-1 font-mono text-mini libelle         ${vocale.hermesParle ? "text-hermes-cyan" : vocale.etat === "operateur" ? "text-hermes-red" : "text-hermes-dim"}`}>
        {vocale.hermesParle ? <><Radio size={10} className="animate-pulse" /> Hermes</>
          : LIBELLES[vocale.etat] ?? ""}
      </span>
      <p className={`min-w-0 flex-1 text-corps leading-snug
        ${vocale.hermesParle ? "text-hermes-text-bright" : "italic text-hermes-muted"}`}>
        {texte}
        {vocale.erreur && <span className="not-italic text-hermes-amber"> {vocale.erreur}</span>}
      </p>
      {vocale.hermesParle && (
        <button type="button" onClick={vocale.taire}
          className="shrink-0 font-mono text-mini libelle text-hermes-dim hover:text-hermes-red">
          Taire
        </button>
      )}
    </div>
  );
}

const MODES: { mode: ModeVocal; libelle: string; titre: string }[] = [
  { mode: "silencieux", libelle: "Muet", titre: "Mode silencieux : aucune réponse n'est lue" },
  { mode: "reponses", libelle: "Voix", titre: "Réponses vocales : chaque réponse est lue" },
  { mode: "mains_libres", libelle: "Mains libres", titre: "Conversation vocale : micro ouvert, réponses lues" },
];

/** Les trois modes vocaux, tels que les préférences enregistrées les
 *  disent — l'interrupteur affiche l'état du serveur, pas un souhait. */
export function ChoixModeVocal({ voix }: { voix: VoixAssistant }) {
  if (!voix.prefs) return null;
  return (
    <div role="radiogroup" aria-label="Mode vocal"
      className="flex h-7 items-center overflow-hidden rounded-lg border border-hermes-border">
      {MODES.map(({ mode, libelle, titre }) => {
        const actif = voix.mode === mode;
        const indispo = mode === "mains_libres" && !voix.disponible;
        return (
          <button key={mode} type="button" role="radio" aria-checked={actif} title={indispo
            ? "Mains libres indisponible : pas de détection de parole côté serveur" : titre}
            disabled={indispo}
            onClick={() => voix.changerMode(mode)}
            className={`h-full px-2 font-mono text-mini uppercase tracking-wider transition-colors
              disabled:opacity-30 ${actif ? "bg-hermes-cyan/15 text-hermes-cyan" : "text-hermes-dim hover:text-hermes-cyan"}`}>
            {libelle}
          </button>
        );
      })}
    </div>
  );
}

/** Le chemin vocal réel : qui écoute, qui transcrit, qui parle — et si la
 *  voix du navigateur a pris le relais, il est dit, pas maquillé. */
export function PanneauVoix({ voix }: { voix: VoixAssistant }) {
  const serveur = (genre: string) => voix.capacites.find((c) => c.genre === genre && c.ou === "serveur");
  const ligne = (label: string, c?: VoiceCapability, repli?: string) => (
    <div className="flex items-baseline justify-between gap-2">
      <dt className="text-hermes-dim">{label}</dt>
      <dd className={`truncate text-right ${c?.disponible ? "text-hermes-text" : "text-hermes-amber"}`}
        title={c?.detail}>
        {c ? (c.disponible ? c.nom : `${c.nom} — indisponible`) : (repli ?? "—")}
      </dd>
    </div>
  );
  const chemin = voix.vocale.chemin;
  return (
    <dl className="space-y-1 font-mono text-mini">
      <div className="flex items-baseline justify-between gap-2">
        <dt className="text-hermes-dim">mode</dt>
        <dd className="text-hermes-cyan">{MODES.find((m) => m.mode === voix.mode)?.libelle}</dd>
      </div>
      {ligne("détection (VAD)", serveur("detection"), "navigateur")}
      {ligne("mot d'éveil", serveur("eveil"))}
      {ligne("transcription", serveur("transcription"), "dictée du navigateur")}
      {ligne("synthèse", serveur("synthese"))}
      <div className="flex items-baseline justify-between gap-2">
        <dt className="text-hermes-dim">a parlé</dt>
        <dd className={`truncate text-right ${chemin?.genre === "navigateur" ? "text-hermes-amber" : "text-hermes-text"}`}>
          {chemin === null ? "pas encore" : chemin.genre === "serveur" ? `serveur · ${chemin.voix}` : "navigateur (repli)"}
        </dd>
      </div>
      {voix.prefs && (
        <div className="flex items-baseline justify-between gap-2">
          <dt className="text-hermes-dim">débit</dt>
          <dd className="flex items-center gap-1.5 text-hermes-text">
            <button onClick={() => voix.changerDebit("plus_lent")} aria-label="Voix plus lente"
              className="text-hermes-dim hover:text-hermes-cyan">−</button>
            ×{voix.prefs.debit.toFixed(2)}
            <button onClick={() => voix.changerDebit("plus_vite")} aria-label="Voix plus rapide"
              className="text-hermes-dim hover:text-hermes-cyan">+</button>
          </dd>
        </div>
      )}
    </dl>
  );
}
