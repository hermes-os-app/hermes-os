import type { VoixServeur } from "@/services/client";

/** Les pièces de la chaîne du son, dites en clair. Le nom technique reste en infobulle : « silero-vad » et
 *  « profil/8a621fb0c671… » occupaient l'écran sans rien apprendre à qui règle une voix (2026-12-26). */
export function nomDePiece(nom: string): string {
  if (/hey_mycroft/i.test(nom)) return "« Hey Mycroft »";
  const whisper = /whisper[/-](\w+)/i.exec(nom);
  if (whisper) return `Whisper ${whisper[1]}`;
  if (/silero/i.test(nom)) return "au silence";
  if (nom === "SpeechSynthesis") return "Voix du navigateur";
  if (nom === "Web Speech API") return "Dictée du navigateur";
  return nom;
}

/** « Voix assurée », « Estelle » : jamais l'identifiant du profil. */
export function nomDeVoix(id: string, voix: readonly VoixServeur[]): string {
  if (!id) return "aucune voix";
  const v = voix.find((x) => x.id === id);
  const [famille, reste = ""] = id.split("/");
  if (famille === "profil") return v?.nom ?? "voix créée";
  const moteur = famille === "pocket" ? "" : famille === "drama" ? "Studio" : famille;
  return `${moteur} ${v?.nom ?? reste}`.trim();
}

/** Ce que fait chaque pièce, pour la liste des moteurs. */
export const ROLE_DE_PIECE: Record<string, string> = {
  detection: "Fin de phrase", eveil: "Mot d'éveil", transcription: "Transcription", synthese: "Voix",
};
