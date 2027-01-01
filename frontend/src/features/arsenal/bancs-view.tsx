"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Bouton } from "@/components/braise";
import { Deux, Repli } from "@/features/atelier/pieces";
import { nomModele } from "@/lib/noms";
import { BenchmarksCatalogue, DetailCampagne, DetailModele } from "./bancs-detail";
import { CampagnesPassees, LancerCampagne, useLancement } from "./bancs-lancer";
import { AuMatin, BancsDeNuit } from "./bancs-nuit";
import { BancsMatrice } from "./bancs-matrice";
import { BancRoles } from "./banc-roles";
import nuees from "./nuee-modeles.module.css";

/** Arsenal › Bancs d'essai — les rôles, leur modèle et de quoi l'opposer à un autre (`banc-roles.tsx`). L'ancien banc attend, replié,
 *  avec son historique : 26 de ses 35 campagnes de rôle n'étaient jamais arrivées au bout (2026-12-24). */
export function BancsView() {
  return (
    <div className="space-y-6">
      <BancRoles entre={(v) => <div className={nuees.cartes}><BancsDeNuit v={v} /><AuMatin v={v} /></div>} />
      <Repli titre="Ancien banc et ses mesures" note="il ne conseille plus rien"><AncienBanc /></Repli>
    </div>
  );
}

/** À gauche ce que les modèles ont prouvé, à droite de quoi en mesurer un. Ouvrir un modèle ou une
 *  mesure passée remplace l'écran, avec un retour : quatre zones se partageaient la page (audit du 2026-12-23), et la réponse
 *  à un clic s'affichait sous une matrice de 500 cases. Les scores viennent de `/models/qualification/synthese`. */

type Vue = { genre: "resultats" } | { genre: "modele"; modele: string; role?: string } | { genre: "campagne"; id: string };

export function AncienBanc() {
  const l = useLancement();
  const [vue, setVue] = useState<Vue>({ genre: "resultats" });
  // Le formulaire renvoie ici quand une licence manque : la clé remonte le repli, ouvert.
  const [epreuves, setEpreuves] = useState(0);
  const retour = () => setVue({ genre: "resultats" });

  if (vue.genre === "modele") {
    return (
      <Fouille key={vue.modele} onRetour={retour}>
        <DetailModele modele={vue.modele} role={vue.role}
          onMesurer={() => { l.setModele(vue.modele); retour(); }} />
      </Fouille>
    );
  }
  if (vue.genre === "campagne") return <Fouille key={vue.id} onRetour={retour}><DetailCampagne id={vue.id} /></Fouille>;
  return (
    <div className="space-y-6">
      <Deux>
        <section aria-label="Résultats"><BancsMatrice onModele={(modele, role) => setVue({ genre: "modele", modele, role })} /></section>
        <LancerCampagne l={l} onOuvrir={(id) => setVue({ genre: "campagne", id })} onVoirBenchmarks={() => setEpreuves((n) => n + 1)} />
      </Deux>
      <div>
        <Repli titre="Mesures passées"><CampagnesPassees modele={l.modele} nom={nomModele(l.modele)} onOuvrir={(id) => setVue({ genre: "campagne", id })} /></Repli>
        <Repli key={epreuves} ouvert={epreuves > 0} titre="Épreuves, licences et préparation"><BenchmarksCatalogue modele={l.modele} /></Repli>
      </div>
    </div>
  );
}

/** Un détail prend la place de la liste ; le clavier suit (le bouton cliqué vient de disparaître). */
function Fouille({ children, onRetour }: { children: ReactNode; onRetour: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.focus({ preventScroll: true }); }, []);
  return (
    <div ref={ref} tabIndex={-1} className="space-y-4 outline-none">
      <Bouton petit variante="f" onClick={onRetour}>← Retour aux résultats</Bouton>
      {children}
    </div>
  );
}
