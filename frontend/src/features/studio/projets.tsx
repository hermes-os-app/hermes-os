"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { studioClient } from "@/services/api/studio";
import { champ, Erreur } from "./champs";

export { useProjetCourant } from "./projet-courant";

/**
 * Les rendus rangés par projet (2026-12-12, demande de l'opérateur) : le projet courant, que reçoivent les nouveaux
 * plans, et le choix d'un projet. Le projet courant vit dans ce navigateur ; chaque plan garde le sien dans la file.
 */
export function useProjets() {
  return useQuery({ queryKey: ["studio", "projets"], queryFn: () => studioClient.projets(), staleTime: 15000 });
}

/** Un projet supprimé restait retenu par ce navigateur, et tout l'écran était grisé (2026-12-17). Seulement à l'arrivée de la
 *  liste : un projet qu'on vient de créer n'y est pas encore. */
export function useProjetDisparu(valeur: string, onChange: (p: string) => void) {
  const { data } = useProjets();
  useEffect(() => {
    if (data && valeur && valeur !== "-" && !data.projets.some((p) => p.nom === valeur)) onChange("");
  }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
}

/** Un projet parmi ceux du disque ; `tous` ajoute « Tous » (filtre) et « Sans projet » vaut `-` dans ce cas. */
export function ChoixProjet({ valeur, onChange, label, tous = false }: {
  valeur: string; onChange: (p: string) => void; label: string; tous?: boolean;
}) {
  const { data } = useProjets();
  useProjetDisparu(valeur, onChange);
  return (
    <select aria-label={label} value={valeur} onChange={(e) => onChange(e.target.value)} className={`${champ} max-w-[200px]`}>
      {tous && <option value="">Tous les projets</option>}
      <option value={tous ? "-" : ""}>Sans projet</option>
      {data?.projets.map((p) => <option key={p.nom} value={p.nom}>{p.nom}</option>)}
    </select>
  );
}

/** Créer un projet, ou renommer celui qui est choisi (son dossier et les chemins de ses recettes). */
export function GestionProjets({ choisi, onChoisir, sansCreer }: { choisi: string; onChoisir: (p: string) => void; sansCreer?: boolean }) {
  const qc = useQueryClient();
  const [mode, setMode] = useState<"" | "creer" | "renommer">("");
  const [nom, setNom] = useState("");
  const action = useMutation({
    mutationFn: () => (mode === "renommer" ? studioClient.renommerProjet(choisi, nom.trim()) : studioClient.creerProjet(nom.trim())),
    onSuccess: (r) => {
      if (!r.success || !r.nom) return;
      onChoisir(r.nom); setMode(""); setNom("");
      void qc.invalidateQueries({ queryKey: ["studio"] });
    },
  });
  const renommable = choisi && choisi !== "-";
  if (!mode) {
    return (
      <span className="flex gap-1">
        {!sansCreer && <Bouton onClick={() => { setMode("creer"); setNom(""); }}>Nouveau projet</Bouton>}
        {renommable && <Bouton petit onClick={() => { setMode("renommer"); setNom(choisi); }}>Renommer</Bouton>}
      </span>
    );
  }
  return (
    <span className="flex flex-wrap items-center gap-1">
      <input aria-label={mode === "creer" ? "Nom du nouveau projet" : "Nouveau nom du projet"} value={nom} autoFocus
        onChange={(e) => setNom(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && nom.trim()) action.mutate(); }}
        className={`${champ} w-[160px]`} />
      <Bouton petit variante="p" disabled={!nom.trim() || action.isPending} onClick={() => action.mutate()}>
        {mode === "creer" ? "Créer" : "Renommer"}</Bouton>
      <Bouton petit onClick={() => setMode("")}>Annuler</Bouton>
      <Erreur texte={action.data && !action.data.success ? action.data.error : action.error?.message} />
    </span>
  );
}
