"use client";

import type { OccupationStation } from "./modele";

/** La chaîne en 2D : la vue par défaut, et le repli de la scène 3D
 *  (WebGL absent, contexte perdu, mouvement réduit). Même données.
 *  Une étape sans travail n'a rien à montrer : elle est nommée en bas, sur une ligne, plutôt qu'en
 *  carte « vide » (six cartes vides cachaient la seule qui travaillait). */
export function StationsPlan({ stations, onChoisir }: {
  stations: OccupationStation[];
  onChoisir: (id: string) => void;
}) {
  const numerotees = stations.map((s, i) => ({ ...s, rang: i + 1 }));
  const occupees = numerotees.filter((s) => s.travaux.length > 0);
  const libres = numerotees.filter((s) => s.travaux.length === 0);
  return (
    <div className="space-y-3">
      {occupees.length > 0 && (
        <ol className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))" }} aria-label="Étapes de fabrication occupées">
          {occupees.map((s) => (
            <li key={s.id} className="tuile min-h-[96px]">
              <div className="text-corps font-medium text-hermes-text-bright">{s.rang}. {s.label}</div>
              <ul className="mt-2 space-y-1">
                {s.travaux.map((t) => (
                  <li key={t.id}>
                    <button
                      type="button"
                      onClick={() => onChoisir(t.id)}
                      className={`min-h-8 w-full truncate text-left text-corps ${t.bloque ? "text-hermes-alarm" : t.attente ? "text-hermes-gold" : "text-hermes-text"}`}
                      title={t.titre}
                    >
                      <span aria-hidden="true">{t.enCours ? "▶ " : t.bloque ? "■ " : t.attente ? "◆ " : "· "}</span>
                      {t.titre}
                      <span className="sr-only">{t.enCours ? ", en cours" : t.bloque ? ", bloqué" : t.attente ? ", attend ton accord" : ""}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ol>
      )}
      {libres.length > 0 && (
        <p className="text-corps text-hermes-muted">
          {occupees.length === 0 ? "La chaîne est libre. Un travail passe par : " : "Étapes libres : "}
          {libres.map((s) => `${s.rang}. ${s.label}`).join(" · ")}
        </p>
      )}
    </div>
  );
}
