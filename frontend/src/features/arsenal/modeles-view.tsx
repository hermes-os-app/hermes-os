"use client";

/** Arsenal › Modèles — la nuée des modèles et la fiche de celui qu'on touche (maquette validée le 2026-12-28).
 *
 *  Tout vient de l'API : `/system/models` (catalogue, fenêtres, KV, rôles), `/runtime/resources` (occupation physique
 *  mesurée) et `/models/cloud/status` ; les vitesses sont celles du catalogue, datées. Un chiffre non mesuré s'affiche
 *  « non mesuré », jamais 0.
 *  Ce que cet écran ne sait pas faire (charger à la main) est dit en une phrase, pas par un bouton grisé (audit du
 *  2026-12-23, B12). */
import { useMemo, useState } from "react";
import { Bouton, Pt } from "@/components/braise";
import { nomRole } from "@/features/atelier/noms";
import { Repli, Tableau } from "@/features/atelier/pieces";
import { useCloudStatus, useLoadedModels, useMonitoringResources, useSystemModelRoles } from "@/hooks/use-api";
import { useBanc } from "@/hooks/use-banc";
import { useCockpitStore } from "@/hooks/use-store";
import { nomModele, pluriel } from "@/lib/noms";
import type { ResourceStatus } from "@/types/hermes";
import { FicheModele, nomDe } from "./fiche-modele";
import { carteMemoire, gioFr, lignesDuRatelier, type LigneModele } from "./modeles-logique";
import { NueeModeles } from "./nuee-modeles";
import { auCentre, carteSansModele, essaims } from "./nuee-logique";
import nuees from "./nuee-modeles.module.css";

export function ModelesView() {
  const flotte = useSystemModelRoles();
  const ressources = useMonitoringResources() as { data?: ResourceStatus };
  const banc = useBanc();
  const [choix, setChoix] = useState<string | null>(null);

  const lignes = useMemo(
    () => lignesDuRatelier(flotte.data?.models ?? [], flotte.data?.roles ?? []),
    [flotte.data],
  );
  const nuee = useMemo(() => essaims(lignes, nomDe, banc.data?.profils ?? []), [lignes, banc.data?.profils]);
  const carte = carteMemoire(ressources.data?.gpu);
  const selection = lignes.find((l) => l.tag === (choix ?? auCentre(nuee))) ?? lignes[0] ?? null;
  const essaim = nuee.find((m) => m.tag === selection?.tag) ?? null;

  return (
    <div className="space-y-6">
      {flotte.isLoading && <p className="text-corps text-hermes-muted">Lecture des modèles…</p>}
      {flotte.isError && (
        <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text" title="/system/models">
          La liste des modèles est injoignable{flotte.error instanceof Error ? ` (${flotte.error.message})` : ""}.
        </p>
      )}
      {flotte.data && lignes.length === 0 && <p className="text-corps text-hermes-muted">Aucun modèle installé.</p>}
      <Anomalies roles={flotte.data?.roles ?? []} modeles={lignes} sansModele={flotte.data?.roles_sans_modele ?? []} />
      {lignes.length > 0 && (
        <div className={nuees.duo}>
          <div className="min-w-0 space-y-3">
            <NueeModeles modeles={nuee} choisi={selection?.tag ?? null} onChoisir={setChoix}
              occupation={carte?.occupeGio == null ? null : carte.occupeGio / carte.totalGio} sansModele={carteSansModele(carte?.occupeGio)} />
            <p className="text-corps text-hermes-muted" data-testid="occupation">
              {carte?.occupeGio == null ? "L'occupation de la carte n'est pas mesurée pour le moment."
                : `${gioFr(carte.occupeGio)} Gio occupés sur ${gioFr(carte.totalGio)}. Hermes refuse un modèle qui ne tiendrait pas en entier sur la carte.`}
            </p>
          </div>
          <FicheModele ligne={selection} essaim={essaim} banc={banc.data} />
        </div>
      )}
      <Fournisseurs lignes={lignes} />
    </div>
  );
}

/** Un rôle routé vers un modèle absent de la flotte fait échouer une requête
 *  sans bruit : on le dit, plutôt que de le laisser disparaître du râtelier. */
function Anomalies({ roles, modeles, sansModele }: {
  roles: { role: string; model: string; installe: boolean | null }[]; modeles: LigneModele[]; sansModele: string[];
}) {
  const tags = new Set(modeles.map((m) => m.tag));
  const orphelins = roles.filter((r) => r.role && r.model && (!tags.has(r.model) || r.installe === false));
  const vides = sansModele.filter((r) => !orphelins.some((o) => o.role === r));
  if (orphelins.length === 0 && vides.length === 0) return null;
  return (
    <div className="space-y-1 border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text" role="alert">
      {orphelins.map((r) => (
        <p key={r.role} title={`${r.role} : ${r.model}`}>
          « {nomRole(r.role)} » ne peut pas répondre : son modèle, {nomModele(r.model)}, {r.installe === false ? "n'est pas installé" : "n'est plus dans la liste"}.
        </p>
      ))}
      {vides.map((r) => <p key={r} title={r}>« {nomRole(r)} » n&apos;a pas de modèle.</p>)}
    </div>
  );
}

/* ── fournisseurs ───────────────────────────────────────────────────────── */

function Fournisseurs({ lignes }: { lignes: LigneModele[] }) {
  const cloud = useCloudStatus();
  const charges = useLoadedModels();
  const ouvrir = useCockpitStore((s) => s.setActiveView);
  const llama = lignes.filter((l) => l.moteur === "llama.cpp");
  const ollama = lignes.filter((l) => l.moteur === "Ollama");
  const actifs = llama.filter((l) => l.loaded).length;
  const c = cloud.data;
  const cloudEtat = !c ? (cloud.isError ? "illisible" : "lecture…") : !c.configured ? "non configuré" : c.authorized ? "autorisé" : "coupé";
  const cloudDetail = !c ? "" : !c.configured ? "Aucune clé : tout se fait sur ta machine."
    : c.authorized ? `${pluriel(c.catalog_size ?? 0, "modèle gratuit", "modèles gratuits")}, ${c.quota_remaining != null ? `${pluriel(c.quota_remaining, "demande restante", "demandes restantes")} aujourd'hui` : "quota inconnu"}.`
      : c.message;
  const rows: { etat?: "v" | "o"; nom: string; detail: string; droite: string }[] = [
    { etat: actifs ? "v" : undefined, nom: "llama.cpp, sur ta machine", detail: `${pluriel(llama.length, "modèle")}, ${pluriel(actifs, "chargé")}`, droite: actifs ? "actif" : "au repos" },
    { etat: (charges.data?.models?.length ?? 0) > 0 ? "v" : undefined, nom: "Ollama, sur ta machine", detail: ollama.map(nomDe).join(", ") || "aucun service déclaré", droite: pluriel(ollama.length, "service") },
    { etat: c?.authorized ? "o" : undefined, nom: "OpenRouter, dans le cloud", detail: cloudDetail, droite: cloudEtat },
  ];
  return (
    <Repli titre="Fournisseurs" note={c?.authorized ? "cloud autorisé" : "tout en local"} testid="fournisseurs">
      <div className="space-y-3">
        <Tableau nom="Fournisseurs">
          <thead><tr><th scope="col">Fournisseur</th><th scope="col">Détail</th><th scope="col">État</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.nom}>
                <th scope="row"><span className="flex items-center gap-2"><Pt etat={r.etat} />{r.nom}</span></th>
                <td className="text-hermes-muted">{r.detail}</td>
                <td>{r.droite}</td>
              </tr>
            ))}
          </tbody>
        </Tableau>
        <p className="text-corps text-hermes-muted">Rien ne part dans le cloud sans ton accord, tâche par tâche.</p>
        <div className="flex flex-wrap gap-2">
          <Bouton petit onClick={() => ouvrir("governance")}>Donner un accord</Bouton>
          <Bouton petit variante="f" onClick={() => ouvrir("security")}>Poser la clé du cloud</Bouton>
        </div>
      </div>
    </Repli>
  );
}
