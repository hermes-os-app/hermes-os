"use client";

import { useState } from "react";
import { Bouton } from "@/components/braise";
import { nomRole } from "@/features/atelier/noms";
import { useMonitoringResources, useSystemModelRoles } from "@/hooks/use-api";
import { useAssignerRole, useRetablirRole, useRolesAssignation } from "@/hooks/use-model-overrides";
import { nomModele } from "@/lib/noms";
import type { ResourceStatus } from "@/types/hermes";
import { etSi } from "./chaine-logique";
import { carteMemoire, gioFr, lignesDuRatelier, type CarteMemoire, type LigneModele } from "./modeles-logique";

/** Donner un autre modèle à un rôle : avant, après, et ce que dit la carte. Un rôle servi est un choix réel, jamais sans le
 *  dernier clic. `vers` null = choisir ici (`choisir`), ou rétablir le modèle par défaut (commande rapide). */
export function Rebranchement({ role, de, vers, choisir = false, onFin }: {
  role: string; de?: string | null; vers: string | null; choisir?: boolean; onFin: () => void;
}) {
  const assigner = useAssignerRole();
  const retablir = useRetablirRole();
  const roles = useRolesAssignation();
  const flotte = useSystemModelRoles();
  const ressources = useMonitoringResources() as { data?: ResourceStatus };
  const actuel = (roles.data?.roles ?? []).find((r) => r.role === role);
  const enPlace = de ?? actuel?.model ?? null;
  const defaut = actuel?.model_defaut ?? null;
  const [choix, setChoix] = useState(vers ?? "");
  const cible = choisir ? choix : vers;
  const lignes = lignesDuRatelier(flotte.data?.models ?? [], flotte.data?.roles ?? []);
  const ligne = cible ? lignes.find((l) => l.tag === cible) ?? null : null;
  const enCours = assigner.isPending || retablir.isPending;
  const erreur = assigner.error ?? retablir.error;
  const valider = () => {
    const fin = { onSuccess: onFin };
    if (cible) assigner.mutate({ role, model: cible }, fin); else retablir.mutate(role, fin);
  };
  return (
    <div className="space-y-3 text-corps text-hermes-text" data-testid="rebranchement">
      <h3 className="text-lu font-medium text-hermes-text-bright" title={role}>{choisir && !cible ? "Changer le modèle de" : "Confirmer le changement de"} « {nomRole(role)} »</h3>
      {choisir && (
        <label className="block space-y-1.5">
          <span>Nouveau modèle</span>
          <select className="b-champ w-full" value={choix} onChange={(e) => setChoix(e.target.value)}>
            <option value="">Choisis un modèle</option>
            {lignes.filter((l) => l.modele && l.tag !== enPlace).map((l) => (
              <option key={l.tag} value={l.tag}>{l.alias ?? nomModele(l.tag)}{l.tag === defaut ? " (par défaut)" : ""}</option>
            ))}
          </select>
        </label>
      )}
      {(cible || !choisir) && (
        <p title={`${enPlace ?? "?"} → ${cible ?? defaut ?? "?"}`}>
          {nomModele(enPlace)} → <b className="font-medium text-hermes-gold">{cible ? nomModele(cible) : `${defaut ? nomModele(defaut) : "le modèle"} (par défaut)`}</b>
        </p>
      )}
      {ligne && <EtSiTexte l={ligne} carte={carteMemoire(ressources.data?.gpu)} />}
      <p className="text-hermes-muted">Ça vaut tout de suite, pour l&apos;assistant et les missions. Tu pourras revenir au modèle par défaut.</p>
      {erreur && <p role="alert" className="text-hermes-alarm">Refusé : {erreur instanceof Error ? erreur.message : String(erreur)}</p>}
      <div className="flex flex-wrap gap-2">
        <Bouton variante="p" petit disabled={enCours || (choisir && !cible)} onClick={valider}>{cible || choisir ? "Changer de modèle" : "Rétablir"}</Bouton>
        <Bouton variante="f" petit onClick={onFin}>Annuler</Bouton>
      </div>
    </div>
  );
}

/** « Et si je chargeais ce modèle ? », dit en une phrase. */
export function EtSiTexte({ l, carte }: { l: LigneModele; carte: CarteMemoire | null }) {
  const v = etSi(l, carte);
  const nom = l.alias ?? nomModele(l.tag);
  const texte = v.genre === "resident" ? `${nom} est déjà chargé.`
    : v.genre === "inconnu" ? `Impossible de dire si ${nom} tiendrait : ${v.raison}.`
    : v.genre === "tient" ? `${nom} tiendrait : il prend ${gioFr(v.besoin)} Gio, il en reste ${gioFr(v.place)}.`
    : `${nom} ne tiendrait pas : il prend ${gioFr(v.besoin)} Gio, il en reste ${gioFr(v.place)}. Il faudrait d'abord décharger un modèle.`;
  return <p className="border-l-2 border-hermes-gold pl-3 text-corps text-hermes-text" data-testid="et-si">{texte}</p>;
}
