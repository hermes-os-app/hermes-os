"use client";

/** Arsenal › Rôles : une ligne par rôle, le modèle qui le sert, sa note, et le conseil du banc. Un seul juge depuis le 2026-12-28 :
 *  l'ancien banc et le nouveau conseillaient chacun leur modèle. Rien ne change sans un geste, et chaque changement se défait dans
 *  l'historique. */
import { useCallback, useMemo, useState } from "react";
import { Bouton } from "@/components/braise";
import { nomRole } from "@/features/atelier/noms";
import { Repli, Tableau } from "@/features/atelier/pieces";
import { useSystemModelRoles } from "@/hooks/use-api";
import { useBanc } from "@/hooks/use-banc";
import {
  useAssignerRole, useAssignerRoleFactory, useModelesRolesFactory, useRetablirRoleFactory, useRolesAssignation,
} from "@/hooks/use-model-overrides";
import { nomModele, pluriel } from "@/lib/noms";
import type { BancFicheDTO, BancRoleDTO, RoleAssignationDTO, RoleChangementDTO, RoleFactoryModeleDTO, SystemModelDTO } from "@/services/client";
import { nombre } from "./banc-logique";
import { ChoisirModele, messageDe } from "./choisir-role";
import { ModeleUnique } from "./modele-unique";
import { gioFr } from "./modeles-logique";
import nuees from "./nuee-modeles.module.css";
import { usageRole } from "./roles-logique";

const SELECT = "b-champ w-full min-w-[190px] !text-corps";
const leJour = (s: number) => new Date(s * 1000).toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" });

export function RolesView() {
  const roles = useRolesAssignation();
  const flotte = useSystemModelRoles();
  const banc = useBanc();
  const [ouvert, setOuvert] = useState<string | null>(null);
  const fermer = useCallback(() => setOuvert(null), []);
  const modeles = useMemo(() => new Map((flotte.data?.models ?? []).map((m) => [m.tag, m])), [flotte.data]);
  const nom = (tag: string | null | undefined) => (tag && modeles.get(tag)?.label) || nomModele(tag);
  const lignes = roles.data?.roles ?? [];
  const juges = new Map((banc.data?.roles ?? []).map((r) => [r.role, r]));
  const histoire = roles.data?.historique ?? [];

  return (
    <div className="space-y-5">
      <ModeleUnique />
      <section className={nuees.carte} aria-label="Qui fait quoi">
        <h2 className="text-titre font-semibold text-hermes-text-bright">Qui fait quoi</h2>
        <p className="mb-3 text-corps text-hermes-muted">Les conseils viennent des notes du banc. Rien ne change sans toi.</p>
        {roles.isLoading && <p className="text-corps text-hermes-muted">Lecture des rôles…</p>}
        {roles.isError && (
          <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text" title="/system/roles">
            Rôles illisibles : le serveur ne répond pas{roles.error instanceof Error ? ` (${roles.error.message})` : ""}.
          </p>
        )}
        {banc.isError && <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text" title="/banc">Les notes ne se lisent pas pour le moment. Tu peux toujours choisir un modèle.</p>}
        {lignes.map((r) => (
          <LigneRole key={r.role} r={r} juge={juges.get(r.role)} modeles={modeles} nom={nom} depuis={histoire.find((h) => h.role === r.role && h.apres === r.model)?.le}
            onChoisir={() => setOuvert(r.role)} />
        ))}
      </section>
      <Historique histoire={histoire} roles={lignes} nom={nom} />
      <RolesFactory nom={nom} />
      {ouvert && <ChoisirModele role={ouvert} banc={banc.data} onFermer={fermer} />}
    </div>
  );
}

function LigneRole({ r, juge, modeles, nom, depuis, onChoisir }: {
  r: RoleAssignationDTO; juge: BancRoleDTO | undefined; modeles: Map<string, SystemModelDTO>; nom: (tag: string | null | undefined) => string; depuis?: number; onChoisir: () => void;
}) {
  const t = juge?.titulaire;
  return (
    <div className={nuees.ligne} data-testid={`role-${r.role}`}>
      <span className="font-medium text-hermes-text-bright" title={usageRole(r.role, r.description)}>{nomRole(r.role)}</span>
      <span className="text-corps text-hermes-text" title={r.model}>{nom(r.model)}{depuis ? <small className="block text-petit text-hermes-muted">depuis le {leJour(depuis)}</small> : null}</span>
      <span className="font-mono text-corps text-hermes-text" data-testid={`note-${r.role}`}><Note t={t} competences={juge?.competences} /></span>
      <span className="text-corps text-hermes-text" data-testid={`conseil-${r.role}`}><Conseil r={r} juge={juge} modeles={modeles} nom={nom} /></span>
      {r.reassignable && r.candidats.some((c) => c !== r.model) ? <Bouton petit aria-label={`Choisir le modèle de ${nomRole(r.role)}`} onClick={onChoisir}>Choisir</Bouton> : <span />}
    </div>
  );
}

function Note({ t, competences }: { t: BancFicheDTO | undefined; competences: string[] | undefined }) {
  if (!t || !competences) return <span className="text-hermes-muted">—</span>;
  if (t.note != null) return <>{nombre(t.note)} ± {nombre(t.erreur ?? 0)}{t.a_remesurer ? <small className="block text-petit text-hermes-muted">à remesurer</small> : null}</>;
  const n = competences.filter((c) => t.competences?.[c]?.note != null).length;
  return <small className="text-petit text-hermes-muted">{n ? `${n} sur ${competences.length} ${n > 1 ? "mesurées" : "mesurée"}` : "pas mesuré"}</small>;
}

function Conseil({ r, juge, modeles, nom }: { r: RoleAssignationDTO; juge: BancRoleDTO | undefined; modeles: Map<string, SystemModelDTO>; nom: (tag: string | null | undefined) => string }) {
  const c = juge?.conseil;
  if (!r.reassignable || c?.etat === "service") return <span className="text-hermes-muted">Service à part, sur le processeur : il ne se change pas ici.</span>;
  if (!juge || !c) return <span className="text-hermes-muted">Outil spécialisé, sans note au banc.</span>;
  if (c.etat === "bien") return <span className="text-hermes-muted">Rien de nettement meilleur.</span>;
  const f = juge.candidats.find((x) => x.modele === c.modele);
  if (c.etat === "a_mesurer" || !f) {
    return <>{nom(r.model)} à mesurer d&apos;abord.{f ? <span className="text-hermes-muted"> Meilleure note pour l&apos;instant : {nom(f.modele)}, {nombre(f.note ?? 0)}.</span> : null}</>;
  }
  const a = modeles.get(f.modele), b = modeles.get(r.model);
  const va = a?.vitesse?.code ?? f.vitesse, vb = b?.vitesse?.code ?? juge.titulaire.vitesse;
  return (
    <>
      <b className={nuees.fort}>{nom(f.modele)}</b> : {[`${nombre(f.note ?? 0)} ± ${nombre(f.erreur ?? 0)}`,
        va && vb ? `écrit à ${Math.round(va)}/s contre ${Math.round(vb)}` : "",
        a?.vram_gb != null && b?.vram_gb != null ? `${gioFr(a.vram_gb)} Gio contre ${gioFr(b.vram_gb)}` : ""].filter(Boolean).join(", ")}.
      {c.provisoire ? <span className="text-hermes-muted"> À confirmer : une des deux notes est à refaire.</span> : null}
      {c.outils_jamais_essayes ? <span className="text-hermes-alarm"> Outils de l&apos;agent jamais essayés.</span> : null}
    </>
  );
}

/** Qui servait quoi. Seul le dernier changement d'un rôle se défait : revenir plus loin se fait par « Choisir ». */
function Historique({ histoire, roles, nom }: { histoire: RoleChangementDTO[]; roles: RoleAssignationDTO[]; nom: (tag: string | null | undefined) => string }) {
  const assigner = useAssignerRole();
  const [tout, setTout] = useState(false);
  const vus = new Set<string>();
  const lignes = histoire.map((h) => {
    const dernier = !vus.has(h.role);
    vus.add(h.role);
    const r = roles.find((x) => x.role === h.role);
    return { h, defaisable: dernier && !!h.avant && r?.model === h.apres && r.candidats.includes(h.avant) };
  });
  return (
    <section className={nuees.carte} aria-label="Historique des rôles">
      <h2 className="text-titre font-semibold text-hermes-text-bright">Historique des rôles</h2>
      {!lignes.length && <p className="text-corps text-hermes-muted">Aucun changement gardé pour le moment. Les prochains s&apos;écriront ici.</p>}
      {lignes.slice(0, tout ? undefined : 5).map(({ h, defaisable }) => (
        <div key={`${h.role}-${h.le}`} className={nuees.ligne} data-genre="histoire">
          <time className="font-mono text-petit text-hermes-muted" dateTime={new Date(h.le * 1000).toISOString()}>{leJour(h.le)}</time>
          <span className="text-corps text-hermes-text">{nomRole(h.role)} : {nom(h.avant)} → {nom(h.apres)}</span>
          {defaisable ? <Bouton petit disabled={assigner.isPending} aria-label={`Rendre ${nomRole(h.role)} à ${nom(h.avant)}`}
            onClick={() => assigner.mutate({ role: h.role, model: h.avant as string })}>Revenir à l&apos;ancien</Bouton> : <span />}
        </div>
      ))}
      {lignes.length > 5 && <Bouton petit variante="f" onClick={() => setTout((x) => !x)}>{tout ? "Voir moins" : `Voir les ${lignes.length} changements`}</Bouton>}
      {assigner.isError && <p role="alert" className="text-corps text-hermes-alarm">Refusé : {messageDe(assigner.error)}</p>}
    </section>
  );
}

/* ── rôles de la Factory ────────────────────────────────────────────────── */

function RolesFactory({ nom }: { nom: (tag: string) => string }) {
  const q = useModelesRolesFactory();
  const roles = q.data?.roles ?? [];
  return (
    <Repli titre="Rôles de la Factory" note={roles.length ? pluriel(roles.length, "étape") : undefined} testid="roles-factory">
      <div className="space-y-3">
        <p className="text-corps text-hermes-muted">Un modèle par étape de fabrication, pris en compte au prochain travail. En parcours court, le modèle des tests écrit aussi la spécification.</p>
        {q.isLoading && <p className="text-corps text-hermes-muted">Lecture…</p>}
        {q.isError && <p role="alert" className="text-corps text-hermes-alarm" title="/factory/roles/modeles">Les rôles de la Factory ne se lisent pas pour le moment.</p>}
        {roles.some((r) => r.override_ignore) && (
          <p className="text-corps text-hermes-gold">Un de tes choix désigne un modèle qui n&apos;existe plus : Hermes choisit à sa place.</p>
        )}
        {roles.length > 0 && (
          <Tableau nom="Rôles de la Factory">
            <thead className="max-[640px]:hidden"><tr><th scope="col">Étape</th><th scope="col">Modèle</th><th scope="col">Parcours court</th><th scope="col">Retour</th></tr></thead>
            <tbody>
              {roles.map((r) => <LigneFactory key={r.role} r={r} nom={nom} />)}
            </tbody>
          </Tableau>
        )}
      </div>
    </Repli>
  );
}

function LigneFactory({ r, nom }: { r: RoleFactoryModeleDTO; nom: (tag: string) => string }) {
  const assigner = useAssignerRoleFactory();
  const retablir = useRetablirRoleFactory();
  const occupe = assigner.isPending || retablir.isPending;
  const erreur = assigner.error ?? retablir.error;
  return (
    <tr data-testid={`factory-${r.role}`} className="max-[640px]:flex max-[640px]:flex-col max-[640px]:py-2">
      <th scope="row" title={r.role}>
        {nomRole(r.role)}
        <span className="mt-0.5 block max-w-md text-petit font-normal text-hermes-muted">{usageRole(r.role, r.description)}</span>
      </th>
      <td>
        <select aria-label={`Modèle de l'étape ${nomRole(r.role)}`} value={r.model ?? ""} disabled={occupe} title={r.model ?? undefined}
          onChange={(e) => assigner.mutate({ role: r.role, model: e.target.value })} className={SELECT}>
          {(!r.model || !r.candidats.includes(r.model)) && <option value={r.model ?? ""}>{r.model ? nom(r.model) : "Hermes choisit"}</option>}
          {r.candidats.map((tag) => <option key={tag} value={tag}>{nom(tag)}</option>)}
        </select>
        {r.model && r.sans_essai && <p className="mt-1 text-petit text-hermes-gold">Pas encore essayé comme agent : un autre modèle peut le remplacer. Mesure-le dans les bancs.</p>}
        {erreur && <p role="alert" className="mt-1 text-corps text-hermes-alarm">Refusé : {messageDe(erreur)}</p>}
      </td>
      <td className="text-petit text-hermes-muted"><span className="hidden max-[640px]:inline">Parcours court : </span>{r.court ?? "non"}</td>
      <td>
        {r.override
          ? <Bouton petit variante="f" disabled={occupe} onClick={() => retablir.mutate(r.role)} title={r.model_defaut ?? undefined}
              aria-label={`Rendre à ${nomRole(r.role)} son modèle par défaut`}>Par défaut</Bouton>
          : <span className="text-petit text-hermes-muted">par défaut</span>}
      </td>
    </tr>
  );
}
