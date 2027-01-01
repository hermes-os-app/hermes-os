/**
 * Le mode Jarvis du PC : l'application du téléphone elle-même (`mobile/`, variante `?pc`), en pleine fenêtre.
 * Une seule application : voix, cartes, quotidien et accords restent identiques, sans seconde version.
 * Elle a besoin d'un jeton d'appareil, jamais du jeton d'API : le Cockpit apparie donc ce PC comme un
 * téléphone, visible et révocable dans Sécurité → Appareils mobiles. Le tour en cours continue côté
 * serveur pendant la bascule, le chat s'y rattache au retour.
 */
import { mobileClient } from "@/services/client";

const CLE_IDENTIFIANTS = "hermes.mobile.identifiants";
export const ADRESSE_JARVIS = "/mobile/index.html?pc=1";

export async function apparierCePC(): Promise<void> {
  if (localStorage.getItem(CLE_IDENTIFIANTS)) return;
  const { code } = await mobileClient.pairing();
  const reponse = await fetch("/api/v1/mobile/pair", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, name: "Ce PC" }),
  });
  if (!reponse.ok) throw new Error(`appariement refusé (HTTP ${reponse.status})`);
  localStorage.setItem(CLE_IDENTIFIANTS, JSON.stringify(await reponse.json()));
}

export async function ouvrirJarvis(aller: (adresse: string) => void = (a) => window.location.assign(a)): Promise<void> {
  await apparierCePC();
  aller(ADRESSE_JARVIS);
}
