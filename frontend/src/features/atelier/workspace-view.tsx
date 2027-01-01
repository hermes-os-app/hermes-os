"use client";

import { useEffect, useMemo, useState } from "react";
import { Bouton, Etiquette, Pt, Segment } from "@/components/braise";
import { ConfirmAction } from "@/components/confirm-action";
import {
  useCreateProject, usePickFolder, useProjects, useRemoveProject, useValidateProject, useWorkspaceAction, useWorkspaces,
} from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { useFluxFactory, useTravailFactory, useTravauxFactory } from "@/hooks/use-factory";
import type { ProjectDTO, TravailFactory } from "@/services/client";
import { lireDiff, versionDe, type FichierDiff } from "./diff";
import { erreurTexte } from "./travail";
import { pluriel } from "@/lib/noms";
import { Repli, styles } from "./pieces";
import { compteChangements } from "./verdict";

type Mode = "diff" | "avant" | "apres";

/** Atelier › Projets : les projets autorisés, ce que le dernier travail y a changé (mesuré sur le disque) et le diff
 *  fichier par fichier. Le diff vient de `changements.diff` de la Factory : borné par le backend, qui dit ce qu'il
 *  omet. « Avant » et « Après » sont reconstruits des seules lignes du diff, jamais lus ailleurs. */
export function WorkspaceView() {
  const projets = useProjects();
  const direct = useFluxFactory() === "open";
  const travaux = useTravauxFactory(direct);
  const param = useCockpitStore((s) => s.activeViewParam);
  const [choisi, setChoisi] = useState<string | null>(null);
  const [fichier, setFichier] = useState<string | null>(null);
  const [travailId, setTravailId] = useState<string | null>(null);
  const [lier, setLier] = useState(false);

  const liste = useMemo(() => projets.data ?? [], [projets.data]);
  useEffect(() => {
    if (choisi || !liste.length) return;
    const lie = param?.startsWith("projet:") ? param.slice(7) : null;
    setChoisi(liste.find((p) => p.id === lie)?.id ?? liste[0].id);
  }, [liste, choisi, param]);
  const projet = liste.find((p) => p.id === choisi) ?? null;
  const duProjet = useMemo(
    () => (travaux.data ?? []).filter((t) => t.projet_id === choisi && t.changements?.verification).sort((a, b) => b.modifie_le - a.modifie_le),
    [travaux.data, choisi],
  );
  const travail = duProjet.find((t) => t.id === travailId) ?? duProjet[0] ?? null;
  // Le diff ne voyage que dans la fiche : la liste, relue sans cesse, le traînait pour tous les travaux.
  const fiche = useTravailFactory(travail?.id ?? null, direct);
  const texteDiff = fiche.data?.id === travail?.id ? fiche.data?.changements?.diff : undefined;
  const diff = useMemo(() => lireDiff(texteDiff), [texteDiff]);
  const ouvert = diff.fichiers.find((f) => f.chemin === fichier) ?? diff.fichiers[0] ?? null;

  return (
    <div className={styles.projets}>
      <aside className="flex min-w-0 flex-col gap-4" aria-label="Projets autorisés">
        {projets.isLoading && <p className="text-corps text-hermes-muted">Chargement des projets…</p>}
        {projets.isError && <p role="alert" className="text-petit text-hermes-alarm">Projets illisibles : {erreurTexte(projets.error)}</p>}
        {projets.isSuccess && !liste.length && <p className="text-petit text-hermes-muted">Aucun dossier ajouté.</p>}
        <ul className="b-liste">
          {liste.map((p) => (
            <li key={p.id}>
              <button type="button" onClick={() => { setChoisi(p.id); setFichier(null); setTravailId(null); }} aria-current={choisi === p.id ? "true" : undefined}
                className={`w-full border-l-2 px-3 py-3 text-left hover:bg-hermes-elevated/40 ${choisi === p.id ? "border-hermes-sodium bg-hermes-elevated/60" : "border-transparent"}`}>
                <span className="block truncate text-lu text-hermes-text-bright">{p.name}</span>
                <span className="block truncate b-mono text-petit text-hermes-muted">{etatProjet(p)}</span>
              </button>
            </li>
          ))}
        </ul>
        {lier ? <FormulaireLien onFini={() => setLier(false)} onLie={(id) => { setChoisi(id); setLier(false); }} />
          : <Bouton onClick={() => setLier(true)}>Ajouter un dossier</Bouton>}
        {projet && <ActionsProjet projet={projet} />}
        <Verrous />
      </aside>

      <section className="min-w-0 space-y-4" aria-label="Changements">
        {projet && <p className="truncate text-corps text-hermes-muted">{projet.root_path ? `Dossier ${projet.root_path.split(/[\\/]/).slice(-2).join("/")}` : "Projet documentaire, sans dossier"}</p>}
        <h3 className="text-lu font-medium text-hermes-text-bright">Ce que le dernier travail a changé</h3>
        {!projet && <p className="text-corps text-hermes-muted">Choisis un projet.</p>}
        {projet && !travail && (
          <p className="text-corps leading-relaxed text-hermes-muted">
            Aucun travail n&apos;a encore modifié ce projet. Les changements s&apos;afficheront ici, fichier par fichier.
          </p>
        )}
        {travail && (
          <>
            {duProjet.length > 1 && (
              <label className="b-champ">
                <select aria-label="Travail comparé" value={travail.id} onChange={(e) => { setTravailId(e.target.value); setFichier(null); }}>
                  {duProjet.map((t) => <option key={t.id} value={t.id}>{t.titre} · {new Date(t.modifie_le * 1000).toLocaleDateString("fr-FR")}</option>)}
                </select>
              </label>
            )}
            <Bilan t={travail} />
            <Fichiers t={travail} diff={diff.fichiers} omis={diff.omis} courant={ouvert?.chemin ?? null} onChoisir={setFichier} />
          </>
        )}
        {travail && <div className="min-w-0 border-t border-hermes-border pt-4" role="group" aria-label="Changements du fichier">
        {travail && !diff.fichiers.length ? (
          <p className="text-corps leading-relaxed text-hermes-muted">
            {fiche.isLoading ? "Lecture des changements…" : fiche.isError ? "Les changements n'ont pas pu être lus." : texteDiff === "" ? "Le détail des changements n'a pas été gardé pour ce travail." : "Ce travail n'a pas de détail ligne à ligne."}
            {diff.omis.length > 0 && " Les fichiers écartés sont dans la liste ci-dessus."}
          </p>
        ) : ouvert ? <Visionneuse f={ouvert} travail={travail} /> : <p className="text-corps text-hermes-muted">Choisis un fichier.</p>}
        </div>}
      </section>
    </div>
  );
}

function etatProjet(p: ProjectDTO): string {
  const v = p.validation_status === "valid" ? "validé" : p.validation_status === "invalid" ? "invalide" : "non validé";
  const depot = p.repository ? `${p.repository}${p.branch ? ` · ${p.branch}` : ""}` : p.kind === "documentaire" ? "documentaire" : "sans dépôt";
  return `${v} · ${depot}`;
}

function Bilan({ t }: { t: TravailFactory }) {
  const c = compteChangements(t);
  return (
    <div className="space-y-3">
      <p className="text-corps text-hermes-muted">{t.titre}</p>
      <div className="flex flex-wrap items-center gap-3 text-petit" title={t.checkpoint || undefined}>
        <span className="border border-hermes-border px-2 py-1.5"><span className="block text-hermes-muted">avant</span><span className="text-hermes-text">{new Date(t.cree_le * 1000).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}</span></span>
        <span aria-hidden className="text-hermes-muted">→</span>
        <span className="border border-hermes-border px-2 py-1.5"><span className="block text-hermes-muted">après</span><span className="text-hermes-text">{t.fini_le ? new Date(t.fini_le * 1000).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "travail en cours"}</span></span>
      </div>
      {c && (
        <p className="text-corps text-hermes-muted">
          {pluriel(c.crees, "fichier créé", "fichiers créés")}, {pluriel(c.modifies, "modifié")}, {pluriel(c.supprimes, "supprimé")}, comptés sur le disque.
        </p>
      )}
    </div>
  );
}

function Fichiers({ t, diff, omis, courant, onChoisir }: {
  t: TravailFactory; diff: FichierDiff[]; omis: { chemin: string; raison: string }[]; courant: string | null; onChoisir: (c: string) => void;
}) {
  const v = t.changements?.verification;
  const lignes = [
    ...(v?.created ?? []).map((c) => ({ c, s: "+" })),
    ...(v?.modified ?? []).map((c) => ({ c, s: "~" })),
    ...(v?.deleted ?? []).map((c) => ({ c, s: "−" })),
  ];
  const parChemin = new Map(diff.map((f) => [f.chemin, f]));
  if (!lignes.length) return <p className="text-corps text-hermes-muted">Aucun fichier changé.</p>;
  return (
    <ul className="max-h-[60vh] overflow-y-auto">
      {lignes.map(({ c, s }) => {
        const f = parChemin.get(c);
        const o = omis.find((x) => x.chemin === c);
        return (
          <li key={`${s}${c}`}>
            <button type="button" disabled={!f} onClick={() => onChoisir(c)} aria-current={courant === c ? "true" : undefined}
              title={o ? `${c}, non détaillé : ${o.raison}` : c}
              className={`grid w-full grid-cols-[16px_minmax(0,1fr)_auto] items-center gap-2 px-2 py-1.5 text-left b-mono text-petit enabled:hover:bg-hermes-elevated/40 ${courant === c ? "bg-hermes-elevated/70 text-hermes-text-bright" : "text-hermes-muted"}`}>
              <span className={s === "+" ? "text-[var(--ember)]" : s === "−" ? "text-hermes-alarm" : "text-hermes-text"}>{s}</span>
              <span className="truncate">{c}</span>
              <span className="text-hermes-muted">{f ? `+${f.ajouts} −${f.retraits}` : o ? "non détaillé" : "sans diff"}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function Visionneuse({ f, travail }: { f: FichierDiff; travail: TravailFactory | null }) {
  const [mode, setMode] = useState<Mode>("diff");
  const [copie, setCopie] = useState(false);
  const chemin = travail?.workspace ? `${travail.workspace.replace(/\/$/, "")}/${f.chemin}` : f.chemin;
  const copier = () => { void navigator.clipboard?.writeText(chemin).then(() => { setCopie(true); setTimeout(() => setCopie(false), 1500); }); };
  return (
    <div className="flex h-full min-h-[320px] flex-col gap-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h3 className="truncate b-mono text-[16px] text-hermes-text-bright">{f.chemin}</h3>
          <p className="text-corps text-hermes-muted">{f.nature === "cree" ? "créé" : f.nature === "supprime" ? "supprimé" : "modifié"} · +{f.ajouts} −{f.retraits}</p>
        </div>
        <Segment label="Mode" valeur={mode} onChange={setMode} options={[{ id: "diff", label: "Changements" }, { id: "avant", label: "Avant" }, { id: "apres", label: "Après" }]} />
      </div>
      <div className="min-h-0 flex-1 overflow-auto border-t border-hermes-border pt-2 b-mono text-petit leading-6">
        {mode === "diff" ? f.lignes.map((l, i) => (
          l.nature === "bloc" ? <div key={i} className="bg-hermes-elevated/50 px-3 text-hermes-muted">{l.texte}</div> : (
            <div key={i} className={`grid grid-cols-[44px_44px_16px_minmax(0,1fr)] whitespace-pre ${l.nature === "ajout" ? "bg-[color-mix(in_srgb,var(--ember)_12%,transparent)]" : l.nature === "retrait" ? "bg-hermes-alarm/10" : ""}`}>
              <span className="pr-2 text-right text-hermes-muted">{l.ancien ?? ""}</span><span className="pr-2 text-right text-hermes-muted">{l.nouveau ?? ""}</span>
              <span className={l.nature === "ajout" ? "text-[var(--ember)]" : "text-hermes-alarm"}>{l.nature === "ajout" ? "+" : l.nature === "retrait" ? "−" : ""}</span>
              <span className="overflow-hidden text-hermes-text">{l.texte}</span>
            </div>
          )
        )) : (
          <>
            <p className="mb-2 text-petit text-hermes-muted">extrait reconstruit des lignes du diff (contexte compris), pas le fichier entier</p>
            <pre className="whitespace-pre-wrap text-hermes-text">{versionDe(f, mode) || (mode === "avant" ? "fichier absent avant le travail" : "fichier supprimé par le travail")}</pre>
          </>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3 border-t border-hermes-border pt-4">
        <Bouton onClick={copier}>{copie ? "Copié" : "Copier le chemin"}</Bouton>
        <span className="ml-auto text-petit text-hermes-muted">Pour revenir en arrière : Historique, « Points de reprise ».</span>
      </div>
    </div>
  );
}

function FormulaireLien({ onFini, onLie }: { onFini: () => void; onLie: (id: string) => void }) {
  const [nom, setNom] = useState("");
  const [dossier, setDossier] = useState("");
  const creer = useCreateProject();
  const valider = useValidateProject();
  const pick = usePickFolder();
  const parcourir = () => pick.mutate(dossier.trim() || undefined, { onSuccess: (r) => { if (r.path) setDossier(r.path); } });
  const erreur = creer.error ?? valider.error ?? pick.error;
  return (
    <form className="space-y-2" onSubmit={(e) => {
      e.preventDefault();
      if (!dossier.trim()) return;
      creer.mutate(
        { name: nom.trim() || dossier.trim().split(/[\\/]/).filter(Boolean).pop() || dossier.trim(), root_path: dossier.trim() },
        { onSuccess: (p) => valider.mutate(p.id, { onSettled: () => onLie(p.id) }) },
      );
    }}>
      <label className="b-champ"><input value={nom} onChange={(e) => setNom(e.target.value)} placeholder="Nom (facultatif)" aria-label="Nom du projet" /></label>
      <label className="b-champ"><input value={dossier} onChange={(e) => setDossier(e.target.value)} placeholder="Chemin complet du dossier" aria-label="Dossier local" /></label>
      <div className="flex gap-2">
        <Bouton petit onClick={parcourir} disabled={pick.isPending}>{pick.isPending ? "Dialogue ouvert…" : "Parcourir"}</Bouton>
        <Bouton petit type="submit" variante="p" disabled={!dossier.trim() || creer.isPending}>Ajouter</Bouton>
        <Bouton petit variante="f" onClick={onFini}>Annuler</Bouton>
      </div>
      {erreur != null && <p role="alert" className="text-petit text-hermes-alarm">{erreurTexte(erreur)}</p>}
    </form>
  );
}

function ActionsProjet({ projet }: { projet: ProjectDTO }) {
  const valider = useValidateProject();
  const retirer = useRemoveProject();
  return (
    <div className="space-y-2 border-t border-hermes-border pt-4">
      <Etiquette>{projet.name}</Etiquette>
      <div className="flex flex-wrap gap-2">
        {projet.root_path && <Bouton petit disabled={valider.isPending} onClick={() => valider.mutate(projet.id)}>{valider.isPending ? "…" : "Valider"}</Bouton>}
        <Bouton petit variante="a" disabled={retirer.isPending} onClick={() => {
          if (window.confirm(`Retirer « ${projet.name} » des projets autorisés ?\nLe dossier sur le disque n'est pas touché.`)) retirer.mutate(projet.id);
        }}>Retirer</Bouton>
      </div>
      {projet.validation_detail && projet.validation_status === "invalid" && <p className="text-petit text-hermes-alarm">{projet.validation_detail}</p>}
      {(valider.isError || retirer.isError) && <p role="alert" className="text-petit text-hermes-alarm">{erreurTexte(valider.error ?? retirer.error)}</p>}
    </div>
  );
}

/** Les verrous d'exécution des missions (espaces d'exécution) : libérer un verrou resté posé, retirer un espace. */
function Verrous() {
  const espaces = useWorkspaces();
  const action = useWorkspaceAction();
  const [erreur, setErreur] = useState<string | null>(null);
  const tous = espaces.data ?? [];
  const run = (id: string, verb: "lock" | "release" | "remove") => { setErreur(null); action.mutate({ id, action: verb }, { onError: (e) => setErreur(erreurTexte(e)) }); };
  return (
    <div className="space-y-2 border-t border-hermes-border pt-2">
      <Repli titre="Verrous" note={espaces.isSuccess ? `${tous.filter((w) => w.locked).length} posés sur ${tous.length}` : "non mesuré"}>
        <ul className="space-y-2">
          {!tous.length && <li className="text-petit text-hermes-muted">Aucun verrou. Une mission qui écrit pose le sien, puis le rend.</li>}
          {tous.map((w) => (
            <li key={w.workspace_id} className="space-y-1 b-mono text-petit">
              <span className="flex items-center gap-2 text-hermes-text"><Pt etat={w.locked ? "v" : undefined} /><span className="truncate" title={w.path ?? ""}>{w.workspace_id.slice(0, 20)}</span></span>
              <span className="block truncate text-hermes-muted">{w.mission_id || "sans mission"} · {w.agent_id || "sans agent"}</span>
              <span className="flex gap-2">
                <Bouton petit disabled={action.isPending} onClick={() => run(w.workspace_id, w.locked ? "release" : "lock")}>{w.locked ? "Libérer" : "Verrouiller"}</Bouton>
                <ConfirmAction label="Supprimer" severity="destructive" target={w.workspace_id} pending={action.isPending} onConfirm={() => run(w.workspace_id, "remove")}
                  description="Marque cet espace d'exécution comme détruit et libère son verrou. Ne supprime aucun fichier réel." />
              </span>
            </li>
          ))}
        </ul>
      </Repli>
      {erreur && <p role="alert" className="text-petit text-hermes-alarm">{erreur}</p>}
    </div>
  );
}
