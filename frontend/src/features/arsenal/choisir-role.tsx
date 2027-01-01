"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Bouton } from "@/components/braise";
import { nomRole } from "@/features/atelier/noms";
import { Tableau } from "@/features/atelier/pieces";
import { useSystemModelRoles } from "@/hooks/use-api";
import { useAssignerRole, useRetablirRole, useRolesAssignation } from "@/hooks/use-model-overrides";
import { nomModele } from "@/lib/noms";
import type { BancFicheDTO, BancVueDTO } from "@/services/client";
import { nombre } from "./banc-logique";
import { gioFr } from "./modeles-logique";
import nuees from "./nuee-modeles.module.css";

/** Rôles que l'agent tient avec ses outils ; même liste que `backend/benchmark_suite/echelle/conseil.py`. */
export const ROLES_AGENT = new Set(["orchestrator", "code_agentic"]);
export const messageDe = (e: unknown) => (e instanceof Error ? e.message : "le changement n'a pas abouti");

export function Fenetre({ titre, children, onFermer }: { titre: string; children: ReactNode; onFermer: () => void }) {
  const boite = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const avant = document.activeElement as HTMLElement | null;
    boite.current?.focus();
    const touche = (e: KeyboardEvent) => { if (e.key === "Escape") onFermer(); };
    window.addEventListener("keydown", touche);
    return () => { window.removeEventListener("keydown", touche); avant?.focus?.(); };
  }, [onFermer]);
  return createPortal(
    <div className={nuees.voile} onMouseDown={(e) => { if (e.target === e.currentTarget) onFermer(); }}>
      <div ref={boite} tabIndex={-1} role="dialog" aria-modal="true" aria-label={titre} className={`${nuees.fenetre} space-y-4 outline-none`}>
        <div className="flex items-start justify-between gap-4">
          <h2 className="text-titre font-semibold text-hermes-text-bright">{titre}</h2>
          <Bouton petit onClick={onFermer}>Fermer</Bouton>
        </div>
        {children}
      </div>
    </div>, document.body);
}

/** La note d'un modèle pour un rôle, incertitude comprise. Une compétence manquante : pas de note, et on le dit. */
export function noteDe(f: BancFicheDTO | undefined): string {
  return f?.note == null ? "pas mesuré" : `${nombre(f.note)} ± ${nombre(f.erreur ?? 0)}${f.a_remesurer ? ", à refaire" : ""}`;
}

/** Choisir le modèle d'un rôle : seulement ceux qui peuvent le tenir, note, vitesse et mémoire côte à côte. */
export function ChoisirModele({ role, banc, onFermer }: { role: string; banc: BancVueDTO | undefined; onFermer: () => void }) {
  const roles = useRolesAssignation();
  const flotte = useSystemModelRoles();
  const assigner = useAssignerRole();
  const retablir = useRetablirRole();
  const [choix, setChoix] = useState<string | null>(null);
  const r = roles.data?.roles.find((x) => x.role === role);
  const b = banc?.roles.find((x) => x.role === role);
  const fiches = new Map((b ? [b.titulaire, ...b.candidats] : []).map((f) => [f.modele, f]));
  const modeles = new Map((flotte.data?.models ?? []).map((m) => [m.tag, m]));
  const tags = [...(r?.candidats ?? [])].filter((t) => t !== r?.model).sort((x, y) => (fiches.get(y)?.note ?? -1) - (fiches.get(x)?.note ?? -1));
  const occupe = assigner.isPending || retablir.isPending, erreur = assigner.error ?? retablir.error;
  const ligne = (tag: string, enPlace: boolean) => {
    const m = modeles.get(tag), f = fiches.get(tag);
    return (
      <tr key={tag} data-choisi={choix === tag}>
        <th scope="row" title={tag}>{m?.label || nomModele(tag)}{enPlace ? <small className={`ml-2 ${nuees.fort}`}>en place</small> : null}
          {ROLES_AGENT.has(role) && banc?.agent && banc.agent[tag] == null ? <small className="block text-hermes-alarm">outils de l&apos;agent jamais essayés</small> : null}</th>
        <td>{noteDe(f)}</td>
        <td>{m?.vitesse?.code ?? (f?.vitesse ? Math.round(f.vitesse) : null) ?? "—"}{m?.vitesse?.code || f?.vitesse ? "/s" : ""}</td>
        <td>{m?.vram_gb == null ? "—" : `${gioFr(m.vram_gb)} Gio`}</td>
        <td>{enPlace ? null : <Bouton petit disabled={occupe} aria-label={`Choisir ${m?.label || nomModele(tag)}`} onClick={() => setChoix(tag)}>Choisir</Bouton>}</td>
      </tr>
    );
  };
  return (
    <Fenetre titre={nomRole(role)} onFermer={onFermer}>
      <p className="text-corps text-hermes-muted">Seuls les modèles capables de tenir ce rôle sont proposés.</p>
      {r ? (
        <Tableau nom={`Modèles pour ${nomRole(role)}`}>
          <thead><tr><th scope="col">Modèle</th><th scope="col">Note sur 8</th><th scope="col">Écriture</th><th scope="col">Mémoire</th><th scope="col">Choix</th></tr></thead>
          <tbody>{r.model ? ligne(r.model, true) : null}{tags.map((t) => ligne(t, false))}</tbody>
        </Tableau>
      ) : <p className="text-corps text-hermes-muted">{roles.isError ? "Les rôles ne se lisent pas pour le moment." : "Lecture des rôles…"}</p>}
      {choix && (
        <div className="flex flex-wrap items-center gap-3 border-l-2 border-hermes-gold pl-3">
          <span className="text-corps text-hermes-text">{nomModele(choix)} remplacera {nomModele(r?.model)} pour « {nomRole(role)} », tout de suite.</span>
          <Bouton petit variante="p" disabled={occupe} onClick={() => assigner.mutate({ role, model: choix }, { onSuccess: onFermer })}>Confirmer</Bouton>
          <Bouton petit variante="f" onClick={() => setChoix(null)}>Annuler</Bouton>
        </div>
      )}
      {r?.override && r.model_defaut && r.model_defaut !== r.model ? (
        <Bouton petit variante="f" disabled={occupe} onClick={() => retablir.mutate(role, { onSuccess: onFermer })}>Revenir au modèle par défaut, {nomModele(r.model_defaut)}</Bouton>
      ) : null}
      {erreur ? <p role="alert" className="text-corps text-hermes-alarm">Refusé : {messageDe(erreur)}</p> : null}
    </Fenetre>
  );
}

/** L'inverse : un modèle choisi, à quel rôle le donner ? */
export function ConfierUnRole({ tag, banc, onFermer }: { tag: string; banc: BancVueDTO | undefined; onFermer: () => void }) {
  const roles = useRolesAssignation();
  const assigner = useAssignerRole();
  const [choix, setChoix] = useState<string | null>(null);
  const possibles = (roles.data?.roles ?? []).filter((r) => r.reassignable && r.model !== tag && r.candidats.includes(tag));
  const actuel = possibles.find((r) => r.role === choix);
  return (
    <Fenetre titre={`Confier un rôle à ${nomModele(tag)}`} onFermer={onFermer}>
      {possibles.length ? (
        <Tableau nom={`Rôles possibles pour ${nomModele(tag)}`}>
          <thead><tr><th scope="col">Rôle</th><th scope="col">Aujourd&apos;hui</th><th scope="col">Sa note</th><th scope="col">Note de {nomModele(tag)}</th><th scope="col">Choix</th></tr></thead>
          <tbody>
            {possibles.map((r) => {
              const b = banc?.roles.find((x) => x.role === r.role);
              return (
                <tr key={r.role} data-choisi={choix === r.role}>
                  <th scope="row">{nomRole(r.role)}{ROLES_AGENT.has(r.role) && banc?.agent && banc.agent[tag] == null ? <small className="block text-hermes-alarm">outils de l&apos;agent jamais essayés</small> : null}</th>
                  <td>{nomModele(r.model)}</td><td>{b ? noteDe(b.titulaire) : "—"}</td><td>{b ? noteDe(b.candidats.find((c) => c.modele === tag)) : "—"}</td>
                  <td><Bouton petit aria-label={`Lui confier ${nomRole(r.role)}`} onClick={() => setChoix(r.role)}>Confier</Bouton></td>
                </tr>
              );
            })}
          </tbody>
        </Tableau>
      ) : <p className="text-corps text-hermes-muted">{roles.data ? "Aucun autre rôle ne peut lui être confié : il a un usage à part, ou il les tient déjà." : "Lecture des rôles…"}</p>}
      {actuel && (
        <div className="flex flex-wrap items-center gap-3 border-l-2 border-hermes-gold pl-3">
          <span className="text-corps text-hermes-text">{nomModele(tag)} remplacera {nomModele(actuel.model)} pour « {nomRole(actuel.role)} », tout de suite.</span>
          <Bouton petit variante="p" disabled={assigner.isPending} onClick={() => assigner.mutate({ role: actuel.role, model: tag }, { onSuccess: onFermer })}>Confirmer</Bouton>
          <Bouton petit variante="f" onClick={() => setChoix(null)}>Annuler</Bouton>
        </div>
      )}
      {assigner.isError ? <p role="alert" className="text-corps text-hermes-alarm">Refusé : {messageDe(assigner.error)}</p> : null}
    </Fenetre>
  );
}
