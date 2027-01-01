import type { Forme } from "@/components/braise/essaim";

import type { Activite } from "./orbe-allures";

/** La forme que prend l'essaim pour chaque activité. À part de `orbe-allures.ts`, que le téléphone charge tel quel. */
const FORMES: Record<Activite, Forme> = {
  repos: "travail", chargement: "travail", routage: "modele", vision: "image", raisonnement: "pense", lecture: "lit",
  recherche: "cherche", ecriture_fichier: "modifie", execution: "execute", delegation: "delegue", compactage: "memoire",
  redaction: "modifie", accord: "accord", accorde: "fini", refuse: "defaut", boucle: "defaut", ecoute: "micro",
  transcription: "micro", parole: "micro", memoire: "memoire", verification: "fini", suppression: "fermer",
  erreur: "defaut", interrompu: "arreter",
};

export const formeDActivite = (a: Activite): Forme => FORMES[a];
