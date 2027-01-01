/**
 * Les préférences vocales — **une seule copie** dans le navigateur.
 *
 * Avant ce module, le Voice Center et l'Assistant lisaient chacun
 * `/voice/state` à leur montage et écrivaient chacun leur copie : le dernier
 * qui écrivait gagnait, avec une version périmée de l'autre. Les écritures
 * partaient sans ordre (une réponse ancienne écrasait une valeur plus
 * récente), un échec était muet, et le minuteur de 400 ms mourait avec le
 * composant qui le portait.
 *
 * Ici :
 * - l'état vit hors de React (un store), partagé par tous les composants ;
 * - la modification est **optimiste** et regroupée, puis envoyée en une seule
 *   requête à la fois — l'ordre est donc celui des modifications ;
 * - la réponse du serveur n'écrase jamais une modification plus récente ;
 * - un échec reste visible (`enregistrement: "echec"`) et réessayable, l'état
 *   édité n'est pas perdu ;
 * - une version périmée (409) recharge le serveur puis renvoie la
 *   modification, une fois.
 *
 * Rien ici ne dit « enregistré » avant que le serveur l'ait confirmé.
 */
import { useSyncExternalStore } from "react";
import {
  ErreurVoix, voiceClient,
  type EtatMoteur, type VoiceCapability, type VoicePreferences, type VoixServeur,
} from "@/services/client";

export type Chargement = "chargement" | "pret" | "erreur";
export type Enregistrement = "inactif" | "en_cours" | "confirme" | "echec";

export interface EtatPrefs {
  prefs: VoicePreferences | null;
  capacites: VoiceCapability[];
  ecoute: VoiceCapability[];
  voixServeur: VoixServeur[];
  moteurs: EtatMoteur[];
  /** Moteurs qui créent des voix (Qwen3-TTS) — pour les diagnostics. */
  moteursCreation: EtatMoteur[];
  chargement: Chargement;
  erreurChargement: string;
  enregistrement: Enregistrement;
  erreurEnregistrement: string;
}

type Changements = Partial<Omit<VoicePreferences, "revision">>;

/** Laisser passer une rafale (curseur glissé) sans une requête par pixel. */
export const DELAI_ENVOI_MS = 300;

const initial = (): EtatPrefs => ({
  prefs: null, capacites: [], ecoute: [], voixServeur: [], moteurs: [], moteursCreation: [],
  chargement: "chargement", erreurChargement: "",
  enregistrement: "inactif", erreurEnregistrement: "",
});

let etat: EtatPrefs = initial();
const abonnes = new Set<() => void>();
let enAttente: Changements = {};
let minuteur: ReturnType<typeof setTimeout> | null = null;
let envoiEnCours: Promise<void> | null = null;
let chargementEnCours: Promise<void> | null = null;

function poser(partiel: Partial<EtatPrefs>): void {
  etat = { ...etat, ...partiel };
  abonnes.forEach((f) => f());
}

const aDesChangements = () => Object.keys(enAttente).length > 0;

/** Lire l'état du serveur. Les modifications non encore envoyées restent
 *  par-dessus : recharger ne doit pas faire sauter un curseur en cours. */
export function charger(): Promise<void> {
  if (chargementEnCours) return chargementEnCours;
  chargementEnCours = (async () => {
    try {
      const r = await voiceClient.state();
      poser({
        prefs: { ...r.preferences, ...enAttente },
        capacites: r.capacites ?? [], ecoute: r.ecoute ?? [],
        voixServeur: r.voix_serveur ?? [], moteurs: r.moteurs ?? [], moteursCreation: r.moteurs_creation ?? [],
        chargement: "pret", erreurChargement: "",
      });
    } catch (e) {
      // Pas de valeurs par défaut inventées : sans état serveur, aucune
      // modification n'est envoyée (elle écraserait des réglages inconnus).
      poser({ chargement: "erreur", erreurChargement: e instanceof Error ? e.message : String(e) });
    } finally {
      chargementEnCours = null;
    }
  })();
  return chargementEnCours;
}

/** Modifier un ou plusieurs réglages : visible tout de suite, envoyé ensuite. */
export function modifier(changements: Changements): void {
  if (!etat.prefs) return;
  enAttente = { ...enAttente, ...changements };
  poser({
    prefs: { ...etat.prefs, ...changements },
    enregistrement: "en_cours", erreurEnregistrement: "",
  });
  if (minuteur) clearTimeout(minuteur);
  minuteur = setTimeout(() => { minuteur = null; void envoyer(); }, DELAI_ENVOI_MS);
}

/** Envoyer maintenant ce qui attend — appelé aussi pour « Réessayer ». */
export function envoyer(): Promise<void> {
  if (minuteur) { clearTimeout(minuteur); minuteur = null; }
  if (envoiEnCours) return envoiEnCours;
  envoiEnCours = (async () => {
    let dejaRelu = false;
    // Une seule requête à la fois : celles-ci partent dans l'ordre où l'on a
    // modifié, et la réponse de l'une ne peut pas doubler celle de la suivante.
    while (aDesChangements() && etat.prefs) {
      const lot = enAttente;
      enAttente = {};
      try {
        const r = await voiceClient.savePreferences(lot, etat.prefs.revision);
        // Les modifications arrivées pendant la requête restent affichées :
        // la réponse ne porte que ce qui était parti.
        poser({ prefs: { ...r.preferences, ...enAttente } });
        poser({ enregistrement: aDesChangements() ? "en_cours" : "confirme", erreurEnregistrement: "" });
      } catch (e) {
        enAttente = { ...lot, ...enAttente };
        if (e instanceof ErreurVoix && e.statut === 409 && !dejaRelu) {
          // Modifié ailleurs entre-temps : relire le serveur, puis renvoyer
          // la même modification sur sa version.
          dejaRelu = true;
          await charger();
          continue;
        }
        poser({
          enregistrement: "echec",
          erreurEnregistrement: e instanceof ErreurVoix && e.statut === 409
            ? "Les réglages ont changé ailleurs : rechargés, réessaie."
            : e instanceof ErreurVoix && e.statut === 500
              ? "Le serveur n'a pas pu enregistrer les réglages."
              : "Le serveur n'a pas répondu : réglages non enregistrés.",
        });
        return;
      }
    }
  })().finally(() => {
    envoiEnCours = null;
    // Une modification arrivée entre la dernière vérification de la boucle et
    // ici ne doit pas attendre la suivante pour partir.
    if (aDesChangements() && !minuteur && etat.enregistrement !== "echec") void envoyer();
  });
  return envoiEnCours;
}

/** Retenter après un échec : la modification n'a pas été perdue. */
export function reessayer(): Promise<void> {
  if (etat.chargement === "erreur") return charger();
  return envoyer();
}

export function lireEtat(): EtatPrefs { return etat; }

function abonner(f: () => void): () => void {
  abonnes.add(f);
  return () => { abonnes.delete(f); };
}

/** Le hook que tous les composants vocaux utilisent. Charge au premier usage. */
export function useVoicePrefs(): EtatPrefs & {
  modifier: typeof modifier; reessayer: typeof reessayer; recharger: typeof charger;
} {
  const e = useSyncExternalStore(abonner, lireEtat, lireEtat);
  if (e.chargement === "chargement" && !chargementEnCours && e.prefs === null) void charger();
  return { ...e, modifier, reessayer, recharger: charger };
}

/** Pour les tests : repartir d'un état vierge. */
export function reinitialiser(): void {
  if (minuteur) clearTimeout(minuteur);
  minuteur = null; enAttente = {}; envoiEnCours = null; chargementEnCours = null;
  etat = initial();
  abonnes.forEach((f) => f());
}
