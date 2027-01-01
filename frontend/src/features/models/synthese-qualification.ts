/** Le nom lisible d'un rôle de l'ancien banc (`code_review_v1` : « code review »). Ses recommandations ont disparu le 2026-12-28 :
 *  un seul juge conseille, le banc par niveaux de l'Arsenal. */
export const nomRole = (r: string) => r.replace(/_v1$/, "").replace(/_/g, " ");
