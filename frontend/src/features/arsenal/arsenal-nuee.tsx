"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Bouton } from "@/components/braise";
import { EnCeMoment } from "@/components/en-ce-moment";
import { AllerAuTableau } from "@/features/atelier/canevas";
import { useMonitoringResources, useSystemModelRoles } from "@/hooks/use-api";
import { useBanc } from "@/hooks/use-banc";
import { useCockpitStore } from "@/hooks/use-store";
import { BancsView } from "./bancs-view";
import { CatalogueView } from "./catalogue-view";
import { nomDe } from "./fiche-modele";
import { ModelesView } from "./modeles-view";
import { carteMemoire, lignesDuRatelier } from "./modeles-logique";
import { auCentre, carteSansModele, essaims, phraseDesRoles } from "./nuee-logique";
import nuees from "./nuee-modeles.module.css";
import { Palette } from "./palette";
import { PIECES, ResteView, type Piece } from "./reste-view";
import { RolesView } from "./roles-view";

const ONGLETS = [["modeles", "Modèles"], ["catalogue", "Catalogue"], ["roles", "Rôles"], ["bancs", "Bancs"], ["reste", "Le reste"]] as const;
type Onglet = (typeof ONGLETS)[number][0];
const estPiece = (id: string): id is Piece => Object.hasOwn(PIECES, id);

/** L'onglet d'une ancienne adresse, d'un lien ou de la commande rapide : aucun de ces chemins ne se perd. */
export function lieuDe(id: string): { onglet: Onglet; piece: Piece | null } {
  if (estPiece(id)) return { onglet: "reste", piece: id };
  return { onglet: id === "candidats" ? "catalogue" : id === "catalogue" || id === "roles" || id === "bancs" || id === "reste" ? id : "modeles", piece: null };
}

/** L'Arsenal en nuée (maquette validée le 2026-12-28) : chaque modèle est un essaim. Quatre onglets à la place d'un plan de neuf
 *  tableaux ; un seul est monté à la fois, les autres ne lisent rien. */
export function ArsenalView() {
  const activeView = useCockpitStore((s) => s.activeView);
  const [lieu, setLieu] = useState(() => lieuDe(activeView));
  const [palette, setPalette] = useState(false);
  const onglets = useRef<Partial<Record<Onglet, HTMLButtonElement | null>>>({});
  const aller = useCallback((id: string) => setLieu(lieuDe(id)), []);
  useEffect(() => { setLieu(lieuDe(activeView)); }, [activeView]);
  useEffect(() => {
    const touche = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (e.key === "/" && !el?.closest?.("input,textarea,select,[contenteditable=true]")) { e.preventDefault(); setPalette(true); }
      if (e.key === "Escape") setPalette(false);
    };
    window.addEventListener("keydown", touche);
    return () => window.removeEventListener("keydown", touche);
  }, []);

  const flotte = useSystemModelRoles();
  const banc = useBanc().data;
  const ressources = useMonitoringResources();
  const sansModele = carteSansModele(carteMemoire(ressources.data?.gpu)?.occupeGio);
  const nuee = flotte.data ? essaims(lignesDuRatelier(flotte.data.models, flotte.data.roles), nomDe, []) : [];
  const charge = nuee.find((m) => m.tag === auCentre(nuee));
  const mieux = (banc?.roles ?? []).filter((r) => r.conseil?.etat === "mieux").length;
  const enFile = (banc?.passes ?? []).filter((p) => p.statut === "en_attente").length;
  const deNuit = (banc?.passes ?? []).some((p) => p.genre === "profil" && (p.statut === "en_attente" || p.statut === "en_cours"));
  const compte: Partial<Record<Onglet, string>> = {
    ...(mieux ? { roles: String(mieux) } : {}), ...(banc?.active ? { bancs: "en cours" } : enFile ? { bancs: `${enFile} en attente` } : {}),
  };
  const clavier = (e: React.KeyboardEvent) => {
    const pas = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!pas) return;
    const i = ONGLETS.findIndex(([o]) => o === lieu.onglet), suivant = ONGLETS[(i + pas + ONGLETS.length) % ONGLETS.length][0];
    aller(suivant);
    onglets.current[suivant]?.focus();
    e.preventDefault();
  };
  const versLaNuit = () => { aller("bancs"); window.setTimeout(() => document.getElementById("bancs-de-nuit")?.scrollIntoView({ block: "start", behavior: "smooth" }), 60); };

  return (
    <AllerAuTableau.Provider value={aller}>
      <div className={nuees.page} data-testid="arsenal">
        <header className={nuees.tete}>
          <h1>
            {flotte.data ? (charge ? `${charge.nom} est sur la carte.` : sansModele === "occupee" ? "La carte est occupée par autre chose." : sansModele === "libre" ? "La carte est libre." : "Aucun modèle chargé.") : flotte.isError ? "Les modèles ne se lisent pas." : "Lecture des modèles…"}{" "}
            <em>{phraseDesRoles(banc)}</em>
          </h1>
          <Bouton variante="p" onClick={versLaNuit}>{deNuit ? "Voir les bancs de cette nuit" : "Lancer les bancs cette nuit"}</Bouton>
        </header>
        <div className={nuees.onglets} role="tablist" aria-label="Arsenal" onKeyDown={clavier}>
          {ONGLETS.map(([id, nom]) => (
            <button key={id} type="button" role="tab" id={`arsenal-${id}`} aria-selected={lieu.onglet === id} aria-controls="arsenal-volet" tabIndex={lieu.onglet === id ? 0 : -1}
              ref={(el) => { onglets.current[id] = el; }} onClick={() => aller(id)}>{nom}{compte[id] ? <small>{compte[id]}</small> : null}</button>
          ))}
        </div>
        <section id="arsenal-volet" role="tabpanel" aria-labelledby={`arsenal-${lieu.onglet}`} className="min-w-0">
          {lieu.onglet === "modeles" ? <div className="space-y-5"><EnCeMoment /><ModelesView /></div> : lieu.onglet === "catalogue" ? <CatalogueView /> : lieu.onglet === "roles" ? <RolesView /> : lieu.onglet === "bancs" ? <BancsView />
            : <ResteView piece={lieu.piece} onOuvrir={(p) => setLieu({ onglet: "reste", piece: p })} onPalette={() => setPalette(true)} />}
        </section>
      </div>
      {palette && <Palette noeuds={[...ONGLETS.slice(0, -1).map(([id, titre]) => ({ id, titre })), ...(Object.keys(PIECES) as Piece[]).map((id) => ({ id, titre: PIECES[id].titre }))]}
        onAller={aller} onFermer={() => setPalette(false)} />}
    </AllerAuTableau.Provider>
  );
}
