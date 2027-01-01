/** « il y a 3 h », depuis une date en secondes ou en ISO. */
export function ilYA(quand: number | string, maintenant = Date.now()): string {
  const s = typeof quand === "number" ? quand : Date.parse(quand) / 1000;
  if (!Number.isFinite(s)) return "";
  const min = Math.max(0, Math.round((maintenant / 1000 - s) / 60));
  if (min < 2) return "à l'instant";
  if (min < 60) return `il y a ${min} min`;
  if (min < 48 * 60) return `il y a ${Math.round(min / 60)} h`;
  return `il y a ${Math.round(min / 1440)} jours`;
}
