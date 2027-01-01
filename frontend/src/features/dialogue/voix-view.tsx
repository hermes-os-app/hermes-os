"use client";

import { VoiceCenter } from "@/features/voice/voice-center";

/** Dialogue › Voix : la chaîne du son (micro, détection, éveil, transcription, synthèse) et ses réglages, conservés
 *  côté serveur. La conversation vocale elle-même se tient dans Conversation. */
export function VoixView() {
  return <VoiceCenter />;
}
