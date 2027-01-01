"use client";

import ConversationCenter from "@/features/conversation/conversation-center";

/** Dialogue › Conversation. La logique du chat (harnais, sélecteur de modèle, preuve en marge, pièces jointes,
 *  streaming, voix, accords Aegis) vit dans `features/conversation` ; l'écran Braise (fils à gauche, conversation au
 *  centre, coulisse à droite) en est la mise en forme. L'onglet « Agent » n'existe plus ici : il est devenu
 *  Garde › Hermes Agent. */
export function ConversationView() {
  return <ConversationCenter />;
}
