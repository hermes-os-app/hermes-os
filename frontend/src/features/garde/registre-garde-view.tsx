"use client";

/** Garde › Registre — le guichet d'accord d'Aegis et ce qui a été décidé
 *  (maquette garde-approbations, 2026-10-23).
 *
 *  Trois sources, celles que l'ancien Governance Center avait remises sur
 *  la bonne autorité (G-36, G-37) : la file d'Aegis (SQLite), la matrice
 *  qu'`AegisEngine` relit à chaque évaluation, et le journal du §18. Le
 *  guichet reste dessiné quand il est vide : l'opérateur voit où la
 *  prochaine demande se posera, et ce qu'un accord vaut. */
import { useMemo, useState } from "react";
import { Bouton, Champ, EnTete, Segment } from "@/components/braise";
import {
  useApprovals, useApproveAction, useAuditLog, useAutonomy, useRejectAction,
} from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { nomModele, pluriel } from "@/lib/noms";
import type { ApprobationAegis, EntreeJournal } from "@/types/hermes";
import {
  LIBELLE_DECISION, cibleDe, classerDecision, enAttente, historique, nomDemandeur, phraseDeDecision, type ClasseDecision,
} from "./garde-logique";
import { nomAction, nomNiveau, nomResultat, resultatBon } from "./garde-noms";
import { Chargement, Erreur, Puce, Tableau, Vide, messageErreur, quand } from "./garde-ui";

type Onglet = "approbations" | "regles" | "audit";
const ONGLETS: readonly Onglet[] = ["approbations", "regles", "audit"];
type Filtre = "toutes" | Exclude<ClasseDecision, "attente">;
const PAGE = 12;

export function RegistreGardeView() {
  const param = useCockpitStore((s) => s.activeViewParam);
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  const onglet: Onglet = ONGLETS.includes(param as Onglet) ? (param as Onglet) : "approbations";
  const choisir = (o: Onglet) => setActiveView("governance", o === "approbations" ? null : o);
  const approbations = useApprovals();
  const attente = enAttente(approbations.data).length;

  return (
    <div className="min-w-0 pb-8">
      <EnTete
        titre={onglet === "approbations" ? "Demandes" : onglet === "regles" ? "Règles d'Aegis" : "Journal"}
        droite={
          <Segment<Onglet> label="Registre" valeur={onglet} onChange={choisir}
            options={[
              { id: "approbations", label: attente ? `Demandes (${attente})` : "Demandes" },
              { id: "regles", label: "Règles" },
              { id: "audit", label: "Journal" },
            ]} />
        }
      />
      {onglet === "approbations" && <Approbations />}
      {onglet === "regles" && <Regles />}
      {onglet === "audit" && <Audit />}
    </div>
  );
}

/* ── Demandes : le guichet et l'historique ──────────────────────────── */

function Approbations() {
  const approbations = useApprovals();
  const approuver = useApproveAction();
  const rejeter = useRejectAction();
  const [erreur, setErreur] = useState<string | null>(null);
  const [recherche, setRecherche] = useState("");
  const [filtre, setFiltre] = useState<Filtre>("toutes");
  const [page, setPage] = useState(PAGE);

  const attente = enAttente(approbations.data);
  const passees = historique(approbations.data);
  const visibles = passees.filter((a) => {
    if (filtre !== "toutes" && classerDecision(a) !== filtre) return false;
    if (!recherche) return true;
    const t = `${a.action_type} ${nomAction(a.action_type)} ${cibleDe(a)} ${a.requesting_agent} ${a.description}`.toLowerCase();
    return t.includes(recherche.toLowerCase());
  });

  const decider = (id: string, verbe: "approuver" | "rejeter") => {
    setErreur(null);
    (verbe === "approuver" ? approuver : rejeter).mutate(
      { id },
      { onError: (e) => setErreur(messageErreur(e)) },
    );
  };
  const occupe = approuver.isPending || rejeter.isPending;

  return (
    <>
      <div className="mt-5 rounded-xl border border-[var(--line-2)] p-5" data-testid="guichet">
        {approbations.isLoading ? <Chargement quoi="Lecture des demandes" />
          : approbations.isError ? <Erreur quoi="File Aegis illisible" erreur={approbations.error} />
          : attente.length === 0 ? (
            <>
              <p className="text-[18px] font-medium text-hermes-text-bright">Rien n&apos;attend ta décision.</p>
              <p className="mt-1 text-corps text-hermes-muted">La prochaine demande arrivera ici.</p>
            </>
          ) : (
            <ul className="flex flex-col gap-6">
              {attente.map((a) => (
                <Demande key={a.id} a={a} occupe={occupe}
                  onAccorder={() => decider(a.id, "approuver")} onRefuser={() => decider(a.id, "rejeter")} />
              ))}
            </ul>
          )}
        {erreur ? <p role="alert" className="mt-3 text-corps text-[var(--alarm)]">Décision refusée : {erreur}</p> : null}
        <p className="mt-4 text-corps text-hermes-muted">Un accord vaut pour une seule tentative. La suivante redemande, même identique.</p>
      </div>

      <section className="mt-8">
        <h3 className="mb-3 text-[17px] font-semibold text-hermes-text-bright">Décisions passées</h3>
        <div className="flex flex-wrap items-center gap-3 pb-3">
          <Champ className="w-[340px] max-w-full">
            <input value={recherche} onChange={(e) => { setRecherche(e.target.value); setPage(PAGE); }}
              placeholder="Chercher une action, un fichier…" aria-label="Chercher dans les décisions passées" />
          </Champ>
          <Segment<Filtre> label="Décision" valeur={filtre} onChange={(f) => { setFiltre(f); setPage(PAGE); }}
            options={[
              { id: "toutes", label: "Toutes" }, { id: "accordee", label: "Accordées" },
              { id: "refusee", label: "Refusées" }, { id: "expiree", label: "Expirées" },
            ]} />
        </div>
        {approbations.isLoading || approbations.isError ? null : passees.length === 0 ? (
          <Vide>Aucune décision encore : Aegis n&apos;a rien eu à te demander.</Vide>
        ) : (
          <>
            <Tableau testid="historique" legende="Décisions passées" colonnes={["Demande", "Décision", "Quand"]}>
              {visibles.slice(0, page).map((a) => <LigneDecision key={a.id} a={a} />)}
            </Tableau>
            {visibles.length === 0 ? <Vide>Aucune décision ne correspond à ce filtre.</Vide> : null}
            {visibles.length > page ? (
              <button type="button" className="garde-lien mt-2" onClick={() => setPage((p) => p + 30)}>{`Voir plus (${pluriel(visibles.length - page, "restante")})`}</button>
            ) : null}
          </>
        )}
      </section>
    </>
  );
}

function Demande({ a, occupe, onAccorder, onRefuser }: {
  a: ApprobationAegis; occupe: boolean; onAccorder: () => void; onRefuser: () => void;
}) {
  return (
    <li className="min-w-0">
      <p className="text-[18px] font-medium leading-snug text-hermes-text-bright">{phraseDeDecision(a)}</p>
      {a.reason ? <p className="mt-1 text-corps text-hermes-text">{a.reason}</p> : null}
      <p className="b-mono mt-2 line-clamp-4 break-all text-petit text-hermes-muted" title={cibleDe(a)}>{cibleDe(a)}</p>
      {a.description && a.description !== cibleDe(a) ? <p className="mt-1 line-clamp-2 text-corps text-hermes-muted" title={a.description}>{a.description}</p> : null}
      <div className="garde-choix max-w-[360px]">
        <Bouton variante="p" disabled={occupe} onClick={onAccorder}>Accorder une fois</Bouton>
        <Bouton variante="a" disabled={occupe} onClick={onRefuser}>Refuser</Bouton>
      </div>
      <p className="mt-2 text-petit text-hermes-muted">Demandé le {quand(a.created_at)}{a.expires_at ? `, à décider avant le ${quand(a.expires_at)}` : ""}.</p>
    </li>
  );
}

function LigneDecision({ a }: { a: ApprobationAegis }) {
  const c = classerDecision(a);
  const consommee = String(a.status).toLowerCase() === "used";
  return (
    <tr>
      <th scope="row" className="!font-normal">
        <span className="line-clamp-2" title={cibleDe(a).slice(0, 600)}>{phraseDeDecision(a)}</span>
      </th>
      <td title={consommee ? "L'agent s'en est servi" : undefined}>
        <Puce ton={c === "accordee" ? "ok" : c === "refusee" ? "a" : undefined}>{c === "attente" ? "en attente" : LIBELLE_DECISION[c]}</Puce>
      </td>
      <td className="whitespace-nowrap !text-hermes-muted"><time>{quand(a.decided_at ?? a.created_at)}</time></td>
    </tr>
  );
}

/* ── Règles : la matrice qu'Aegis applique ──────────────────────────── */

function Regles() {
  const autonomie = useAutonomy();
  const [recherche, setRecherche] = useState("");
  const [filtre, setFiltre] = useState<"tous" | "humain" | "autorise">("tous");
  const cats = autonomie.data?.categories ?? [];
  const visibles = cats.filter((c) => {
    if (filtre !== "tous" && c.effet_courant !== filtre) return false;
    return !recherche || `${c.nom} ${nomAction(c.nom)}`.toLowerCase().includes(recherche.toLowerCase());
  }).sort((a, b) => nomAction(a.nom).localeCompare(nomAction(b.nom), "fr"));

  return (
    <div className="mt-5">
      <p className="max-w-[60rem] text-corps leading-relaxed text-hermes-text">
        Ce qu&apos;Aegis fait de chaque action en mode {nomNiveau(autonomie.data?.level).toLowerCase()}. Celles marquées « toujours à toi »
        te demandent quel que soit le mode.
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-3 pb-3">
        <Champ className="w-[340px] max-w-full">
          <input value={recherche} onChange={(e) => setRecherche(e.target.value)} placeholder="Chercher une action…" aria-label="Chercher une action" />
        </Champ>
        <Segment label="Effet" valeur={filtre} onChange={setFiltre}
          options={[{ id: "tous", label: "Toutes" }, { id: "humain", label: "Te demandent" }, { id: "autorise", label: "Passent seules" }]} />
      </div>
      {autonomie.isLoading ? <Chargement quoi="Lecture des règles" />
        : autonomie.isError ? <Erreur quoi="Règles d'Aegis illisibles" erreur={autonomie.error} />
        : cats.length === 0 ? <Vide>Aegis n&apos;a pas donné ses règles.</Vide>
        : visibles.length === 0 ? <Vide>Aucune action ne correspond à ce filtre.</Vide>
        : (
          <Tableau legende="Règles d'Aegis" colonnes={["Action", "En ce moment", "Pourquoi"]}>
            {visibles.map((c) => (
              <tr key={c.nom} title={c.nom}>
                <th scope="row">{nomAction(c.nom)}</th>
                <td><Puce ton={c.effet_courant === "humain" ? "v" : "ok"}>{c.effet_courant === "humain" ? "te demande" : "passe seule"}</Puce></td>
                <td className="!text-hermes-muted">{c.mandatory_validation ? "toujours à toi" : !c.mutating ? "ne fait que lire" : c.min_autonomy_for_auto_allow ? `passe seule à partir du mode ${nomNiveau(c.min_autonomy_for_auto_allow).toLowerCase()}` : ""}</td>
              </tr>
            ))}
          </Tableau>
        )}
    </div>
  );
}

/* ── Journal : le journal d'audit du §18 ────────────────────────────── */

function Audit() {
  const audit = useAuditLog();
  const [recherche, setRecherche] = useState("");
  const [page, setPage] = useState(40);
  const tout = useMemo(() => audit.data ?? [], [audit.data]);
  const visibles = tout.filter((e) => !recherche || JSON.stringify(e).toLowerCase().includes(recherche.toLowerCase()));

  return (
    <div className="mt-5">
      <Champ className="mb-3 w-[420px] max-w-full">
        <input value={recherche} onChange={(e) => { setRecherche(e.target.value); setPage(40); }} placeholder="Chercher dans le journal…" aria-label="Chercher dans le journal" />
      </Champ>
      {audit.isLoading ? <Chargement quoi="Lecture du journal" />
        : audit.isError ? <Erreur quoi="Journal illisible" erreur={audit.error} />
        : tout.length === 0 ? <Vide>Le journal est vide.</Vide>
        : visibles.length === 0 ? <Vide>Aucune entrée ne correspond à cette recherche.</Vide>
        : (
          <>
            <Tableau legende="Journal des actions" colonnes={["Demande", "Résultat", "Modèle", { t: "Durée", n: true }, "Quand"]}>
              {visibles.slice(0, page).map((e, i) => <LigneAudit key={e.id ?? i} e={e} />)}
            </Tableau>
            {visibles.length > page ? <button type="button" className="garde-lien mt-2" onClick={() => setPage((p) => p + 100)}>{`Voir plus (${pluriel(visibles.length - page, "restante")})`}</button> : null}
          </>
        )}
    </div>
  );
}

function LigneAudit({ e }: { e: EntreeJournal }) {
  const decision = (e.routing_decision ?? {}) as { model_selected?: string; reason?: string };
  return (
    <tr>
      <th scope="row" className="!font-normal"><span className="line-clamp-2" title={e.request ?? ""}>{e.request || "Demande non notée"}</span>
        <span className="block text-petit text-hermes-muted">{nomDemandeur(e.agent)}</span></th>
      <td>{e.result ? <Puce ton={resultatBon(e.result) ? "ok" : "a"}>{nomResultat(e.result)}</Puce> : <span className="text-hermes-muted">non noté</span>}</td>
      <td title={decision.model_selected}>{decision.model_selected ? nomModele(decision.model_selected) : "aucun"}</td>
      <td className="n">{typeof e.duration_ms === "number" ? `${(e.duration_ms / 1000).toFixed(1).replace(".", ",")} s` : "non mesurée"}</td>
      <td className="whitespace-nowrap !text-hermes-muted"><time>{quand(e.timestamp)}</time></td>
    </tr>
  );
}
