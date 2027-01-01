"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { voiceClient } from "@/services/client";

/** Qui parle et qui ecoute. `serveur` = Pocket TTS et faster-whisper, qui
 *  tournent sur CPU et ne disputent rien a la VRAM du modele de mission ;
 *  `navigateur` = les API Web Speech, gardees en repli. */
export type MoteurVocal = "serveur" | "navigateur";

/**
 * La voix, côté navigateur (HOS-173).
 *
 * Chrome et Edge livrent une reconnaissance et une synthèse qui marchent,
 * gratuitement et sans toucher au GPU. Sur cette machine — 16 Gio de VRAM
 * partagés avec le modèle qui porte les missions — c'est décisif : un
 * Whisper local disputerait sa place au cerveau des missions, et le projet
 * a déjà mesuré ce que coûte un second modèle qui réclame la sienne.
 *
 * Ce module n'expose que ce que le navigateur sait faire, et il le dit quand
 * il ne sait pas. Les contrôles qui dépendent du moteur du serveur (débit,
 * hauteur…) sont, eux, décidés par les capacités que ce moteur déclare
 * (`/voice/state`) — voir `voice-center.tsx`.
 */

export interface Voix {
  nom: string;
  langue: string;
  locale: boolean;
}

export interface EtatSynthese {
  disponible: boolean;
  parle: boolean;
  voix: Voix[];
  /** Quel moteur a **réellement** parlé : `null` tant que rien n'a été dit.
   *  Il n'est posé qu'une fois le son lancé — pas à l'intention. */
  moteurEffectif: MoteurVocal | null;
  /** La voix du serveur qui a parlé (`pocket/estelle`), ou vide. */
  voixEffective: string;
  /** Pourquoi une autre voix ou langue que celle demandée a été utilisée,
   *  ou pourquoi le serveur a été abandonné. Vide sinon. */
  repli: string;
  dire: (texte: string) => void;
  taire: () => void;
}

/** Le nom d'un rejet de `play()` que le navigateur oppose à un son lancé sans
 *  geste de l'utilisateur : le serveur a répondu, ce n'est pas une panne. */
const REFUS_AUTOPLAY = "NotAllowedError";

export function useSynthese(
  nomVoix: string,
  debit: number,
  hauteur: number,
  moteurVoulu: MoteurVocal = "serveur",
): EtatSynthese {
  const [voix, setVoix] = useState<Voix[]>([]);
  const [parle, setParle] = useState(false);
  const disponible = typeof window !== "undefined" && "speechSynthesis" in window;

  useEffect(() => {
    if (!disponible) return;
    // Chrome peuple la liste de façon asynchrone : un seul appel au montage
    // rend souvent un tableau vide, et l'écran afficherait « aucune voix »
    // sur une machine qui en a douze.
    const charger = () => {
      setVoix(
        window.speechSynthesis.getVoices().map((v) => ({
          nom: v.name, langue: v.lang, locale: v.localService,
        })),
      );
    };
    const synthese = window.speechSynthesis;
    charger();
    synthese.addEventListener("voiceschanged", charger);
    return () => synthese.removeEventListener("voiceschanged", charger);
  }, [disponible]);

  /** Le lecteur courant et sa requête : un seul à la fois. */
  const lecteur = useRef<{ audio: HTMLAudioElement; url: string } | null>(null);
  const requete = useRef<AbortController | null>(null);
  /** Numéro de la demande en cours. Une réponse qui revient avec un numéro
   *  dépassé (Couper, ou une lecture plus récente) est jetée sans jouer. */
  const generation = useRef(0);
  const [moteurEffectif, setMoteurEffectif] = useState<MoteurVocal | null>(null);
  const [voixEffective, setVoixEffective] = useState("");
  const [repli, setRepli] = useState("");

  /** Arrêter tout ce qui joue ou se prépare, et libérer l'URL — sur **tous**
   *  les chemins (arrêt, remplacement, fin, erreur, démontage). */
  const arreter = useCallback(() => {
    generation.current += 1;
    requete.current?.abort();
    requete.current = null;
    const l = lecteur.current;
    lecteur.current = null;
    if (l) {
      l.audio.onended = null;
      l.audio.onerror = null;
      l.audio.pause();
      URL.revokeObjectURL(l.url);
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }, []);

  useEffect(() => arreter, [arreter]);

  const direNavigateur = useCallback((texte: string, mon: number) => {
    if (!disponible || !texte.trim() || mon !== generation.current) return;
    const u = new SpeechSynthesisUtterance(texte);
    const choisie = window.speechSynthesis.getVoices().find((v) => v.name === nomVoix);
    if (choisie) u.voice = choisie;
    u.rate = debit;
    u.pitch = hauteur;
    // `cancel()` d'un énoncé précédent déclenche son `onend` : seul l'énoncé
    // de la génération courante a le droit de toucher à `parle`.
    u.onstart = () => { if (mon === generation.current) setParle(true); };
    u.onend = () => { if (mon === generation.current) setParle(false); };
    u.onerror = () => { if (mon === generation.current) setParle(false); };
    setMoteurEffectif("navigateur");
    setVoixEffective("");
    window.speechSynthesis.speak(u);
  }, [disponible, nomVoix, debit, hauteur]);

  /** La voix locale du serveur. Le nom de voix du navigateur n'est pas
   *  transmis (il désigne une voix *du navigateur*) : le serveur applique la
   *  sienne, résolue depuis les préférences persistées. */
  const direServeur = useCallback(async (texte: string, mon: number) => {
    const ctrl = new AbortController();
    requete.current = ctrl;
    const r = await voiceClient.speakDetaille(texte, ctrl.signal);
    // Obsolète : « Couper » ou une lecture plus récente est passé pendant
    // l'attente. Ce son ne doit ni jouer ni laisser d'URL.
    if (mon !== generation.current) return;
    const url = URL.createObjectURL(r.audio);
    const a = new Audio(url);
    lecteur.current = { audio: a, url };
    const fini = () => {
      if (lecteur.current?.audio !== a) return;
      lecteur.current = null;
      URL.revokeObjectURL(url);
      setParle(false);
    };
    a.onended = fini;
    a.onerror = fini;
    try {
      await a.play();
    } catch (e) {
      if (lecteur.current?.audio === a) { lecteur.current = null; URL.revokeObjectURL(url); }
      if (mon !== generation.current) return;
      throw e;
    }
    if (mon !== generation.current) return;
    // Posés **après** le démarrage du son, pas à l'intention.
    setMoteurEffectif("serveur");
    setVoixEffective(r.voix);
    setRepli([r.repli, r.langueRepli].filter(Boolean).join(" · "));
    setParle(true);
  }, []);

  const dire = useCallback((texte: string) => {
    if (!texte.trim()) return;
    arreter();
    const mon = generation.current;
    setRepli("");
    if (moteurVoulu === "serveur") {
      void direServeur(texte, mon).catch((e: unknown) => {
        // Annulée par « Couper » ou par une lecture plus récente : rien à dire.
        if (mon !== generation.current || (e as { name?: string })?.name === "AbortError") return;
        setParle(false);
        if ((e as { name?: string })?.name === REFUS_AUTOPLAY) {
          // Le serveur a répondu ; c'est le navigateur qui refuse de lancer un
          // son sans geste. Tomber sur la voix du navigateur la ferait passer
          // pour une panne du serveur.
          setRepli("Le navigateur a bloqué la lecture : clique sur Écouter.");
          return;
        }
        // Le serveur n'a pas de voix locale, ou ne répond pas. Une voix
        // système imparfaite vaut mieux qu'un silence — mais il faut le dire,
        // sinon l'opérateur croit entendre celle du serveur.
        setRepli("Le serveur n'a pas répondu — voix du navigateur.");
        direNavigateur(texte, mon);
      });
      return;
    }
    direNavigateur(texte, mon);
  }, [moteurVoulu, direServeur, direNavigateur, arreter]);

  const taire = useCallback(() => {
    arreter();
    setParle(false);
  }, [arreter]);

  return {
    // Le serveur parle même sans `speechSynthesis` : la synthèse est donc
    // possible dès que l'un des deux répond. Le panneau croise cela avec les
    // moteurs mesurés par le serveur (`/voice/state`).
    disponible: disponible || moteurVoulu === "serveur",
    parle, voix, moteurEffectif, voixEffective, repli, dire, taire,
  };
}

/** Les langues que la dictée accepte, du plus probable au moins. */
export const LANGUES = [
  { code: "fr-FR", label: "Français" },
  { code: "en-US", label: "English (US)" },
  { code: "en-GB", label: "English (UK)" },
  { code: "es-ES", label: "Español" },
  { code: "de-DE", label: "Deutsch" },
  { code: "it-IT", label: "Italiano" },
] as const;

export function useVoixFiltrees(voix: Voix[], langue: string): Voix[] {
  return useMemo(() => {
    const prefixe = langue.slice(0, 2).toLowerCase();
    const memeLangue = voix.filter((v) => v.langue.toLowerCase().startsWith(prefixe));
    // Les voix d'une autre langue restent listées après : un opérateur
    // francophone peut vouloir une voix anglaise pour lire du code.
    return [...memeLangue, ...voix.filter((v) => !memeLangue.includes(v))];
  }, [voix, langue]);
}
