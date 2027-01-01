"use client";

import { useCockpitStore } from "@/hooks/use-store";
import { useTravauxModeles, type TravailModele } from "@/hooks/use-travaux-modeles";
import { nomModele } from "@/lib/noms";

const ETAT: Record<TravailModele["etat"], string> = {
  calcule: "travaille", attend: "attend la carte", refuse: "refusé", reserve: "prêt",
};

/** Ce qui occupe les modèles en ce moment, d'où que ça vienne : un banc lancé par une autre session, une routine, une
 *  conversation. L'Arsenal annonçait « Aucun modèle chargé » et l'Atelier « Rien ne tourne » pendant un banc de deux heures
 *  (2026-12-26). `sauf` retire le lieu où l'on est déjà ; `note` dit ce que cela change ici. */
export function EnCeMoment({ sauf, note }: { sauf?: string; note?: string }) {
  const travaux = useTravauxModeles().filter((t) => t.lieu !== sauf);
  const aller = useCockpitStore((s) => s.setActiveView);
  if (!travaux.length) return null;
  return (
    <section aria-label="En ce moment" className="space-y-1.5 border-l-2 border-hermes-sodium pl-3">
      {travaux.map((t) => (
        <p key={t.id} className="flex flex-wrap items-baseline gap-x-2 text-corps text-hermes-text">
          <span><b className="font-semibold text-hermes-text-bright">{t.nom}</b> : {nomModele(t.modele)} {ETAT[t.etat]}
            {t.depuis ? ` depuis ${dureeDepuis(t.depuis)}` : ""}{t.raison ? `, ${t.raison}` : ""}</span>
          <button type="button" className="b-lien" onClick={() => aller(t.vue)}>Voir</button>
        </p>
      ))}
      {note && <p className="text-petit text-hermes-muted">{note}</p>}
    </section>
  );
}

/** « moins d'une minute », « 12 min », « 2 h 05 ». */
export function dureeDepuis(debut: number, maintenant = Date.now() / 1000): string {
  const m = Math.floor(Math.max(0, maintenant - debut) / 60);
  if (m < 1) return "moins d'une minute";
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`;
}
