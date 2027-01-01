"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { voiceClient } from "@/services/client";
import { noterVolume } from "./volume-micro";

/**
 * La conversation vocale de l'Assistant (Voice 2.0, 2026-09-27).
 *
 * Ce module ne parle pas à l'agent. Il transforme la voix en texte et le
 * texte en voix ; ce qui se dit passe par le `send()` du chat — même
 * session, même routage, même journal que ce qui s'écrit. `/voice/turn`,
 * qui répondait par un second chemin sans historique, a été retiré pour
 * cette raison (`ab10fda`).
 *
 * La détection de parole est côté serveur (Silero VAD, WS /voice/ecoute) :
 * le navigateur n'envoie que des trames PCM 16 kHz.
 */

export type ModeEcoute = "mains_libres" | "appui" | "eveil";

export type EtatVocal =
  | "ferme"          // micro coupé
  | "connexion"      // micro ou serveur en cours d'ouverture
  | "attente_eveil"  // mains libres, en attente de « hey Mycroft »
  | "ecoute"         // micro ouvert, personne ne parle
  | "operateur"      // l'opérateur parle
  | "transcription"; // Whisper relit l'énoncé

/* Sous-échantillonnage vers 16 kHz dans le fil audio : moyenne par
   paquets, qui sert aussi de filtre anti-repliement grossier — suffisant
   pour de la voix, et sans dépendance. Une trame part toutes les 1024
   échantillons (64 ms) : assez court pour que l'interruption réagisse,
   assez long pour ne pas noyer le serveur de messages. */
const CAPTURE = `
class HermesCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.pas = sampleRate / 16000; this.acc = 0; this.somme = 0; this.nb = 0;
    this.tampon = new Int16Array(1024); this.n = 0;
  }
  process(entrees) {
    const canal = entrees[0] && entrees[0][0];
    if (!canal) return true;
    for (let i = 0; i < canal.length; i++) {
      this.somme += canal[i]; this.nb++; this.acc++;
      if (this.acc >= this.pas) {
        this.acc -= this.pas;
        const v = Math.max(-1, Math.min(1, this.somme / this.nb));
        this.somme = 0; this.nb = 0;
        this.tampon[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
        if (this.n === this.tampon.length) {
          this.port.postMessage(this.tampon.buffer.slice(0));
          this.n = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("hermes-capture", HermesCapture);
`;

/* ── Découpage des phrases à dire ───────────────────────────────────── */

/** Ce qui se lit à voix haute d'un morceau de Markdown. Les blocs de code
 *  sont tus : épeler une fonction n'apprend rien à personne, et l'écran
 *  les montre déjà. */
export function textePrononcable(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    // Sans avaler la ponctuation finale : c'est elle qui clôt la phrase.
    .replace(/https?:\/\/\S*[^\s.,;:!?)]/g, " ")
    .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+\.)\s+/gm, "")
    .replace(/[*_~|]+/g, "")
    .replace(/\s+/g, " ")
    // Seulement . et , : le français espace ; : ! ?
    .replace(/ ([.,])/g, "$1")
    .trim();
}

/** Les phrases complètes d'un tampon qui se remplit jeton par jeton, et ce
 *  qui reste en attente de sa fin.
 *
 *  Une phrase trop courte (« Oui. ») est gardée pour la suivante : chaque
 *  phrase coûte un aller-retour de synthèse, et une voix hachée en
 *  fragments d'un mot sonne plus mal qu'un léger retard. Un bloc de code
 *  ouvert retient tout jusqu'à sa fermeture. */
export function extrairePhrases(tampon: string, min = 24): { phrases: string[]; reste: string } {
  const phrases: string[] = [];
  let reste = tampon;
  for (;;) {
    const ouvertures = (reste.match(/```/g) ?? []).length;
    const limite = ouvertures % 2 === 1 ? reste.lastIndexOf("```") : reste.length;
    const zone = reste.slice(0, limite);
    const re = /[.!?…:](?=\s)|\n\s*\n/g;
    let coupe = -1;
    let m: RegExpExecArray | null;
    while ((m = re.exec(zone))) {
      const fin = m.index + m[0].length;
      if (textePrononcable(zone.slice(0, fin)).length >= min) { coupe = fin; break; }
    }
    if (coupe < 0) break;
    const phrase = textePrononcable(reste.slice(0, coupe));
    if (phrase) phrases.push(phrase);
    reste = reste.slice(coupe).replace(/^\s+/, "");
  }
  return { phrases, reste };
}

/* ── Le hook ────────────────────────────────────────────────────────── */

/** Ce qu'une transcription a coûté, mesuré des deux côtés du micro. */
export interface MesureTranscription {
  /** Quand le serveur a dit la fin de parole (horloge du navigateur). */
  finParoleA: number;
  /** Fin de parole → transcription finale reçue, réseau compris. */
  attenteMs: number;
  /** La part Whisper seule, mesurée par le serveur. */
  whisperMs?: number;
}

/** Le chemin par lequel Hermes a réellement parlé. */
export type CheminVoix = { genre: "serveur"; voix: string } | { genre: "navigateur" } | null;

interface Options {
  /** Une phrase entendue et transcrite — à envoyer au chat. */
  onTranscription: (texte: string, mesure?: MesureTranscription) => void;
  /** L'opérateur a repris la parole pendant que Hermes répondait. */
  onInterruption: () => void;
  /** Le mode continu : `eveil` si le mot d'éveil est demandé. */
  modeContinu: "mains_libres" | "eveil";
  /** Le premier son d'une réponse vient de sortir — mesure « premier jeton
   *  → premier audio ». */
  onPremierAudio?: () => void;
  /** La lecture d'une réponse est finie (ou coupée). */
  onFinLecture?: (coupee: boolean) => void;
  /** Les réglages que la voix du **navigateur** doit respecter quand elle
   *  prend le relais : sans eux, le repli parlait avec la voix, le débit, la
   *  hauteur et la langue par défaut du système, quoi que l'opérateur ait réglé. */
  reglagesNavigateur?: { voix: string; debit: number; hauteur: number; langue: string };
}

export interface ConversationVocale {
  etat: EtatVocal;
  /** Les mains libres sont-elles ouvertes (par opposition à un appui). */
  continu: boolean;
  /** Ce que l'opérateur est en train de dire — provisoire, relu toutes les
   *  1,5 s par Whisper côté serveur. */
  provisoire: string;
  /** La phrase que Hermes prononce en ce moment. */
  phraseHermes: string;
  hermesParle: boolean;
  erreur: string;
  basculerContinu: () => void;
  appuyer: () => void;
  relacher: () => void;
  /** Ajouter du texte de réponse à dire ; `fin` vide le dernier reste. */
  dire: (morceau: string) => void;
  finDeReponse: () => void;
  /** Coupe la voix et vide sa file — la seule coupure audio, appelée par
   *  Stop, la reprise de parole (barge-in) et « silence ». */
  taire: () => void;
  /** Relit un texte entier (« répète »). */
  relire: (texte: string) => void;
  /** Reprend la lecture que `taire` a coupée (« continue ») ; faux s'il
   *  n'y avait rien à reprendre. */
  reprendre: () => boolean;
  /** La voix qui a parlé en dernier : serveur (nommée) ou navigateur. */
  chemin: CheminVoix;
  annoncer: (texte: string) => void;
}

export function useConversationVocale({
  onTranscription, onInterruption, modeContinu, onPremierAudio, onFinLecture, reglagesNavigateur,
}: Options): ConversationVocale {
  const [etat, setEtatBrut] = useState<EtatVocal>("ferme");
  const etatRef = useRef<EtatVocal>("ferme");
  const setEtat = useCallback((e: EtatVocal) => { etatRef.current = e; setEtatBrut(e); }, []);
  const [continu, setContinu] = useState(false);
  const [provisoire, setProvisoire] = useState("");
  const [phraseHermes, setPhraseHermes] = useState("");
  const [hermesParle, setHermesParle] = useState(false);
  const [erreur, setErreur] = useState("");

  // Les rappels changent à chaque rendu du parent ; les garder en ref évite
  // de rouvrir le micro quand le chat se redessine.
  const rappels = useRef({ onTranscription, onInterruption, onPremierAudio, onFinLecture, reglagesNavigateur });
  rappels.current = { onTranscription, onInterruption, onPremierAudio, onFinLecture, reglagesNavigateur };
  const [chemin, setChemin] = useState<CheminVoix>(null);
  const finParoleA = useRef(0);

  const socket = useRef<WebSocket | null>(null);
  const flux = useRef<MediaStream | null>(null);
  const contexte = useRef<AudioContext | null>(null);
  const continuRef = useRef(false);
  const appuiEnCours = useRef(false);
  const parleRef = useRef(false);
  // Une seule ouverture à la fois : un clic court appelle `appuyer` puis
  // `basculerContinu` dans le même geste, et deux `getUserMedia` concurrents
  // laisseraient un micro ouvert que plus rien ne ferme.
  const ouverture = useRef<Promise<WebSocket | null> | null>(null);
  /** Numéro de l'ouverture du micro en cours. `fermer()` l'incrémente : une
   *  ouverture qui se termine après une fermeture (second clic, démontage) voit
   *  son numéro dépassé et libère ce qu'elle a pris au lieu de le réaffecter —
   *  avant, le micro et le WebSocket restaient ouverts derrière un bouton fermé. */
  const generationOuverture = useRef(0);
  // Les préférences arrivent après le premier rendu : l'ouverture, faite
  // une fois, doit lire le mode d'aujourd'hui, pas celui du montage.
  const modeRef = useRef(modeContinu);
  modeRef.current = modeContinu;

  /* ── Lecture phrase par phrase ── */
  const generation = useRef(0);
  const tamponTexte = useRef("");
  const file = useRef<{ texte: string; audio: Promise<{ audio: Blob; voix: string }> | null }[]>([]);
  const lecteur = useRef<HTMLAudioElement | null>(null);
  const enLecture = useRef(false);
  // Ce que `taire` a coupé, pour « continue ».
  const restant = useRef<string[]>([]);
  // Le premier son de la réponse en cours n'a pas encore été émis.
  const premierAudioAttendu = useRef(true);

  const taire = useCallback(() => {
    const coupees = file.current.map((f) => f.texte);
    const reste = textePrononcable(tamponTexte.current);
    if (coupees.length || reste) restant.current = [...coupees, ...(reste ? [reste] : [])];
    const parlait = enLecture.current;
    generation.current += 1;
    file.current = [];
    tamponTexte.current = "";
    lecteur.current?.pause();
    lecteur.current = null;
    if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
    enLecture.current = false;
    parleRef.current = false;
    setHermesParle(false);
    setPhraseHermes("");
    if (parlait) rappels.current.onFinLecture?.(true);
  }, []);

  const lireFile = useCallback(async () => {
    if (enLecture.current) return;
    enLecture.current = true;
    const gen = generation.current;
    try {
      while (file.current.length && gen === generation.current) {
        const item = file.current[0];
        item.audio ??= voiceClient.speakDetaille(item.texte);
        // Préparer la suivante pendant que celle-ci joue — mais **après**
        // la synthèse de celle-ci, jamais en même temps : Pocket TTS tourne
        // sur CPU, et deux synthèses simultanées se partageaient les mêmes
        // cœurs, ce qui retardait justement la première phrase.
        const suivante = file.current[1];
        if (suivante && !suivante.audio) {
          const texteSuivant = suivante.texte;
          suivante.audio = item.audio.then(
            () => voiceClient.speakDetaille(texteSuivant),
            () => voiceClient.speakDetaille(texteSuivant));
        }
        parleRef.current = true;
        setHermesParle(true);
        setPhraseHermes(item.texte);
        try {
          const { audio: blob, voix } = await item.audio;
          if (gen !== generation.current) return;
          setChemin({ genre: "serveur", voix });
          // Le serveur a répondu : un message de repli resté d'une phrase
          // précédente ne dit plus la vérité.
          setErreur((e) => (e.startsWith("Voix serveur") ? "" : e));
          const url = URL.createObjectURL(blob);
          const a = new Audio(url);
          lecteur.current = a;
          let rejet: unknown = null;
          try {
            await new Promise<void>((fin) => {
              a.onended = () => fin();
              a.onerror = () => fin();
              a.onpause = () => fin();
              a.onplaying = () => {
                if (premierAudioAttendu.current) {
                  premierAudioAttendu.current = false;
                  rappels.current.onPremierAudio?.();
                }
              };
              a.play().catch((e) => { rejet = e; fin(); });
            });
          } finally {
            URL.revokeObjectURL(url);
          }
          // Un `play()` refusé ne doit pas sauter la phrase en silence : elle
          // retombe sur la voix du navigateur, comme une panne du serveur.
          if (rejet) throw rejet;
        } catch {
          // Le serveur n'a pas de voix : la voix du navigateur plutôt
          // qu'un silence — et le chemin le dit, au lieu de laisser croire
          // que le moteur serveur a parlé.
          if (gen !== generation.current) return;
          setChemin({ genre: "navigateur" });
          setErreur("Voix serveur indisponible — voix du navigateur.");
          if (typeof window !== "undefined" && "speechSynthesis" in window) {
            await new Promise<void>((fin) => {
              const u = new SpeechSynthesisUtterance(item.texte);
              const r = rappels.current.reglagesNavigateur;
              if (r) {
                const choisie = window.speechSynthesis.getVoices().find((v) => v.name === r.voix);
                if (choisie) u.voice = choisie;
                u.rate = r.debit;
                u.pitch = r.hauteur;
                u.lang = r.langue;
              }
              u.onstart = () => {
                if (premierAudioAttendu.current) {
                  premierAudioAttendu.current = false;
                  rappels.current.onPremierAudio?.();
                }
              };
              u.onend = () => fin();
              u.onerror = () => fin();
              window.speechSynthesis.speak(u);
            });
          }
        }
        if (gen !== generation.current) return;
        file.current.shift();
      }
    } finally {
      if (gen === generation.current) {
        enLecture.current = false;
        parleRef.current = false;
        setHermesParle(false);
        setPhraseHermes("");
        if (!file.current.length && !tamponTexte.current) {
          restant.current = [];
          rappels.current.onFinLecture?.(false);
        }
      }
    }
  }, []);

  const dire = useCallback((morceau: string) => {
    if (!tamponTexte.current && !file.current.length && !enLecture.current) {
      premierAudioAttendu.current = true;
    }
    tamponTexte.current += morceau;
    const { phrases, reste } = extrairePhrases(tamponTexte.current);
    tamponTexte.current = reste;
    if (!phrases.length) return;
    file.current.push(...phrases.map((texte) => ({ texte, audio: null })));
    void lireFile();
  }, [lireFile]);

  const finDeReponse = useCallback(() => {
    const reste = textePrononcable(tamponTexte.current);
    tamponTexte.current = "";
    if (reste) {
      file.current.push({ texte: reste, audio: null });
      void lireFile();
    }
  }, [lireFile]);

  const relire = useCallback((texte: string) => {
    taire();
    restant.current = [];
    premierAudioAttendu.current = true;
    const { phrases, reste } = extrairePhrases(texte, 1);
    const tout = [...phrases, ...(textePrononcable(reste) ? [textePrononcable(reste)] : [])];
    file.current.push(...tout.map((t) => ({ texte: t, audio: null })));
    void lireFile();
  }, [taire, lireFile]);

  /** Une phrase de service (« Hermes demande votre autorisation… »), dite
   *  après ce qui est déjà en file, sans toucher au texte de la réponse. */
  const annoncer = useCallback((texte: string) => {
    const t = textePrononcable(texte);
    if (!t) return;
    file.current.push({ texte: t, audio: null });
    void lireFile();
  }, [lireFile]);

  const reprendre = useCallback(() => {
    const reste = restant.current;
    if (!reste.length || enLecture.current) return false;
    restant.current = [];
    premierAudioAttendu.current = false;
    file.current.push(...reste.map((t) => ({ texte: t, audio: null })));
    void lireFile();
    return true;
  }, [lireFile]);

  /* ── Micro et écoute ── */
  const interrompre = useCallback(() => {
    if (parleRef.current || file.current.length) taire();
    rappels.current.onInterruption();
  }, [taire]);

  const fermer = useCallback(() => {
    generationOuverture.current += 1;
    socket.current?.close();
    socket.current = null;
    ouverture.current = null;
    flux.current?.getTracks().forEach((p) => p.stop());
    flux.current = null;
    void contexte.current?.close().catch(() => {});
    contexte.current = null;
    continuRef.current = false;
    appuiEnCours.current = false;
    setContinu(false);
    setEtat("ferme");
    setProvisoire("");
  }, [setEtat]);

  const ouvrir = useCallback((mode: ModeEcoute): Promise<WebSocket | null> => {
    ouverture.current ??= ouvrirVraiment(mode);
    return ouverture.current;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const ouvrirVraiment = async (mode: ModeEcoute): Promise<WebSocket | null> => {
    const mon = ++generationOuverture.current;
    const perimee = () => mon !== generationOuverture.current;
    setErreur("");
    setEtat("connexion");
    let f: MediaStream | undefined;
    let ctx: AudioContext | undefined;
    let ouvert: WebSocket | undefined;
    /** Rendre ce que cette ouverture a pris, sans toucher à ce qu'une autre tient. */
    const liberer = () => {
      f?.getTracks().forEach((p) => p.stop());
      void ctx?.close().catch(() => {});
      ouvert?.close();
    };
    try {
      // L'annulation d'écho est ce qui empêche Hermes de s'interrompre
      // lui-même en mains libres : sans elle, le micro entend le
      // haut-parleur et le VAD y voit une reprise de parole.
      f = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
      if (perimee()) { liberer(); return null; }
      flux.current = f;
      ctx = new AudioContext();
      contexte.current = ctx;
      const url = URL.createObjectURL(new Blob([CAPTURE], { type: "application/javascript" }));
      try {
        await ctx.audioWorklet.addModule(url);
      } finally {
        // Libérée aussi quand le chargement échoue : l'URL fuyait sur ce chemin.
        URL.revokeObjectURL(url);
      }
      if (perimee()) { liberer(); return null; }
      const noeud = new AudioWorkletNode(ctx, "hermes-capture");
      ctx.createMediaStreamSource(f).connect(noeud);

      const socketOuvert = new WebSocket(voiceClient.ecouteUrl(mode));
      ouvert = socketOuvert;
      socketOuvert.binaryType = "arraybuffer";
      socket.current = socketOuvert;
      await new Promise<void>((ok, ko) => {
        socketOuvert.onopen = () => ok();
        socketOuvert.onerror = () => ko(new Error("écoute injoignable"));
      });
      if (perimee()) { liberer(); return null; }
      const ws = socketOuvert;
      noeud.port.onmessage = (e: MessageEvent<ArrayBuffer>) => {
        noterVolume(e.data);
        if (ws.readyState === WebSocket.OPEN) ws.send(e.data);
      };
      ws.onclose = () => { if (socket.current === ws) fermer(); };
      ws.onmessage = (e) => {
        let m: { type: string; texte?: string; detail?: string; mode?: string; transcription_ms?: number };
        try { m = JSON.parse(String(e.data)); } catch { return; }
        switch (m.type) {
          case "pret":
            setEtat(m.mode === "eveil" ? "attente_eveil" : "ecoute");
            break;
          case "eveil":
            interrompre();
            setEtat("ecoute");
            break;
          case "debut_parole":
            interrompre();
            setProvisoire("");
            setEtat("operateur");
            break;
          case "provisoire":
            // Un provisoire qui arrive après la fin de l'énoncé est
            // périmé : la transcription définitive est déjà en route.
            if (etatRef.current === "operateur") setProvisoire(m.texte ?? "");
            break;
          case "fin_parole":
            finParoleA.current = performance.now();
            setEtat("transcription");
            break;
          case "transcription":
          case "rien":
            setProvisoire("");
            if (m.type === "transcription" && m.texte) {
              const fin = finParoleA.current;
              rappels.current.onTranscription(m.texte, fin ? {
                finParoleA: fin, attenteMs: Math.round(performance.now() - fin),
                whisperMs: m.transcription_ms,
              } : undefined);
              finParoleA.current = 0;
            }
            if (!continuRef.current && !appuiEnCours.current) fermer();
            else setEtat(modeRef.current === "eveil" && continuRef.current ? "attente_eveil" : "ecoute");
            break;
          case "erreur":
            setErreur(m.detail ?? "écoute impossible");
            fermer();
            break;
        }
      };
      return ws;
    } catch (e) {
      // Fermée entre-temps : rien à dire, et rien à fermer de plus — une
      // autre ouverture a peut-être déjà pris la place.
      if (perimee()) { liberer(); return null; }
      const nom = e instanceof DOMException ? e.name : "";
      setErreur(nom === "NotAllowedError" ? "Micro refusé : autorise-le pour ce site."
        : nom === "NotFoundError" ? "Aucun micro détecté."
        : e instanceof Error ? e.message : "micro indisponible");
      fermer();
      return null;
    }
  };

  const basculerContinu = useCallback(() => {
    if (continuRef.current) { fermer(); return; }
    continuRef.current = true;
    setContinu(true);
    void ouvrir(modeContinu).then((ws) => {
      if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "mode", mode: modeContinu }));
    });
  }, [fermer, ouvrir, modeContinu]);

  const appuyer = useCallback(() => {
    appuiEnCours.current = true;
    interrompre();
    void ouvrir("appui").then((ws) => {
      if (!ws) return;
      if (!appuiEnCours.current) {
        // Relâché avant que le micro soit prêt : rien n'a été tenu, et un
        // micro resté ouvert derrière un bouton relâché serait un mensonge.
        if (!continuRef.current) fermer();
        return;
      }
      ws.send(JSON.stringify({ type: "appui" }));
      setEtat("operateur");
    });
  }, [ouvrir, interrompre, fermer, setEtat]);

  const relacher = useCallback(() => {
    if (!appuiEnCours.current) return;
    appuiEnCours.current = false;
    const ws = socket.current;
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "relache" }));
      setEtat("transcription");
    }
  }, [setEtat]);

  useEffect(() => () => { taire(); fermer(); }, [taire, fermer]);

  return {
    etat, continu, provisoire, phraseHermes, hermesParle, erreur,
    basculerContinu, appuyer, relacher, dire, finDeReponse, taire,
    relire, reprendre, chemin, annoncer,
  };
}
