import type { JourDTO } from "@/services/client";

const JOURS = ["dimanche", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"];

/** « dentiste mardi à 15h30 » : le jour et l'heure se lisent dans la phrase, au lieu de deux champs de plus à régler.
 *  Seuls les jours de la semaine affichée comptent ; ce qui n'est pas reconnu reste dans le titre. */
export function lireSaisie(texte: string, jours: JourDTO[], aujourdhui: string): { titre: string; jour?: string; heure?: string } {
  let reste = ` ${texte} `, jour: string | undefined, heure: string | undefined;
  const retirer = (motif: RegExp) => { const m = reste.match(motif); if (m) reste = reste.replace(m[0], " "); return m; };
  const h = retirer(/\s(?:à|a|vers|dès)?\s*([01]?\d|2[0-3])\s?(?:h|:)\s?([0-5]\d)?(?=\s)/i) ?? null;
  if (h) heure = `${h[1].padStart(2, "0")}:${h[2] ?? "00"}`;
  else if (retirer(/\s(?:à\s)?midi(?=\s)/i)) heure = "12:00";
  const relatif = retirer(/\s(aujourd['’]hui|ce soir|après-demain|demain)(?=\s)/i)?.[1].toLowerCase();
  if (relatif) {
    const d = new Date(`${aujourdhui}T12:00`);
    d.setDate(d.getDate() + (relatif === "demain" ? 1 : relatif === "après-demain" ? 2 : 0));
    jour = jours.find((j) => j.date === `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`)?.date;
    if (relatif === "ce soir" && !heure) heure = "19:00";
  } else {
    const nom = retirer(new RegExp(`\\s(?:le\\s)?(${JOURS.join("|")})(?=\\s)`, "i"))?.[1].toLowerCase();
    if (nom) jour = jours.find((j) => new Date(`${j.date}T12:00`).getDay() === JOURS.indexOf(nom))?.date;
  }
  return { titre: reste.replace(/\s+/g, " ").trim(), jour, heure };
}

/** Les dîners de la semaine passée qui rempliraient des soirs encore vides, jour pour jour. */
export function dinersARepasser(jours: JourDTO[], avant: JourDTO[] | undefined): { date: string; plat: string }[] {
  return jours.flatMap((j, i) => {
    const plat = avant?.[i]?.repas?.plat;
    return plat && !j.repas?.plat ? [{ date: j.date, plat }] : [];
  });
}
