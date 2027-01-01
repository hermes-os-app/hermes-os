// @ts-check
/**
 * Notifications Web Push côté téléphone (§9.3b).
 *
 * L'abonnement (`PushSubscription`) appartient au navigateur ; cette classe
 * ne fait que le créer avec la clé publique VAPID de Hermes OS et le donner
 * au serveur (`/mobile/push/subscribe`). Le chiffrement du message reste
 * entre `backend/mobile/notifications.py` et ce navigateur — le service du
 * fournisseur (FCM…) ne voit jamais le texte.
 */
import { V1 } from "./noyau.js";

/** @param {string} base64url */
function versOctets(base64url) {
  const pad = "=".repeat((4 - (base64url.length % 4)) % 4);
  const base64 = `${base64url}${pad}`.replace(/-/g, "+").replace(/_/g, "/");
  const brut = atob(base64);
  const sortie = new Uint8Array(brut.length);
  for (let i = 0; i < brut.length; i++) sortie[i] = brut.charCodeAt(i);
  return sortie;
}

export function disponible() {
  return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

/** @returns {"indisponible" | NotificationPermission} */
export function permission() {
  return disponible() ? Notification.permission : "indisponible";
}

/** L'abonnement actif, ou `null` — sans jamais demander de permission. */
export async function abonnement() {
  if (!disponible()) return null;
  const enregistrement = await navigator.serviceWorker.ready;
  return enregistrement.pushManager.getSubscription();
}

/**
 * Demande la permission si besoin, abonne le navigateur, et donne
 * l'abonnement au serveur. @param {{ json(c: string, o?: any): Promise<any> }} client
 */
export async function activer(client) {
  if (!disponible()) throw new Error("notifications indisponibles sur ce navigateur");
  const p = await Notification.requestPermission();
  if (p !== "granted") throw new Error("permission refusée");
  const enregistrement = await navigator.serviceWorker.ready;
  let sub = await enregistrement.pushManager.getSubscription();
  if (!sub) {
    const { cle } = await client.json(`${V1}/mobile/push/public-key`);
    sub = await enregistrement.pushManager.subscribe({
      userVisibleOnly: true, applicationServerKey: versOctets(cle),
    });
  }
  const j = /** @type {any} */ (sub.toJSON());
  await client.json(`${V1}/mobile/push/subscribe`, { method: "POST",
    json: { endpoint: j.endpoint, keys: j.keys } });
}

/** @param {{ json(c: string, o?: any): Promise<any> }} client */
export async function desactiver(client) {
  const sub = await abonnement();
  await sub?.unsubscribe();
  await client.json(`${V1}/mobile/push/unsubscribe`, { method: "POST", json: {} }).catch(() => {});
}
