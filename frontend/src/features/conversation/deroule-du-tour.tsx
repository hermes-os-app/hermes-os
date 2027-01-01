"use client";

import React, { useState } from "react";
import { ChevronDown, ListTree } from "lucide-react";

/**
 * Le déroulé d'un tour : ce qui s'est passé, dans l'ordre, et combien de
 * temps chaque étape a pris (2026-10-08).
 *
 * Une seule trace pour le texte et la voix — intention, routage, outils,
 * Aegis, réponse, synthèse, interruption — tirée des événements que le tour
 * a **réellement** reçus : en-têtes de routage, morceaux du flux, accords,
 * messages de l'écoute et lecture audio. Aucun bus à part : chaque étape est
 * notée par le code qui reçoit l'événement, et lue ici.
 *
 * Les latences vocales sont mesurées sur l'horloge du navigateur ; la part
 * Whisper seule vient du serveur et est dite comme telle.
 */

export type GenreEtape =
  | "parole" | "transcription" | "commande" | "envoi" | "routage" | "premier_jeton" | "outil"
  | "resultat" | "aegis" | "aegis_fin" | "fin_reponse" | "audio" | "fin_audio"
  | "interruption" | "erreur";

export interface EtapeTour {
  t: number;
  genre: GenreEtape;
  libelle: string;
}

export interface MesuresTour {
  /** Fin de parole (le VAD du serveur a fermé l'énoncé). */
  finParoleA?: number;
  /** Fin de parole → transcription reçue, réseau compris. */
  attenteTranscriptionMs?: number;
  /** La part Whisper, mesurée par le serveur. */
  whisperMs?: number;
  envoiA: number;
  premierJetonA?: number;
  premierAudioA?: number;
  finReponseA?: number;
  finAudioA?: number;
  interrompu?: boolean;
}

function ms(a?: number, b?: number): string {
  if (a === undefined || b === undefined) return "—";
  const d = Math.max(0, b - a);
  return d >= 1000 ? `${(d / 1000).toFixed(1)} s` : `${Math.round(d)} ms`;
}

const COULEUR: Partial<Record<GenreEtape, string>> = {
  aegis: "text-hermes-amber", aegis_fin: "text-hermes-amber", erreur: "text-hermes-red",
  interruption: "text-hermes-red", outil: "text-hermes-cyan", resultat: "text-hermes-cyan",
  audio: "text-hermes-violet", fin_audio: "text-hermes-violet", parole: "text-hermes-violet",
  transcription: "text-hermes-violet",
};

export function DerouleDuTour({ etapes, mesures }: { etapes: EtapeTour[]; mesures?: MesuresTour }) {
  const [ouvert, setOuvert] = useState(false);
  if (!etapes.length) return null;
  const debut = etapes[0].t;
  const vocal = mesures?.finParoleA !== undefined || mesures?.premierAudioA !== undefined;
  const origine = mesures?.finParoleA ?? mesures?.envoiA;
  const fin = mesures?.finAudioA ?? mesures?.finReponseA;
  return (
    <div className="mt-1.5">
      <button onClick={() => setOuvert((v) => !v)}
        className="flex items-center gap-1 font-mono text-mini libelle text-hermes-dim hover:text-hermes-cyan">
        <ListTree size={10} /> Déroulé du tour
        {mesures && (
          <span className="normal-case tracking-normal">
            · 1er jeton {ms(mesures.envoiA, mesures.premierJetonA)}
            {vocal && <> · 1er son {ms(mesures.premierJetonA, mesures.premierAudioA)}</>}
            {" "}· total {ms(origine, fin)}
            {mesures.interrompu && " · interrompu"}
          </span>
        )}
        <ChevronDown size={10} className={`transition-transform ${ouvert ? "rotate-180" : ""}`} />
      </button>
      {ouvert && (
        <div className="mt-1 rounded-lg border border-hermes-border/60 bg-hermes-elevated/30 px-3 py-2">
          {mesures && vocal && (
            <dl className="mb-2 grid grid-cols-2 gap-x-4 gap-y-0.5 font-mono text-mini">
              <dt className="text-hermes-dim">fin de parole → transcription</dt>
              <dd className="text-right text-hermes-text">
                {mesures.attenteTranscriptionMs !== undefined ? ms(0, mesures.attenteTranscriptionMs) : "—"}
                {mesures.whisperMs !== undefined && <span className="text-hermes-dim"> (Whisper {ms(0, mesures.whisperMs)})</span>}
              </dd>
              <dt className="text-hermes-dim">transcription → 1er jeton</dt>
              <dd className="text-right text-hermes-text">{ms(mesures.envoiA, mesures.premierJetonA)}</dd>
              <dt className="text-hermes-dim">1er jeton → 1er son</dt>
              <dd className="text-right text-hermes-text">{ms(mesures.premierJetonA, mesures.premierAudioA)}</dd>
              <dt className="text-hermes-dim">durée totale</dt>
              <dd className="text-right text-hermes-text">{ms(origine, fin)}</dd>
            </dl>
          )}
          <ol className="space-y-0.5">
            {etapes.map((e, i) => (
              <li key={i} className="flex gap-2 font-mono text-mini">
                <span className="w-14 shrink-0 text-right tabular-nums text-hermes-dim">+{ms(debut, e.t)}</span>
                <span className={`min-w-0 ${COULEUR[e.genre] ?? "text-hermes-muted"}`}>{e.libelle}</span>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}
