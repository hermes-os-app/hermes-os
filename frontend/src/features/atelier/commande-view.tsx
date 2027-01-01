"use client";

import { useMemo, useState, type ReactNode } from "react";
import { Bouton } from "@/components/braise";
import { useLoadedModels, useProjects } from "@/hooks/use-api";
import { useModelesRolesFactory } from "@/hooks/use-model-overrides";
import { useCockpitStore } from "@/hooks/use-store";
import { useCreerTravail, useDeuxVersions, useEstimationFactory, useRolesFactory } from "@/hooks/use-factory";
import { ExecutionViewer } from "@/features/execution-viewer/execution-viewer";
import { Preflight } from "@/features/execution-viewer/preflight";
import { modelesParEtape, STATIONS } from "@/features/factory/modele";
import { nomModele, pluriel } from "@/lib/noms";
import type { EstimationFactory, TravailFactory } from "@/services/client";
import { GalerieDeDeparts } from "./galerie";
import { useAllerAuTableau } from "./canevas";
import { nomRole } from "./noms";
import { Repli, styles, Tableau } from "./pieces";
import { ReecrireLaDemande } from "./reecriture";
import { FicheProjet, PointDeDepart, Programmer } from "./reglages-projet";
import { erreurTexte } from "./travail";

type Ampleur = "petit" | "long" | "court" | "rapide";
type Branche = "auto" | "oui" | "non";

type Choix = { id: Ampleur; titre: string; detail: string };
/** Les deux parcours restent au choix, le court d'avance : mêmes notes sur neuf essais, 40 % de temps en moins (2026-12-31). */
const PARCOURS: Choix[] = [
  { id: "court", titre: "Court", detail: "Plus rapide. Convient à la plupart des travaux." },
  { id: "long", titre: "Complet", detail: "Plus long. Découpe le travail et le relit davantage. Pour un gros projet, ou quand tu n'es pas pressé." },
];
const PETITS: Choix[] = [
  { id: "rapide", titre: "Rapide", detail: "Pour une petite retouche : pas de spécification, une construction, une seule revue." },
  { id: "petit", titre: "Petit", detail: "Une seule mission, avec un plan que tu valides." },
];

/** Atelier › Nouveau travail. Trois champs suffisent : le titre, la demande, le projet. L'ampleur, les critères, la branche et
 *  le parcours attendent sous « Tous les réglages » (audit B12 : la liste des rôles et des modèles s'affichait avant même la
 *  demande, et deux lignes disaient « non réglable »). Un petit travail passe par la route des missions, un long par celle de
 *  la Factory. */
export function CommandeView() {
  const [ampleur, setAmpleur] = useState<Ampleur>("court");
  const [reglages, setReglages] = useState(false);
  const [projet, setProjet] = useState("");
  const [creee, setCreee] = useState<string | null>(null);
  const [titre, setTitre] = useState("");
  const [demande, setDemande] = useState("");
  const [criteres, setCriteres] = useState("");
  const [contraintes, setContraintes] = useState("");
  const [branche, setBranche] = useState<Branche>("auto");
  const [voirPlan, setVoirPlan] = useState(true);
  const [deux, setDeux] = useState(false);
  const [versions, setVersions] = useState<[string, string]>(["", ""]);
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  const aller = useAllerAuTableau();
  const voir = (tableau: string, vue: string) => (aller ? aller(tableau) : setActiveView(vue));
  const projets = useProjects();
  const estimation = useEstimationFactory(projet);
  const creer = useCreerTravail();
  const deuxVersions = useDeuxVersions();
  const factory = ampleur !== "petit";

  const valides = (projets.data ?? []).filter((p) => p.root_path && p.validation_status === "valid");
  const lignes = (s: string) => s.split("\n").map((l) => l.trim()).filter(Boolean);
  const manque = [!titre.trim() && "un titre", !demande.trim() && "une demande", !projet && "un projet", deux && ampleur === "long" && !(versions[0].trim() && versions[1].trim()) && "ce qui distingue les deux versions"].filter(Boolean) as string[];
  const lancer = (demarrer: boolean) => {
    if (manque.length) return;
    const corps = { titre: titre.trim(), demande: demande.trim(), projet_id: projet, criteres: lignes(criteres), contraintes: lignes(contraintes), demarrer };
    if (deux && ampleur === "long") {
      deuxVersions.mutate({ ...corps, premiere: versions[0].trim(), seconde: versions[1].trim() },
        { onSuccess: () => { setTitre(""); setDemande(""); setDeux(false); voir("usine", "factory"); } });
      return;
    }
    creer.mutate(
      { ...corps, sur_branche: branche === "auto" ? null : branche === "oui", rapide: ampleur === "rapide", court: ampleur === "court", plan: voirPlan ? "toujours" : "questions" },
      { onSuccess: (t) => { if ((t as TravailFactory).id) { setTitre(""); setDemande(""); voir("usine", "factory"); } } },
    );
  };

  if (creee) {
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-3">
          <h3 className="text-lu font-medium text-hermes-text-bright" title={creee}>Ton travail est lancé</h3>
          <Bouton petit onClick={() => setCreee(null)}>Nouveau travail</Bouton>
        </div>
        <ExecutionViewer key={creee} id={creee} />
      </div>
    );
  }

  const boutonReglages = (
    <button type="button" className="min-h-9 text-corps text-hermes-muted underline-offset-4 hover:text-hermes-text-bright hover:underline" aria-expanded={reglages}
      onClick={() => setReglages((r) => !r)}>{reglages ? "Masquer les réglages" : "Tous les réglages"}</button>
  );

  return (
    <div className="space-y-6">
      {factory && !demande.trim() ? <GalerieDeDeparts onChoisir={(d) => { setTitre((x) => x || d.titre); setDemande(d.demande); }} /> : null}
      {factory ? (
        <form className="space-y-5" aria-label="Nouveau travail" onSubmit={(e) => { e.preventDefault(); lancer(true); }}>
          <Champ etiquette="Titre">
            <input value={titre} onChange={(e) => setTitre(e.target.value)} maxLength={200} placeholder="Une page de réservation" className="b-champ w-full !h-10 !text-lu" />
          </Champ>
          <Champ etiquette="Demande" aide="Ce que l'agent doit construire, avec tes mots.">
            <textarea value={demande} onChange={(e) => setDemande(e.target.value)} rows={7}
              placeholder="Une page où l'on choisit une date et un nombre de places, puis un récapitulatif." className="b-champ w-full !text-lu" />
          </Champ>
          <ReecrireLaDemande demande={demande} titre={titre} projet={projet}
            onUtiliser={(d) => { setTitre(d.titre || titre); setDemande(d.demande); setCriteres(d.criteres.join("\n")); }} />
          <Champ etiquette="Projet">
            <select value={projet} onChange={(e) => setProjet(e.target.value)} className="b-champ w-full !h-10 !text-lu">
              <option value="">{projets.isLoading ? "Lecture des projets…" : "Choisis un projet"}</option>
              {valides.map((p) => <option key={p.id} value={p.id} title={p.root_path ?? undefined}>{p.name}</option>)}
            </select>
          </Champ>
          {!projets.isLoading && projets.data && !valides.length && (
            <p className="text-corps text-hermes-gold">
              Aucun projet validé. <button type="button" className="underline underline-offset-4" onClick={() => voir("projets", "workspace")}>Ajoute un dossier dans Projets</button>.
            </p>
          )}
          <Ampleurs titre="Parcours" choix={PARCOURS} valeur={ampleur} onChoisir={setAmpleur}
            note={(id) => dureeDuParcours(estimation.data, id === "court" ? "court" : "complet")} />
          {(ampleur === "long" || ampleur === "court") && !deux && (
            <label className="flex items-center gap-3 text-corps text-hermes-text">
              <input type="checkbox" checked={voirPlan} onChange={(e) => setVoirPlan(e.target.checked)} />Me montrer son plan avant de coder
            </label>
          )}
          {ampleur === "rapide" && <p className="text-corps text-hermes-muted">Parcours rapide : une construction, une seule revue.</p>}
          {(creer.isError || deuxVersions.isError) && <p role="alert" className="text-corps text-hermes-alarm">{erreurTexte(creer.error ?? deuxVersions.error)}</p>}
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <Bouton type="submit" variante="p" disabled={manque.length > 0 || creer.isPending || deuxVersions.isPending}>{creer.isPending || deuxVersions.isPending ? "Création…" : "Créer et démarrer"}</Bouton>
            {boutonReglages}
          </div>
          <p className="text-corps text-hermes-muted" aria-live="polite">
            {manque.length ? `Il manque ${manque.join(manque.length > 2 ? ", " : " et ")}.` : <DureeProbable estimation={estimation.data} surProjet={!!projet} />}
          </p>
        </form>
      ) : (
        <div className="space-y-4">
          <Preflight key={ampleur} sansTitre mode="mission" onAnnuler={() => setAmpleur("court")} onCree={(p) => setCreee(p.id)} />
          {boutonReglages}
        </div>
      )}

      {reglages && (
        <section className="space-y-5 border-t border-hermes-border pt-5" aria-label="Tous les réglages">
          <Ampleurs titre="Pour un tout petit travail" choix={PETITS} valeur={ampleur} onChoisir={setAmpleur} />
          {factory && (
            <>
              <Champ etiquette="Critères d'acceptation" aide="Un par ligne : ce qui prouvera que c'est réussi.">
                <textarea value={criteres} onChange={(e) => setCriteres(e.target.value)} rows={3} className="b-champ w-full" />
              </Champ>
              <Champ etiquette="Contraintes" aide="Une par ligne.">
                <textarea value={contraintes} onChange={(e) => setContraintes(e.target.value)} rows={3} className="b-champ w-full" />
              </Champ>
              {(!deux || ampleur !== "long") && (
                <Champ etiquette="Où il écrit" aide="Sur une branche à part, ton code reste intact : tu compares, puis tu fusionnes dans Résultats.">
                  <select value={branche} onChange={(e) => setBranche(e.target.value as Branche)} className="b-champ w-full">
                    <option value="auto">Branche à part si le projet a déjà du code</option>
                    <option value="oui">Toujours sur une branche à part</option>
                    <option value="non">Directement dans le dossier</option>
                  </select>
                </Champ>
              )}
              {ampleur === "long" && (
                <div className="space-y-2">
                  <label className="flex items-start gap-3">
                    <input type="checkbox" className="mt-0.5" checked={deux} onChange={(e) => setDeux(e.target.checked)} />
                    <span className="text-corps text-hermes-text">Faire deux versions au choix
                      <span className="block text-petit text-hermes-muted">Chacune sur sa branche. Compte le double de temps.</span></span>
                  </label>
                  {deux && ([0, 1] as const).map((i) => (
                    <input key={i} aria-label={`Ce qui distingue la version ${"AB"[i]}`} value={versions[i]} maxLength={1000} className="b-champ w-full"
                      placeholder={i ? "Version B : par exemple, colorée et animée" : "Version A : par exemple, sobre et claire"}
                      onChange={(e) => setVersions((v) => (i ? [v[0], e.target.value] : [e.target.value, v[1]]))} />
                  ))}
                </div>
              )}
              <Bouton disabled={manque.length > 0 || creer.isPending} onClick={() => lancer(false)}>Créer sans démarrer</Bouton>
            </>
          )}
          {factory && (
            <>
              <Repli titre="Partir d'une erreur ou d'un ticket">
                <PointDeDepart projetId={projet} onRemplir={(x, d) => { setTitre(x.slice(0, 200)); setDemande(d); }} />
              </Repli>
              <Repli titre="Fiche du projet"><FicheProjet projetId={projet} /></Repli>
              <Repli titre="Refaire à heure fixe"><Programmer titre={titre} demande={demande} projetId={projet} rapide={ampleur === "rapide"} /></Repli>
            </>
          )}
          <Repli titre="Le parcours et les modèles">
            {factory ? <Parcours estimation={estimation.data} court={ampleur === "court"} onRoles={() => setActiveView("roles")} /> : (
              <p className="text-corps leading-relaxed text-hermes-muted">
                {ampleur === "petit"
                  ? "L'agent découpe ta demande en tâches et te montre son plan. Rien ne part avant ton « Démarrer ». À la fin, Hermes compare le dossier avant et après : la réussite se lit sur le disque."
                  : "L'agent planifie et avance seul dans le dossier du projet. Tout ce qui en sort te demande un accord. Il part tout de suite."}
              </p>
            )}
          </Repli>
        </section>
      )}
    </div>
  );
}

function Champ({ etiquette, aide, children }: { etiquette: string; aide?: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <label className="block space-y-1.5">
        <span className="block text-corps font-medium text-hermes-text">{etiquette}</span>
        {children}
      </label>
      {aide && <p className="text-petit text-hermes-muted">{aide}</p>}
    </div>
  );
}

const minutes = (s: number) => pluriel(Math.max(1, Math.round(s / 60)), "minute");

const dureeDuParcours = (e: EstimationFactory | undefined, p: "court" | "complet") => {
  if (!e?.parcours) return "";
  const { duree_s, travaux } = e.parcours[p];
  return duree_s ? `Environ ${minutes(duree_s)}, d'après ${pluriel(travaux, "travail réussi", "travaux réussis")}.` : "Durée inconnue : pas assez de travaux réussis.";
};

function Ampleurs({ titre, choix, valeur, onChoisir, note }: { titre: string; choix: Choix[]; valeur: Ampleur; onChoisir: (a: Ampleur) => void; note?: (id: Ampleur) => string }) {
  return (
    <div className="space-y-2">
      <p className="text-corps font-medium text-hermes-text">{titre}</p>
      <div className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }} role="radiogroup" aria-label={titre}>
        {choix.map((a) => (
          <button key={a.id} type="button" role="radio" aria-checked={valeur === a.id} onClick={() => onChoisir(a.id)}
            className={`space-y-1 rounded-lg border px-3 py-2.5 text-left ${valeur === a.id ? "border-hermes-sodium bg-hermes-elevated" : "border-hermes-border hover:bg-hermes-elevated/40"}`}>
            <span className="block text-corps font-medium text-hermes-text-bright">{a.titre}</span>
            <span className="block text-petit leading-snug text-hermes-muted">{a.detail}</span>
            {note?.(a.id) && <span className="block text-petit leading-snug text-hermes-text">{note(a.id)}</span>}
          </button>
        ))}
      </div>
    </div>
  );
}

/** La durée constatée sur des travaux terminés, jamais une prévision. */
function DureeProbable({ estimation, surProjet }: { estimation?: EstimationFactory; surProjet: boolean }) {
  if (!estimation?.travaux) return <>Aucun travail terminé comparable : durée inconnue.</>;
  return <>{surProjet ? "Sur ce projet" : "Jusqu'ici"}, {pluriel(estimation.travaux, "travail terminé", "travaux terminés")} : {minutes(estimation.duree_mediane_s ?? 0)} en général.</>;
}

/** Le parcours d'un travail long : chaque étape, le modèle qui la servira (lu, pas saisi) et la durée médiane mesurée. */
function Parcours({ estimation, court, onRoles }: { estimation?: EstimationFactory; court: boolean; onRoles: () => void }) {
  const roles = useRolesFactory();
  const modelesRoles = useModelesRolesFactory();
  const residents = useLoadedModels();
  const parEtape = useMemo(
    () => modelesParEtape(roles.data?.roles ?? [], modelesRoles.data?.roles ?? [], (residents.data?.models ?? []).map((m) => m.name)),
    [roles.data, modelesRoles.data, residents.data],
  );
  const med = estimation && estimation.travaux > 0 ? estimation : null;
  const parRole = med?.duree_par_role_s ?? {};
  // Le parcours court saute des étapes, et le modèle des tests y écrit aussi la spécification.
  const duCourt = new Map((modelesRoles.data?.roles ?? []).map((r) => [r.role, r.court]));
  const desTests = Object.values(parEtape).flat().find((p) => p.role === "TEST_DESIGNER");
  const lignes = STATIONS.flatMap((s) => parEtape[s.id].map((p) => ({ etape: s.label, ...p, siBesoin: court && duCourt.get(p.role) === "si besoin" })))
    .filter((l) => !court || duCourt.get(l.role))
    .map((l) => (court && l.role === "SPEC_WRITER" && desTests ? { ...l, modele: desTests.modele, charge: desTests.charge } : l));
  return (
    <div className="space-y-4">
      {med && (
        <p className="text-corps text-hermes-muted">
          {Math.round((med.taux_reussite ?? 0) * 100)} % de réussite sur {pluriel(med.travaux, "travail terminé", "travaux terminés")}, {pluriel(med.cycles_median ?? 1, "passage")} en général.
        </p>
      )}
      {roles.isError && <p role="alert" className="text-corps text-hermes-alarm">Rôles illisibles : {erreurTexte(roles.error)}</p>}
      <Tableau nom="Étapes, modèles et durées">
        <thead><tr><th scope="col">Rôle</th><th scope="col" className={styles.secondaire}>Étape</th><th scope="col">Modèle</th><th scope="col" className={styles.n}>Durée médiane</th></tr></thead>
        <tbody>
          {lignes.map((l) => (
            <tr key={l.role}>
              <th scope="row" title={l.role}>{nomRole(l.role)}{l.siBesoin ? " (si besoin)" : ""}</th>
              <td className={`text-hermes-muted ${styles.secondaire}`}>{l.etape}</td>
              <td className={l.modele ? "text-hermes-muted" : "text-hermes-alarm"} title={l.modele ?? undefined}>{l.modele ? nomModele(l.modele) : "aucun modèle"}{l.charge ? " · chargé" : ""}</td>
              <td className={`text-hermes-muted ${styles.n}`}>{parRole[l.role] != null ? minutes(parRole[l.role]) : "non mesurée"}</td>
            </tr>
          ))}
        </tbody>
      </Tableau>
      <p className="text-corps leading-relaxed text-hermes-muted">
        En cas d&apos;échec, le travail se répare seul {roles.data ? `${pluriel(roles.data.max_reprises, "fois", "fois")} au plus` : "un nombre limité de fois"}. Si un modèle ne tient pas sur la carte, le travail attend.{" "}
        <button type="button" className="underline underline-offset-4 hover:text-hermes-text" onClick={onRoles}>Changer un modèle</button>
      </p>
    </div>
  );
}
