"use client";

import { useEffect, useRef, useState } from "react";

import { Operateur, type ReglagesFigure } from "@/components/operateur";
import { braise, formeDuRail, gesteDe, type Braise, type Geste } from "@/components/braise/gestes-nuee";
import { alea, animer, mouvementCoupe, toileDe } from "@/components/braise/horloge-points";
import { teintes } from "@/components/braise/points";
import { useOperateur } from "@/hooks/use-operateur";
import { useTelephone } from "@/hooks/use-telephone";
import { useCockpitStore } from "@/hooks/use-store";
import type { TravailModele } from "@/hooks/use-travaux-modeles";
import { nomModele } from "@/lib/noms";

const COLONNES = 52;
const LIGNES = 78;
/** Capture de la Nuée réduite à un point par pixel : le repli, quand la carte graphique ne peut pas dessiner la vraie. */
const CAPTURE = "data:image/jpeg;base64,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";

type Grain = Braise & { gris: boolean };
let grains: Promise<Grain[]> | null = null;

function lireLaNuee(): Promise<Grain[]> {
  return grains ??= new Promise((rendre) => {
    const image = new Image();
    image.onload = () => {
      const lecture = document.createElement("canvas");
      lecture.width = COLONNES;
      lecture.height = LIGNES;
      const y = lecture.getContext("2d", { willReadFrequently: true });
      const o: Grain[] = [];
      if (y) {
        y.drawImage(image, 0, 0);
        const d = y.getImageData(0, 0, COLONNES, LIGNES).data;
        for (let k = 0; k < COLONNES * LIGNES; k++) {
          const [rouge, vert, bleu] = [d[k * 4], d[k * 4 + 1], d[k * 4 + 2]];
          const l = (rouge * 0.5 + vert * 0.4 + bleu * 0.1) / 255;
          if (l > 0.16) o.push({ i: k % COLONNES, j: Math.floor(k / COLONNES), l, z: alea(k) * 2 - 1, gris: Math.abs(rouge - bleu) < 40 });
        }
      }
      rendre(o);
    };
    image.src = CAPTURE;
  });
}

/** Les braises de la Nuée jouant un geste. D'un geste au suivant, elle passe en fondu : un saut se lirait comme un défaut. */
function Toile({ geste }: { geste: Geste }) {
  const toile = useRef<HTMLCanvasElement>(null);
  const precedent = useRef<Geste>("repos");
  useEffect(() => {
    const c = toile.current;
    if (!c) return;
    let fini = false, arreter = () => { };
    void lireLaNuee().then((points) => {
      if (fini) return;
      const avant = precedent.current, debut = performance.now();
      precedent.current = geste;
      arreter = animer((instant) => {
        const d = toileDe(c);
        if (!d) return 1000;
        const t = teintes(c), s = instant / 1000, part = instant ? Math.min(1, (instant - debut) / 700) : 1;
        for (const p of points) {
          const n = braise(geste, p, s);
          if (part < 1) { const v = braise(avant, p, s); for (let k = 0; k < 4; k++) n[k] = v[k] + (n[k] - v[k]) * part; }
          const [e, dx, dy, a] = n;
          const eteint = e <= 0.02, m = p.l * 0.5 + e * 0.62;
          d.x.globalAlpha = eteint && geste !== "repos" && geste !== "fini" ? a * 0.55 : a;
          d.x.fillStyle = eteint ? (p.gris ? (p.l > 0.45 ? t.vide : t.faible) : p.l > 0.5 ? t.vive : t.faible) : m > 0.82 ? t.chaude : m > 0.36 ? t.vive : t.faible;
          d.x.fillRect(1 + p.i * 2.5 + dx, p.j * 2.22 + dy, 1.7, 1.7);
        }
        d.x.globalAlpha = 1;
        // Au repos, une image toutes les 5 s : assez pour suivre un changement de thème, sans rien animer.
        return geste === "repos" && part >= 1 ? 5000 : 50;
      });
    });
    return () => { fini = true; arreter(); };
  }, [geste]);
  return <canvas ref={toile} className={`b-nuee ${geste === "repos" ? "" : "vive"} ${geste === "defaut" ? "defaut" : ""}`} aria-hidden="true" data-geste={geste} />;
}

/**
 * La vraie Nuée à la taille de la barre (2026-12-30). Jusque-là la barre rejouait la capture ci-dessus, floue et sans les formes de Jarvis,
 * par crainte du coût d'une seconde scène : mesuré sur la RX 6800, il est de 30 Mo et d'environ 1 % de la carte. Quatre fois moins de braises que
 * Jarvis, deux pixels par point pour qu'elles restent nettes, et rien ne bouge pendant un rendu du Studio ni avec les animations réduites.
 */
const DANS_LA_BARRE: ReglagesFigure = { cote: 160, px: 2, repos: 15, actif: 30, gel: mouvementCoupe };

const ETATS = { attend: "attend la carte", reserve: "chargé, prêt", refuse: "carte refusée" } as const;

/** « 40 s », « 12 min », « 2 h 05 » : la barre n'a pas la place d'une seconde de plus. */
export function depuisQuand(s: number): string {
  if (s < 60) return `${Math.max(0, Math.round(s))} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  return `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`;
}

/** La Nuée en bas de la barre des lieux : elle fait ce que fait le modèle, où qu'il travaille, et dit où le regarder. */
export function NueeRail({ travaux }: { travaux: TravailModele[] }) {
  const operateur = useOperateur();
  const telephone = useTelephone();
  const aller = useCockpitStore((s) => s.setActiveView);
  const [maintenant, setMaintenant] = useState(() => Date.now() / 1000);
  const t = travaux[0];
  useEffect(() => {
    if (!t) return;
    setMaintenant(Date.now() / 1000);
    const h = setInterval(() => setMaintenant(Date.now() / 1000), 5000);
    return () => clearInterval(h);
  }, [t]);
  const geste = gesteDe(operateur.etat, travaux);
  const duree = t?.depuis ? depuisQuand(maintenant - t.depuis) : "";
  const dit = !t ? "" : t.etat === "calcule" ? duree : ETATS[t.etat];
  return (
    <div className="b-nuee-place">
      {t ? (
        <button type="button" className="b-nuee-dit" onClick={() => aller(t.vue)}
          title={travaux.map((w) => `${w.nom} : ${nomModele(w.modele)}, ${w.etat !== "calcule" ? ETATS[w.etat] : `au travail${w.depuis ? ` depuis ${depuisQuand(maintenant - w.depuis)}` : ""}`}${w.raison ? ` (${w.raison})` : ""}`).join("\n")}>
          <b>{t.nom}{travaux.length > 1 ? ` +${travaux.length - 1}` : ""}</b>
          <span>{nomModele(t.modele)}</span>
          <span>{dit}</span>
        </button>
      ) : operateur.etat !== "repos" ? <p className="b-nuee-dit"><b>{operateur.libelle}</b></p> : null}
      {/* Au téléphone, la barre ne montre pas la Nuée : ne pas ouvrir une scène 3D cachée. */}
      {telephone ? null : (
        <Operateur etat={operateur.etat} forme={formeDuRail(operateur.etat, operateur.signal, travaux)} taille={132}
          reglages={DANS_LA_BARRE} repli={<Toile geste={geste} />} />
      )}
    </div>
  );
}
