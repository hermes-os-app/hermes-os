"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Bouton, Pt } from "@/components/braise";
import { EnCeMoment } from "@/components/en-ce-moment";
import { useAllerAuTableau } from "@/features/atelier/canevas";
import { nomAgent, nomRole } from "@/features/atelier/noms";
import { Jauge, Repli } from "@/features/atelier/pieces";
import { useAgents, useIntelligenceDecisions, useIntelligenceShadow, useMonitoringResources, useSystemModelRoles } from "@/hooks/use-api";
import { useRolesAssignation } from "@/hooks/use-model-overrides";
import { useBanc } from "@/hooks/use-banc";
import { useTravauxModeles } from "@/hooks/use-travaux-modeles";
import { nomModele, pluriel } from "@/lib/noms";
import type { ResourceStatus } from "@/types/hermes";
import { agentsParModele, propositionsParModele, servisLeJour, shadowParModele, type PropositionRole } from "./chaine-logique";
import { carteMemoire, fenetre, gioFr, lignesDuRatelier, type CarteMemoire, type LigneModele } from "./modeles-logique";
import { EtSiTexte, Rebranchement } from "./rebranchement";

/** La vue d'ensemble : la carte graphique, puis chaque modèle avec les rôles qu'il sert et les agents qui le préfèrent.
 *  Choisir un modèle dit s'il tiendrait sur la carte ; choisir un rôle (ou le glisser sur un autre modèle) propose de le
 *  changer de modèle. Le passé et les essais en parallèle se déplient : ils servent rarement. */
export function ChaineNoeud({ onPalette }: { onPalette: () => void }) {
  const flotte = useSystemModelRoles();
  const ressources = useMonitoringResources() as { data?: ResourceStatus };
  const banc = useBanc();
  const agents = useAgents();
  const roles = useRolesAssignation();
  const [choix, setChoix] = useState<string | null>(null);
  const [calqueShadow, setCalqueShadow] = useState(false);
  const [ilYa, setIlYa] = useState(0);
  const [glisse, setGlisse] = useState<{ role: string; de: string } | null>(null);
  const [rebrancher, setRebrancher] = useState<{ role: string; de: string; vers: string | null } | null>(null);
  // Le panneau s'ouvre en haut de la page : sans le ramener à l'écran, un clic sur une carte du bas semblait sans effet.
  const panneau = useRef<HTMLDivElement>(null);
  useEffect(() => { if (rebrancher) panneau.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" }); }, [rebrancher]);
  const aller = useAllerAuTableau();
  const travaux = useTravauxModeles();
  const shadow = useIntelligenceShadow();
  const decisions = useIntelligenceDecisions(500);

  const lignes = useMemo(() => lignesDuRatelier(flotte.data?.models ?? [], flotte.data?.roles ?? []), [flotte.data]);
  const carte = carteMemoire(ressources.data?.gpu);
  const props = useMemo(() => propositionsParModele((banc.data?.roles ?? []).filter((r) => r.conseil?.etat === "mieux")
    .map((r) => ({ role_config: r.role, en_place: r.titulaire.modele, proposition: r.conseil?.modele ?? null }))), [banc.data]);
  const { parModele, routes } = useMemo(() => agentsParModele(agents.data ?? []), [agents.data]);
  const ombres = useMemo(() => shadowParModele(shadow.data?.runs ?? []), [shadow.data]);
  const servis = useMemo(
    () => servisLeJour(decisions.data?.decisions ?? [], ilYa, Date.now() / 1000), [decisions.data, ilYa]);
  const reassignables = useMemo(
    () => new Set((roles.data?.roles ?? []).filter((r) => r.reassignable).map((r) => r.role)), [roles.data]);
  const catalogue = useMemo(() => new Set((flotte.data?.models ?? []).map((m) => m.tag)), [flotte.data]);
  // Pendant un glisser, tout le catalogue llama.cpp s'affiche : un modèle sans rôle est justement une cible.
  const visibles = lignes.filter((l) => l.loaded || l.roles.length || props.has(l.tag) || parModele.has(l.tag)
    || (calqueShadow && ombres.has(l.tag)) || (ilYa > 0 && servis.has(l.tag)) || (!!glisse && catalogue.has(l.tag)));
  const selection = lignes.find((l) => l.tag === choix) ?? null;
  const repos = lignes.length - visibles.length;

  if (flotte.isLoading) return <p className="text-corps text-hermes-muted">Lecture des modèles…</p>;
  if (flotte.isError) return <p role="alert" className="text-corps text-hermes-alarm" title="/system/models injoignable">La liste des modèles ne se lit pas pour le moment.</p>;

  const jour = ilYa === 0 ? "Aujourd'hui" : ilYa === 1 ? "Hier" : `Il y a ${ilYa} jours`;
  return (
    <div className="space-y-5" data-testid="chaine">
      <Occupation carte={carte} residents={lignes.filter((l) => l.loaded && l.gio !== 0)} choisi={selection} />
      <EnCeMoment />
      {rebrancher && (
        <div ref={panneau} className="rounded-lg border border-hermes-gold p-4">
          <Rebranchement key={`${rebrancher.role}-${rebrancher.vers}`} role={rebrancher.role} de={rebrancher.de} vers={rebrancher.vers} choisir onFin={() => setRebrancher(null)} />
        </div>
      )}
      <section className="space-y-3" aria-label="Modèles et rôles">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h3 className="text-lu font-medium text-hermes-text-bright">Qui sert quoi</h3>
            <p className="text-corps text-hermes-muted">Clique sur un rôle pour lui donner un autre modèle.{repos ? <> {aller ? <button type="button" className="b-lien" onClick={() => aller("modeles")}>{pluriel(repos, "modèle")} sans rôle</button> : `${pluriel(repos, "modèle")} sans rôle, dans « Modèles ».`}</> : null}</p>
          </div>
          <Bouton petit variante="f" onClick={onPalette} title="Touche /">Commande rapide</Bouton>
        </div>
        <ul className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 270px), 1fr))" }}>
          {visibles.map((l) => (
            <CarteModele key={l.tag} l={l} choisi={choix === l.tag} onChoisir={() => setChoix(choix === l.tag ? null : l.tag)}
              proposes={props.get(l.tag) ?? []} agents={(parModele.get(l.tag) ?? []).map((a) => nomAgent(a.name))}
              ombre={calqueShadow ? ombres.get(l.tag) ?? null : null}
              servi={ilYa > 0 ? servis.get(l.tag) ?? 0 : null}
              deplacables={reassignables}
              cible={!!glisse && glisse.de !== l.tag && catalogue.has(l.tag)}
              travail={travaux.find((t) => t.modele === l.tag && t.etat === "calcule")?.nom}
              onProposer={(p) => setRebrancher({ role: p.role, de: p.enPlace ?? "", vers: p.propose })}
              onChanger={(role) => setRebrancher({ role, de: l.tag, vers: null })}
              onGlisser={(role) => setGlisse(role ? { role, de: l.tag } : null)}
              onDeposer={() => { if (glisse && glisse.de !== l.tag && catalogue.has(l.tag)) setRebrancher({ ...glisse, vers: l.tag }); setGlisse(null); }} />
          ))}
        </ul>
        {routes.length > 0 && (
          <p className="text-corps text-hermes-muted">
            {routes.length > 1 ? "Ces agents prennent" : "Cet agent prend"} le modèle du rôle demandé : {routes.map((a) => nomAgent(a.name)).join(", ")}.
          </p>
        )}
      </section>
      <Repli titre="Revoir un autre jour, ou les essais en parallèle">
        <div className="space-y-3">
          <label className="flex flex-wrap items-center gap-3 text-corps text-hermes-text">
            Jour
            <input type="range" min={0} max={13} value={13 - ilYa} aria-label="Curseur du temps" aria-valuetext={jour}
              onChange={(e) => setIlYa(13 - Number(e.target.value))} className="h-8 w-48 accent-[var(--hermes-sodium)]" />
            <span className={ilYa ? "text-hermes-gold" : "text-hermes-muted"}>{jour}</span>
          </label>
          {ilYa > 0 && (
            <p className="text-corps text-hermes-muted" data-testid="note-temps">
              {jour}, {pluriel([...servis.values()].reduce((a, b) => a + b, 0), "réponse notée", "réponses notées")} au journal. Les cartes disent
              quel modèle a réellement répondu ce jour-là. Les rôles affichés sont ceux d&apos;aujourd&apos;hui : l&apos;historique des affectations n&apos;est pas enregistré.
            </p>
          )}
          <label className="flex min-h-8 items-center gap-3 text-corps text-hermes-text">
            <input type="checkbox" checked={calqueShadow} onChange={() => setCalqueShadow(!calqueShadow)} />
            Montrer les essais en parallèle{shadow.data ? ` · ${shadow.data.runs.length}` : ""}
          </label>
          {calqueShadow && shadow.data && !shadow.data.policy.enabled && (
            <p className="text-corps text-hermes-muted">Les essais en parallèle sont arrêtés. Ils s&apos;activent dans « Évolution ».</p>
          )}
        </div>
      </Repli>
    </div>
  );
}

function CarteModele({ l, choisi, onChoisir, proposes, agents, ombre, servi, deplacables, cible, travail, onProposer, onChanger, onGlisser, onDeposer }: {
  l: LigneModele; choisi: boolean; onChoisir: () => void; proposes: PropositionRole[]; agents: string[];
  ombre: { essais: number; termines: number; contre: string[] } | null; servi: number | null;
  deplacables: Set<string>; cible: boolean; travail?: string; onProposer: (p: PropositionRole) => void; onChanger: (role: string) => void; onGlisser: (role: string | null) => void; onDeposer: () => void;
}) {
  const [survol, setSurvol] = useState(false);
  return (
    <li data-testid={`modele-${l.tag}`}
      onDragOver={(e) => { if (cible) { e.preventDefault(); setSurvol(true); } }}
      onDragLeave={() => setSurvol(false)}
      onDrop={(e) => { e.preventDefault(); setSurvol(false); onDeposer(); }}
      className={`space-y-2 rounded-lg border p-3 transition-[border-color,opacity] ${servi === 0 ? "opacity-50" : ""} ${
        survol ? "border-hermes-gold bg-[color-mix(in_srgb,var(--hermes-gold)_8%,transparent)]"
        : choisi ? "border-hermes-sodium"
        : cible ? "border-dashed border-[color-mix(in_srgb,var(--hermes-gold)_55%,transparent)]"
        : "border-hermes-border"}`}>
      <button type="button" aria-pressed={choisi} onClick={onChoisir} title={`${l.tag} (${l.moteur})`} className="block min-h-8 w-full text-left">
        <span className="flex items-center gap-2 text-corps font-medium text-hermes-text-bright"><Pt etat={l.loaded ? "v" : undefined} />{l.alias ?? nomModele(l.tag)}</span>
        <span className="block text-petit text-hermes-muted">
          {l.gio == null ? "mémoire non mesurée" : l.gio === 0 ? "sur le processeur" : `${gioFr(l.gio)} Gio`}{l.fenetre == null ? "" : ` · contexte ${fenetre(l.fenetre)}`}{travail ? "" : l.loaded ? " · chargé" : ""}
          {travail ? <b className="font-medium text-hermes-sodium"> · {travail}</b> : null}
        </span>
      </button>
      {servi != null && <p className="text-petit text-hermes-gold">{servi ? `A répondu ${pluriel(servi, "fois", "fois")}` : "N'a pas répondu ce jour-là"}</p>}
      <ul className="flex flex-wrap gap-1.5" aria-label={`Rôles de ${l.alias ?? nomModele(l.tag)}`}>
        {l.roles.map((r) => (
          <li key={r}>
            {deplacables.has(r) ? (
              // Un <div> et non un <button> : un élément glissable dans un bouton ne se glisse pas sous Chromium.
              <div role="button" tabIndex={0} draggable title={`${r} : clique pour changer de modèle, ou glisse sur un autre modèle`}
                onClick={() => onChanger(r)}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onChanger(r); } }}
                onDragStart={(e) => { e.dataTransfer.setData("text/plain", r); e.dataTransfer.effectAllowed = "move"; onGlisser(r); }}
                onDragEnd={() => onGlisser(null)}
                className="flex min-h-8 cursor-grab items-center rounded border border-hermes-border px-2.5 text-petit text-hermes-text hover:border-hermes-sodium">{nomRole(r)}</div>
            ) : <span title={`${r} : service à part, son modèle ne se change pas ici`} className="flex min-h-8 items-center px-1 text-petit text-hermes-muted">{nomRole(r)}</span>}
          </li>
        ))}
        {!l.roles.length && !proposes.length && <li className="text-petit text-hermes-muted">Aucun rôle</li>}
      </ul>
      {proposes.length > 0 && (
        <div className="space-y-1.5">
          <p className="text-petit text-hermes-gold" title="D'après les notes du banc, au-delà de leur incertitude.">Nettement mieux noté au banc :</p>
          <ul className="flex flex-wrap gap-1.5" aria-label="Rôles proposés">
            {proposes.map((p) => (
              <li key={p.role}>
                <button type="button" onClick={() => onProposer(p)} title={p.enPlace ? `Aujourd'hui : ${nomModele(p.enPlace)}` : undefined}
                  className="min-h-8 rounded border border-dashed border-hermes-gold px-2.5 text-petit text-hermes-text hover:border-solid">{nomRole(p.role)}</button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {ombre && (
        <p className="text-petit text-hermes-glacier" data-testid={`ombre-${l.tag}`}>
          En parallèle : {pluriel(ombre.essais, "essai")}, {pluriel(ombre.termines, "fini")} · contre {ombre.contre.map(nomModele).join(", ") || "un modèle inconnu"}
        </p>
      )}
      {agents.length > 0 && <p className="text-petit text-hermes-muted">Préféré par {agents.join(", ")}</p>}
    </li>
  );
}

/** La carte graphique d'une ligne : ce qui l'occupe, la limite d'admission, et ce que prendrait le modèle choisi. */
export function Occupation({ carte, residents, choisi }: { carte: CarteMemoire | null; residents: LigneModele[]; choisi: LigneModele | null }) {
  if (!carte || carte.occupeGio == null) {
    return <p className="text-corps text-hermes-muted">L&apos;occupation de la carte graphique n&apos;est pas mesurée pour le moment.</p>;
  }
  return (
    <section className="space-y-2" aria-label="Carte graphique">
      <h3 className="text-lu font-medium text-hermes-text-bright">Carte graphique</h3>
      <Jauge nom="Mémoire de la carte" part={carte.occupeGio / carte.totalGio} couleur="var(--hermes-sodium)"
        texte={`${gioFr(carte.occupeGio)} Gio occupés sur ${gioFr(carte.totalGio)}`} />
      <p className="text-corps text-hermes-muted">
        {residents.length ? `Chargé : ${residents.map((r) => r.alias ?? nomModele(r.tag)).join(", ")}. `
          : carte.occupeGio > 2 ? "Hermes n'y a chargé aucun modèle : un autre programme l'occupe. " : "Aucun modèle chargé. "}
        Hermes refuse un modèle qui ne tiendrait pas en entier sur la carte.
      </p>
      {choisi && <EtSiTexte l={choisi} carte={carte} />}
    </section>
  );
}
