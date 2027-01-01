"use client";

import { memo, useEffect, useRef, useState, type ReactNode } from "react";
import { FORMES_NUEE, POSTURES, type EtatOperateur, type FormeNuee } from "@/lib/operateur-etats";

export { POSTURES };
export type { EtatOperateur };

/**
 * L'opérateur — la Nuée, Hermès en braises, à la place du robot 3D (2026-12-24).
 *
 * C'est la même figure que Jarvis et le fond du chat (`mobile/js/figure.js`), chargée par le navigateur et non empaquetée.
 * Le contrat n'a pas bougé : `EtatOperateur`, `POSTURES` et le composant `Operateur`.
 *
 * * **Aucune animation ne s'arrête avant sa tâche** : le composant joue l'état qu'on lui donne tant qu'on ne lui en donne pas
 *   un autre. C'est `use-operateur` qui décide quand une tâche finit.
 * * **Il ne casse rien s'il ne peut pas rendre** : sans WebGL, contexte perdu ou porte mobile fermée, une carte fixe donne le
 *   libellé et la teinte.
 * * **`memo`** : le Cockpit rafraîchit sa télémétrie à la seconde ; la figure ne se recrée pas à chaque relevé.
 */
export interface OperateurProps {
  etat: EtatOperateur;
  /** Largeur en pixels. La hauteur suit le rapport 560 × 640. */
  taille?: number;
  className?: string;
  /** Une forme plus précise que celle de l'état, quand l'appelant en sait plus. */
  forme?: FormeNuee;
  /** Ce qui se montre quand la carte graphique ne peut pas la dessiner. À défaut, le logo et le libellé. */
  repli?: ReactNode;
  /** Voir `figure()` : lu une fois, au montage. */
  reglages?: ReglagesFigure;
}

export interface ReglagesFigure { cote?: number; px?: number; repos?: number; actif?: number; gel?: () => boolean }

type Figure = { imposer(forme: string | null): void; detruire(): void };
const MODULE_FIGURE = "/mobile/js/figure.js";
/** Sur un thème clair, le noir de la figure devient du blanc qui se fond dans la page. */
export function fondClair(couleur: string): boolean {
  const [r, v, b] = couleur.match(/[\d.]+/g)?.slice(0, 3).map(Number) ?? [0, 0, 0];
  return r * 0.299 + v * 0.587 + b * 0.114 > 140;
}

const SILENCE = () => ({ graves: 0, medium: 0, aigus: 0, parle: false });

function OperateurBrut({ etat, taille = 228, className = "", forme: voulue, repli: secours, reglages }: OperateurProps) {
  const p = POSTURES[etat] ?? POSTURES.repos;
  const forme = voulue ?? FORMES_NUEE[etat] ?? "repos";
  const cadre = useRef<HTMLDivElement>(null);
  const vivante = useRef<Figure | null>(null);
  // Le module arrive après coup : la figure part de l'état du moment, pas de celui du montage.
  const derniere = useRef(forme);
  derniere.current = forme;
  const reglagesDuMontage = useRef(reglages);
  const [repli, setRepli] = useState(false);
  const [clair, setClair] = useState(false);

  useEffect(() => {
    let abandon = false;
    const place = cadre.current;
    // Le thème Omarchy change sans recharger la page : une barre toujours affichée doit le suivre.
    const lireFond = () => setClair(fondClair(getComputedStyle(document.body).backgroundColor));
    lireFond();
    const suivi = setInterval(lireFond, 5000);
    void import(/* webpackIgnore: true */ MODULE_FIGURE).then(({ figure }) => {
      if (abandon || !place) return;
      vivante.current = figure(place, SILENCE, () => { if (!abandon) setRepli(true); }, reglagesDuMontage.current) as Figure;
      vivante.current.imposer(derniere.current);
    }).catch(() => { if (!abandon) setRepli(true); });
    return () => {
      abandon = true;
      clearInterval(suivi);
      vivante.current?.detruire();
      vivante.current = null;
    };
  }, []);

  useEffect(() => { vivante.current?.imposer(forme); }, [forme]);

  return (
    <div
      className={`operateur-3d ${className}`}
      style={{ ["--corps" as string]: p.teinte, width: taille, maxWidth: "100%" }}
      role="img"
      aria-label={`Opérateur Hermes — ${p.libelle}`}
      data-etat={etat}
    >
      {repli ? secours ?? (
        <div className="operateur-repli">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/hermes-os-logo.png" alt="" width={72} height={72} />
          <span>{p.libelle}</span>
        </div>
      ) : (
        <div ref={cadre} className="operateur-3d-cadre" data-clair={clair ? "oui" : undefined} />
      )}
    </div>
  );
}

export const Operateur = memo(OperateurBrut);
